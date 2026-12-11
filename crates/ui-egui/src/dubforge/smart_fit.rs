use std::collections::{BTreeMap, BTreeSet};

use filmcraft_engine::{EngineError, Session};
use filmcraft_project::{AppliedFit, ClipId, ItemId, Label, ManagedClip, Marker, MarkerId, MarkerKind, ParamValue, Sequence, TrackItem};
use filmcraft_time::Tick;

use super::{Value, edit_foundation::snapshot, mixing_plan, rows, sequence, val};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Settings {
    pub video_min: u32,
    pub video_max: u32,
    pub audio_min: u32,
    pub audio_max: u32,
    pub pitch: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self { video_min: 70, video_max: 130, audio_min: 100, audio_max: 130, pitch: true }
    }
}

impl Settings {
    pub fn valid(self) -> bool {
        self.video_min <= self.video_max && self.audio_min <= self.audio_max
            && [self.video_min, self.video_max, self.audio_min, self.audio_max].iter().all(|i| (50..=200).contains(i))
    }
}

#[derive(Debug, PartialEq)]
pub(super) struct Review {
    pub line: String,
    pub clip: Option<ClipId>,
    pub at: Tick,
    pub after: Tick,
    pub reason: String,
}

#[derive(Debug, PartialEq)]
pub(super) struct Fit {
    pub edit: ItemId,
    pub total: usize,
    pub review: Vec<Review>,
    pub settings: Settings,
    pub revision: String,
    pub boundaries: Vec<i64>,
    before: Vec<ManagedClip>,
    expected: Vec<ManagedClip>,
    targets: Vec<(ClipId, Tick, Tick, f64)>,
}

fn error(message: impl Into<String>) -> EngineError {
    EngineError::Other(message.into())
}

/// Legacy Smart Hybrid: allow small speech changes at normal video speed, prefer the
/// 80% video floor for larger overruns, then use the permitted video floor. For an
/// underrun, prefer speeding up the picture before slowing speech.
fn durations(slot: Tick, wav: Tick, frame: Tick, settings: Settings) -> Option<(Tick, Tick)> {
    let slot_ticks = slot.0 as f64;
    let wav_ticks = wav.0 as f64;
    let [v_min, v_max, a_min, a_max] = [settings.video_min, settings.video_max, settings.audio_min, settings.audio_max].map(|p| f64::from(p) / 100.0);
    let video_low = (slot_ticks / v_max).ceil();
    let video_high = (slot_ticks / v_min).floor();
    let audio_low = (wav_ticks / a_max).ceil();
    let audio_high = (wav_ticks / a_min).floor();
    let low = video_low.max(audio_low);
    // A natural or minimum-speed take can finish a fraction of a frame before the video.
    let high = video_high.min(audio_high + frame.0 as f64 - 1.0);
    if low > high || frame.0 <= 0 {
        return None;
    }
    let ratio = wav_ticks / slot_ticks;
    let preferred = if (1.0..=1.12).contains(&ratio) {
        slot_ticks
    } else if ratio > 1.0 {
        let gentle = wav_ticks.min(slot_ticks / v_min.max(0.8));
        if gentle >= low { gentle } else { wav_ticks }
    } else {
        wav_ticks.max(slot_ticks / v_max)
    };
    let target = preferred.clamp(low, high);
    let grid = frame.0 as f64;
    let floor = (low / grid).ceil() * grid;
    let ceil = (high / grid).floor() * grid;
    let video = if video_low == video_high || (target == slot_ticks && (low..=high).contains(&slot_ticks)) {
        target
    } else {
        if floor > ceil { return None; }
        ((target / grid).round() * grid).clamp(floor, ceil)
    };
    let audio = video.min(audio_high);
    (audio >= audio_low).then_some((Tick(video as i64), Tick(audio as i64)))
}

fn pristine_take(clip: &TrackItem, row: &mixing_plan::PlanSegment, duration: Tick) -> bool {
    clip.start == Tick(row.start_tick) && clip.source_in == Tick::ZERO && clip.duration == duration
        && clip.speed == 1.0 && !clip.reverse && clip.frame_hold.is_none() && clip.link.is_none() && clip.group.is_none()
}

