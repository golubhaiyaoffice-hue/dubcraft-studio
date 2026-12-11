use super::{FilmcraftApp, Pending, service, valid_slug};
use filmcraft_engine::{EngineError, Session};
use filmcraft_media::{MediaSource, reader::FileReader, wav::WavSource};
use filmcraft_project::{ClipId, ItemId, MediaRef, Project, Track, TrackId, TrackKind};
use filmcraft_time::{Tick, TimeRange};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
};

fn cached_audio(project: &Path, line: &str, take: &Value, fitted: bool) -> Result<PathBuf, String> {
    if !super::valid_slug(line) {
        return Err("Invalid dialogue ID.".into());
    }
    let dir = project.join("work/filmcraft-takes").join(line);
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let audio = project.join("takes/audio");
    let source = if fitted { audio.join("fitted") } else { audio }.join(format!("{line}.wav"));
    let mut reader = fs::File::open(&source).map_err(|e| format!("{}: {e}", source.display()))?;
    let mut temp = tempfile::NamedTempFile::new_in(&dir).map_err(|e| e.to_string())?;
    let mut hash = Sha256::new();
    let mut buf = [0; 65536];
    loop {
        let n = reader.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        hash.update(&buf[..n]);
        temp.write_all(&buf[..n]).map_err(|e| e.to_string())?;
    }
    let digest = format!("{:x}", hash.finalize());
    if !fitted
        && let Some(expected) = take["wav_sha256"].as_str().filter(|s| !s.is_empty())
        && expected != digest
    {
        return Err(format!("Take {line} changed. Refresh before replacing."));
    }
    let file = dir.join(format!("{digest}.wav"));
    if !file.exists() {
        temp.persist_noclobber(&file).map_err(|e| e.to_string())?;
    }
    Ok(file)
}
pub(super) fn media_path(s: &Session, id: ItemId) -> Option<&Path> {
    match &s.project.item(id)?.as_media()?.media {
        MediaRef::File { path } => Some(Path::new(path)),
        _ => None,
    }
}
#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Stem {
    Vocals,
    Background,
}

impl Stem {
    pub(super) const ALL: [Self; 2] = [Self::Vocals, Self::Background];

    pub(super) fn index(self) -> usize {
        match self {
            Self::Vocals => 0,
            Self::Background => 1,
        }
    }

    pub(super) fn key(self) -> &'static str {
        match self {
            Self::Vocals => "vocals",
            Self::Background => "background",
        }
    }

    pub(super) fn label(self) -> &'static str {
        match self {
            Self::Vocals => "Vocals",
            Self::Background => "Background",
        }
    }

    fn matches(self, s: &Session, slug: &str, item: ItemId) -> bool {
        // Managed review sequences copied between installations can still reference the old project root.
        let suffix = Path::new(slug).join("work/separation").join(format!("{}.wav", self.key()));
        media_path(s, item).is_some_and(|path| path.ends_with(suffix))
    }

    pub(super) fn for_item(s: &Session, slug: &str, item: ItemId) -> Option<Self> {
        Self::ALL.into_iter().find(|role| role.matches(s, slug, item))
    }
}

pub(super) fn edit_uses_stem(s: &Session, slug: &str, role: Stem) -> bool {
    let Some((_, review, _)) = s.project.dubbing_sequences.as_ref() else { return false };
    s.project
        .sequences()
        .filter(|item| item.id != *review)
        .filter_map(|item| item.as_sequence())
        .flat_map(|seq| &seq.audio_tracks)
        .flat_map(|track| &track.items)
        .any(|clip| role.matches(s, slug, clip.item))
}

pub(super) fn sync_review_stems(app: &mut super::FilmcraftApp, slug: &str, fresh: [Option<std::time::SystemTime>; 2]) -> Result<(), String> {
    sync_review_version(app, slug, fresh, None)
}

pub(super) fn sync_review_version(
    app: &mut super::FilmcraftApp,
    slug: &str,
    fresh: [Option<std::time::SystemTime>; 2],
    version: Option<(&str, &str)>,
) -> Result<(), String> {
    let changed = fresh != app.studio.stem_modified;
    if changed {
        app.stop_for_scrub();
    }
    let previous = app.studio.stem_modified;
    let label = version.map_or("Update generated review tracks", |(_, label)| label);
    let mut source_error = None;
    app.session
        .edit_group(label, |session| {
            sync_stems(session, slug, fresh, previous)?;
            source_error = session.edit_group("Synchronize dubbed source audio", |session| super::edit_foundation::sync_sources(session, slug)).err();
            if let Some((version, _)) = version {
                session.edit(label, |project, _| {
                    project.prepare_version = Some(version.into());
                    Ok(())
                })?;
            }
            Ok(())
        })
        .map_err(|error| error.to_string())?;
    if changed {
        app.session.media.clear();
        app.tl.peaks.lock().unwrap_or_else(|error| error.into_inner()).clear();
    }
    app.studio.stem_modified = fresh;
    source_error.map_or(Ok(()), |error| Err(error.to_string()))
}

