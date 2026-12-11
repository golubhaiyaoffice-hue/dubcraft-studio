use std::collections::{BTreeMap, BTreeSet};

use filmcraft_engine::{EngineError, Session};
use filmcraft_project::{ClipId, DubbedEdit, DubbedSource, ItemId, ManagedClip, Sequence, Track, TrackId, TrackKind};
use filmcraft_time::{Tick, TimeRange};

use super::{json, sequence};

fn other(message: impl Into<String>) -> EngineError {
    EngineError::Other(message.into())
}

fn identities(s: &Session, slug: &str) -> filmcraft_engine::Result<(ItemId, ItemId)> {
    s.project
        .dubbing_sequences
        .as_ref()
        .filter(|(id, _, _)| id == slug)
        .map(|(_, review, edit)| (*review, *edit))
        .ok_or_else(|| other("Open the associated dubbing project."))
}

/// Register original placements from sequence creation, or recover the original ID window from
/// the old bootstrap (the edit was populated before the source review was created).
pub(super) fn init(s: &mut Session, slug: &str, source: Option<ItemId>) -> filmcraft_engine::Result<()> {
    let (review, edit) = identities(s, slug)?;
    if s.project.dubbed_edit.as_ref().is_some_and(|state| state.sequence == edit) {
        return Ok(());
    }
    let legacy = source.is_none();
    let source = if let Some(source) = source {
        source
    } else {
        let mut candidates = s.project.items.values().filter(|item| item.id < edit && item.as_media().is_some_and(|m| m.info.video.is_some()));
        let source = candidates.next().map(|item| item.id).ok_or_else(|| other("The original source item could not be identified safely."))?;
        if candidates.next().is_some() {
            return Err(other("The original source item could not be identified safely."));
        }
        source
    };
    let q = s.project.sequence(edit).ok_or(EngineError::NoSequence)?;
    let mut sources = BTreeMap::new();
    let mut original_track = None;
    for track in q.all_tracks() {
        for clip in track.items.iter().filter(|clip| clip.item == source && (!legacy || (edit.0 < clip.id.0 && clip.id.0 < review.0))) {
            let role = if track.kind == TrackKind::Video { DubbedSource::Picture } else { DubbedSource::Original };
            sources.insert(clip.id, role);
            if role == DubbedSource::Original {
                original_track.get_or_insert(track.id);
            }
        }
    }
    let mut present = [None; 2];
    for track in &q.audio_tracks {
        for clip in &track.items {
            if let Some(role) = sequence::Stem::for_item(s, slug, clip.item) {
                present[role.index()].get_or_insert(track.id);
            }
        }
    }
    let reviewed: BTreeSet<_> = s.project.sequence(review).into_iter().flat_map(|q| q.all_tracks()).flat_map(|t| &t.items).map(|c| c.item).collect();
    let mut stems_placed = present.map(|track| track.is_some());
    if legacy {
        for id in s.project.items.keys().filter(|id| !reviewed.contains(id)) {
            if let Some(role) = sequence::Stem::for_item(s, slug, *id) {
                stems_placed[role.index()] = true;
            }
        }
    }
    let mut placed_dialogue: BTreeSet<_> = q.audio_tracks.iter().flat_map(|t| &t.items).filter_map(|c| sequence::line_for(s, slug, c.item)).collect();
    if legacy {
        placed_dialogue.extend(s.project.items.keys().filter(|id| !reviewed.contains(id)).filter_map(|id| sequence::line_for(s, slug, *id)));
    }
    s.edit("Register dubbed source layers", |p, _| {
        let stem_tracks = sequence::Stem::ALL.map(|role| present[role.index()].unwrap_or_else(|| TrackId(p.alloc_id())));
        let q = p.sequence_mut(edit).ok_or(EngineError::NoSequence)?;
        if !legacy {
            // Use the primary native audio placement in Edit. Source review keeps every stream.
            let primary = original_track.or_else(|| q.audio_tracks.first().map(|track| track.id));
            q.audio_tracks.retain(|track| Some(track.id) == primary);
            if let Some(track) = original_track.and_then(|id| q.track_mut(id)) {
                track.name = "Original audio".into();
            }
            if let Some(track) = q.video_tracks.iter_mut().find(|t| t.items.iter().any(|clip| sources.contains_key(&clip.id))) {
                track.name = "Source video".into();
            }
            for clip in q.all_tracks_mut().flat_map(|track| &mut track.items).filter(|clip| sources.contains_key(&clip.id)) {
                clip.link = None;
            }
        }
        let mut at = original_track.and_then(|id| q.audio_tracks.iter().position(|t| t.id == id)).map_or(q.audio_tracks.len().min(1), |i| i + 1);
        for role in sequence::Stem::ALL {
            let id = stem_tracks[role.index()];
            if let Some(index) = q.audio_tracks.iter().position(|track| track.id == id) {
                at = index + 1;
            } else {
                q.audio_tracks.insert(at, Track::new(id, TrackKind::Audio, role.label().into()));
                at += 1;
            }
        }
        p.dubbed_edit = Some(DubbedEdit {
            sequence: edit,
            source_media: source,
            sources,
            stem_tracks,
            stems_placed,
            placed_dialogue,
            dialogue_clips: BTreeMap::new(),
            dialogue_tracks: BTreeSet::new(),
            cuts: None,
            legacy,
            cut_clips: Vec::new(),
            fit: None,
        });
        Ok(())
    })
}