fn check_markers(q: &Sequence, fit: &AppliedFit) -> Result<(), String> {
    if fit.markers.iter().any(|marker| !q.markers.contains(marker)) {
        return Err("A Smart Fit marker was edited. Undo the previous fit before applying another.".into());
    }
    Ok(())
}

pub(super) fn applied_matches(q: &Sequence, state: &filmcraft_project::DubbedEdit) -> bool {
    let Some(fit) = &state.fit else { return false };
    let ids: BTreeSet<_> = fit.after.iter().map(|row| row.clip.id).collect();
    !ids.is_empty() && snapshot(q, |id| ids.contains(&id)) == fit.after
        && snapshot(q, |id| state.sources.contains_key(&id)).iter().all(|row| ids.contains(&row.clip.id))
        && check_markers(q, fit).is_ok()
}

pub(super) fn calculate(s: &Session, slug: &str, plan: &mixing_plan::MixingPlan, segments: &Value, takes: &Value, settings: Settings) -> Result<Fit, String> {
    if !settings.valid() { return Err("Set each minimum speed at or below its maximum.".into()); }
    let edit = ItemId(plan.source.sequence);
    let state = s.project.dubbed_edit_for(edit)
        .filter(|state| plan.project == slug && state.source_media.0 == plan.source.media)
        .ok_or("Open the Dubbed edit sequence associated with this Mixing Plan.")?;
    let q = s.project.sequence(edit).ok_or("The Dubbed edit sequence is missing.")?;
    let input = mixing_plan::read_inputs(s, slug, edit, segments, takes, plan.gap_threshold_ms)?;
    if plan.status != mixing_plan::Status::Applied || mixing_plan::compute(&input).revision != plan.revision
        || !state.cuts.as_ref().is_some_and(|cuts| cuts.iter().map(|t| t.0).eq(plan.cuts.iter().map(|cut| cut.tick))) {
        return Err("Apply a current Mixing Plan before calculating fit.".into());
    }

    let current_sources = snapshot(q, |id| state.sources.contains_key(&id));
    let mut baseline = BTreeMap::new();
    if let Some(last) = &state.fit {
        check_markers(q, last)?;
        let ids: BTreeSet<_> = last.after.iter().map(|row| row.clip.id).collect();
        if snapshot(q, |id| ids.contains(&id)) != last.after
            || current_sources.iter().any(|row| !ids.contains(&row.clip.id)) {
            return Err("Managed clips changed after Smart Fit. Undo the previous fit before fitting again.".into());
        }
        baseline.extend(last.before.iter().map(|row| (row.clip.id, row.clone())));
    } else {
        let unchanged = if state.cut_clips.is_empty() {
            plan.applied.as_ref().is_some_and(|applied| mixing_plan::recorded_layout(q, state, applied))
        } else {
            current_sources == state.cut_clips
        };
        if !unchanged {
            return Err("Managed source clips changed after cutting. Restore the automatic layout before fitting.".into());
        }
        baseline.extend(current_sources.iter().map(|row| (row.clip.id, row.clone())));
    }

    let source_end = Tick(plan.source.duration_ticks);
    let mut boundaries: Vec<_> = std::iter::once(Tick::ZERO).chain(plan.cuts.iter().map(|cut| Tick(cut.tick)))
        .chain(std::iter::once(source_end)).collect();
    boundaries.sort_unstable();
    boundaries.dedup();
    let mut fitted = BTreeMap::new();
    let mut review = Vec::new();
    let mut fixed_takes = Vec::new();
    let mut original_takes = BTreeMap::new();
    let by_line: BTreeMap<_, _> = rows(&takes["takes"]).iter().map(|take| (val(take, "line_id"), take)).collect();
    let mut placed: BTreeMap<_, Vec<_>> = BTreeMap::new();
    for clip in q.audio_tracks.iter().flat_map(|track| &track.items) {
        if let Some(line) = sequence::line_for(s, slug, clip.item) {
            placed.entry(line).or_default().push(clip.id);
        }
    }

    for row in &plan.segments {
        let ids = placed.get(&row.id).map(Vec::as_slice).unwrap_or_default();
        let selected = ids.first().copied();
        let mut reason = "Generate a current take and place it in Edit.";
        if let [id] = ids
            && let Some((track, live)) = q.find_item(*id)
        {
            let original = baseline.get(id).map_or(live, |row| &row.clip);
            let natural = s.project.item(live.item).map(|item| item.duration()).unwrap_or_default();
            let current_take = by_line.get(row.id.as_str()).is_some_and(|take| {
                sequence::valid_take(take)
                    && take["wav_sha256"].as_str().is_some_and(|digest| sequence::media_path(s, live.item)
                        .and_then(std::path::Path::file_stem).is_some_and(|stem| stem == digest))
                    && take["natural_duration_s"].as_f64().is_some_and(|seconds| (natural.seconds() - seconds).abs() < 0.002)
            });
            if !current_take {
                reason = "The placed take differs from the current generated WAV.";
            } else if !pristine_take(original, row, natural) || q.track(track).is_some_and(|t| t.locked) {
                reason = "The placed dialogue was manually edited or is on a locked track.";
            } else {
                let slot = Tick(row.source_end_tick - row.source_start_tick);
                if let Some((video, audio)) = durations(slot, natural, Tick(plan.source.frame_ticks), settings) {
                    fitted.insert(Tick(row.source_start_tick), (video, audio, *id));
                } else {
                    reason = "Natural take cannot fit this slot within the selected speed limits.";
                }
                original_takes.insert(*id, (row, track, original.clone()));
                if fitted.get(&Tick(row.source_start_tick)).is_some_and(|fit| fit.2 == *id) {
                    continue;
                }
            }
        } else if !ids.is_empty() {
            reason = "Several clips reference this dialogue. Keep one take to fit it automatically.";
        }
        let at = selected.and_then(|id| q.find_item(id).map(|(_, clip)| clip.start)).unwrap_or(Tick(row.start_tick));
        if selected.is_some_and(|id| !original_takes.contains_key(&id)) {
            fixed_takes.push(Tick(row.start_tick));
        }
        review.push(Review { line: row.id.clone(), at, after: at, clip: selected, reason: reason.into() });
    }

    let mut regions = BTreeMap::new();
    let mut at = Tick::ZERO;
    for pair in boundaries.windows(2) {
        let source = pair[1] - pair[0];
        let duration = fitted.get(&pair[0]).map_or(source, |row| row.0);
        regions.insert(pair[0], (at, duration, pair[1]));
        at = Tick(at.0.checked_add(duration.0).ok_or("The fit would exceed the supported timeline duration.")?);
    }
    let map_time = |source: Tick| {
        regions.range(..=source).next_back().map_or(source, |(start, &(at, duration, end))| {
            let offset = (source - *start).0 as f64;
            at + Tick((offset * duration.0 as f64 / (end - *start).0 as f64).round() as i64)
        })
    };
    if fixed_takes.iter().any(|&source| map_time(source) != source) {
        return Err("A stale, locked or manually edited dialogue would lose sync. Use audio-only limits or resolve that clip first.".into());
    }

    let mut targets = Vec::new();
    for original in baseline.values().filter(|row| state.sources.contains_key(&row.clip.id)) {
        let clip = &original.clip;
        if clip.reverse || clip.frame_hold.is_some() || clip.speed != 1.0 || clip.source_in != clip.start {
            return Err("A source clip no longer matches the original source range.".into());
        }
        let start = map_time(clip.start);
        let end = map_time(clip.end().min(source_end)) + (clip.end() - source_end).max(Tick::ZERO);
        let duration = end - start;
        let media = clip.source_out() - clip.source_in;
        if regions.range((std::ops::Bound::Excluded(clip.start), std::ops::Bound::Excluded(clip.end())))
            .any(|(&boundary, &(_, duration, end))| duration != end - boundary || fitted.contains_key(&clip.start)) {
            return Err("A source layer is missing an automatic cut. Reapply the source cuts before fitting.".into());
        }
        targets.push((clip.id, start, duration, media.0 as f64 / duration.0 as f64));
    }
    for (id, (row, track, clip)) in original_takes {
        let (start, duration) = match fitted.get(&Tick(row.source_start_tick)) {
            Some(&(_, audio, _)) => (map_time(Tick(row.source_start_tick)), audio),
            None => (map_time(clip.start), clip.duration),
        };
        if let Some(issue) = review.iter_mut().find(|issue| issue.clip == Some(id)) {
            issue.after = start;
        }
        targets.push((id, start, duration, clip.duration.0 as f64 / duration.0 as f64));
        baseline.insert(id, ManagedClip { track, clip });
    }
    for issue in &mut review {
        if issue.clip.is_none() {
            issue.after = map_time(issue.at);
        }
    }
    // Restore the baseline of any take fitted previously whose binding has since become stale.
    // Keep its existing content in place and let the current plan report the stale binding.
    for row in baseline.values() {
        if !targets.iter().any(|target| target.0 == row.clip.id) {
            targets.push((row.clip.id, row.clip.start, row.clip.duration, row.clip.speed));
            if let Some(issue) = review.iter_mut().find(|issue| issue.clip == Some(row.clip.id)) { issue.after = row.clip.start; }
        }
    }

    // Validate the transaction in memory. The native operation checks overlaps without rippling
    // external media or modifying the actual sequence.
    let mut preview = q.clone();
    retime(&mut preview, &targets).map_err(|e| format!("Fit cannot be applied safely. {e}"))?;
    let before: Vec<_> = baseline.into_values().collect();
    let ids: BTreeSet<_> = before.iter().map(|row| row.clip.id).collect();
    let expected = snapshot(q, |id| ids.contains(&id));
    Ok(Fit { edit, total: plan.segments.len(), review, settings, revision: plan.revision.clone(),
        boundaries: plan.cuts.iter().map(|cut| cut.tick).collect(), before, expected, targets })
}

