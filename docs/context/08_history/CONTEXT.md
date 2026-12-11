---
type: section
scope: history
updated: 2026-12-07
---

# 08 History — what each task delivered

Owns: the dated trail, so a behavior can be traced to the task that created it. A row is a record
of what a report *claimed at that time*; today's truth is [02_status](../02_status/CONTEXT.md).
Does not own: plans ([06_tasks](../06_tasks/CONTEXT.md)).

| Task | Subject | Report | Notes that matter later |
| --- | --- | --- | --- |
| 004–009 | Native workspace shell, Prepare, Casting, AI Visual, Script & Dub, Edit + export | [IMPLEMENTATION-STATUS.md](../../dubforge/IMPLEMENTATION-STATUS.md), `qa/*/` | The milestone list; written before Mixing Plan and Smart Fit existed |
| 010 | Native AI visual report | [task-010-native-ai-visual-report.md](../../dubforge/task-010-native-ai-visual-report.md), [task-010-2-ai-visual-refinement.md](../../dubforge/task-010-2-ai-visual-refinement.md) | Approval architecture: [AI-VISUAL-APPROVED-ARCHITECTURE.md](../../dubforge/AI-VISUAL-APPROVED-ARCHITECTURE.md) |
| 011 | Script & Dub | [task-011-script-and-dub.md](../../dubforge/task-011-script-and-dub.md), [-2](../../dubforge/task-011-2-script-and-dub-refinement.md), [-3 Libra TTS](../../dubforge/task-011-3-libra-tts.md) | `HEAD` (`9f3094e`) is task 011.3 — everything after it is uncommitted |
| 012 | Resource monitor, takes, native pipeline proof | [task-014-2-resource-monitor-and-takes.md](../../dubforge/task-014-2-resource-monitor-and-takes.md), [NATIVE-PIPELINE-VERIFICATION.md](../../dubforge/NATIVE-PIPELINE-VERIFICATION.md) | Where `resources.rs` and the take controls came from |
| 013 | Smart Fit | [task-013-3-smart-fit-report.md](../../dubforge/task-013-3-smart-fit-report.md) | Retime into slots, pitch correction; `smart_fit::calculate/apply` |
| 015 | Native sequence lifecycle + audit of "done" claims | [task-015-1-native-sequence-lifecycle.md](../../dubforge/task-015-1-native-sequence-lifecycle.md), `handover/` | Fresh `Edit NN` per handoff; audits found receipts not reconciled and a `&[]` review sync |
| 016.0 | Cloud TTS | [task-0160-cloud-tts-report.md](../../dubforge/task-0160-cloud-tts-report.md) | Also the first report to record that the Master Goal copy is missing |
| 016.1 | Launch fixes | [task-0161-launch-fixes.md](../../dubforge/task-0161-launch-fixes.md) | Repeats the missing Master Goal |
| 016.2 | Mixing Plan boundary fix | this memory | Last-segment overshoot; see [05_bugs B1](../05_bugs/CONTEXT.md) |

## Corrections to older reports

Append here instead of editing a dated report.

- **Task 015's "receipts not reconciled / clips not placed"** — not established. `init` rebuilds
  `placed_dialogue` from clips present in the sequence, so `placed_dialogue: 78` may simply mean all
  78 lines were placed. Open question [Q1](../05_bugs/CONTEXT.md#unverified-questions-settle-before-you-fix-them).
- **Task 015's "`switch()` passes `&[]` to `sync_raw_review`"** — the call site moved to the event
  poller ([dubforge.rs:852](../../../crates/ui-egui/src/dubforge.rs#L852)) and navigation now goes
  through `switch()` for every page ([dubforge.rs:992](../../../crates/ui-egui/src/dubforge.rs#L992)).
  The lane-deletion risk remains, but the original description is stale: see
  [Q2](../05_bugs/CONTEXT.md#unverified-questions-settle-before-you-fix-them).

| ICM-AUDIT-2 (2026-12-07) | Independent verification of the ICM reconstruction; Master Goal v1.3 restored; identity → DubCraft Studio | [ICM-INDEPENDENT-VERIFICATION-REPORT.md](../ICM-INDEPENDENT-VERIFICATION-REPORT.md) | `TL-01` was never implemented despite the map implying reuse; Edit has no owner acceptance; 120 IDs verified intact |
| CLEANUP-1 (2026-12-08) | Pre-release cleanup: 7 277 files (2 714.6 MB logical, 1 704 MB on disk) archived outside the repo; `.gitignore` ignores per-task capture folders | [09_cleanup](../09_cleanup/CONTEXT.md) + archive `D:/DubCraft-Archive-2026-12-08/MANIFEST.md` | nothing deleted; `data/projects/` was already absent at 16:27 that day, before the pass — **the owner confirmed on 2026-12-09 that they deleted those completed projects themselves**, so the absence is expected state and that investigation is closed; three `pre-*.exe` rollback points kept on purpose |
| STORAGE-1 (2026-12-08) | Project storage, artifact ownership and AutoSave/recovery traced to source; [11_storage](../11_storage/CONTEXT.md) added, [project-storage](../../../map/objects/studio/project-storage.md) card added | this section | **B6 withdrawn** — `TL-01` reuse is real (`panels.rs:145-147`); no project delete/rename exists (HG-02 gap); custom project folder is a missing feature under `AR-08`, not a bug |

## How to add a task

One row: id, subject, report path, and the one fact a future agent would otherwise rediscover by
accident. If the report is missing, say so in the row — a task with no report is itself a finding.