fn sync_stems(
    s: &mut Session,
    slug: &str,
    fresh: [Option<std::time::SystemTime>; 2],
    previous: [Option<std::time::SystemTime>; 2],
) -> filmcraft_engine::Result<()> {
    let review = s.project.dubbing_sequences.as_ref().filter(|(id, _, _)| id == slug).map(|(_, review, _)| *review)
        .ok_or(filmcraft_engine::EngineError::NoSequence)?;
    let root = super::folder(slug).join("work/separation");
    for role in Stem::ALL {
        let index = role.index();
        let path = root.join(format!("{}.wav", role.key()));
        let item = s
            .project.sequence(review)
            .and_then(|seq| seq.audio_tracks.iter().flat_map(|track| &track.items).find(|clip| role.matches(s, slug, clip.item)).map(|clip| clip.item));
        let Some(item) = item else { continue };
        if fresh[index].is_none() {
            if !edit_uses_stem(s, slug, role) {
                remove_review_stem(s, review, item).map_err(filmcraft_engine::EngineError::Other)?;
            }
        } else if previous[index].is_some_and(|stamp| Some(stamp) != fresh[index]) {
            s.execute("media.relink", json!({"item":item.0,"path":path,"force":true,"relinkOthers":false}))?;
        }
    }
    add_stems(s, slug).map_err(filmcraft_engine::EngineError::Other)?;
    Ok(())
}

fn remove_review_stem(s: &mut Session, review: ItemId, item: ItemId) -> Result<(), String> {
    let seq = s.project.sequence(review).ok_or("Source review sequence is missing.")?;
    let mut clips = Vec::new();
    let mut lanes = Vec::new();
    for lane in &seq.audio_tracks {
        let first = clips.len();
        clips.extend(lane.items.iter().filter(|clip| clip.item == item).map(|clip| clip.id));
        if clips.len() > first {
            lanes.push(lane.id);
        }
    }
    s.edit_group("Remove generated stem from review", |s| {
        // A bin deletion keeps file-backed clips offline while they are still on a sequence.
        s.edit_sequence_at(review, "Detach review clips", None, |seq, _, state| {
            filmcraft_edit::delete_items(seq, &clips);
            state.selection.retain(|id| !clips.contains(id));
            seq.audio_tracks.retain(|track| !lanes.contains(&track.id) || !track.items.is_empty());
            Ok(())
        })?;
        s.execute("project.delete", json!({"items":[item.0]}))?;
        Ok(())
    })
    .map_err(|error| error.to_string())
}
pub(super) fn line_for(s: &Session, slug: &str, id: ItemId) -> Option<String> {
    line_for_item(&s.project, slug, id)
}

fn line_for_item(project: &Project, slug: &str, id: ItemId) -> Option<String> {
    let root = super::folder(slug).join("work/filmcraft-takes");
    let MediaRef::File { path } = &project.item(id)?.as_media()?.media else { return None };
    let path = Path::new(path);
    let dir = path.parent()?;
    if !path.starts_with(root) && !dir.parent()?.ends_with(Path::new(slug).join("work/filmcraft-takes")) { return None; }
    let line = dir.file_name()?.to_str()?;
    valid_slug(line).then(|| line.to_owned())
}
pub(super) fn has_edit_references(s: &Session, slug: &str) -> bool {
    let review = s.project.dubbing_sequences.as_ref().map(|(_, review, _)| *review);
    let raw = super::folder(slug).join("takes/audio");
    s.project.sequences().filter(|item| Some(item.id) != review).any(|item| {
        s.project.sequence(item.id).is_some_and(|sequence| {
            sequence.audio_tracks.iter().chain(&sequence.video_tracks).flat_map(|track| &track.items).any(|clip| {
                Some(clip.item) == review || line_for(s, slug, clip.item).is_some() || media_path(s, clip.item).is_some_and(|path| path.starts_with(&raw))
            })
        })
    })
}

pub(super) fn selected_line(s: &Session, slug: &str) -> Option<String> {
    let id = s.state.selection.first()?;
    let seq = s.active_sequence()?;
    let clip = seq.audio_tracks.iter().flat_map(|t| &t.items).find(|c| c.id == *id)?;
    line_for(s, slug, clip.item)
}

/// A take with usable audio for its current dialogue text. Which engine, voice or
/// generation setting is selected now belongs to the *next* take, never to this one.
pub(super) fn valid_take(take: &Value) -> bool {
    matches!(take["status"].as_str(), Some("generated" | "approved" | "fitted" | "placed"))
        && take["audio_missing"] != true
        && take["translation_stale"] != true
}

pub(super) fn raw_lane(track: &Track, s: &Session, slug: &str) -> bool {
    review_take_lane(track, &s.project, slug)
}

pub(crate) fn review_take_lane(track: &Track, project: &Project, slug: &str) -> bool {
    track.name.strip_prefix('V').and_then(|v| v.parse::<u32>().ok()).is_some_and(|n| n > 0)
        && !track.items.is_empty()
        && track.items.iter().all(|clip| line_for_item(project, slug, clip.item).is_some())
}

const TAKE_ID: &str = "dubforge.take_identity";
const TAKE_NUMBER: &str = "dubforge.take_number";

fn stamp_take(project: &mut filmcraft_project::Project, item: ItemId, take: &Value) {
    if let Some(item) = project.item_mut(item) {
        if let Some(identity) = take["take_identity"].as_str() {
            item.metadata.insert(TAKE_ID.into(), identity.into());
        }
        if let Some(number) = take["take_number"].as_u64() {
            item.metadata.insert(TAKE_NUMBER.into(), number.to_string());
        }
    }
}

pub(crate) fn item_take_number(project: &filmcraft_project::Project, item: ItemId) -> Option<u64> {
    project.item(item)?.metadata.get(TAKE_NUMBER)?.parse().ok()
}

