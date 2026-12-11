//! Mixing Plan: the shared cutting pipeline for Dubbing and AI Explanation.
//!
//! The plan is a small JSON document beside `studio.fcproj`. It records the authoritative Final
//! Segment timing, the short-gap allocation that decides every cut, the frame-aligned source ranges
//! and, after the native razor ran, the identities of the clips that actually exist. Native timing
//! (Tick, FrameRate, `filmcraft_edit::razor_items`) does all the frame work; this module only
//! decides *where* the boundaries belong.

use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;

use filmcraft_engine::{EngineError, Session};
use filmcraft_project::{ClipId, DubbedEdit, DubbedSource, ItemId, Sequence, TrackKind};
use filmcraft_time::{FrameRate, Tick};
use serde::{Deserialize, Serialize};

use super::{Value, rows, sequence, val};

/// Upper bound of the threshold control.
pub(super) const GAP_MAX_MS: u32 = 1000;
const SCHEMA: u32 = 1;
const EPS: f64 = 1e-9;

fn other(message: impl Into<String>) -> EngineError {
    EngineError::Other(message.into())
}

// ---------------------------------------------------------------------------------------------
// Plan document
// ---------------------------------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Status {
    Planned,
    Applied,
    Stale,
    Invalid,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanSource {
    pub sequence: u64,
    pub media: u64,
    pub duration_s: f64,
    pub duration_ticks: i64,
    pub fps_num: i64,
    pub fps_den: i64,
    pub fps: f64,
    /// Duration of one native frame in ticks: the grid every cut is snapped to.
    pub frame_ticks: i64,
    pub duration_source: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanSegment {
    pub id: String,
    pub index: usize,
    /// Precise dialogue timing, preserved independently of the frame-aligned source range.
    pub start_s: f64,
    pub end_s: f64,
    pub start_tick: i64,
    pub end_tick: i64,
    /// Frame-aligned source range this dialogue owns.
    pub source_start_s: f64,
    pub source_end_s: f64,
    pub source_start_tick: i64,
    pub source_end_tick: i64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub natural_s: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub estimated_s: Option<f64>,
    /// Speaking deficit used for gap allocation (need minus available dialogue time).
    pub deficit_s: f64,
    pub lead_alloc_s: f64,
    pub trail_alloc_s: f64,
    pub script_units: u32,
    pub script_kind: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanCut {
    pub tick: i64,
    pub seconds: f64,
    pub kind: String,
    pub between: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanRange {
    pub kind: String,
    pub start_tick: i64,
    pub end_tick: i64,
    pub start_s: f64,
    pub end_s: f64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanIssue {
    pub code: String,
    pub message: String,
    #[serde(skip_serializing_if = "Vec::is_empty", default)]
    pub segments: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanClip {
    pub clip: u64,
    pub track: u64,
    pub role: String,
    pub start_tick: i64,
    pub end_tick: i64,
    pub source_in: i64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct PlanApplied {
    pub cut_count: usize,
    pub revision: String,
    pub gap_threshold_ms: u32,
    pub clips: Vec<PlanClip>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub(crate) struct MixingPlan {
    pub schema: u32,
    pub project: String,
    pub source: PlanSource,
    /// Fingerprint of the authoritative segment timing the plan was built from.
    pub revision: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub prepare_version: Option<String>,
    pub gap_threshold_ms: u32,
    pub status: Status,
    pub segments: Vec<PlanSegment>,
    pub cuts: Vec<PlanCut>,
    pub independent: Vec<PlanRange>,
    #[serde(skip_serializing_if = "Vec::is_empty", default)]
    pub issues: Vec<PlanIssue>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub applied: Option<PlanApplied>,
}

impl MixingPlan {
    pub(super) fn summary(&self) -> String {
        match self.status {
            Status::Applied => format!(
                "Plan applied: {} cut positions across {} source layers ({} dialogues).",
                self.cuts.len(),
                self.applied.as_ref().map_or(0, |a| {
                    a.clips.iter().map(|c| c.role.as_str()).collect::<std::collections::BTreeSet<_>>().len()
                }),
                self.segments.len()
            ),
            Status::Planned => format!("Plan calculated: {} dialogues, {} cut positions.", self.segments.len(), self.cuts.len()),
            Status::Stale => "Plan is stale: the Final Segments changed after the cuts were applied.".into(),
            Status::Invalid => self.issues.first().map_or_else(|| "Plan is invalid.".into(), |issue| format!("Plan is invalid: {}", issue.message)),
        }
    }

    pub(super) fn matches_segments(&self, segments: &Value) -> bool {
        let current = rows(&segments["lines"]);
        current.len() == self.segments.len() && self.segments.iter().all(|segment| {
            current.iter().any(|row| row["line_id"] == segment.id
                && row["start"].as_f64().map(seconds) == Some(segment.start_s)
                && row["end"].as_f64().map(seconds) == Some(segment.end_s))
        })
    }

    fn error(&self) -> Option<String> {
        match self.status {
            Status::Invalid => Some(self.issues.first().map_or_else(|| "The Mixing Plan is invalid.".into(), |issue| issue.message.clone())),
            _ => None,
        }
    }
}

pub(super) fn plan_path(slug: &str) -> PathBuf {
    super::folder(slug).join("mixing_plan.json")
}

fn write_plan(slug: &str, plan: &MixingPlan) -> Result<(), String> {
    let path = sequence_plan_path(slug, ItemId(plan.source.sequence));
    let json = serde_json::to_string_pretty(plan).map_err(|error| format!("Could not encode the Mixing Plan: {error}"))?;
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|error| format!("Could not create the project folder: {error}"))?;
    }
    use std::io::Write as _;
    let parent = path.parent().ok_or("The Mixing Plan has no project folder.")?;
    let mut temp = tempfile::NamedTempFile::new_in(parent).map_err(|error| error.to_string())?;
    temp.write_all(json.as_bytes()).and_then(|_| temp.as_file().sync_all())
        .map_err(|error| format!("Could not write the Mixing Plan: {error}"))?;
    temp.persist(&path).map_err(|error| format!("Could not save the Mixing Plan: {error}"))?;
    Ok(())
}

fn sequence_plan_path(slug: &str, edit: ItemId) -> PathBuf {
    super::folder(slug).join(format!("mixing-plan-{}.json", edit.0))
}

pub(super) fn read_plan(slug: &str, edit: ItemId) -> Option<MixingPlan> {
    [sequence_plan_path(slug, edit), plan_path(slug)].into_iter().find_map(|path| {
        let text = std::fs::read_to_string(path).ok()?;
        let plan: MixingPlan = serde_json::from_str(&text).ok()?;
        (plan.project == slug && plan.source.sequence == edit.0).then_some(plan)
    })
}

// ---------------------------------------------------------------------------------------------
// Authoritative input
// ---------------------------------------------------------------------------------------------

pub(super) struct SegmentInput {
    pub id: String,
    pub start: f64,
    pub end: f64,
    pub script: String,
}

pub(super) struct PlanInput {
    pub slug: String,
    pub sequence: ItemId,
    pub media: ItemId,
    pub length: f64,
    pub duration_source: String,
    pub rate: FrameRate,
    pub prepare_version: Option<String>,
    pub gap_ms: u32,
    pub segments: Vec<SegmentInput>,
    pub natural: BTreeMap<String, f64>,
}

/// Read the active Final Segments, the available script and the natural generated durations.
/// Missing takes are normal: the plan only needs them to decide which neighbour owns a short gap.
pub(super) fn read_inputs(s: &Session, slug: &str, edit: ItemId, segments: &Value, takes: &Value, gap_ms: u32) -> Result<PlanInput, String> {
    if !s.project.dubbing_sequences.as_ref().is_some_and(|(id, _, _)| id == slug) {
        return Err("Open the associated dubbing project.".into());
    }
    let q = s.project.sequence(edit).ok_or("The Edit sequence is missing.")?;
    let state = s.project.dubbed_edit_for(edit);
    let media = state
        .map(|state| state.source_media)
        .or_else(|| {
            q.all_tracks()
                .filter(|track| track.kind == TrackKind::Video)
                .flat_map(|track| &track.items)
                .find(|clip| s.project.item(clip.item).is_some_and(|item| item.as_media().is_some_and(|m| m.info.video.is_some())))
                .map(|clip| clip.item)
        })
        .ok_or("The original source video could not be identified in Dubbed edit.")?;
    // Native media metadata is authoritative. The studio document is only a fallback for builds
    // whose project file predates it, which is what produced the invalid-duration blocker.
    let native = s.project.item(media).map(|item| item.duration()).filter(|d| *d > Tick::ZERO);
    let studio = segments["source"]["duration_s"].as_f64().filter(|v| v.is_finite() && *v > 0.0);
    let (length_ticks, duration_source) = match (native, studio) {
        (Some(ticks), _) => (ticks, "native media".to_string()),
        (None, Some(seconds)) => (Tick::from_seconds_f64(seconds), "studio document".to_string()),
        (None, None) => return Err("The source duration is unavailable. The original video could not be measured and the project has no recorded duration.".into()),
    };
    let mut list = Vec::new();
    for row in rows(&segments["lines"]) {
        let id = val(row, "line_id").to_owned();
        let timing = row["start"].as_f64().zip(row["end"].as_f64());
        let Some((start, end)) = timing.filter(|(start, end)| start.is_finite() && end.is_finite()) else {
            list.push(SegmentInput { id, start: f64::NAN, end: f64::NAN, script: String::new() });
            continue;
        };
        let script = ["target_text", "source_text", "text", "script"]
            .iter()
            .find_map(|key| row.get(*key).and_then(Value::as_str))
            .unwrap_or_default()
            .to_owned();
        list.push(SegmentInput { id, start, end, script });
    }
    let mut natural = BTreeMap::new();
    for take in rows(&takes["takes"]) {
        // Natural duration is available whenever a take has audio; placement status is irrelevant
        // to how much time the line needs.
        if take["audio_missing"].as_bool().unwrap_or(false) || take["translation_stale"].as_bool().unwrap_or(false) {
            continue;
        }
        let id = val(take, "line_id").to_owned();
        if let Some(seconds) = take["natural_duration_s"].as_f64().filter(|v| v.is_finite() && *v > 0.0) {
            natural.insert(id, seconds);
        }
    }
    Ok(PlanInput {
        slug: slug.to_owned(),
        sequence: edit,
        media,
        length: length_ticks.seconds(),
        duration_source,
        rate: q.settings.frame_rate,
        prepare_version: s.project.prepare_version.clone(),
        gap_ms: gap_ms.min(GAP_MAX_MS),
        segments: list,
        natural,
    })
}

// ---------------------------------------------------------------------------------------------
// Gap allocation
// ---------------------------------------------------------------------------------------------

fn script_kind(script: &str) -> (&'static str, u32) {
    let mut deva = 0u32;
    let mut cjk = 0u32;
    let mut latin = 0u32;
    for ch in script.chars() {
        match ch as u32 {
            // Devanagari base characters; combining marks do not add a syllable.
            0x0904..=0x0939 | 0x0958..=0x095F | 0x0961 | 0x0966..=0x096F => deva += 1,
            0x3040..=0x30FF | 0x3400..=0x4DBF | 0x4E00..=0x9FFF | 0xAC00..=0xD7AF => cjk += 1,
            0x0590..=0x06FF | 0x0750..=0x077F => latin += 1,
            _ if ch.is_alphanumeric() => latin += 1,
            _ => {}
        }
    }
    // Akṣaras and CJK characters carry more speech per unit than Latin letters.
    match (deva, cjk, latin) {
        (0, 0, _) => ("latin", latin),
        (d, 0, l) if d * 3 >= l => ("devanagari", d),
        (0, c, l) if c * 3 >= l => ("cjk", c),
        (d, c, l) => {
            if d >= c && d >= l {
                ("devanagari", d)
            } else if c >= l {
                ("cjk", c)
            } else {
                ("latin", l)
            }
        }
    }
}

/// Deterministic speaking-duration estimate. No language model, no external service.
fn estimate(script: &str) -> (f64, u32, &'static str) {
    let (kind, units) = script_kind(script);
    let rate = match kind {
        "devanagari" => 11.0,
        "cjk" => 5.5,
        _ => 15.0,
    };
    let seconds = (f64::from(units) / rate + 0.15).max(0.2);
    (seconds, units, kind)
}

struct Allocation {
    left: Vec<f64>,
    right: Vec<f64>,
    independent: Vec<(f64, f64, &'static str)>,
    cuts: Vec<(f64, &'static str, usize, usize)>,
    issues: Vec<PlanIssue>,
}

/// Decide which dialogue owns each short gap, and where the shared boundaries fall.
fn allocate(segments: &[SegmentInput], need: &[f64], length: f64, threshold: f64) -> Allocation {
    let n = segments.len();
    let mut left = vec![0.0; n];
    let mut right = vec![0.0; n];
    let mut extra = vec![0.0; n];
    let mut independent = Vec::new();
    let mut cuts = Vec::new();
    let mut issues = Vec::new();
    if n == 0 {
        return Allocation { left, right, independent, cuts, issues };
    }
    let lead = segments[0].start;
    if lead >= threshold && lead > EPS {
        left[0] = segments[0].start;
        independent.push((0.0, segments[0].start, "lead"));
        cuts.push((segments[0].start, "lead", 0, 0));
    }
    for index in 0..n.saturating_sub(1) {
        let (previous, next) = (&segments[index], &segments[index + 1]);
        let gap = next.start - previous.end;
        let shared = |left: &mut Vec<f64>, right: &mut Vec<f64>| {
            right[index] = previous.end;
            left[index + 1] = previous.end;
        };
        if gap <= EPS {
            if gap < -EPS {
                issues.push(PlanIssue {
                    code: "overlap".into(),
                    message: format!("Final Segments {} and {} overlap.", previous.id, next.id),
                    segments: vec![previous.id.clone(), next.id.clone()],
                });
            }
            shared(&mut left, &mut right);
            cuts.push((previous.end, "shared", index, index + 1));
        } else if gap < threshold {
            let deficit = |i: usize| need[i] - ((segments[i].end - segments[i].start) + extra[i]);
            let (d_previous, d_next) = (deficit(index), deficit(index + 1));
            let available = |i: usize| (segments[i].end - segments[i].start).max(0.05);
            let next_wins = if (d_next - d_previous).abs() > 1e-6 {
                d_next > d_previous
            } else {
                (d_next / available(index + 1) - d_previous / available(index)).abs() > 1e-6
                    && d_next / available(index + 1) > d_previous / available(index)
            };
            if next_wins {
                shared(&mut left, &mut right);
                extra[index + 1] += gap;
                cuts.push((previous.end, "next_owns_gap", index, index + 1));
            } else {
                right[index] = next.start;
                left[index + 1] = next.start;
                extra[index] += gap;
                cuts.push((next.start, "previous_owns_gap", index, index + 1));
            }
        } else {
            right[index] = previous.end;
            left[index + 1] = next.start;
            independent.push((previous.end, next.start, "gap"));
            cuts.push((previous.end, "gap_start", index, index + 1));
            cuts.push((next.start, "gap_end", index, index + 1));
        }
    }
    let last = n - 1;
    // A last turn that runs past the native end owns no trailing range: its effective cutting
    // range is clamped to the source, so the plan never asks for a cut at or beyond it.
    let trail = length - segments[last].end.min(length);
    if trail >= threshold && trail > EPS {
        right[last] = segments[last].end;
        independent.push((segments[last].end, length, "trail"));
        cuts.push((segments[last].end, "trail", last, last));
    } else {
        right[last] = length;
    }
    Allocation { left, right, independent, cuts, issues }
}

fn clamp_ticks(t: f64) -> i64 {
    let raw = t * filmcraft_time::TICKS_PER_SECOND as f64;
    if !raw.is_finite() {
        return 0;
    }
    raw.round().clamp(i64::MIN as f64 / 4.0, i64::MAX as f64 / 4.0) as i64
}

fn seconds(v: f64) -> f64 {
    (v * 1e6).round() / 1e6
}

fn fingerprint(segments: &[SegmentInput], length: f64, rate: FrameRate, gap_ms: u32) -> String {
    let mut hash = 0xcbf2_9ce4_8422_2325u64;
    let mut feed = |text: &str| {
        for byte in text.as_bytes() {
            hash ^= u64::from(*byte);
            hash = hash.wrapping_mul(0x100_0000_01b3);
        }
        hash ^= 0xff;
        hash = hash.wrapping_mul(0x100_0000_01b3);
    };
    feed(&format!("{length:.6}|{}:{}|{gap_ms}", rate.num, rate.den));
    for segment in segments {
        feed(&format!("{}:{:.6}:{:.6}", segment.id, segment.start, segment.end));
    }
    format!("{hash:016x}")
}

// ---------------------------------------------------------------------------------------------
// Plan calculation
// ---------------------------------------------------------------------------------------------

pub(super) fn compute(input: &PlanInput) -> MixingPlan {
    let rate = input.rate.sane();
    let threshold = f64::from(input.gap_ms) / 1000.0;
    let mut issues: Vec<PlanIssue> = Vec::new();
    let mut segments: Vec<SegmentInput> = Vec::with_capacity(input.segments.len());
    segments.extend(input.segments.iter().map(|s| SegmentInput { id: s.id.clone(), start: s.start, end: s.end, script: s.script.clone() }));
    segments.sort_by(|a, b| a.start.total_cmp(&b.start).then_with(|| a.id.cmp(&b.id)));
    // A source turn can end past the native source end: the container tail (audio stream, edit
    // list) outlives the picture by a frame or two. The plan only cuts existing source frames,
    // so that turn keeps its Final Segment interval and its generated audio while its effective
    // range stops at the source end, and Smart Fit absorbs the duration difference. Only a turn
    // that starts outside the source cannot be cut at all.
    let mut usable = Vec::new();
    for segment in segments {
        let valid = segment.start.is_finite()
            && segment.end.is_finite()
            && segment.start >= 0.0
            && segment.start < segment.end
            && segment.start < input.length;
        if valid {
            usable.push(segment);
        } else {
            issues.push(PlanIssue {
                code: "interval".into(),
                message: format!("Final Segment {} has an invalid or out-of-range interval.", segment.id),
                segments: vec![segment.id],
            });
        }
    }
    let mut plan = MixingPlan {
        schema: SCHEMA,
        project: input.slug.clone(),
        source: PlanSource {
            sequence: input.sequence.0,
            media: input.media.0,
            duration_s: seconds(input.length),
            duration_ticks: clamp_ticks(input.length),
            fps_num: rate.num,
            fps_den: rate.den,
            fps: f64::from(rate.num as f32) / f64::from(rate.den as f32),
            frame_ticks: rate.frame_duration().0,
            duration_source: input.duration_source.clone(),
        },
        revision: fingerprint(&usable, input.length, rate, input.gap_ms),
        prepare_version: input.prepare_version.clone(),
        gap_threshold_ms: input.gap_ms,
        status: Status::Planned,
        segments: Vec::new(),
        cuts: Vec::new(),
        independent: Vec::new(),
        issues: Vec::new(),
        applied: None,
    };
    if input.length <= 0.0 || !input.length.is_finite() {
        issues.push(PlanIssue { code: "duration".into(), message: "The source duration is unavailable or invalid.".into(), segments: Vec::new() });
    }
    if usable.is_empty() {
        issues.push(PlanIssue { code: "segments".into(), message: "There are no current Final Segments.".into(), segments: Vec::new() });
    }
    if !issues.is_empty() {
        plan.issues = issues;
        plan.status = Status::Invalid;
        return plan;
    }
    let mut need = Vec::with_capacity(usable.len());
    let mut estimates = Vec::with_capacity(usable.len());
    let mut kinds = Vec::with_capacity(usable.len());
    let mut units = Vec::with_capacity(usable.len());
    for segment in &usable {
        let (estimated, count, kind) = estimate(&segment.script);
        estimates.push(estimated);
        kinds.push(kind.to_string());
        units.push(count);
        need.push(*input.natural.get(&segment.id).unwrap_or(&estimated));
    }
    let allocation = allocate(&usable, &need, input.length, threshold);
    issues.extend(allocation.issues);
    // One snapped Tick per boundary; native conversion decides the frame, the set removes
    // coincident boundaries so a frame is never cut twice.
    let mut boundaries: BTreeMap<i64, (f64, &'static str, usize, usize)> = BTreeMap::new();
    for (at, kind, previous, next) in &allocation.cuts {
        let snapped = rate.snap_nearest(Tick(clamp_ticks(*at))).0;
        if snapped <= 0 {
            continue;
        }
        boundaries.entry(snapped).or_insert((*at, kind, *previous, *next));
    }
    let end_of_source = rate.snap_nearest(Tick(clamp_ticks(input.length))).0;
    boundaries.retain(|tick, _| *tick < end_of_source);
    let mut ranges = Vec::with_capacity(usable.len());
    for (index, segment) in usable.iter().enumerate() {
        let start = rate.snap_nearest(Tick(clamp_ticks(allocation.left[index]))).0;
        let end = rate.snap_nearest(Tick(clamp_ticks(allocation.right[index]))).0;
        if end <= start {
            issues.push(PlanIssue {
                code: "subframe".into(),
                message: format!("Final Segment {} maps to a zero-length frame range; its identity is kept but it owns no source frames.", segment.id),
                segments: vec![segment.id.clone()],
            });
        }
        ranges.push((start, end));
        plan.segments.push(PlanSegment {
            id: segment.id.clone(),
            index,
            start_s: seconds(segment.start),
            end_s: seconds(segment.end),
            start_tick: clamp_ticks(segment.start),
            end_tick: clamp_ticks(segment.end),
            source_start_s: seconds(start as f64 / filmcraft_time::TICKS_PER_SECOND as f64),
            source_end_s: seconds(end as f64 / filmcraft_time::TICKS_PER_SECOND as f64),
            source_start_tick: start,
            source_end_tick: end,
            natural_s: input.natural.get(&segment.id).copied().map(seconds),
            estimated_s: input.natural.contains_key(&segment.id).then_some(()).map_or(Some(seconds(estimates[index])), |_| None),
            deficit_s: seconds(need[index] - (segment.end - segment.start)),
            lead_alloc_s: seconds((segment.start - allocation.left[index]).max(0.0)),
            trail_alloc_s: seconds((allocation.right[index] - segment.end).max(0.0)),
            script_units: units[index],
            script_kind: kinds[index].clone(),
        });
    }
    // Complete coverage: the ordered source ranges plus independent ranges must span the source
    // exactly once, with no missing or duplicated frames.
    let mut covered: Vec<(i64, i64, String)> = ranges.iter().map(|(s, e)| (*s, *e, "segment".to_string())).collect();
    for (start, end, kind) in &allocation.independent {
        covered.push((
            rate.snap_nearest(Tick(clamp_ticks(*start))).0,
            rate.snap_nearest(Tick(clamp_ticks(*end))).0,
            format!("independent_{kind}"),
        ));
    }
    covered.sort_by_key(|(start, _, _)| *start);
    let mut cursor = 0i64;
    for (start, end, kind) in &covered {
        if *start > cursor {
            issues.push(PlanIssue {
                code: "coverage".into(),
                message: format!("The source is not covered between {:.3} s and {:.3} s.", cursor as f64 / filmcraft_time::TICKS_PER_SECOND as f64, *start as f64 / filmcraft_time::TICKS_PER_SECOND as f64),
                segments: Vec::new(),
            });
        } else if *start < cursor {
            issues.push(PlanIssue {
                code: "coverage".into(),
                message: format!("The planned ranges overlap at {:.3} s ({}).", *start as f64 / filmcraft_time::TICKS_PER_SECOND as f64, kind),
                segments: Vec::new(),
            });
        }
        cursor = cursor.max(*end);
    }
    if cursor < end_of_source {
        issues.push(PlanIssue {
            code: "coverage".into(),
            message: "The planned ranges end before the source does.".into(),
            segments: Vec::new(),
        });
    }
    plan.cuts = boundaries
        .into_iter()
        .map(|(tick, (at, kind, previous, next))| PlanCut {
            tick,
            seconds: seconds(at),
            kind: kind.to_string(),
            between: if previous == next {
                vec![usable[previous].id.clone()]
            } else {
                vec![usable[previous].id.clone(), usable[next].id.clone()]
            },
        })
        .collect();
    plan.independent = allocation
        .independent
        .iter()
        .map(|(start, end, kind)| PlanRange {
            kind: format!("independent_{kind}"),
            start_tick: rate.snap_nearest(Tick(clamp_ticks(*start))).0,
            end_tick: rate.snap_nearest(Tick(clamp_ticks(*end))).0,
            start_s: seconds(*start),
            end_s: seconds(*end),
        })
        .collect();
    plan.issues = issues;
    plan.status = Status::Invalid;
    if plan.issues.is_empty() {
        plan.status = Status::Planned;
    }
    plan
}

// ---------------------------------------------------------------------------------------------
// Apply
// ---------------------------------------------------------------------------------------------

#[derive(Debug, PartialEq)]
pub(super) enum Outcome {
    Applied(usize),
    AlreadyApplied,
}

fn linear(clip: &filmcraft_project::TrackItem) -> bool {
    (clip.speed - 1.0).abs() < 1e-9 && !clip.reverse
}

/// Joining through edits leaves the old cut receipt in the project. Only a full native
/// placement on each surviving managed layer is sufficient to supersede that receipt.
fn restored_source_layers(s: &Session, slug: &str, q: &Sequence, state: &DubbedEdit) -> bool {
    let mut picture = false;
    let mut tracks = BTreeSet::new();
    for (track, clip, role) in q.all_tracks().flat_map(|track| {
        track.items.iter().filter_map(move |clip| state.sources.get(&clip.id).map(|role| (track, clip, role)))
    }) {
        if !tracks.insert(track.id) || clip.start != Tick::ZERO || clip.source_in != Tick::ZERO
            || clip.speed != 1.0 || clip.reverse || clip.frame_hold.is_some()
        {
            return false;
        }
        let Some(duration) = s.project.item(clip.item).map(|item| item.duration()).filter(|d| *d > Tick::ZERO) else {
            return false;
        };
        let expected = match role {
            DubbedSource::Picture | DubbedSource::Original => {
                let kind = if *role == DubbedSource::Picture { TrackKind::Video } else { TrackKind::Audio };
                if clip.item != state.source_media || track.kind != kind || (*role == DubbedSource::Picture && picture) {
                    return false;
                }
                picture |= *role == DubbedSource::Picture;
                let rate = q.settings.frame_rate;
                rate.snap_nearest(duration).max(rate.frame_duration())
            }
            DubbedSource::Vocals | DubbedSource::Background => {
                let stem = if *role == DubbedSource::Vocals { sequence::Stem::Vocals } else { sequence::Stem::Background };
                if track.kind != TrackKind::Audio || track.id != state.stem_tracks[stem.index()]
                    || sequence::Stem::for_item(s, slug, clip.item) != Some(stem)
                {
                    return false;
                }
                duration
            }
        };
        if clip.duration != expected {
            return false;
        }
    }
    picture
}

/// Name the first thing that stops the razor, so the status line is actionable.
fn obstacle(s: &Session, slug: &str, q: &Sequence, state: &DubbedEdit, length: Tick, restored: bool) -> Option<String> {
    if restored && !restored_source_layers(s, slug, q, state) {
        return Some("The synchronized source layers do not match their original uncut ranges.".into());
    }
    if !restored && !picture_in_sync(q, state, length) {
        return Some("The original video does not cover the whole source from 00:00 in Dubbed edit.".into());
    }
    let mut problems = Vec::new();
    for track in q.all_tracks() {
        for clip in &track.items {
            if state.sources.contains_key(&clip.id) {
                if track.locked {
                    problems.push(format!("{} is on the locked track {}.", clip.name, track.name));
                } else if !linear(clip) {
                    problems.push(format!("{} is retimed.", clip.name));
                } else if track.transitions.iter().any(|t| t.from == Some(clip.id) || t.to == Some(clip.id)) {
                    problems.push(format!("{} has a transition.", clip.name));
                }
            } else if state.legacy && sequence::Stem::for_item(s, slug, clip.item).is_some() {
                problems.push(format!("{} is a separated stem outside Dubbed edit.", clip.name));
            }
        }
    }
    problems.first().cloned()
}

fn picture_in_sync(q: &Sequence, state: &DubbedEdit, length: Tick) -> bool {
    q.video_tracks.iter().flat_map(|track| &track.items).any(|clip| {
        state.sources.get(&clip.id) == Some(&DubbedSource::Picture)
            && clip.item == state.source_media && clip.start == Tick::ZERO
            && (clip.end() - length).0.abs() <= q.frame_rate().frame_duration().0
            && linear(clip)
    })
}

pub(super) fn recorded_layout(q: &Sequence, state: &DubbedEdit, applied: &PlanApplied) -> bool {
    let current: BTreeSet<_> = q.all_tracks().flat_map(|track| {
        track.items.iter().filter(|clip| state.sources.contains_key(&clip.id))
            .map(|clip| (clip.id.0, track.id.0, clip.start.0, clip.end().0, clip.source_in.0))
    }).collect();
    applied.clips.iter().map(|clip| (clip.clip, clip.track, clip.start_tick, clip.end_tick, clip.source_in))
        .collect::<BTreeSet<_>>() == current
}

pub(super) fn layout_matches(s: &Session, plan: &MixingPlan) -> bool {
    let edit = ItemId(plan.source.sequence);
    let Some(state) = s.project.dubbed_edit_for(edit) else { return false };
    let Some(q) = s.project.sequence(edit) else { return false };
    if plan.status != Status::Applied || state.source_media.0 != plan.source.media
        || !state.cuts.as_ref().is_some_and(|cuts| cuts.iter().map(|t| t.0).eq(plan.cuts.iter().map(|cut| cut.tick)))
        || !q.video_tracks.iter().flat_map(|track| &track.items).any(|clip| {
            clip.item == state.source_media && state.sources.get(&clip.id) == Some(&DubbedSource::Picture)
        })
    {
        return false;
    }
    if state.fit.is_some() {
        return super::smart_fit::applied_matches(q, state);
    }
    let current = super::edit_foundation::snapshot(q, |id| state.sources.contains_key(&id));
    if state.cut_clips.is_empty() {
        plan.applied.as_ref().is_some_and(|record| recorded_layout(q, state, record))
    } else {
        current == state.cut_clips
    }
}

pub(super) fn apply(s: &mut Session, slug: &str, edit: ItemId, segments: &Value, takes: &Value, gap_ms: u32, reapply: bool) -> Result<Outcome, String> {
    s.edit_group("Apply Mixing Plan source cuts", |s| {
        let restored = reapply && s.project.dubbed_edit_for(edit).is_some_and(|state| {
            state.fit.is_none() && state.cuts.as_ref().is_some_and(|cuts| !cuts.is_empty())
                && s.project.sequence(edit).is_some_and(|q| restored_source_layers(s, slug, q, state))
        });
        if restored {
            s.edit("Retire obsolete source cuts", |project, _| {
                let state = project.dubbed_edit_for_mut(edit).ok_or_else(|| other("No dubbed source layers."))?;
                state.cuts = None;
                state.cut_clips.clear();
                Ok(())
            })?;
        }
        apply_cuts(s, slug, edit, segments, takes, gap_ms, reapply, restored).map_err(other)
    }).map_err(|e| e.to_string())
}

fn apply_cuts(s: &mut Session, slug: &str, edit: ItemId, segments: &Value, takes: &Value, gap_ms: u32, reapply: bool, restored: bool) -> Result<Outcome, String> {
    let input = read_inputs(s, slug, edit, segments, takes, gap_ms)?;
    let mut plan = compute(&input);
    let previous = read_plan(slug, edit);
    let state = s.project.dubbed_edit_for(edit).cloned().ok_or("No dubbed source layers.")?;
    let q = s.project.sequence(edit).ok_or("The Edit sequence is missing.")?;
    let cut_clips = super::edit_foundation::snapshot(q, |id| state.sources.contains_key(&id));
    let unchanged = !state.cut_clips.is_empty() && state.cut_clips == cut_clips;
    let has_cuts = state.cuts.is_some() || cut_clips.iter().any(|row| row.clip.start > Tick::ZERO);
    if has_cuts && let Some(old) = previous.as_ref().filter(|old| old.status == Status::Applied && old.source.sequence == edit.0) {
        let same_plan = old.revision == plan.revision && old.gap_threshold_ms == plan.gap_threshold_ms
            && old.cuts.iter().map(|cut| cut.tick).eq(plan.cuts.iter().map(|cut| cut.tick))
            && state.cuts.as_ref().is_some_and(|cuts| cuts.iter().map(|t| t.0).eq(old.cuts.iter().map(|cut| cut.tick)));
        if same_plan && layout_matches(s, old) {
            // Late stems can add cuts without changing the input plan. Save their identities
            // when the native receipt confirms that the source layout is still automatic.
            if unchanged && !old.applied.as_ref().is_some_and(|r| recorded_layout(q, &state, r)) {
                plan.status = Status::Applied;
                plan.applied = Some(applied_record(&plan, &state, &cut_clips));
                write_plan(slug, &plan)?;
            }
            return Ok(Outcome::AlreadyApplied);
        }
    }
    let old_layout = state.cut_clips.is_empty() && previous.as_ref().is_some_and(|old| {
        old.status == Status::Applied && old.source.sequence == edit.0
            && old.applied.as_ref().is_some_and(|record| recorded_layout(q, &state, record))
            && state.cuts.as_ref().is_some_and(|cuts| cuts.iter().map(|t| t.0).eq(old.cuts.iter().map(|cut| cut.tick)))
    });
    if let Some(error) = plan.error() {
        return Err(error);
    }
    if has_cuts && !reapply {
        return Err("Source cuts are already present. Open Timing & Fit to review or reapply them.".into());
    }
    if has_cuts && state.fit.is_some() {
        return Err("Undo Smart Fit on this sequence before changing its source cuts.".into());
    }
    if has_cuts && !unchanged && !old_layout {
        return Err("The automatic cuts cannot be restored safely. The source clips were edited or their original cut receipt is missing.".into());
    }
    let boundaries: Vec<Tick> = plan.cuts.iter().map(|cut| Tick(cut.tick)).collect();
    let count = boundaries.len();
    let length = Tick(clamp_ticks(input.length));
    let edit_result = (|| -> filmcraft_engine::Result<()> {
        if has_cuts {
            let owned = &state.sources;
            let cuts = state.cuts.as_deref().unwrap_or_default();
            s.edit_sequence_at(edit, "Restore automatically cut source", None, |q, _, _| {
                for track in q.all_tracks() {
                    let touches = |id: Option<ClipId>| id.is_some_and(|id| owned.contains_key(&id));
                    if track.items.iter().any(|c| owned.contains_key(&c.id)) && (track.locked
                        || track.transitions.iter().any(|t| touches(t.from) || touches(t.to))) {
                        return Err(other("Unlock the source tracks and resolve transitions before reapplying cuts."));
                    }
                }
                let pairs = filmcraft_edit::through::through_edits(q).into_iter().filter(|join| {
                    let preserves_attributes = q.find_item(join.left).zip(q.find_item(join.right)).is_some_and(|((_, a), (_, b))| {
                        let mut comparable = b.clone();
                        comparable.id = a.id;
                        comparable.start = a.start;
                        comparable.source_in = a.source_in;
                        comparable.duration = a.duration;
                        &comparable == a
                    });
                    owned.get(&join.left).is_some_and(|role| owned.get(&join.right) == Some(role))
                        && cuts.contains(&join.time) && preserves_attributes
                }).count();
                let eligible: BTreeSet<_> = cut_clips.iter().filter(|row| cuts.contains(&row.clip.start)).map(|row| row.clip.id).collect();
                if pairs != eligible.len() {
                    return Err(other("The previous automatic cuts are no longer continuous."));
                }
                let joined = filmcraft_edit::through::join_through_edits_where(q, |a, b| {
                    eligible.contains(&b) && owned.get(&a).is_some_and(|role| owned.get(&b) == Some(role))
                });
                if joined != pairs { return Err(other("Could not restore all automatically cut clips.")); }
                Ok(())
            })?;
            s.edit("Restore source ownership", |p, _| {
                if let Some(current) = p.dubbed_edit_for_mut(edit) {
                    // Keep deletion receipts outside the healed cuts.
                    for row in &cut_clips {
                        if cuts.contains(&row.clip.start) {
                            current.sources.remove(&row.clip.id);
                        }
                    }
                }
                Ok(())
            })?;
        }
        let current = s.project.dubbed_edit_for(edit).ok_or_else(|| other("No dubbed source layers."))?;
        let q = s.project.sequence(edit).ok_or(EngineError::NoSequence)?;
        if let Some(reason) = obstacle(s, slug, q, current, length, restored) {
            return Err(other(format!("Source cuts were skipped. {reason}")));
        }
        let ids: Vec<_> = current.sources.keys().copied().collect();
        if !boundaries.is_empty() {
            super::edit_foundation::razors(s, edit, &ids, &boundaries)?;
        }
        s.edit("Record applied Mixing Plan", |p, _| {
            let state = p.dubbed_edit_for(edit).ok_or_else(|| other("No dubbed source layers."))?;
            let q = p.sequence(edit).ok_or(EngineError::NoSequence)?;
            let clips = super::edit_foundation::snapshot(q, |id| state.sources.contains_key(&id));
            plan.status = Status::Applied;
            plan.applied = Some(applied_record(&plan, state, &clips));
            let state = p.dubbed_edit_for_mut(edit).ok_or_else(|| other("No dubbed source layers."))?;
            state.cuts = Some(boundaries.clone());
            state.cut_clips = clips;
            Ok(())
        })?;
        write_plan(slug, &plan).map_err(other)
    })();
    edit_result.map_err(|error| error.to_string())?;
    Ok(Outcome::Applied(count))
}

fn applied_record(plan: &MixingPlan, state: &DubbedEdit, rows: &[filmcraft_project::ManagedClip]) -> PlanApplied {
    let mut clips: Vec<_> = rows.iter().map(|row| {
        let clip = &row.clip;
        let role = match state.sources[&clip.id] {
            DubbedSource::Picture => "picture",
            DubbedSource::Original => "original",
            DubbedSource::Vocals => "vocals",
            DubbedSource::Background => "background",
        };
        PlanClip { clip: clip.id.0, track: row.track.0, role: role.into(), start_tick: clip.start.0, end_tick: clip.end().0, source_in: clip.source_in.0 }
    }).collect();
    clips.sort_by_key(|clip| (clip.track, clip.start_tick));
    PlanApplied { cut_count: plan.cuts.len(), revision: plan.revision.clone(), gap_threshold_ms: plan.gap_threshold_ms, clips }
}

// ---------------------------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    fn seg(id: &str, start: f64, end: f64) -> SegmentInput {
        SegmentInput { id: id.into(), start, end, script: "A short spoken line.".into() }
    }

    fn input(segments: Vec<SegmentInput>, length: f64, gap_ms: u32, rate: FrameRate, natural: &[(&str, f64)]) -> PlanInput {
        PlanInput {
            slug: "fixture".into(),
            sequence: ItemId(1),
            media: ItemId(2),
            length,
            duration_source: "native media".into(),
            rate,
            prepare_version: None,
            gap_ms,
            segments,
            natural: natural.iter().map(|(id, seconds)| ((*id).to_string(), *seconds)).collect(),
        }
    }

    fn cut_seconds(plan: &MixingPlan) -> Vec<f64> {
        plan.cuts.iter().map(|cut| cut.seconds).collect()
    }

    /// Adjacent dialogue pairs at a chosen gap; both lines are 2 s long and need 2 s of speech,
    /// so the gap has no timing pressure and the stable fallback (previous) owns it.
    fn pair(gap_ms: u32, threshold_ms: u32) -> MixingPlan {
        let gap = f64::from(gap_ms) / 1000.0;
        let plan = compute(&input(vec![seg("A", 0.5, 2.5), seg("B", 2.5 + gap, 4.5 + gap)], 5.0 + gap, threshold_ms, FrameRate::FPS_25, &[("A", 2.0), ("B", 2.0)]));
        assert_eq!(plan.status, Status::Planned, "{:?}", plan.issues);
        plan
    }

    #[test]
    fn gap_matrix_matches_the_threshold_rules() {
        // Zero gap: one shared cut.
        assert_eq!(cut_seconds(&pair(0, 1000)), vec![2.5]);
        // Short gaps below 1000 ms: exactly one cut, allocated to the previous dialogue.
        for gap in [100, 300, 500, 700, 900, 999] {
            let plan = pair(gap, 1000);
            assert_eq!(plan.cuts.len(), 1, "gap {gap}");
            let expected = 2.5 + f64::from(gap) / 1000.0; // cut at the next dialogue start
            assert_eq!(plan.cuts[0].seconds, expected, "gap {gap}");
            assert_eq!(plan.cuts[0].kind, "previous_owns_gap");
            assert!(plan.segments[0].trail_alloc_s > 0.0 && plan.segments[1].lead_alloc_s < 1e-9);
        }
        // 1000 ms and above: two cuts with an independent gap clip.
        for gap in [1000, 1200] {
            let plan = pair(gap, 1000);
            assert_eq!(plan.cuts.len(), 2, "gap {gap}");
            assert_eq!(plan.independent.len(), 1);
            assert_eq!(plan.cuts[0].seconds, 2.5);
            assert_eq!(plan.cuts[1].seconds, 2.5 + f64::from(gap) / 1000.0);
        }
    }

    #[test]
    fn threshold_changes_which_rule_applies() {
        let plan = compute(&input(vec![seg("A", 0.05, 2.05), seg("B", 2.55, 4.55)], 4.6, 400, FrameRate::FPS_25, &[("A", 2.0), ("B", 2.0)]));
        assert_eq!(plan.cuts.len(), 2);
        let plan = compute(&input(vec![seg("A", 0.05, 2.05), seg("B", 2.55, 4.55)], 4.6, 501, FrameRate::FPS_25, &[("A", 2.0), ("B", 2.0)]));
        assert_eq!(plan.cuts.len(), 1);
    }

    #[test]
    fn greater_deficit_wins_the_gap() {
        // B needs 1.4 s more than its 2 s window, A is satisfied: the gap moves to B's side.
        let plan = compute(&input(vec![seg("A", 0.5, 2.5), seg("B", 3.1, 5.1)], 6.0, 1000, FrameRate::FPS_25, &[("A", 2.0), ("B", 3.0)]));
        assert_eq!(plan.cuts[0].kind, "next_owns_gap");
        assert_eq!(plan.cuts[0].seconds, 2.5);
        // And the other way round.
        let plan = compute(&input(vec![seg("A", 0.5, 2.5), seg("B", 3.1, 5.1)], 6.0, 1000, FrameRate::FPS_25, &[("A", 3.0), ("B", 2.0)]));
        assert_eq!(plan.cuts[0].kind, "previous_owns_gap");
        assert_eq!(plan.cuts[0].seconds, 3.1);
    }

    #[test]
    fn equal_deficits_use_relative_pressure_then_the_previous_dialogue() {
        // Equal absolute deficit, B is the shorter window: B has greater relative pressure.
        let plan = compute(&input(vec![seg("A", 0.4, 4.4), seg("B", 4.6, 5.6)], 5.8, 1000, FrameRate::FPS_25, &[("A", 5.0), ("B", 2.0)]));
        assert_eq!(plan.cuts[0].kind, "next_owns_gap");
        // Identical relative pressure: stable fallback keeps the gap with the previous dialogue.
        let plan = compute(&input(vec![seg("A", 0.4, 2.4), seg("B", 2.6, 4.6)], 4.8, 1000, FrameRate::FPS_25, &[("A", 3.0), ("B", 3.0)]));
        assert_eq!(plan.cuts[0].kind, "previous_owns_gap");
    }

    #[test]
    fn runs_of_short_gaps_account_for_gaps_already_granted() {
        // A is satisfied by its first gap, so the second short gap goes to B.
        let plan = compute(&input(
            vec![seg("A", 0.0, 2.0), seg("B", 2.2, 4.2), seg("C", 4.4, 6.4)],
            8.0,
            1000,
            FrameRate::FPS_25,
            &[("A", 2.0), ("B", 3.0), ("C", 2.0)],
        ));
        // B needs 1 s more than its window, so both gaps move to B: the first cut sits at A's end,
        // the second at C's start.
        assert_eq!(plan.cuts[0].kind, "next_owns_gap");
        assert_eq!(plan.cuts[1].kind, "previous_owns_gap");
        assert_eq!(plan.cuts[0].seconds, 2.0);
        assert_eq!(plan.cuts[1].seconds, 4.4);
    }

    #[test]
    fn missing_audio_falls_back_to_the_script_estimate() {
        let long = SegmentInput { id: "B".into(), start: 2.7, end: 4.7, script: "This translated line is deliberately much longer than the other one.".into() };
        let plan = compute(&input(vec![seg("A", 0.5, 2.5), long], 5.2, 1000, FrameRate::FPS_25, &[]));
        assert!(plan.segments[1].natural_s.is_none());
        assert!(plan.segments[1].estimated_s.is_some());
        assert_eq!(plan.cuts[0].kind, "next_owns_gap");
        // Partial availability: the measured take still wins against an estimate.
        let plan = compute(&input(vec![seg("A", 0.5, 2.5), seg("B", 2.7, 4.7)], 5.2, 1000, FrameRate::FPS_25, &[("A", 2.0), ("B", 4.0)]));
        assert_eq!(plan.cuts[0].kind, "next_owns_gap");
    }

    #[test]
    fn lead_and_trail_gaps_below_the_threshold_stay_with_the_dialogue() {
        let plan = compute(&input(vec![seg("A", 0.4, 2.0), seg("B", 2.5, 4.0)], 4.3, 1000, FrameRate::FPS_25, &[]));
        assert!(plan.independent.is_empty());
        assert_eq!(plan.segments[0].source_start_tick, 0);
        assert_eq!(plan.segments[1].source_end_tick, FrameRate::FPS_25.snap_nearest(Tick::from_seconds_f64(4.3)).0);
        // Larger lead and trail gaps become independent clips.
        let plan = compute(&input(vec![seg("A", 1.5, 3.0), seg("B", 3.5, 5.0)], 7.0, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.independent.len(), 2);
        assert_eq!(plan.independent[0].start_s, 0.0);
        assert_eq!(plan.independent[1].end_s, 7.0);
        assert_eq!(plan.cuts.first().unwrap().seconds, 1.5);
        assert_eq!(plan.cuts.last().unwrap().seconds, 5.0);
        assert_eq!(plan.cuts.last().unwrap().tick % FrameRate::FPS_25.frame_duration().0, 0);
    }

    #[test]
    fn coincident_and_sub_frame_boundaries_are_deduplicated() {
        // 5 ms apart at 24 fps maps both boundaries to one frame: a single cut, both IDs kept.
        let plan = compute(&input(vec![seg("A", 0.0, 1.0), seg("B", 1.005, 2.0)], 2.5, 1000, FrameRate::FPS_24, &[]));
        assert_eq!(plan.cuts.len(), 1);
        assert_eq!(plan.segments.len(), 2);
        assert_eq!(plan.cuts[0].between, vec!["A".to_string(), "B".to_string()]);
        // A zero-length planned range is reported instead of the dialogue disappearing.
        let plan = compute(&input(vec![seg("A", 0.0, 1.0), seg("B", 1.0, 1.005), seg("C", 1.005, 2.0)], 2.0, 1000, FrameRate::FPS_24, &[]));
        assert!(plan.issues.iter().any(|issue| issue.code == "subframe"), "{:?}", plan.issues);
        assert_eq!(plan.segments.len(), 3);
        assert_eq!(plan.segments[1].id, "B");
    }

    #[test]
    fn rational_and_integral_rates_keep_full_coverage() {
        let rates = [
            FrameRate::FPS_24,
            FrameRate::FPS_25,
            FrameRate::FPS_30,
            FrameRate::FPS_23_976,
            FrameRate::FPS_29_97,
            FrameRate::FPS_59_94,
        ];
        for rate in rates {
            let mut segments = Vec::new();
            let mut cursor = 0.0;
            for index in 0..24 {
                let start = cursor + 0.137 * index as f64 % 0.4;
                let end = start + 0.9;
                segments.push(seg(&format!("L{index}"), start, end));
                cursor = end + [0.0, 0.1, 0.3, 1.2][index % 4];
            }
            let plan = compute(&input(segments, cursor + 2.4, 1000, rate, &[]));
            assert_eq!(plan.status, Status::Planned, "{rate:?}: {:?}", plan.issues);
            let frame = rate.frame_duration().0;
            for cut in &plan.cuts {
                assert_eq!(cut.tick % frame, 0, "{rate:?} cut {} is not frame aligned", cut.tick);
            }
            let mut boundaries: Vec<i64> = plan.cuts.iter().map(|cut| cut.tick).collect();
            let sorted = boundaries.clone();
            boundaries.dedup();
            assert_eq!(boundaries, sorted, "{rate:?} has a duplicate boundary");
            // Full coverage: adjacent planned ranges touch, first starts at 0, last ends at the source end.
            let mut pieces: Vec<(i64, i64)> = plan.segments.iter().map(|s| (s.source_start_tick, s.source_end_tick)).collect();
            pieces.extend(plan.independent.iter().map(|r| (r.start_tick, r.end_tick)));
            pieces.sort();
            assert_eq!(pieces[0].0, 0, "{rate:?}");
            for pair in pieces.windows(2) {
                assert_eq!(pair[0].1, pair[1].0, "{rate:?} gap or overlap in planned ranges");
            }
            assert_eq!(pieces.last().unwrap().1, rate.snap_nearest(Tick::from_seconds_f64(cursor + 2.4)).0, "{rate:?}");
        }
    }

    #[test]
    fn two_hundred_segments_stay_exact_and_compact() {
        let mut segments = Vec::new();
        let mut cursor = 0.25;
        for index in 0..200 {
            let start = cursor;
            let end = start + 1.1 + (index % 5) as f64 * 0.05;
            segments.push(seg(&format!("L{index:06}"), start, end));
            cursor = end + [0.0, 0.05, 0.25, 0.9, 1.4][index % 5];
        }
        let plan = compute(&input(segments, cursor + 1.6, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.status, Status::Planned, "{:?}", plan.issues.iter().map(|i| &i.message).collect::<Vec<_>>());
        assert_eq!(plan.segments.len(), 200);
        let mut previous = 0i64;
        for cut in &plan.cuts {
            assert!(cut.tick > previous, "boundaries must increase");
            assert_eq!(cut.tick % FrameRate::FPS_25.frame_duration().0, 0);
            previous = cut.tick;
        }
        let mut pieces: Vec<(i64, i64)> = plan.segments.iter().map(|s| (s.source_start_tick, s.source_end_tick)).collect();
        pieces.extend(plan.independent.iter().map(|r| (r.start_tick, r.end_tick)));
        pieces.sort();
        assert_eq!(pieces[0].0, 0);
        for pair in pieces.windows(2) {
            assert_eq!(pair[0].1, pair[1].0, "planned ranges must stay contiguous");
        }
        assert_eq!(pieces.last().unwrap().1, FrameRate::FPS_25.snap_nearest(Tick::from_seconds_f64(cursor + 1.6)).0);
        // Independent clips fill the coverage too; the plan must not depend on them being empty.
        assert!(plan.independent.len() > 35);
    }

    #[test]
    fn revision_changes_when_timing_or_threshold_changes() {
        let base = input(vec![seg("A", 0.0, 1.0), seg("B", 1.2, 2.2)], 4.0, 1000, FrameRate::FPS_25, &[]);
        let first = compute(&base).revision;
        let moved = input(vec![seg("A", 0.0, 1.0), seg("B", 1.3, 2.2)], 4.0, 1000, FrameRate::FPS_25, &[]);
        assert_ne!(first, compute(&moved).revision);
        let other_threshold = input(vec![seg("A", 0.0, 1.0), seg("B", 1.2, 2.2)], 4.0, 900, FrameRate::FPS_25, &[]);
        assert_ne!(first, compute(&other_threshold).revision);
        assert_eq!(first, compute(&base).revision);
    }

    #[test]
    fn invalid_input_is_reported_instead_of_discarded() {
        let plan = compute(&input(vec![seg("A", 0.1, 2.0), seg("B", 1.5, 3.0)], 5.0, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.status, Status::Invalid);
        assert!(plan.issues.iter().any(|issue| issue.message.contains("overlap")));
        // A turn that starts at or past the source end is genuinely invalid.
        let plan = compute(&input(vec![seg("A", 5.2, 6.0)], 5.0, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.status, Status::Invalid);
        assert!(plan.issues.iter().any(|issue| issue.code == "interval"));
        let plan = compute(&input(vec![seg("A", 5.0, 6.0)], 5.0, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.status, Status::Invalid);
        // A turn that only ends past the source end is clamped, not rejected.
        let plan = compute(&input(vec![seg("A", 0.1, 9.0)], 5.0, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.status, Status::Planned, "{:?}", plan.issues);
        let plan = compute(&input(vec![], 5.0, 1000, FrameRate::FPS_25, &[]));
        assert_eq!(plan.status, Status::Invalid);
    }

    #[test]
    fn a_turn_past_the_source_end_still_cuts_and_leaves_the_fit_to_smart_fit() {
        // The reported boundary case: the last Final Segment ends 44 ms past the native source
        // and its generated WAV is longer than the slot. The plan cuts source frames only, so
        // neither the overshoot nor the long take blocks the plan.
        let plan = compute(&input(
            vec![seg("A", 0.5, 3.0), seg("B", 3.0, 5.044)],
            5.0,
            500,
            FrameRate::FPS_25,
            &[("A", 2.0), ("B", 12.0)],
        ));
        assert_eq!(plan.status, Status::Planned, "{:?}", plan.issues);
        assert_eq!(plan.segments.len(), 2);
        // The Final Segment keeps its own interval, so the plan still matches the Final Segments.
        assert_eq!(plan.segments[1].end_s, 5.044);
        // Its effective source range stops with the source, and no cut lands at or past the end.
        let source_end = FrameRate::FPS_25.snap_nearest(Tick::from_seconds_f64(5.0)).0;
        assert_eq!(plan.segments[1].source_start_tick, FrameRate::FPS_25.snap_nearest(Tick::from_seconds_f64(3.0)).0);
        assert_eq!(plan.segments[1].source_end_tick, source_end);
        assert!(plan.cuts.iter().all(|cut| cut.tick < source_end));
        assert!(plan.independent.iter().all(|range| range.end_tick <= source_end));
        // The take is longer than its slot: only Smart Fit handles that, so it is not planned here.
        assert!(plan.segments[1].deficit_s > 0.0);
    }

    #[test]
    fn plan_round_trips_through_json() {
        let plan = pair(300, 1000);
        let text = serde_json::to_string_pretty(&plan).unwrap();
        let back: MixingPlan = serde_json::from_str(&text).unwrap();
        assert_eq!(back, plan);
    }

    #[test]
    fn plan_file_name_is_project_local() {
        assert!(plan_path("example").ends_with(std::path::Path::new("example").join("mixing_plan.json")));
    }
}