fn stem_path(slug: &str, stem: sequence::Stem) -> std::path::PathBuf {
    super::folder(slug).join("work/separation").join(format!("{}.wav", stem.key()))
}

pub(super) fn snapshot(q: &Sequence, ids: impl Fn(ClipId) -> bool) -> Vec<ManagedClip> {
    let mut clips: Vec<_> = q.all_tracks().flat_map(|track| {
        track.items.iter().filter(|clip| ids(clip.id))
            .map(|clip| ManagedClip { track: track.id, clip: clip.clone() })
            .collect::<Vec<_>>()
    }).collect();
    clips.sort_by_key(|entry| entry.clip.id);
    clips
}

fn linear(clip: &filmcraft_project::TrackItem) -> bool {
    clip.start == clip.source_in && clip.speed == 1.0 && !clip.reverse && clip.frame_hold.is_none()
}

fn picture_in_sync(q: &Sequence, state: &DubbedEdit, end: Tick) -> bool {
    let mut picture: Vec<_> = q
        .video_tracks
        .iter()
        .flat_map(|t| &t.items)
        .filter(|c| state.sources.get(&c.id) == Some(&DubbedSource::Picture) && c.item == state.source_media)
        .collect();
    picture.sort_by_key(|c| c.start);
    let mut at = Tick::ZERO;
    for clip in picture {
        if clip.start != at || !linear(clip) {
            return false;
        }
        at = clip.end();
    }
    at > Tick::ZERO && (at - end).0.abs() <= q.settings.frame_rate.frame_duration().0
}

/// The original and its separated stems share content. New Vocals are muted. Background can
/// become the audible bed only if muting the original would affect no user material or mix.
fn source_mix(q: &mut Sequence, state: &DubbedEdit, role: sequence::Stem) -> bool {
    if role == sequence::Stem::Vocals || q.audio_tracks.iter().any(|track| track.solo) {
        return true;
    }
    let original: Vec<_> =
        q.audio_tracks.iter_mut().filter(|track| track.items.iter().any(|clip| state.sources.get(&clip.id) == Some(&DubbedSource::Original))).collect();
    if original.iter().any(|track| {
        !track.muted
            && track.enabled
            && (track.locked
                || track.volume_db != 0.0
                || track.pan != 0.0
                || !track.effects.is_empty()
                || track.items.iter().any(|clip| state.sources.get(&clip.id) != Some(&DubbedSource::Original) || !linear(clip)))
    }) {
        return true;
    }
    for track in original {
        if track.enabled {
            track.muted = true;
        }
    }
    false
}

