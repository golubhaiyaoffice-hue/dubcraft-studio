---
type: section
scope: requirements
updated: 2026-12-07
---

# 10 Requirements — traceability from the Master Goal to code

Owns: the *status vocabulary*, the section→module→entry-point map, and the gaps between an approved
requirement and the implementation. Does **not** own requirement text: that is
[DUBFORGE-MASTER-GOAL.md](../../dubforge/DUBFORGE-MASTER-GOAL.md) (v1.5, 120 IDs). Never copy a
requirement here; cite its ID.

## Status vocabulary (used everywhere in this memory)

| Term | Means |
| --- | --- |
| **REQUIRED** | established owner requirement, in force |
| **PLANNED** | agreed direction, no code yet |
| **DEFERRED** | intended later milestone; *not* permission to implement now |
| **OPEN** | owner decision missing; do not resolve by speculation |
| **GUIDANCE** | proposed behavior inferred by the owner, subject to review |
| **IMPLEMENTED** | code exists on the current branch (static reading, not a run) |
| **AGENT-REPORTED TESTED** | an agent report claims a run; not re-run here |
| **NATIVE UI VERIFIED** | a document run of the desktop app showed the behavior, with a screenshot |
| **OWNER ACCEPTED** | the owner explicitly accepted it; the only state that closes a workspace |
| **BLOCKED** | cannot progress without an owner decision or external prerequisite |
| **UNVERIFIED** | nobody has evidence; treat as unknown, never as working |

## Integrity of the goal document

Checked 2026-12-07 against the installed copy: **120 requirement IDs defined, 120 distinct IDs
referenced, no ID referenced without a definition, no duplicate definition.** Counts by prefix:
`PV 6, UX 9, AR 8, HG 7, WF 7, TL 6, PR 11, CA 10, AV 13, SD 9, ED 5, ML 6, VS 5, TS 3, ID 4, QA 11`.
`§17` is the change log (v1.0 → v1.5); `§18` is a **2026-12-01 implementation checkpoint**, history
only, explicitly "not an independent verification".

## Section → code → status

