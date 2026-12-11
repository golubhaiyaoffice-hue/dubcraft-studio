---
type: process
scope: studio
title: Plan persistence
updated: 2026-12-07
summary: The Mixing Plan JSON is written per sequence and re-read on reopen; fingerprint guards staleness.
---

# Plan persistence

## Is

How a computed plan survives closing the app, and how the app knows it is stale.

1. **Write.** `write_plan` ([mixing_plan.rs:182](../../crates/ui-egui/src/dubforge/mixing_plan.rs#L182))
   writes `mixing-plan-<sequence>.json` under the project slug directory
   (`sequence_plan_path` :197). Check: file exists after Apply Cuts.
2. **Fingerprint.** `fingerprint` (:445) hashes (segments, length, frame rate, gap) so a reopened
   plan can be compared with fresh inputs. Check: unchanged inputs → same fingerprint.
3. **Re-read.** On reopen, `read_inputs` (:235) rebuilds inputs from Final Segments + takes and
   `matches_segments` decides whether the stored plan still describes them. Stored `end_s` values
   are the **original** segment ends (the B1 clamp affects only the effective cut range). Check:
   reopening an applied project shows Applied, not Planned.
4. **Re-apply.** `apply(..., reapply=true)` re-razors from the stored plan. Check: cuts reappear
   identically; no duplicated clips.

## Failure paths

| Symptom | Likely cause |
| --- | --- |
| Plan lost on reopen | wrote to a different slug dir (`sequence_plan_path`) |
| Plan shows Planned after success | fingerprint mismatch (gap/rate changed, or segments edited) |
| Plan invalid after a take regeneration | `matches_segments` correctly rejecting — recompute, don't patch the JSON |

## Related objects

[mixing-plan](../objects/studio/mixing-plan.md), [continue-to-edit](continue-to-edit.md)
