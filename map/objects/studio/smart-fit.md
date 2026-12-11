---
type: object
scope: studio
title: Smart Fit
cites: [crates/ui-egui/src/dubforge/smart_fit.rs, crates/ui-egui/src/dubforge/production.rs]
updated: 2026-12-07
summary: Retimes generated takes into their allocated slots; pitch correction.
status_verified: 2026-12-07
---

# Smart Fit

## Is

After [mixing-plan](mixing-plan.md) has cut the source, Smart Fit makes each generated take fit its
slot: it measures the take, computes an effective duration (retime within pitch limits, else trim),
and rewrites clip timing. `smart_fit.rs` (20 KB), `pub(crate) mod smart_fit` in
[dubforge.rs:5](../../../crates/ui-egui/src/dubforge.rs#L5). Report: task 013.3.

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| "Calculate" / "Apply Fit" buttons, automation ids | `production.rs` `studio.edit.fit.calculate` (~1203), `studio.edit.fit.apply` (~1205), `studio.review.fit` (~374) |
| Fit math: short/long takes, thresholds | `durations` [smart_fit.rs:60](../../../crates/ui-egui/src/dubforge/smart_fit.rs#L60); `valid()` :25 |
| A take that was hand-edited getting retimed | `pristine_take` :97 — only pristine takes are auto-fit |
| Markers disagreeing after fit | `check_markers` :102 |
| Clip timing actually rewritten | `retime` :280 |
| Pitch correction on/off | `correct_pitch` :331, `correct_selection` :357 |
| Entry points | `calculate` :117, `apply` :293 |

## If you change this…

| You touch | Also move |
| --- | --- |
| `durations`/thresholds semantics | the PlanSegment `deficit_s` produced by [mixing-plan](mixing-plan.md) (`allocate`); a take that overruns the *source* end must still fit — see B1 |
| `Fit` / `AppliedFit` shape | `edit_foundation::snapshot` consumers, marker checks |
| Retime bounds | `crates/edit` retime primitives; export must still render (pitch/retime flags on clips) |

## Persisted shape

- Fit results are applied through engine commands (undoable) and recorded against the plan;
  re-running Calculate must be idempotent for pristine takes.

## Notes

- State: Implemented, **Unverified since Task 013.3**
  ([02_status](../../../docs/context/02_status/CONTEXT.md),
  [task-013-3-smart-fit-report.md](../../../docs/dubforge/task-013-3-smart-fit-report.md)).
- The owner correction stands: a **small boundary fix, not a Smart Fit rewrite**. If a symptom
  looks like it needs new fit logic, first prove with `pristine_take`/`durations` where it diverges.

## Surfaces

Native UI + service (`tools/speech_recipe.py`); writes pitch/speed on placed clips. Owns retiming only.

## See

[smart_fit.rs](../../../crates/ui-egui/src/dubforge/smart_fit.rs) (`calculate` :117, `apply` :293). Requirement IDs: `ED-04`, `SD-06`.

## If you change this — does not hit

the cut decisions in `mixing_plan.rs` (never move a cut from here) or the source media.
