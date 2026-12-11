---
type: object
scope: studio
title: AI Visual
cites: [crates/ui-egui/src/dubforge/visual_ui.rs, crates/ui-egui/src/dubforge/visual_ui/prompts.rs, crates/ui-egui/src/dubforge/evidence_ui.rs, backend/forge/tools/ai_visual.py, backend/forge/tools/ai_explain.py, backend/forge/tools/visual_evidence.py]
updated: 2026-12-07
summary: Dubbing/Explanation analysis, planned blocks, narration contract, evidence.
status_verified: 2026-12-07
---

# AI Visual

## Is

The screen that watches the film with the model and plans what will be said. Two modes selected by
one toggle ([visual_ui.rs:279](../../../crates/ui-egui/src/dubforge/visual_ui.rs#L279)): **Dubbing**
(analysis → blocks to dub) and **Explanation** (analysis → narration script). Native `visual_ui.rs`
(44 KB) + `visual_ui/prompts.rs` (9 KB) + `evidence_ui.rs` (9 KB). Service `tools/ai_visual.py`
(59 KB), `ai_explain.py` (53 KB), `visual_evidence.py` (26 KB), `scene_analysis.py`.

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| Mode toggle, Dubbing vs Explanation | `visual_ui.rs:279`; `ai_visual_mode` in project JSON; event poller readiness check in `dubforge.rs` (:849) |
| Analysis quality / blocks / timestamps | `tools/ai_visual.py`, `scene_analysis.py` |
| Narration script generation | `tools/ai_explain.py`; contract export at `visual_ui.rs:148` |
| Prompts | `visual_ui/prompts.rs` (native-side), prompt building in `ai_visual.py` |
| Evidence timeline, screenshots-to-model | `evidence_ui.rs`, `tools/visual_evidence.py` |
| Reset of results | `visual_ui.rs:805` (mode-specific confirm) |

## If you change this…

| You touch | Also move |
| --- | --- |
| `ai_visual_mode` values | Script & Dub generation (`workflow_ui.rs`), [mixing-plan](mixing-plan.md) (both modes share it), readiness gate in `dubforge.rs` |
| Planned-block / narration shape | `dubbing_workflow.py`, `narration.py`, script exchange in `tools/script.py` + `dubbing_exchange.py` |
| Evidence capture format | `visual_evidence.py` pairing with `evidence_ui.rs` |

## Persisted shape

- Analysis results and narration under `data/projects/<slug>/work/`; Explanation exports land in the
  project's Explanation exports folder (`visual_ui.rs:148`).
- The approved constraints for this screen are
  [AI-VISUAL-APPROVED-ARCHITECTURE.md](../../../docs/dubforge/AI-VISUAL-APPROVED-ARCHITECTURE.md) —
  read before redesigning anything here.

## Notes

- A real model inference run is **Unverified** since Task 010
  ([02_status](../../../docs/context/02_status/CONTEXT.md)). Do not claim AI Visual works from a
  report; run one.
- "A copy is saved in the project's Explanation exports" — the explanation *mode* and explanation
  *exports* are the same feature from two directions; confusing them caused wrong-path edits before.

## Surfaces

Native UI (`visual_ui.rs`, `visual_ui/prompts.rs`); service routes in `production_api.py`; per-block status persisted with the project. Writes blocks and ranges, never audio.

## See

[visual_ui.rs](../../../crates/ui-egui/src/dubforge/visual_ui.rs), `backend/forge/tools/{ai_visual,ai_explain,visual_evidence}.py`. Requirement IDs: `AV-01…13`.

## If you change this — does not hit

Script & Dub takes, the Mixing Plan, or the Edit sequence.

The [Evidence ZIP exporter](../../../backend/forge/tools/visual_evidence.py) samples the complete original source independently of planning. The export keeps original analysis blocks and transcript references. Current, partial or absent analysis must not block source contact sheets.