pub(crate) fn edit_take_number(app: &super::FilmcraftApp, item: ItemId) -> Option<u64> {
    let project = &app.session.project;
    if let Some(number) = item_take_number(project, item) { return Some(number); }
    let line = line_for(&app.session, &app.studio.slug, item)?;
    let digest = media_path(&app.session, item)?.file_stem()?.to_str()?;
    let row = super::rows(&app.studio.data.takes["takes"]).iter().find(|row| row["line_id"] == line)?;
    let mut choices = super::rows(&row["available_takes"]).iter().filter(|take| take["wav_sha256"] == digest);
    let number = choices.next()?["take_number"].as_u64()?;
    choices.next().is_none().then_some(number)
}

fn matches_take(s: &Session, item: ItemId, take: &Value) -> bool {
    take["take_identity"].as_str().is_none_or(|id| s.project.item(item)
        .and_then(|item| item.metadata.get(TAKE_ID)).is_some_and(|stored| stored == id))
}

fn take_matches(s: &Session, item: ItemId, take: &Value) -> bool {
    matches_take(s, item, take)
        && take["wav_sha256"].as_str().is_some_and(|hash| media_path(s, item)
            .and_then(Path::file_stem).is_some_and(|stem| stem == hash))
}

fn take_item(s: &mut Session, slug: &str, line: &str, take: &Value) -> filmcraft_engine::Result<ItemId> {
    if !valid_slug(line) {
        return Err(EngineError::Other("Invalid dialogue ID.".into()));
    }
    let folder = super::folder(slug);
    let cached = take["wav_sha256"].as_str()
        .filter(|hash| hash.len() == 64 && hash.bytes().all(|c| c.is_ascii_hexdigit()))
        .map(|hash| folder.join("work/filmcraft-takes").join(line).join(format!("{hash}.wav")))
        .filter(|path| path.is_file());
    let path = match cached {
        Some(path) => path,
        None => cached_audio(&folder, line, take, false).map_err(EngineError::Other)?,
    };
    if let Some(item) = s.project.items.keys().copied()
        .find(|item| media_path(s, *item) == Some(path.as_path()) && matches_take(s, *item, take))
    {
        return Ok(item);
    }
    let imported = s.execute("file.import", json!({"paths":[path]}))?;
    let item = ItemId(imported["items"][0].as_u64().ok_or_else(|| EngineError::Other("Could not import the WAV.".into()))?);
    s.edit("Record take identity", |project, _| {
        stamp_take(project, item, take);
        Ok(())
    })?;
    Ok(item)
}

/// Project the current raw takes into the existing native source review sequence.
pub(super) fn sync_raw_review(s: &mut Session, slug: &str, takes: &[Value]) -> Result<(), String> {
    let Some((_, review, _)) = s.project.dubbing_sequences.as_ref().filter(|(id, _, _)| id == slug) else { return Ok(()) };
    let review = *review;
    let Some(seq) = s.project.sequence(review) else { return Ok(()) };
    let old_lanes: Vec<_> = seq.audio_tracks.iter().filter(|track| raw_lane(track, s, slug)).cloned().collect();
    let mut desired: Vec<_> = takes
        .iter()
        .filter(|take| valid_take(take))
        .filter_map(|take| {
            let start = take["start"].as_f64().filter(|v| v.is_finite() && *v >= 0.)?;
            let duration = take["natural_duration_s"].as_f64().filter(|v| v.is_finite() && *v > 0.)?;
            Some((super::val(take, "line_id"), Tick::from_seconds_f64(start), Tick::from_seconds_f64(duration), take))
        })
        .collect();
    desired.sort_by_key(|(id, start, _, _)| (*start, *id));
    let current: Vec<_> = old_lanes.iter().flat_map(|t| &t.items).collect();
    if current.len() == desired.len()
        && desired.iter().all(|(id, start, duration, take)| {
            current.iter().any(|clip| {
                clip.start == *start
                    && clip.duration == *duration
                    && line_for(s, slug, clip.item).as_deref() == Some(*id)
                    && take_matches(s, clip.item, take)
            })
        })
    {
        return Ok(());
    }
    let rate = seq.settings.frame_rate;
    // The lanes are a projection of the current takes. Resource edits own the undo step.
    let history = std::mem::take(&mut s.history);
    let result = s.edit_group("Update raw dialogue review", |s| {
        let mut media = Vec::with_capacity(desired.len());
        for (id, at, duration, take) in desired {
            media.push((take_item(s, slug, id, take)?, at, duration));
        }
        s.edit("Lay out raw dialogue lanes", |project, state| {
            let mut lanes: Vec<Track> = Vec::new();
            for (item, start, duration) in media {
                let index = lanes.iter().position(|track| track.end() <= start).unwrap_or(lanes.len());
                if index == lanes.len() {
                    let mut track =
                        old_lanes.get(index).cloned().unwrap_or_else(|| Track::new(TrackId(project.alloc_id()), TrackKind::Audio, format!("V{}", index + 1)));
                    track.items.clear();
                    lanes.push(track);
                }
                let mut clip = project
                    .make_track_item(item, TrackKind::Audio, start, TimeRange::new(Tick::ZERO, duration), rate)
                    .ok_or_else(|| filmcraft_engine::EngineError::Other("Generated audio item is missing.".into()))?;
                clip.duration = duration;
                lanes[index].items.push(clip);
            }
            let seq = project.sequence_mut(review).ok_or(filmcraft_engine::EngineError::NoSequence)?;
            seq.audio_tracks.retain(|track| !old_lanes.iter().any(|old| old.id == track.id));
            seq.audio_tracks.extend(lanes);
            state.selection.retain(|id| !current.iter().any(|clip| clip.id == *id));
            Ok(())
        })
    });
    s.history = history;
    if result.is_ok() {
        // This projection edits the session directly, outside execute's live-mix publication.
        s.previews.live.publish_project(s.project.clone());
    }
    result.map_err(|error| error.to_string())
}

