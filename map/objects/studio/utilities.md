---
type: object
scope: studio
title: Utilities (models, resources, evidence)
cites: [crates/ui-egui/src/dubforge/resources.rs, crates/ui-egui/src/dubforge/evidence_ui.rs, crates/ui-egui/src/dubforge/utilities.rs, backend/forge/model_registry.py, backend/forge/model_runtime.py, backend/forge/hardware.py]
updated: 2026-12-07
summary: Model lifecycle, resource monitor, evidence panels, misc utility pages.
status_verified: 2026-12-07
---

# Utilities

## Is

The cross-cutting surfaces that are not one pipeline stage: model download/enablement
(`model_registry.py` 25 KB, `model_runtime.py` 26 KB, `hardware.py` 11 KB), the resource monitor
(`resources.rs` 11 KB), evidence review (`evidence_ui.rs` 9 KB — see also [ai-visual](ai-visual.md)),
and misc utility pages (`utilities.rs` 20 KB). Native entry points register as
`studio.utility.{label}` ([dubforge.rs:1064](../../../crates/ui-egui/src/dubforge.rs#L1064)) and
`studio.models.*` (:1303-1333).

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| Model missing / won't enable / wrong state shown | `backend/forge/model_registry.py`, routes in `system_api.py` (26 KB); native models panel `dubforge.rs` :1303 |
| Runtime load errors, device/GPU choice | `model_runtime.py`, `hardware.py` |
| Resource monitor values (CPU/GPU/RAM) | `resources.rs`; backend collectors behind it |
| Evidence panel display | `evidence_ui.rs` (capture side is [ai-visual](ai-visual.md)) |
| Utility page layout/labels | `utilities.rs`; nav ids `studio.utility.*` |

## If you change this…

| You touch | Also move |
| --- | --- |
| Model ids / catalog shape | `model_registry.py` ↔ native models panel ↔ `backend/tests` expectations |
| Engine catalog (`/api/tts/engines`, `/api/asr/engines`) | [script-dub](script-dub.md) engine pickers; `capabilities.py` |
| Resource sampling | `job_control.py` / `job_history.py` if job-scoped; keep polling off the UI thread |

## Persisted shape

- Model state is service-side; weights live in `models/` (gitignored, 954 MB) and runtimes in
  `runtimes/` (7.4 GB). Never commit them; never read weights as text.

## Notes

- `resources.rs` and the resource/take controls arrived in Task 014.2
  ([task-014-2-resource-monitor-and-takes.md](../../../docs/dubforge/task-014-2-resource-monitor-and-takes.md));
  state **Unverified** end-to-end.

## Surfaces

Native UI + `service.rs`; reads/writes model and runtime state. Owns the in-workspace model/resource panels.

## See

[utilities.rs](../../../crates/ui-egui/src/dubforge/utilities.rs), [service.rs](../../../crates/ui-egui/src/dubforge/service.rs), `backend/forge/{model_registry,model_runtime,hardware}.py`. Requirement IDs: `ML-05`, `HG-03`.

## If you change this — does not hit

any pipeline decision; it reports availability, it does not choose models for a job.
