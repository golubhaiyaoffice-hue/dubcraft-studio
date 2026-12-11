---
type: object
scope: studio
title: Mixing Plan
cites: [crates/ui-egui/src/dubforge/mixing_plan.rs, crates/ui-egui/src/dubforge/production.rs]
updated: 2026-12-07
summary: Source cutting and gap allocation; never fitting. The boundary fix lives here.
status_verified: 2026-12-07
---

# Mixing Plan

## Is

"the shared cutting pipeline for Dubbing and AI Explanation" ([mixing_plan.rs:1](../../../crates/ui-egui/src/dubforge/mixing_plan.rs#L1)).
56 KB, one module. It reads Final Segments + takes, decides where to cut the source picture and how
much breathing room each line gets, and persists a plan JSON that
[edit-sequence](edit-sequence.md) razors from. Decision D7: **cutting only — never fitting.**

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| `Final Segment … has an invalid or out-of-range interval.` | validity predicate in `compute` [mixing_plan.rs:466](../../../crates/ui-egui/src/dubforge/mixing_plan.rs#L466) — see [05_bugs B1](../../../docs/context/05_bugs/CONTEXT.md) |
| Cuts in the wrong places / too much or too little air | `allocate` :357, gap setting `GAP_MAX_MS`, estimate at :337 |
| Plan status wrong (`Planned`/`Applied`/`Invalid`…) | `apply` :779, status rendering :147 |
| Plan file not written / not found on reopen | `write_plan` :182, `sequence_plan_path` :197, `fingerprint` :445 |
| "Apply Cuts" button / automation id | `production.rs` `studio.edit.cut.apply` (~1142) |
| Source layers restored / obstacle detection | `restored_source_layers` :670, `obstacle` :712, `picture_in_sync` :738 |
| Applying cuts to the timeline | `apply_cuts` :797, `applied_record` :913 |

## If you change this…

| You touch | Also move |
| --- | --- |
| Segment validity rules | `input.length` source (native source duration), tests `invalid_input_is_reported_instead_of_discarded`, `a_turn_past_the_source_end_…` |
| `PlanSegment.end_s` semantics | `matches_segments()` must keep matching stored segments — the fix preserves original ends and clamps only the *effective cut range* |
| `source_end_tick` / boundaries | `boundaries.retain(|tick| *tick < end_of_source)` — razors at/beyond the end are forbidden; `edit_foundation::razors` |
| Plan JSON schema | [plan-persistence](../../processes/plan-persistence.md); persisted under the project |
| `read_inputs` (:235) signature | `read_inputs` callers are `apply` itself ([:798](../../../crates/ui-egui/src/dubforge/mixing_plan.rs#L798)) and `smart_fit.rs:124`; `apply` callers are `production.rs:1144` and `sequence.rs:439` (`fresh_edit`) |

## Persisted shape

- `mixing-plan-<sequence>.json` beside the project data: `status`, `segments[]` (with original
  `end_s`), `cuts[]`, `revision`, fingerprint of (segments, length, rate, gap).
- The tail clamp is explicit: `let trail = length - segments[last].end.min(length);` — the last
  segment's *effective* end stops at the source end; its stored end does not change.

## Notes

- 15 unit tests pass (`cargo test -p filmcraft-ui-egui mixing_plan`, 2026-12-07). Runtime behavior
  is **Unverified** — see the acceptance scenario in
  [06_tasks](../../../docs/context/06_tasks/CONTEXT.md).
- A too-long take is not this module's problem. It cuts by source ranges; [smart-fit](smart-fit.md)
  absorbs duration differences. Do not add fitting here (task correction, owner).

## Surfaces

Native UI + a persisted plan under the project; unit tests in the same file. Owns the cut decisions and the gap allocation.

## See

[mixing_plan.rs](../../../crates/ui-egui/src/dubforge/mixing_plan.rs) (`compute` :466, `allocate` :357, `apply` :779, `write_plan` :182). Requirement IDs: `ED-02`, `ED-03`.

## If you change this — does not hit

Smart Fit's retiming (the plan leaves the gap; fit fills it), take generation, or the transcript.