pub(super) fn working_edit(s: &Session, slug: &str) -> Option<ItemId> {
    s.project.dubbing_sequences.as_ref()
        .filter(|(project, _, _)| project == slug)
        .map(|(_, _, edit)| *edit)
}

pub(super) fn next_edit_name(s: &Session) -> String {
    let last = s.project.sequences().filter_map(|item| {
        item.name.strip_prefix("Edit ").and_then(|suffix| suffix.parse::<u64>().ok())
    }).max().unwrap_or(0);
    let number = last.checked_add(1).unwrap_or(s.project.next_id);
    format!("Edit {number:02}")
}

pub(super) fn valid_edit(s: &Session, id: ItemId) -> bool {
    s.project.sequence(id).is_some()
        && s.project.dubbing_sequences.as_ref().is_none_or(|(_, review, _)| *review != id)
}

/// Create a native sequence from the source item, even when the previous edit was deleted.
pub(super) fn fresh_edit(s: &mut Session, slug: &str, source_path: &str, segments: &Value, takes: &Value)
    -> Result<(ItemId, Option<String>), String>
{
    let (_, review, previous) = s.project.dubbing_sequences.clone().filter(|(id, _, _)| id == slug)
        .ok_or("Open the associated dubbing project.")?;
    let source = s.project.dubbed_edit_for(previous).map(|state| state.source_media)
        .filter(|id| s.project.item(*id).and_then(|item| item.as_media()).is_some())
        .or_else(|| s.project.sequence(review).and_then(|q| q.video_tracks.first()?.items.first().map(|clip| clip.item)))
        .filter(|id| s.project.item(*id).and_then(|item| item.as_media()).is_some())
        .or_else(|| s.project.items.keys().copied().find(|id| !source_path.is_empty() && media_path(s, *id) == Some(Path::new(source_path))));
    let gap = s.prefs.general.dubforge_cut_gap_ms.min(super::mixing_plan::GAP_MAX_MS);
    s.edit_group("Create dubbed Edit sequence", |s| {
        let source = match source {
            Some(item) => item,
            None => {
                if !Path::new(source_path).is_file() {
                    return Err(EngineError::Other("The original source video is missing.".into()));
                }
                let imported = s.execute("file.import", json!({"paths":[source_path]}))?;
                ItemId(imported["items"][0].as_u64().ok_or_else(|| EngineError::Other("Could not import the source video.".into()))?)
            }
        };
        let name = next_edit_name(s);
        s.execute("file.newSequenceFromClip", json!({"items":[source.0]}))?;
        let edit = s.state.active_sequence.filter(|edit| *edit != previous && *edit != review).ok_or(EngineError::NoSequence)?;
        s.edit("Designate working Edit sequence", |p, _| {
            p.item_mut(edit).ok_or(EngineError::NoSequence)?.name = name;
            if let Some(old) = p.dubbed_edit.take()
                && p.sequence(old.sequence).is_some()
            {
                p.archived_dubbed_edits.insert(old.sequence, old);
            }
            p.dubbing_sequences = Some((slug.into(), review, edit));
            Ok(())
        })?;
        super::edit_foundation::init(s, slug, Some(source))?;
        super::edit_foundation::sync_sources(s, slug)?;
        sync_edit_takes(s, slug, super::rows(&segments["lines"]), super::rows(&takes["takes"]), &[]).map_err(EngineError::Other)?;
        let cut_issue = super::mixing_plan::apply(s, slug, edit, segments, takes, gap, false).err();
        Ok((edit, cut_issue))
    }).map_err(|e| e.to_string())
}

