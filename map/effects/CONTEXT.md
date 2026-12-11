---
type: contract
scope: studio system map
updated: 2026-12-07
---

# Effects — what a change breaks

Derived from the object cards' "If you change this…" tables. Regenerate by reading the cards;
never hand-edit a fact in two places — fix the card, and this file follows.

## Highest-blast-radius surfaces

| Surface | Blast radius |
| --- | --- |
| `Final Segments` shape (`lines[]` id/start/end, seconds) | [prepare](../objects/studio/prepare.md), [mixing-plan](../objects/studio/mixing-plan.md) `read_inputs`, [smart-fit](../objects/studio/smart-fit.md), `dubbed_edit.rs`, script exchange |
| `DubbedEdit` persisted fields | [edit-sequence](../objects/studio/edit-sequence.md), `crates/project`, plan persistence |
| Plan JSON schema (`status`, `segments[]`, `cuts[]`, fingerprint) | [mixing-plan](../objects/studio/mixing-plan.md), [plan-persistence](../processes/plan-persistence.md), reopen path |
| Take record shape (`takes[]`, `retired[]`) | [script-dub](../objects/studio/script-dub.md), `sync_edit_takes`, event poller |
| `ai_visual_mode` values | [ai-visual](../objects/studio/ai-visual.md), [script-dub](../objects/studio/script-dub.md), readiness gate in `dubforge.rs` |
| `PAGES` / page labels | all `switch()` call sites, automation ids `studio.<Page>`, QA harnesses |
| Backend route shapes | `service.rs` callers, `backend/tests/openapi_snapshot.json` gate |
| Tick/timebase (D10) | everything timing-shaped: razors, fit, export |
| Model/engine ids | [utilities](../objects/studio/utilities.md), engine pickers, `capabilities.py` |
| Overlay names / global buttons (`HG-*`) | [home-utilities](../objects/studio/home-utilities.md), automation ids `studio.<label>`, `studio.jobs.*`, `studio.models.*` |
| `panels/`, `dock*`, `control.rs` | [editor-infra](../objects/platform/editor-infra.md), every screen and every QA harness |
| `.fcproj` sequence handed to export | [edit-sequence](../objects/studio/edit-sequence.md) → [export-render](../objects/platform/export-render.md), golden tests |

| Writing, deleting or pruning a file in the project folder | [project-storage](../objects/studio/project-storage.md); [11_storage](../../docs/context/11_storage/CONTEXT.md) for the ownership class — never delete external media, `models/`, `runtimes/` or the voice library |
| AutoSave, recovery journal, save/save-as | [project-storage](../objects/studio/project-storage.md) → `crates/engine/src/autosave.rs`, `crates/format/src/autosave.rs` |

## Rule

If your change touches a row above, open the owning card first and run its named check. If the
change is *outside* every row, it is probably in the wrong layer — stop and say why it belongs there.