fn retime(q: &mut Sequence, targets: &[(ClipId, Tick, Tick, f64)]) -> filmcraft_engine::Result<()> {
    let changes: Vec<_> = targets.iter().copied().filter(|(id, start, duration, speed)| {
        q.find_item(*id).is_none_or(|(_, clip)| (clip.start, clip.duration, clip.speed) != (*start, *duration, *speed))
    }).collect();
    filmcraft_edit::retime_positions(q, &changes).map_err(|e| error(e.to_string()))
}

pub(super) fn calculation_matches(s: &Session, fit: &Fit) -> bool {
    s.project.sequence(fit.edit).is_some_and(|q| fit.expected.iter().all(|row| {
        q.find_item(row.clip.id).is_some_and(|(track, clip)| track == row.track && clip == &row.clip)
    }))
}

pub(super) fn apply(s: &mut Session, fit: &Fit) -> Result<(), String> {
    let state = s.project.dubbed_edit_for(fit.edit).ok_or("The Dubbed edit sequence changed.")?;
    let q = s.project.sequence(fit.edit).ok_or("The Dubbed edit sequence is missing.")?;
    let ids: BTreeSet<_> = fit.before.iter().map(|row| row.clip.id).collect();
    if snapshot(q, |id| ids.contains(&id)) != fit.expected {
        return Err("The managed clips changed. Calculate Smart Fit again.".into());
    }
    let old_markers = state.fit.as_ref().map(|fit| fit.markers.iter().map(|m| m.id).collect::<BTreeSet<_>>()).unwrap_or_default();
    let receipt = s.edit_group("Apply Smart Fit", |s| {
        let applied = s.edit_sequence_at(fit.edit, "Retime managed clips", None, |q, ctx, _| {
            retime(q, &fit.targets)?;
            for track in &mut q.audio_tracks {
                for clip in &mut track.items {
                    if ids.contains(&clip.id) && !track.locked {
                        correct_pitch(clip, fit.settings.pitch)?;
                    }
                }
            }
            q.markers.retain(|marker| !old_markers.contains(&marker.id));
            let mut markers = Vec::new();
            for issue in &fit.review {
                let marker = Marker { id: MarkerId(ctx.alloc()), start: issue.after, duration: Tick::ZERO,
                    name: format!("Smart Fit · {}", issue.line), comment: issue.reason.clone(), kind: MarkerKind::Comment,
                    color: Label::Mango, custom_color: None, author: String::new(), url: String::new() };
                q.markers.push(marker.clone());
                markers.push(marker);
            }
            q.markers.sort_by_key(|marker| marker.start);
            Ok(AppliedFit { total: fit.total, before: fit.before.clone(), after: snapshot(q, |id| ids.contains(&id)), markers })
        })?;
        s.edit("Record Smart Fit", |p, _| {
            p.dubbed_edit_for_mut(fit.edit).ok_or_else(|| error("The Dubbed edit sequence changed."))?.fit = Some(applied);
            Ok(())
        })
    });
    receipt.map_err(|error| error.to_string())
}