/// Retiring a take in Script & Dub releases only a pristine automatic placement.
fn detach_retired(s: &mut Session, slug: &str, edit: ItemId, retired: &[Value]) -> Result<Vec<String>, String> {
    let Some(q) = s.project.sequence(edit) else { return Ok(Vec::new()) };
    let Some(state) = s.project.dubbed_edit_for(edit) else { return Ok(Vec::new()) };
    let mut remove = Vec::new();
    let mut review = Vec::new();
    for take in retired {
        let line = super::val(take, "line_id");
        if !state.placed_dialogue.contains(line) { continue; }
        let mut clips = q.audio_tracks.iter().flat_map(|track| track.items.iter().map(move |clip| (track, clip)))
            .filter(|(_, clip)| line_for(s, slug, clip.item).as_deref() == Some(line));
        let Some((track, clip)) = clips.next() else { continue };
        let safe = state.fit.is_none() && clips.next().is_none()
            && state.dialogue_clips.get(line).is_none_or(|id| *id == clip.id)
            && state.dialogue_tracks.contains(&track.id)
            && !track.locked && !track.transitions.iter().any(|t| t.from == Some(clip.id) || t.to == Some(clip.id))
            && take["start"].as_f64().is_some_and(|start| clip.start == Tick::from_seconds_f64(start))
            && clip.start >= Tick::ZERO && clip.source_in == Tick::ZERO && clip.speed == 1.
            && !clip.reverse && clip.enabled && clip.frame_hold.is_none() && clip.link.is_none() && clip.group.is_none()
            && clip.name == line && clip.effects == filmcraft_project::effect::intrinsic_audio()
            && clip.gain_db == 0. && clip.markers.is_empty() && clip.essential.is_none()
            && !clip.maintain_pitch && clip.custom_label_color.is_none()
            && s.project.item(clip.item).is_some_and(|item| item.label == clip.label
                && (item.duration() - clip.duration).0.abs() <= Tick::from_seconds_f64(0.001).0)
            && take_matches(s, clip.item, take);
        if safe {
            remove.push((line, clip.id));
        } else {
            review.push(line.to_owned());
        }
    }
    if !remove.is_empty() {
        let ids: Vec<_> = remove.iter().map(|(_, id)| *id).collect();
        s.edit_group("Detach retired dialogue takes", |s| {
            s.edit_sequence_at(edit, "Detach retired dialogue takes", None, |q, _, editor| {
                filmcraft_edit::delete_items(q, &ids);
                editor.selection.retain(|id| !ids.contains(id));
                Ok(())
            })?;
            s.edit("Release retired take placements", |p, _| {
                let state = p.dubbed_edit_for_mut(edit).ok_or(EngineError::NoSequence)?;
                for (line, _) in &remove {
                    state.placed_dialogue.remove(*line);
                    state.dialogue_clips.remove(*line);
                }
                Ok(())
            })
        }).map_err(|error| error.to_string())?;
    }
    Ok(review)
}

/// Publish active takes to the working edit without changing the visible native tab.
pub(super) fn sync_edit_takes(s: &mut Session, slug: &str, segments: &[Value], takes: &[Value], retired: &[Value]) -> Result<Vec<String>, String> {
    let (_, _, edit) = s.project.dubbing_sequences.as_ref().filter(|(id, _, _)| id == slug)
        .ok_or("Open the associated dubbing project.")?;
    let edit = *edit;
    let mut review = detach_retired(s, slug, edit, retired)?;
    let Some(q) = s.project.sequence(edit) else { return Ok(review) };
    let state = s.project.dubbed_edit_for(edit).ok_or("Dubbed source layers have not been initialized.")?;
    let mut placed: BTreeMap<String, Vec<ClipId>> = BTreeMap::new();
    for clip in q.audio_tracks.iter().flat_map(|track| &track.items) {
        if let Some(line) = line_for(s, slug, clip.item) {
            placed.entry(line).or_default().push(clip.id);
        }
    }
    let slots: BTreeMap<_, _> = segments.iter().map(|line| (super::val(line, "line_id"), line)).collect();
    let mut changes = Vec::new();
    for take in takes.iter().filter(|take| valid_take(take)) {
        let line = super::val(take, "line_id");
        let Some(slot) = slots.get(line) else { continue };
        if take["start"] != slot["start"] || take["end"] != slot["end"] { continue; }
        let Some(start) = slot["start"].as_f64().filter(|v| v.is_finite() && *v >= 0.) else { continue };
        let Some(duration) = take["natural_duration_s"].as_f64().filter(|v| v.is_finite() && *v > 0.) else { continue };
        let at = Tick::from_seconds_f64(start);
        let duration = Tick::from_seconds_f64(duration);
        let Some(end) = at.0.checked_add(duration.0).map(Tick) else { continue };
        let existing = placed.get(line).map_or(&[][..], Vec::as_slice);
        match existing {
            [] if state.placed_dialogue.contains(line) => {} // A deleted Edit clip is not a missing take.
            [] if state.fit.is_some() => review.push(line.to_owned()),
            [] => changes.push((line, at, duration, None, take)),
            [id] => {
                let (track_id, clip) = q.find_item(*id).expect("Indexed clip belongs to this sequence");
                if take_matches(s, clip.item, take) {
                    continue;
                }
                let managed = state.dialogue_clips.get(line).map_or_else(
                    || state.placed_dialogue.contains(line),
                    |managed| managed == id,
                );
                let safe = managed && state.fit.is_none() && clip.start == at && clip.source_in == Tick::ZERO
                    && clip.speed == 1. && !clip.reverse && clip.frame_hold.is_none()
                    && clip.group.is_none() && clip.link.is_none()
                    && s.project.item(clip.item).is_some_and(|item| (item.duration() - clip.duration).0.abs() <= Tick::from_seconds_f64(0.001).0)
                    && q.track(track_id).is_some_and(|track| !track.locked
                        && !track.transitions.iter().any(|t| t.from == Some(*id) || t.to == Some(*id))
                        && !track.items.iter().any(|other| other.id != *id && other.start < end && other.end() > at));
                if safe {
                    changes.push((line, at, duration, Some((track_id, *id)), take));
                } else {
                    review.push(line.to_owned());
                }
            }
            _ => review.push(line.to_owned()),
        }
    }
    changes.sort_by_key(|(line, at, _, prior, _)| (prior.is_none(), *at, *line));
    if changes.is_empty() {
        s.previews.live.publish_project(s.project.clone());
        return Ok(review);
    }
    s.edit_group("Synchronize dialogue takes in Edit", |s| {
        for (line, at, duration, prior, take) in changes {
            let q = s.project.sequence(edit).ok_or(EngineError::NoSequence)?;
            let end = at + duration;
            let lane = if let Some((track_id, id)) = prior {
                if q.track(track_id).is_none_or(|track|
                    track.items.iter().any(|clip| clip.id != id && clip.start < end && clip.end() > at))
                {
                    review.push(line.to_owned());
                    continue;
                }
                Some(track_id)
            } else {
                let state = s.project.dubbed_edit_for(edit).ok_or(EngineError::NoSequence)?;
                q.audio_tracks.iter().find(|track| !track.locked && !state.stem_tracks.contains(&track.id)
                    && (state.dialogue_tracks.contains(&track.id) || !track.items.is_empty())
                    && track.items.iter().all(|clip| line_for(s, slug, clip.item).is_some()
                        && (clip.end() <= at || clip.start >= end)))
                    .map(|track| track.id)
            };
            let item = take_item(s, slug, line, take)?;
            let (track, id) = s.edit("Update managed dialogue clip", |p, _| {
                let rate = p.sequence(edit).ok_or(EngineError::NoSequence)?.frame_rate();
                let track = lane.unwrap_or_else(|| TrackId(p.alloc_id()));
                let id = if let Some((_, id)) = prior {
                    let q = p.sequence_mut(edit).ok_or(EngineError::NoSequence)?;
                    let (_, clip) = q.find_item_mut(id).ok_or(EngineError::NoSequence)?;
                    clip.item = item;
                    clip.duration = duration;
                    id
                } else {
                    let mut clip = p.make_track_item(item, TrackKind::Audio, at, TimeRange::new(Tick::ZERO, duration), rate)
                        .ok_or_else(|| EngineError::Other("The generated media is missing.".into()))?;
                    clip.duration = duration;
                    clip.name = line.into();
                    let id = clip.id;
                    let q = p.sequence_mut(edit).ok_or(EngineError::NoSequence)?;
                    if lane.is_none() {
                        let name = format!("Audio {}", q.audio_tracks.len() + 1);
                        q.audio_tracks.push(Track::new(track, TrackKind::Audio, name));
                    }
                    let lane = q.track_mut(track).ok_or(EngineError::NoSequence)?;
                    lane.items.push(clip);
                    lane.items.sort_by_key(|clip| clip.start);
                    id
                };
                p.sequence(edit).ok_or(EngineError::NoSequence)?.check().map_err(EngineError::Other)?;
                Ok((track, id))
            })?;
            s.edit("Record dialogue placement", |p, _| {
                let state = p.dubbed_edit_for_mut(edit).ok_or(EngineError::NoSequence)?;
                state.placed_dialogue.insert(line.into());
                state.dialogue_clips.insert(line.into(), id);
                state.dialogue_tracks.insert(track);
                Ok(())
            })?;
        }
        Ok(())
    }).map_err(|error| error.to_string())?;
    s.previews.live.publish_project(s.project.clone());
    Ok(review)
}

