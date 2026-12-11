---
type: section
scope: status
updated: 2026-12-11
---

# 02 Status — implemented, tested, accepted, unverified

Owns: the current state of each workspace. Does not own: requirement text
([Master Goal](../../dubforge/DUBFORGE-MASTER-GOAL.md)) or defect detail
([05_bugs](../05_bugs/CONTEXT.md)).

Vocabulary (defined in [10_requirements](../10_requirements/CONTEXT.md)): REQUIRED, PLANNED,
DEFERRED, OPEN, IMPLEMENTED, AGENT-REPORTED TESTED, NATIVE UI VERIFIED, OWNER ACCEPTED, BLOCKED,
UNVERIFIED. Implemented ≠ tested ≠ accepted. **No owner acceptance after 2026-12-01 is on record
anywhere in this repository** — the Master Goal `§18` acceptance column is the last word we have.

## Workspaces

| Workspace | Requirement | Implementation | Verification | Acceptance |
| --- | --- | --- | --- | --- |
| Prepare (separation, transcript, Final Segments) | `PR-*` | IMPLEMENTED | AGENT-REPORTED TESTED (commits `88b808a`, `11e3d5b`, `e41d26c`); not re-run this session | accepted *before* 2026-12-01 per `§18` |
| Casting (speakers → voices, canvas) | `CA-*` | IMPLEMENTED | AGENT-REPORTED TESTED (`fd9b6ea`, `109389c`) | accepted *before* 2026-12-01 |
| AI Visual (Dubbing + Explanation) | `AV-*` | IMPLEMENTED (frontend + backend) | [Offline AV-08 inference benchmark](../06_tasks/ai-visual-continuity-benchmark.md), both installed adapters; native end-to-end unverified | `§18`: "final visual acceptance pending" |
| Script & Dub (script, TTS, takes) | `SD-*` | IMPLEMENTED | AGENT-REPORTED TESTED (tasks 011–011.3, 016.0 cloud TTS) | **not accepted** |
| Edit (handoff, Mixing Plan, Smart Fit) | `ED-*`, `SD-06` | IMPLEMENTED | Mixing Plan unit tests: 15 passed (2026-12-07). [Alpha native QA](../06_tasks/alpha-stability-2026-12-09.md) saved Edit 02 with a real Libra take and preserved a manually renamed clip after script replacement. Smart Fit was outside that run. | **not accepted** (`§18` says DEFERRED; later code does not create acceptance) |
| Export / render | `ED-05` | FilmCraft native export pipeline exists | Implemented/tested as FilmCraft; DubCraft end-to-end export not re-verified | not accepted |
| Voice Studio (standalone) | `VS-*` | IMPLEMENTED (MVP) | AGENT-REPORTED TESTED only | not accepted |
| Transcription Studio (standalone) | `TS-01…03` | Themed native file and live workspaces, SenseVoice and MOSS | Native Hindi MOSS and Chinese SenseVoice, edited exports, two-chunk MOSS replay | Physical microphone and owner acceptance pending. [Verification](../06_tasks/transcription-studio-repair-2026-12-09.md) |
| Home, Projects, Settings, Jobs, Models, Voice Library | `HG-*`, part of `ML-*` | IMPLEMENTED as overlays ([dubforge.rs:1032](../../../crates/ui-egui/src/dubforge.rs#L1032), `:1265-1353`) | AGENT-REPORTED only | not accepted |
| Shared monitor / review timeline reuse | `TL-*` | IMPLEMENTED — header, Program monitor and review-timeline panel are the shared ones (`panels.rs:145-147`); studio draws only the dialogue lanes inside the shared panel | static inspection 2026-12-08; **no native run** | n/a (was B6, withdrawn) |
| Project storage & artifact lifecycle | `AR-03`, `AR-06`, `AR-08`, `HG-02` | layout IMPLEMENTED and verified on disk; **custom project folder, project rename/delete and relocatable projects are missing** | static inspection + read-only listing of one project, 2026-12-08 ([11_storage](../11_storage/CONTEXT.md)) | n/a |
| Public release | `PV-05`, `ID-04` | not started | none | **BLOCKED** — requires independent Windows install verification |

## Verification ledger — what actually ran

| Date | Command / action | Result |
| --- | --- | --- |
| 2026-12-07 | `cargo test -p filmcraft-ui-egui mixing_plan` | 15 passed |
| 2026-12-07 | `cargo build -p filmcraft` | finished; `target/debug/DubCraft.exe` republished (88 613 888 B, sha256 `c60bbab8…ec8`) |
| 2026-12-07 | `links.py` over `docs/context` and `map` | 0 broken links |
| 2026-12-07 | repository/documentation audit | this memory; no native UI scenario executed |
| 2026-12-08 | pre-release cleanup: reference scan, archive move, `git status`, both `links.py` gates | 7 277 files archived outside the repo, 1 704 MB released, 0 tracked or owner files touched; links 169/0 and 226/0 |
| 2026-12-08 | storage/lifecycle source inspection + read-only `data/projects/<qa-project>` listing | layout, ownership and AutoSave/recovery paths established; **no native UI scenario, no build** |
| 2026-12-08 | [Offline AV-08 model benchmark](../06_tasks/ai-visual-continuity-benchmark.md) | 18 final requests, 12 scored outputs; A most reliable on the tested sequence |
| 2026-12-08 | Native Explanation script import and single-line Libra generation | Exact 165-segment attachment imported on a disposable copy with 12/60 analyzed blocks. Zero-analysis and missing-ID import verified through the same backend. |
| 2026-12-09 | [Owner QA and release audit](../06_tasks/qa-audit-2026-12-09.md) — static reads across UI/backend, one disposable native session, process and log inspection | 7 confirmed bugs (B12–B18: backend lock-out, block-scoped ZIP frames, top-bar overpaint, branding, VRAM label, hardcoded path, Home palette), 4 missing features (transcript copy/export, per-segment delete, model registration, narration preflight), 14 PASS verdicts; **no code changed, no build, no inference, no download, nothing deleted** |
| 2026-12-09 | Native launch of `target/debug/DubCraft.exe` (own instance, closed after) | **Backend did not start** — orphaned backend PID 12624 held `data/backend.lock` (B12). Home, project view and the 1424/1084/904 px bars captured under `qa/audit-2026-12-09-native/` |

The offline AV-08 benchmark verifies model/runtime inference only. Per `QA-04`, source inspection, API tests, synthetic native
interaction, real pointer tests, screenshots and real model inference are different evidence classes —
state which one you used.

## Deliberately unverified

- Native AI Visual end-to-end workflow (both modes), and any production implementation or acceptance of Explanation continuity (`AV-08`).
- Voice Studio rewrite end-to-end; cloud TTS (Task 016.0) rounding.
- Smart Fit behavior since Task 013.3.
- Take placement on a fresh Edit sequence ([Q1](../05_bugs/CONTEXT.md)).
- Review-lane deletion risk ([Q2](../05_bugs/CONTEXT.md)).

## Where the numbers come from

`§18` of the Master Goal is an owner-supplied **2026-12-01** record of *agent reports*, explicitly
"not an independent verification". It is quoted as history; it is not current status. Every row
above marked IMPLEMENTED rests on reading the code, not on that table.

## Alpha stability pass

See the [implementation and verification record](../06_tasks/alpha-stability-2026-12-09.md) for the backend, shell, evidence, script and model-folder changes.