pub(super) fn sync_sources(s: &mut Session, slug: &str) -> filmcraft_engine::Result<()> {
    let (_, edit) = identities(s, slug)?;
    if s.project.sequence(edit).is_none() {
        return Ok(());
    }
    init(s, slug, None)?;
    let mut state = s.project.dubbed_edit.clone().ok_or_else(|| other("No dubbed source layers."))?;
    let q = s.project.sequence(state.sequence).ok_or(EngineError::NoSequence)?;
    let end = s.project.item(state.source_media).map(|item| item.duration()).ok_or_else(|| other("The source media is missing."))?;

    // Older files recorded only the first source clip. Follow an anchored, uninterrupted
    // through-edit chain to synchronize new stems even when the old cut plan is unavailable.
    let mut legacy_source = BTreeMap::new();
    if state.legacy && state.cut_clips.is_empty() && state.fit.is_none() {
        for track in q.all_tracks() {
            let Some(first) = track.items.first() else { continue; };
            let Some(role @ (DubbedSource::Picture | DubbedSource::Original)) = state.sources.get(&first.id).copied() else { continue; };
            if first.start == Tick::ZERO && first.item == state.source_media {
                let chain: Vec<_> = std::iter::once(first).chain(track.items.windows(2)
                    .take_while(|pair| filmcraft_edit::through::is_through_edit(&pair[0], &pair[1]) && linear(&pair[1]))
                    .map(|pair| &pair[1])).collect();
                if chain.last().is_some_and(|clip| (clip.end() - end).0.abs() <= q.settings.frame_rate.frame_duration().0) {
                    legacy_source.extend(chain.into_iter().filter(|clip| !state.sources.contains_key(&clip.id)).map(|clip| (clip.id, role)));
                }
            }
        }
        state.sources.extend(&legacy_source);
    }
    if !picture_in_sync(q, &state, end) {
        return Ok(());
    }
    let picture_cuts: Vec<_> = q.video_tracks.iter().flat_map(|track| &track.items)
        .filter(|clip| clip.start > Tick::ZERO && state.sources.get(&clip.id) == Some(&DubbedSource::Picture))
        .map(|clip| clip.start).collect();
    // A stem clip can already sit on a source track without a receipt (older builds placed
    // Background themselves). Adopt those clips so the plan cuts them like any source layer.
    let mut adopt: Vec<_> = legacy_source.into_iter().collect();
    let mut already_present = [false; 2];
    for role in sequence::Stem::ALL {
        for clip in q.audio_tracks.iter().flat_map(|track| &track.items) {
            if sequence::Stem::for_item(s, slug, clip.item) != Some(role) {
                continue;
            }
            already_present[role.index()] |= !state.stems_placed[role.index()];
            if !state.sources.contains_key(&clip.id) {
                adopt.push((clip.id, if role == sequence::Stem::Vocals { DubbedSource::Vocals } else { DubbedSource::Background }));
            }
        }
    }
    // Releases without clip receipts used the Background WAV on disk as a placement receipt.
    // A review-only asset and an empty, untouched reserved track identify that migration case.
    let background = sequence::Stem::Background;
    let review = identities(s, slug)?.0;
    let review_items: BTreeSet<_> = s.project.sequence(review).into_iter()
        .flat_map(|q| q.all_tracks()).flat_map(|t| &t.items).map(|clip| clip.item).collect();
    let review_only_background = state.legacy && !state.sources.values().any(|role| *role == DubbedSource::Background)
        && !adopt.iter().any(|(_, role)| *role == DubbedSource::Background)
        && review_items.iter().any(|id| sequence::Stem::for_item(s, slug, *id) == Some(background))
        && !s.project.items.keys().any(|id| !review_items.contains(id) && sequence::Stem::for_item(s, slug, *id) == Some(background));

    let candidates: Vec<_> = sequence::Stem::ALL
        .into_iter()
        .filter_map(|role| {
            let index = role.index();
            let path = stem_path(slug, role);
            let track = q.track(state.stem_tracks[index])?;
            let misplaced_dialogue = !track.items.is_empty() && track.items.iter().all(|c| sequence::line_for(s, slug, c.item).is_some());
            ((!state.stems_placed[index] || role == background && review_only_background)
                && !already_present[index]
                && path.is_file()
                && !track.locked
                && (track.items.is_empty() || misplaced_dialogue))
            .then_some((role, path, misplaced_dialogue))
        })
        .collect();
    if candidates.is_empty() && !already_present.contains(&true) && adopt.is_empty() {
        return Ok(());
    }
    s.edit_group("Synchronize dubbed source audio", |s| {
        if already_present.contains(&true) || !adopt.is_empty() {
            s.edit("Keep existing separated audio", |p, _| {
                let state = p.dubbed_edit.as_mut().ok_or_else(|| other("No dubbed source layers."))?;
                for (placed, exists) in state.stems_placed.iter_mut().zip(already_present) {
                    *placed |= exists;
                }
                for (clip, role) in &adopt {
                    state.sources.insert(*clip, *role);
                }
                Ok(())
            })?;
        }
        for (role, path, misplaced_dialogue) in candidates {
            let existing = s.project.items.keys().copied().find(|id| sequence::media_path(s, *id) == Some(path.as_path()));
            let item = if let Some(item) = existing {
                item
            } else {
                let imported = s.execute("file.import", json!({"paths":[path]}))?;
                ItemId(imported["items"][0].as_u64().ok_or_else(|| other("Could not import the separated stem."))?)
            };
            let (clip, edit, boundaries) = s.edit("Place separated audio", |p, _| {
                let mut state = p.dubbed_edit.clone().ok_or_else(|| other("No dubbed source layers."))?;
                let rate = p.sequence(state.sequence).ok_or(EngineError::NoSequence)?.settings.frame_rate;
                let duration =
                    p.item(item).map(|i| i.duration()).filter(|d| *d > Tick::ZERO).ok_or_else(|| other("The separated stem has no playable audio."))?;
                let mut clip = p
                    .make_track_item(item, TrackKind::Audio, Tick::ZERO, TimeRange::new(Tick::ZERO, duration), rate)
                    .ok_or_else(|| other("Could not place the separated stem."))?;
                clip.duration = duration;
                let id = clip.id;
                if misplaced_dialogue {
                    let old = state.stem_tracks[role.index()];
                    let fresh = TrackId(p.alloc_id());
                    let q = p.sequence_mut(state.sequence).ok_or(EngineError::NoSequence)?;
                    let at = q.audio_tracks.iter().position(|track| track.id == old)
                        .ok_or_else(|| other("The reserved stem track is missing."))?;
                    let mut dialogue = q.audio_tracks.remove(at);
                    if dialogue.name == role.label() { dialogue.name = "Generated dialogue".into(); }
                    q.audio_tracks.insert(at, Track::new(fresh, TrackKind::Audio, role.label().into()));
                    q.audio_tracks.push(dialogue);
                    state.stem_tracks[role.index()] = fresh;
                    state.dialogue_tracks.insert(old);
                }
                let q = p.sequence_mut(state.sequence).ok_or(EngineError::NoSequence)?;
                let muted = source_mix(q, &state, role);
                let track = q.track_mut(state.stem_tracks[role.index()]).ok_or_else(|| other("The source audio track is missing."))?;
                track.muted = muted;
                track.items.push(clip);
                state.sources.insert(id, if role == sequence::Stem::Vocals { DubbedSource::Vocals } else { DubbedSource::Background });
                state.stems_placed[role.index()] = true;
                let result = (id, state.sequence, state.cuts.clone().unwrap_or_else(|| picture_cuts.clone()));
                p.dubbed_edit = Some(state);
                Ok(result)
            })?;
            if !boundaries.is_empty() {
                razors(s, edit, &[clip], &boundaries)?;
            }
            s.edit("Record synchronized stem", |p, _| {
                let state = p.dubbed_edit.as_ref().ok_or_else(|| other("No dubbed source layers."))?;
                if state.cut_clips.is_empty() { return Ok(()); }
                let source_role = if role == sequence::Stem::Vocals { DubbedSource::Vocals } else { DubbedSource::Background };
                let q = p.sequence(edit).ok_or(EngineError::NoSequence)?;
                let added = snapshot(q, |id| state.sources.get(&id) == Some(&source_role));
                if let Some(state) = &mut p.dubbed_edit {
                    state.cut_clips.extend(added);
                    state.cut_clips.sort_by_key(|entry| entry.clip.id);
                }
                Ok(())
            })?;
        }
        Ok(())
    })
}