pub(super) fn changed_take_duration(s: &Session, slug: &str, take: &Value) -> bool {
    let Some((_, _, edit)) = s.project.dubbing_sequences.as_ref().filter(|(id, _, _)| id == slug) else { return false };
    let Some(natural) = take["natural_duration_s"].as_f64() else { return false };
    let line = super::val(take, "line_id");
    s.project.sequence(*edit).into_iter().flat_map(|q| &q.audio_tracks).flat_map(|track| &track.items)
        .filter(|clip| line_for(s, slug, clip.item).as_deref() == Some(line))
        .any(|clip| s.project.item(clip.item).is_some_and(|item| (item.duration().seconds() - natural).abs() > 0.001))
}

pub(super) fn place(s: &mut Session, slug: &str, take: &Value) -> Result<String, String> {
    replace_or_place(s, slug, take, false)
}
pub(super) fn place_fitted(s: &mut Session, slug: &str, take: &Value) -> Result<String, String> {
    replace_or_place(s, slug, take, true)
}
fn replace_or_place(s: &mut Session, slug: &str, take: &Value, fitted: bool) -> Result<String, String> {
    let project = super::folder(slug);
    let line = super::val(take, "line_id");
    if s.path.as_deref().map(Path::new) != Some(&project.join("studio.fcproj")) && s.path.is_some() {
        return Err("Open the associated DubCraft Studio sequence.".into());
    }
    if s.project.dubbing_sequences.as_ref().is_some_and(|(_, _, edit)| Some(*edit) != s.state.active_sequence) {
        return Err("Open Edit to place or replace this take.".into());
    }
    if !fitted && changed_take_duration(s, slug, take) {
        return Err(format!("{line} needs fitting. The take duration changed and the existing edit was kept."));
    }
    let file = cached_audio(&project, line, take, fitted)?;
    let prior = s
        .active_sequence()
        .into_iter()
        .flat_map(|seq| &seq.audio_tracks)
        .flat_map(|track| &track.items)
        .map(|clip| (clip.id, clip.item))
        .find(|(_, item)| line_for(s, slug, *item).as_deref() == Some(line));
    if let Some((clip, item)) = prior {
        if media_path(s, item) == Some(file.as_path()) {
            return Ok(format!("{line} already uses this take."));
        }
        let before = s.project.item(item).and_then(|i| i.as_media()).map(|m| m.info.duration.seconds()).unwrap_or_default();
        s.edit_group("Replace dialogue take", |s| {
            s.execute("media.replaceFootage", json!({"item":item.0,"path":file}))?;
            // The existing clip is named after its dialogue, so the Edit timeline reads
            // "L500001" instead of the WAV hash. The media file and the take keep the hash.
            s.execute("clip.rename", json!({"clips":[clip.0],"name":line}))?;
            Ok(())
        })
        .map_err(|e| e.to_string())?;
        let after = s.project.item(item).and_then(|i| i.as_media()).map(|m| m.info.duration.seconds()).unwrap_or_default();
        return Ok(if (after - before).abs() > 0.001 {
            format!("{line} take replaced ({before:.3} s → {after:.3} s). Review the existing trim and fit.")
        } else {
            format!("{line} take replaced. Placement and clip edits retained.")
        });
    }
    if fitted {
        return Err("Place the dialogue take before replacing it with fitted audio.".into());
    }
    let start = take["start"].as_f64().filter(|v| v.is_finite() && *v >= 0.).ok_or("Take has no source start.")?;
    if !take["natural_duration_s"].as_f64().is_some_and(|duration| duration.is_finite() && duration > 0.) {
        return Err("Take has no measured duration.".into());
    }
    let at = Tick::from_seconds_f64(start);
    s.edit_group("Place dialogue audio", |s| {
        let imported = s.execute("file.import", json!({"paths":[file]}))?;
        let item = imported["items"][0].as_u64().ok_or_else(|| filmcraft_engine::EngineError::Other("Could not import the WAV.".into()))?;
        let duration = s
            .project
            .item(ItemId(item))
            .map(|media| media.duration())
            .filter(|duration| *duration > Tick::ZERO)
            .ok_or_else(|| filmcraft_engine::EngineError::Other("The WAV has no playable audio duration.".into()))?;
        let end =
            Tick(at.0.checked_add(duration.0).ok_or_else(|| filmcraft_engine::EngineError::Other("The take extends beyond the supported timeline.".into()))?);
        let seq = s.active_sequence().ok_or(filmcraft_engine::EngineError::NoSequence)?;
        let known = s.project.dubbed_edit.as_ref().map(|state| &state.dialogue_tracks);
        let lane = seq
            .audio_tracks
            .iter()
            .find(|track| {
                !track.locked
                    && !s.project.dubbed_edit.as_ref().is_some_and(|state| state.stem_tracks.contains(&track.id))
                    && (!track.items.is_empty() || known.is_some_and(|known| known.contains(&track.id)))
                    && track.items.iter().all(|clip| line_for(s, slug, clip.item).is_some() && (clip.end() <= at || clip.start >= end))
            })
            .map(|track| json!(track.id.0))
            .unwrap_or(json!("new"));
        let placed = s.execute(
            "timeline.place",
            json!({"item":item,"audioTrack":lane,"time":at.0,
            "video":false,"audio":true,"exactAudioTime":true}),
        )?;
        let clips: Vec<u64> = placed["clips"].as_array().map(|ids| ids.iter().filter_map(Value::as_u64).collect()).unwrap_or_default();
        if !clips.is_empty() {
            // Name the placed clip after its dialogue ("L500001"); the imported WAV file,
            // its hash and the take identity are untouched.
            s.execute("clip.rename", json!({"clips":clips,"name":line}))?;
        }
        let track = s.active_sequence().and_then(|q| q.audio_tracks.iter().find(|track| track.items.iter().any(|clip| clip.item.0 == item))).map(|track| track.id);
        s.edit("Record dialogue placement", |p, _| {
            stamp_take(p, ItemId(item), take);
            if let Some(state) = &mut p.dubbed_edit {
                state.placed_dialogue.insert(line.into());
                if let Some(track) = track { state.dialogue_tracks.insert(track); }
            }
            Ok(())
        })?;
        Ok(())
    })
    .map_err(|error| error.to_string())?;
    Ok(format!("{line} placed at {start:.3} s"))
}
pub(super) fn audition(app: &mut FilmcraftApp, ctx: &egui::Context, route: &str) -> Result<(), String> {
    let tokens: Vec<_> = route.split('/').collect();
    let path = match tokens.as_slice() {
        ["", "api", "tts", "cloud", "preview"] => service::data_root().join("cloud-tts/preview.wav"),
        ["", "api", "projects", slug, "tts", "preview", id]
            if valid_slug(slug) && !id.is_empty() && id.len() <= 22 && id.bytes().all(|byte| byte.is_ascii_digit()) =>
        {
            super::folder(slug).join("work/tts-tests").join(id).join("preview.wav")
        }
        ["", "api", "voice-library", id, "audio"] if valid_slug(id) => service::data_root().join("voices").join(id).join("audio.wav"),
        ["", "api", "projects", slug, "takes", line, "audio"] if valid_slug(slug) && valid_slug(line) => {
            super::folder(slug).join("takes/audio").join(format!("{line}.wav"))
        }
        ["", "api", "projects", slug, "takes", line, "history", take]
            if valid_slug(slug) && valid_slug(line) && !take.is_empty() && take.len() <= 22 && take.bytes().all(|b| b.is_ascii_digit()) =>
        {
            super::folder(slug).join("takes/history").join(line).join(take).join("audio.wav")
        }
        _ => return Err("No playable WAV is available for this selection.".into()),
    };
    audition_path(app, ctx, path);
    Ok(())
}