| IDs | Section | Owned by (map card) | Primary evidence | Status |
| --- | --- | --- | --- | --- |
| `PV-01…06` | Product vision | — (product definition) | [01_product](../01_product/CONTEXT.md) | REQUIRED |
| `UX-01…09` | Design / UX | [studio-shell](../../../map/objects/studio/studio-shell.md), [editor-infra](../../../map/objects/platform/editor-infra.md) | `theme.rs`, `dock.rs`, `dock_ui.rs`, each screen module | REQUIRED; per-screen conformity UNVERIFIED |
| `AR-01…08` | Architecture & project integrity | [03_architecture](../03_architecture/CONTEXT.md), [map](../../../map/AGENTS.md) | `crates/{engine,project,edit,media}`, `backend/forge/project.py` | REQUIRED; `AR-05`/`AR-08` hold by construction |
| `HG-01…07` | Home & global utilities | [home-utilities](../../../map/objects/studio/home-utilities.md) | [dubforge.rs:1032](../../../crates/ui-egui/src/dubforge.rs#L1032), `:1265-1353`, `utilities.rs`, [projects](../../../crates/ui-egui/src/dubforge.rs#L1194) | IMPLEMENTED; acceptance none |
| `WF-01…07` | Dubbing workflow & dependencies | [pipeline](../../../map/processes/pipeline.md) | page order `dubforge.rs:29`, handoff chain | IMPLEMENTED; `WF-05` gating UNVERIFIED |
| `TL-01…06` | Shared monitor & timelines | [editor-infra](../../../map/objects/platform/editor-infra.md) | header, Program monitor and review-timeline panel reused (`panels.rs:145-147`) | IMPLEMENTED (static); native unverified |
| `PR-01…11` | Prepare: separation & transcript | [prepare](../../../map/objects/studio/prepare.md) | `prepare.rs`, `prepare_api.py`, `tools/{asr,segment,separation}.py` | IMPLEMENTED; AGENT-REPORTED TESTED |
| `CA-01…10` | Casting | [casting](../../../map/objects/studio/casting.md) | `casting.rs`, `casting/canvas.rs`, `tools/speakers.py` | IMPLEMENTED; AGENT-REPORTED TESTED |
| `AV-01…13` | AI Visual | [ai-visual](../../../map/objects/studio/ai-visual.md) | `visual_ui.rs`, `tools/{ai_visual,ai_explain}.py` | IMPLEMENTED; [offline model inference benchmark](../06_tasks/ai-visual-continuity-benchmark.md); native end-to-end UNVERIFIED |
| `SD-01…09` | Script & Dub | [script-dub](../../../map/objects/studio/script-dub.md) | `workflow_ui.rs`, `production_api.py`, `tools/{narration,tts}.py` | IMPLEMENTED; SD-08 verified in [native import QA](../06_tasks/CONTEXT.md#2026-12-08--sd-08-independent-explanation-import) |
| `ED-01…05` | Edit & Export | [mixing-plan](../../../map/objects/studio/mixing-plan.md), [smart-fit](../../../map/objects/studio/smart-fit.md), [export-render](../../../map/objects/platform/export-render.md) | `mixing_plan.rs`, `smart_fit.rs`, `sequence.rs` | IMPLEMENTED; **N1 native acceptance outstanding** |
| `ML-01…06` | Model framework, storage, runtime | [home-utilities](../../../map/objects/studio/home-utilities.md), `backend/forge/{model_registry,model_runtime,hardware}.py` | Models overlay, `models/`, `runtimes/` | IMPLEMENTED; runtime lifecycle UNVERIFIED |
| `VS-01…05` | Standalone Voice Studio | [script-dub](../../../map/objects/studio/script-dub.md) (Voice Studio section) | `voice_studio.rs`, `backend/forge/voice_studio.py` | IMPLEMENTED (MVP); acceptance none |
| `TS-01…03` | Standalone Transcription Studio | [Transcription Studio](../../../map/objects/studio/transcription-studio.md) | [Alpha evidence](../06_tasks/alpha-stability-2026-12-09.md) | File ASR and phrase-level typing implemented. Physical microphone check pending. |
| `ID-01…04` | Identity & distribution | [09_cleanup](../09_cleanup/CONTEXT.md), `packaging/`, `xtask/` | `scripts/package-dubforge-alpha.ps1`, `packaging/*` | PLANNED; public release **BLOCKED** (`PV-05`) |
| `QA-01…11` | Development & acceptance rules | [07_testing](../07_testing/CONTEXT.md), [06_tasks](../06_tasks/CONTEXT.md) | `cargo xtask ci`, control channel | in force |

## Requirements this memory exists to satisfy

- **`QA-11`** (persistent multi-agent context, owner direction 2026-12-07): root `AGENTS.md` entry,
  progressive context, source-grounded System Map, one canonical Master Goal, separate status/bugs/
  decisions/tasks/evidence/handoff records, stable IDs, honest state classes, validated links and a
  fresh-context Walk Test. This `docs/context/` + `map/` pair is the implementation.
- **`QA-05`** (handoff): commit/build/launch paths, real tests, regressions, remaining limits →
  [06_tasks](../06_tasks/CONTEXT.md#handoff).
- **`QA-09`** (review gate): screenshots + owner acceptance per fix; a fix is not done on a test
  alone.

## Known gaps between requirement and implementation

| Requirement | Gap | Where recorded |
| --- | --- | --- |
| `AR-08`, `HG-02` | no custom project folder at creation, no project rename/delete/archive, projects not relocatable (absolute source path) | [11_storage](../11_storage/CONTEXT.md) |
| `AV-08` | Explanation needs bounded previous-block continuity; approved direction, **design OPEN**, no code | [04_decisions D14](../04_decisions/CONTEXT.md) |
| `ED-02` | four-audio-category direction recorded; current allocation is per-segment gap only | [mixing-plan](../../../map/objects/studio/mixing-plan.md) |
| `TS-01…03` | The Alpha request activated the standalone card and approved file and phrase-level live modes. Detailed history and player refinement remain open. | [02_status](../02_status/CONTEXT.md) |
| `ID-04`, `PV-05` | no independent-install release verification | [09_cleanup](../09_cleanup/CONTEXT.md) |

## Updating this file

When a task moves a requirement, change exactly one row: its status and its evidence link. Never
restate the requirement. If a requirement has no owner in this table, the map is missing a card —
add the card, not a paragraph here.

## Owner direction, 2026-12-08 — storage & portability (pending ratification)

The owner stated a storage direction on 2026-12-08. It is **not** part of the Master Goal yet, so it
gets local ids and must not be cited as an approved `AR`/`HG`/`ED` requirement. `AR-08` already calls
this area "future separately reviewed requirements", which is why none of these is filed as a bug.

| Local id | Direction | Today |
| --- | --- | --- |
| `ST-01` | Keep the existing default project location | works — `<repo>/data/projects`, `FORGE_PROJECTS_ROOT` overrides |
| `ST-02` | Offer a custom project folder when creating a project | missing — `POST /api/projects` has no folder field |
| `ST-03` | Keep project-owned generated artifacts inside the project directory | mostly holds — see the escape table in [11_storage](../11_storage/CONTEXT.md) |
| `ST-04` | Support portable project storage without owner-specific absolute paths | missing — the source path is absolute (`project.json.source.video_path`) |
| `ST-05` | Allow export destinations outside the project | works — final renders go where the user exports; only `exports/qc.json` is project-owned |
| `ST-06` | Never delete external source media, shared models, runtimes or global voice profiles when deleting a project | nothing can be deleted today, so the guarantee must be built *with* delete, not assumed |

Rules for using them: implement nothing from this table without an owner task; when the owner folds
them into the goal, replace the local ids with the real ones and delete this section rather than
keeping a second vocabulary. Nothing here may contradict `AR-03` (one coherent project folder),
`AR-06` (portable, configurable, Unicode) or `VS-01`/`VS-04` (Voice Studio is project-independent).
