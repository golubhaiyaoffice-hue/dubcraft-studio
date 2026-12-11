---
type: process
scope: studio
title: Continue to Edit
updated: 2026-12-07
summary: Fresh Edit sequence, source layers, take placement, plan application.
---

# Continue to Edit

## Is

Trigger: **Continue to Edit** on Script & Dub (`studio.takes.handoff`,
[workflow_ui.rs](../../crates/ui-egui/src/dubforge/workflow_ui.rs) ~1029) →
`fresh_working_edit` → `sequence::fresh_edit`
([sequence.rs:401](../../crates/ui-egui/src/dubforge/sequence.rs#L401)). Decision D8: every
handoff creates a **new** `Edit NN` sequence and archives the previous one; nothing is mutated
in place.

1. **Create sequence.** `fresh_edit` mints `Edit NN` (owner project shows Edit 01…Edit 05) and
   detaches retired takes (`detach_retired` :445). Check: new sequence active, old one archived.
2. **Init foundation.** `edit_foundation::init` (:24) identifies source item, classifies existing
   clips (Picture/Original), detects stems. Check: no "could not be identified safely" error.
3. **Place takes.** `sync_edit_takes` (:496) places one clip per take at source-time starts;
   snapshot WAVs land in `work/filmcraft-takes/<line>/<sha>.wav`. Check: dialogue clip count =
   take count (see Q1 — `placed_dialogue` tombstone at :522).
4. **Apply plan.** `mixing_plan::apply(..., reapply=false)` (:779) razors the source and allocates
   gaps. Check: `mixing-plan-<edit>.json` has `"status": "Applied"`; no interval error (B1).
5. **Switch.** `switch_to(app, "Edit", Some(edit))`. Check: Edit page visible, timeline populated.

## Failure paths

| Symptom | Likely step | Card |
| --- | --- | --- |
| `Final Segment … out-of-range` | 4 | [mixing-plan](../objects/studio/mixing-plan.md), [05_bugs B1](../../docs/context/05_bugs/CONTEXT.md) |
| Takes present in backend, absent in Edit | 3 | [edit-sequence](../objects/studio/edit-sequence.md) (Q1) |
| Old Edit kept being edited | 1 | `fresh_edit` counting |
| Source layers doubled/missing | 2 | `edit_foundation` |

## Related objects

[edit-sequence](../objects/studio/edit-sequence.md), [mixing-plan](../objects/studio/mixing-plan.md),
[script-dub](../objects/studio/script-dub.md), [plan-persistence](plan-persistence.md)
