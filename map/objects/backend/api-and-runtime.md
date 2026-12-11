---
type: object
scope: backend
title: Backend service — routes, jobs, model runtime
universe: live
status: verified
status_date: 2026-12-07
cites: [backend/forge/cli.py, backend/forge/prepare_api.py, backend/forge/production_api.py, backend/forge/system_api.py, backend/forge/voice_studio_api.py, backend/forge/job_control.py, backend/forge/model_runtime.py, backend/tests/openapi_snapshot.json]
updated: 2026-12-07
summary: The Python service's HTTP surface, job layer and model lifecycle, as seen from the UI.
---

# Backend service — `backend/forge/` (24 modules, 30 tools)

## Is

The repo-local Python service that does the work the Rust UI will not: separation, ASR, speaker
detection, LLM/VLM analysis, TTS, cloud TTS, model install and runtime hosting. The UI is a client;
it never imports Python and never spawns models itself.

## Why this shape

`AR-04` requires a loopback HTTP service launched on demand by `scripts/backend.py`, so heavy AI work
is isolated from the GPU/UI process, restartable, and testable without a window. Gating by an OpenAPI
snapshot (`backend/tests/openapi_snapshot.json`) is what keeps UI and service from drifting apart
silently.

## Shape

| Layer | Files |
| --- | --- |
| Entry / process | `cli.py`, `capabilities.py` (machine + model capability report), `paths.py`, `errors.py` |
| HTTP surfaces | `prepare_api.py` (44 KB), `production_api.py` (37 KB, `register` at [:244](../../../backend/forge/production_api.py#L244)), `system_api.py` (26 KB), `voice_studio_api.py`, `project.py`, `manifest.py` |
| Jobs | `job_control.py` (11 KB), `job_history.py`, `events.py` |
| Models | `model_registry.py` (24 KB), `model_runtime.py` (25 KB), `hardware.py` (11 KB), `fish_runtime.py` (20 KB) |
| Voice storage | `voice_studio.py` (29 KB), `tools/voice_library.py`, `tools/voice_assignments.py` |
| IO safety | `atomicio.py`, `hashing.py` |
| Tools (30) | `ai_visual.py` 59 KB, `ai_explain.py` 53 KB, `tts.py` 46 KB, `tts_engines.py` 44 KB, `dubbing_workflow.py` 41 KB, `asr.py` 32 KB, `cloud_tts.py` 31 KB, `speakers.py` 31 KB, `visual_evidence.py` 26 KB, `narration.py` 25 KB, `script.py`, `smart_chunk.py`, `separation.py`, `scene_analysis.py`, `audio_qc.py`, `speech_recipe.py`, … |
| Tests | `backend/tests/*.py` (11 files) + OpenAPI snapshot gate |

## Connected to

- Owns: HTTP routes, job records, model install/runtime, all AI inference.
- Owned by: [studio-shell](../studio/studio-shell.md) via `service.rs`; started by `scripts/backend.py`.
- Joins: [prepare](../studio/prepare.md), [casting](../studio/casting.md), [script-dub](../studio/script-dub.md),
  [ai-visual](../studio/ai-visual.md), [home-utilities](../studio/home-utilities.md) (models/jobs).
- Looks-like-but-is-not: `forge` here is **not** RustForge. It is the legacy folder name of the
  DubCraft service and the product name stays as-is for compatibility (`§17 v1.3`).

## If you change this

**Hits:** the OpenAPI snapshot (and therefore the UI's typed client), the capability report that
gates every model dropdown, job records shown in the Jobs overlay, and the tests under
`backend/tests/`.

**Does not hit:** the Rust editor (timeline, export, project format), `cargo xtask ci`'s Rust gates,
or `.fcproj` schema. Adding a route does not by itself change any UI.

## Contract rules

`AR-03`: no silent mock, hard-coded result or fake success — a missing model or runtime is an explicit
error. Long work returns a job and progress; cancellation is a real cancel (`job_control.py`).
`QA-02`: verify with real assets and real models; a mocked route proves nothing about inference.

## Surfaces

UI (HTTP on loopback, token-free but local-only), agents (via the UI), `data/` for downloads and job
history, `models/` and `runtimes/` for weights and interpreters.

## See

[cli.py](../../../backend/forge/cli.py), [model_runtime.py](../../../backend/forge/model_runtime.py),
`backend/tests/openapi_snapshot.json`. Requirement IDs: `AR-03`, `AR-04`, `ML-01…05`, `QA-02`.

## Alpha lifecycle and model discovery

The [host service](../../../crates/ui-egui/src/dubforge/service.rs) launches the [Python sidecar](../../../scripts/backend.py) with private readiness and startup-error files. The sidecar watches the verified parent handle on Windows and keeps the data-root lock until exit. Local adapters and supported native downloads resolve against the same configured model storage. [Transcription Studio](../studio/transcription-studio.md) uses the shared job registry without project-state writes.