pub(super) fn audition_path(app: &mut FilmcraftApp, ctx: &egui::Context, path: PathBuf) {
    stop_audition(app);
    app.studio.audition_query = Some(Pending::spawn(ctx, move || {
        let reader = FileReader::open(&path).map_err(|error| format!("Cannot open preview audio: {error}"))?;
        let source = WavSource::open("DubForge audio preview", std::sync::Arc::new(reader)).map_err(|error| error.to_string())?;
        let seconds = source.info().duration.seconds();
        if !(0.0 < seconds && seconds <= 300.0) {
            return Err("Preview supports WAV clips up to five minutes. Use the timeline to play longer media.".into());
        }
        let sample_rate = 24_000;
        let frames = (seconds * f64::from(sample_rate)).ceil() as usize;
        let audio = source.audio(0, frames, sample_rate).map_err(|error| error.to_string())?;
        let count = audio.channels.len();
        let Some(mut samples) = audio.channels.first().cloned() else { return Err("This WAV has no audio channels.".into()) };
        for channel in audio.channels.iter().skip(1) {
            for (sample, other) in samples.iter_mut().zip(channel) {
                *sample += other;
            }
        }
        for sample in &mut samples {
            *sample /= count as f32;
        }
        Ok(filmcraft_tts::Audio { samples, sample_rate })
    }));
}