fn correct_pitch(clip: &mut TrackItem, enabled: bool) -> filmcraft_engine::Result<bool> {
    let needs = enabled && !clip.maintain_pitch && (clip.speed.abs() - 1.0).abs() > 1e-6;
    let current = clip.effects.iter().position(|effect| effect.effect == "pitch_shifter" && effect.auto_pitch);
    if !needs {
        if let Some(index) = current { clip.effects.remove(index); }
        return Ok(current.is_some());
    }
    let semitones = -12.0 * clip.speed.abs().log2();
    if !semitones.is_finite() || semitones.abs() > 12.0 + 1e-9 {
        return Err(error("Playback speed is outside the native Pitch Shifter range."));
    }
    let semitones = semitones.clamp(-12.0, 12.0);
    let whole = semitones.trunc();
    let mut effect = filmcraft_project::find_effect("pitch_shifter").ok_or_else(|| error("The native Pitch Shifter is unavailable."))?.instance();
    effect.auto_pitch = true;
    if let Some(param) = effect.param_mut("semitones") { param.value = ParamValue::Float(whole); }
    if let Some(param) = effect.param_mut("cents") { param.value = ParamValue::Float((semitones - whole) * 100.0); }
    if let Some(index) = current {
        if clip.effects[index] == effect { return Ok(false); }
        clip.effects[index] = effect;
    } else {
        clip.effects.push(effect);
    }
    Ok(true)
}

