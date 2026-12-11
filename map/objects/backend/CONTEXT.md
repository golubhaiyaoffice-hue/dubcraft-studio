---
type: contract
scope: backend
updated: 2026-12-07
---

# Backend cluster — how this folder is read

One job: the Python service in `backend/forge/` — everything that needs Python, workers, or pip
(model runtimes, ASR/TTS, analysis). It owns project text/metadata/takes; it never touches the
timeline (decision D4). Launched by `scripts/backend.py`; reached only over loopback HTTP from
`dubforge/service.rs`.

## Modules that matter

| Area | Files |
| --- | --- |
| HTTP surface | `prepare_api.py` (44 KB), `production_api.py` (37 KB, `register` at :244), `system_api.py` (26 KB), `voice_studio_api.py` |
| Prepare tools | `tools/{separation,asr,segment,source_pauses,smart_chunk,speakers}.py` — see [prepare](../studio/prepare.md) |
| Generation | `tools/{tts,tts_engines,tts_config,cloud_tts,dubbing_workflow,narration}.py` — see [script-dub](../studio/script-dub.md) |
| AI Visual | `tools/{ai_visual,ai_explain,visual_evidence,scene_analysis,vision_models}.py` — see [ai-visual](../studio/ai-visual.md) |
| Models/hardware | `model_registry.py`, `model_runtime.py`, `fish_runtime.py`, `hardware.py`, `capabilities.py` — see [utilities](../studio/utilities.md) |
| Jobs/history | `job_control.py`, `job_history.py`, `prepare_history.py`, `events.py` |

## Cards

| Card | Owns |
| --- | --- |
| [api-and-runtime](api-and-runtime.md) | HTTP routes, jobs, model registry/runtime, capability gating |

## Do not

- Do not change a route shape without regenerating `backend/tests/openapi_snapshot.json`
  ([07_testing](../../../docs/context/07_testing/CONTEXT.md)).
- Do not write into the owner project from a test; use a copy under `target/qa/` or a fixture.
- Do not treat `tools/` modules as importable by Rust; the boundary is HTTP + JSON only.