pub(super) fn play_audition_audio(app: &mut FilmcraftApp, audio: std::sync::Arc<filmcraft_tts::Audio>, from: f64) -> Result<(), String> {
    app.stop_source();
    let duration = app.play_tts_audio_from(audio, from)?;
    app.studio.audition_end = Some(std::time::Instant::now() + std::time::Duration::from_secs_f64(duration + 0.15));
    Ok(())
}

pub(super) fn poll_audition(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if let Some(result) = app.studio.audition_query.as_ref().and_then(Pending::poll) {
        app.studio.audition_query = None;
        let playback = result.and_then(|audio| {
            let audio = std::sync::Arc::new(audio);
            play_audition_audio(app, audio.clone(), 0.)?;
            if let Some(preview) = &mut app.studio.casting_audition {
                preview.audio = Some(audio);
                preview.started = Some(std::time::Instant::now());
            }
            Ok(())
        });
        if let Err(message) = playback {
            app.studio.casting_audition = None;
            app.studio.message = message;
        }
    }
    if let Some(end) = app.studio.audition_end {
        if !app.playback.tts_preview || app.playback.playing || app.source_playback.clock.playing {
            app.studio.audition_end = None;
            app.studio.casting_audition = None;
        } else if end <= std::time::Instant::now() {
            stop_audition(app);
        } else {
            ctx.request_repaint_after(end.saturating_duration_since(std::time::Instant::now()));
        }
    }
}

pub(super) fn stop_audition(app: &mut FilmcraftApp) {
    app.studio.audition_query = None;
    app.studio.casting_audition = None;
    if app.studio.audition_end.take().is_some() && app.playback.tts_preview && !app.playback.playing && !app.source_playback.clock.playing {
        app.stop();
    }
}
pub(super) fn add_stems(s: &mut Session, slug: &str) -> Result<(), String> {
    let review = s.project.dubbing_sequences.as_ref().filter(|(id, _, _)| id == slug).map(|(_, review, _)| *review).ok_or("Source review sequence is missing.")?;
    for role in Stem::ALL {
        let name = role.key();
        let path = super::folder(slug).join("work/separation").join(format!("{name}.wav"));
        if !path.is_file() {
            continue;
        }
        if s.project.sequence(review).is_some_and(|q| q.audio_tracks.iter().flat_map(|t| &t.items).any(|c| media_path(s, c.item) == Some(path.as_path()))) {
            continue;
        }
        // A project copied to another workspace can still reference its old generated stems.
        // Relink the review item in place to retain its mix settings and a single track per stem.
        if let Some(item) = s.project.sequence(review).and_then(|q| {
                q.audio_tracks.iter().flat_map(|track| &track.items).find(|c| role.matches(s, slug, c.item)).map(|c| c.item)
            })
        {
            s.execute("media.relink", json!({"item":item.0, "path":path, "relinkOthers":false})).map_err(|e| e.to_string())?;
            continue;
        }
        let imported = s.execute("file.import", json!({"paths":[path]})).map_err(|e| e.to_string())?;
        let item = ItemId(imported["items"][0].as_u64().ok_or("Could not import separated stem.")?);
        s.edit("Place separated audio in Source review", |p, _| {
            let rate = p.sequence(review).ok_or(filmcraft_engine::EngineError::NoSequence)?.settings.frame_rate;
            let mut track = Track::new(TrackId(p.alloc_id()), TrackKind::Audio, role.label().into());
            track.muted = true;
            let duration = p.item(item).map(|i| i.duration()).filter(|d| *d > Tick::ZERO)
                .ok_or_else(|| filmcraft_engine::EngineError::Other("The separated stem has no playable audio.".into()))?;
            let clip = p.make_track_item(item, TrackKind::Audio, Tick::ZERO, TimeRange::new(Tick::ZERO, duration), rate)
                .ok_or_else(|| filmcraft_engine::EngineError::Other("Could not place review audio.".into()))?;
            track.items.push(clip);
            p.sequence_mut(review).ok_or(filmcraft_engine::EngineError::NoSequence)?.audio_tracks.push(track);
            Ok(())
        }).map_err(|e| e.to_string())?;
    }
    Ok(())
}