pub(super) fn razors(s: &mut Session, edit: ItemId, clips: &[ClipId], boundaries: &[Tick]) -> filmcraft_engine::Result<()> {
    let mut owned = s.project.dubbed_edit_for(edit).ok_or_else(|| other("No dubbed source layers."))?.sources.clone();
    let mut eligible: BTreeSet<_> = clips.iter().copied().collect();
    s.edit_sequence_at(edit, "Split source-derived clips", None, |q, ctx, _| {
        for &boundary in boundaries {
            let at: Vec<_> = q
                .all_tracks()
                .filter(|t| !t.locked)
                .filter_map(|t| {
                    t.item_at(boundary)
                        .filter(|c| c.start < boundary && eligible.contains(&c.id))
                        .and_then(|c| owned.get(&c.id).copied().map(|role| (t.id, role, c.id)))
                })
                .collect();
            if at.is_empty() {
                continue;
            }
            let ids: Vec<_> = at.iter().map(|(_, _, id)| *id).collect();
            let new = filmcraft_edit::razor_items(q, &ids, boundary, ctx);
            for (track, role, _) in at {
                if let Some(right) = q.track(track).and_then(|t| t.item_at(boundary)).filter(|c| new.contains(&c.id)) {
                    eligible.insert(right.id);
                    owned.insert(right.id, role);
                }
            }
        }
        Ok(())
    })?;
    s.edit("Remember source cuts", |p, _| {
        p.dubbed_edit_for_mut(edit).ok_or_else(|| other("No dubbed source layers."))?.sources = owned;
        Ok(())
    })
}