pub(crate) fn correct_selection(s: &mut Session) -> Result<usize, String> {
    let selected: BTreeSet<_> = s.state.selection.iter().copied().collect();
    let Some(q) = s.active_sequence() else { return Ok(0); };
    let mut changes = BTreeMap::new();
    for clip in q.audio_tracks.iter().filter(|track| !track.locked).flat_map(|track| &track.items).filter(|c| selected.contains(&c.id)) {
        let mut candidate = clip.clone();
        if correct_pitch(&mut candidate, true).map_err(|error| format!("{} — {error}", clip.name))? {
            changes.insert(clip.id, candidate.effects);
        }
    }
    if changes.is_empty() { return Ok(0); }
    let count = changes.len();
    s.edit_sequence("Auto Pitch Correction", |q, _, _| {
        for (id, effects) in changes {
            let (_, clip) = q.find_item_mut(id).ok_or_else(|| error("An audio clip is no longer selected."))?;
            clip.effects = effects;
        }
        Ok(count)
    }).map_err(|error| error.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn audio_only_video_only_and_combined_respect_limits() {
        let slot = Tick(1000);
        let frame = Tick(10);
        let audio_only = Settings { video_min: 100, video_max: 100, ..Settings::default() };
        assert_eq!(durations(slot, Tick(1200), frame, audio_only), Some((slot, slot)));
        let video_only = Settings { audio_min: 100, audio_max: 100, ..Settings::default() };
        assert_eq!(durations(slot, Tick(1200), frame, video_only), Some((Tick(1200), Tick(1200))));
        let combined = durations(slot, Tick(1500), frame, Settings::default()).unwrap();
        assert_eq!(combined, (Tick(1250), Tick(1250)));
        assert!(durations(slot, Tick(3000), frame, Settings::default()).is_none());
    }
}
