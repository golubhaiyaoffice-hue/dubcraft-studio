# Model Management, Dependency & Clean-Installation Audit

**Product:** DubCraft Studio (formerly DubForge Studio)
**Repository audited:** local `<local checkout>` (branch `studio`, HEAD `9f3094e`)
**Published repository:** `github.com/golubhaiyaoffice-hue/dubcraft-studio`
**Release inspected:** `v0.1.0-alpha.1` (`DubCraft-Studio-Windows-x64.zip`, 30,438,717 B)
**Date:** 2026-12-12
**Task type:** audit + implementation plan only. No source code was modified, no fix implemented, nothing committed or pushed.

---

## Evidence classes used in this report

Per `QA-04` / `docs/context/07_testing/CONTEXT.md`, evidence is labelled:

| Class | Meaning | Used here |
|---|---|---|
| **Static source** | Code read, not executed | Most findings |
| **Release inspection** | Downloaded and listed the published ZIP; compared its backend to the working tree | Yes |
| **API probe** | Read-only enumeration through the Python modules | Yes (`descriptors()` with the clean default config) |
| **Upstream metadata** | Hugging Face API queried for repo ID, file list, sizes, licence tags | Yes |
| **Native UI run** | The packaged app was launched and clicked | **No** |
| **Clean Windows VM** | A fresh machine without Python/models | **No** |
| **Real model inference** | A model actually generated/transcribed | **No** |

No model weights were downloaded. The 30.4 MB release ZIP was downloaded to `%TEMP%` only for inspection and is not part of the repository.

---

# A. Executive Summary

The owner-reported problem is real, and its root cause is architectural rather than a single broken button.

**DubCraft Studio has a model _catalog_, not a model _manager_.**

1. The Models overlay and `GET /api/models` can enumerate every model family the adapters know, including missing ones, with a status and a reason. That part works.
2. But the catalog is deliberately **read-only**. Every descriptor is emitted with `"install": {"mode": "manual", ...}` ([model_registry.py:93](../../../backend/forge/model_registry.py#L93), `:122`, `:161`, `:191`, `:247`, `:268`). There is **no download route, no install route, no progress, no checksum, no extraction, no registration, no health check, no repair, no uninstall** in the HTTP surface. The pinned OpenAPI snapshot contains no `/api/models/download*` or `/api/models/install*` path (`backend/tests/openapi_snapshot.json`).
3. The only "installation" flow documented anywhere is: copy `backend/configs/default.toml` to `data/prepare.toml`, then hand-edit absolute model and runtime paths ([WINDOWS-ALPHA.md:8](../WINDOWS-ALPHA.md#L8), [INSTALL.md in the release], [06-INSTALLATION-AND-RELEASE-READINESS.md:96-142](../handover/06-INSTALLATION-AND-RELEASE-READINESS.md#L96)).
4. The handover document states the design intention explicitly: **"No download. `download_model` does not exist. Installing weights is a documented manual step."** ([03-MODEL-AND-HARDWARE-ARCHITECTURE.md:235-241](../handover/03-MODEL-AND-HARDWARE-ARCHITECTURE.md#L235), [06-INSTALLATION-AND-RELEASE-READINESS.md:129-138](../handover/06-INSTALLATION-AND-RELEASE-READINESS.md#L129)).
5. The packaged alpha therefore still requires the user to install **Python 3.11**, run **pip** through `Setup-DubCraft.cmd`, install **FFmpeg/FFprobe**, possibly install the **VC++ redistributable**, and separately provision **eight or more isolated model runtimes**. This contradicts the owner's final acceptance goal ("No manual Python commands, no manual pip installation, no manual environment configuration, no manual model-path editing").

A second independent problem compounds it: the application never produces the configuration file it tells the user to edit. The package ships `backend/configs/default.toml`; the adapter paths in it are either empty (VoxCPM2, Kitten, Fish, Maya) or point at folders that are not in the ZIP (Libra). A clean install therefore opens Models with almost every engine in `missing-runtime` and offers no next action inside the app.

**Top findings**

| # | Priority | Finding |
|---|---|---|
| M-01 | **P0** | No model download/install/reigster/health capability exists in the app or API. |
| M-02 | **P0** | Clean install still requires manual Python, pip, FFmpeg and model-runtime setup. |
| M-03 | **P0** | First-run flow cannot take a user from "no models" to a working model; missing models have no in-app remedy. |
| M-04 | **P1** | The registry carries no installable file list, URL, size, checksum or licence for most models. |
| M-05 | **P1** | Manual `data/prepare.toml` authoring is required; there is no UI editor and the file is not created by Setup. |
| M-06 | **P1** | No dependency bootstrap or per-provider isolated environment creation. |
| M-07 | **P1** | `[paths].uvr_models` is documented but ignored by the separation adapter. |
| M-08 | **P1** | `recognized_storage()` recognises only WeMM and Libra, so correctly placed models still show "not recognized". |
| M-09 | **P1** | The existing Rust model downloader (`transcript.downloadModel`) is compiled out of the release (`default = []`). |
| M-10 | **P1** | No model health/inference test; Load/Unload exists only for VoxCPM2 and Fish. |
| M-11 | **P1** | Published `studio` is an unrelated root commit; the release contains scripts this checkout does not generate. |
| M-12 | **P2** | CPU-only machines are falsely told ASR/separation/vision models are "compatible" although adapters hard-code CUDA. |
| M-13 | **P2** | Disk-space preflight is effectively dead except for separation models. |
| M-14 | **P2** | Model list refresh is inconsistent; some workspaces cache the catalog until restart. |
| M-15 | **P2** | No checksum or completeness verification for manually installed weights. |
| M-16 | **P2** | `GET /api/models` runs synchronous probes and took ~3.0 s with the clean default config on this PC. |
| M-17 | **P2** | Most engines cannot be loaded/unloaded or tested from Models. |
| M-18 | **P2** | Python support is contradictory: docs say 3.11+, code uses `audioop` (removed in 3.13), Setup enforces exactly 3.11. |
| M-19 | **P2** | Backend discovery can fall back to a compile-time developer path. |
| M-20 | **P2** | Data-folder fallback still uses the legacy name `%LOCALAPPDATA%\DubForge Studio`; relocation is not guided. |
| M-21 | **P3** | User-facing docs disagree about whether Python/FFmpeg installation is the user's job. |
| M-22 | **P3** | `python -m forge models` is list-only; no install/verify subcommand. |
| M-23 | **P3** | `recognized_models` sounds comprehensive but reports only two families. |

**Confirmed closed:** the previously recorded hard-coded model root `<machine-local-model-root>` (old B17) is no longer present anywhere in `backend/`, `crates/` or `scripts/` (grep, 2026-12-12).

**What is genuinely good and should be reused**

- A capability-based registry already models categories, capabilities, languages, runtime adapter, parameters, evaluation and explicit unknowns ([model_registry.py](../../../backend/forge/model_registry.py)).
- Hardware detection is honest about unknown VRAM and lower bounds ([hardware.py](../../../backend/forge/hardware.py)).
- Runtime ownership, orphan detection and idle unload are implemented ([model_runtime.py](../../../backend/forge/model_runtime.py)).
- The Rust `filmcraft-speech` catalogue already demonstrates the exact download pattern the product needs: pinned URL + size + SHA-256 + confirmation + progress + atomic rename ([crates/speech/src/models.rs](../../../crates/speech/src/models.rs), [crates/tts/src/catalog.rs](../../../crates/tts/src/catalog.rs)).
- `job_control.py` already provides durable jobs, progress, cancel and resume.
- Cloud credentials are DPAPI-encrypted, never plaintext ([cloud_tts.py:56-80](../../../backend/forge/tools/cloud_tts.py#L56)).

The recommended direction is therefore not a new subsystem from zero. It is to extend the existing registry with install metadata, add a download/install job layer behind the existing job system, add a first-run/Models UI over it, and bundle or bootstrap the Python/FFmpeg runtime. Section J gives the design.

---

# B. Current Model-Management Architecture

## B1. UI surfaces

| Surface | File | Behaviour |
|---|---|---|
| Global utilities row (`Jobs / Settings / Voice Library / Models / Projects`) | [dubforge.rs:1042-1109](../../../crates/ui-egui/src/dubforge.rs#L1042) | `Models` opens an overlay and calls `utilities::refresh_models` |
| Models overlay dispatch | [dubforge.rs:1298-1382](../../../crates/ui-egui/src/dubforge.rs#L1298) | Cloud provider section, runtime retention, separation diagnostics, runtime model rows, then the catalog |
| Cloud TTS configuration | [cloud_ui.rs](../../../crates/ui-egui/src/dubforge/cloud_ui.rs) | Add provider, API key, discovery, manual model, test voice |
| Model catalog renderer | [utilities.rs:102-153](../../../crates/ui-egui/src/dubforge/utilities.rs#L102) | Category filter; each row expands to capabilities, languages, devices, runtime, licence, source, location, evaluation, blockers, reason, hint |
| Runtime retention | [utilities.rs:207-237](../../../crates/ui-egui/src/dubforge/utilities.rs#L207) | Idle-unload choice, persisted through `PUT /api/models/runtime/retention` |
| Settings → Local setup | [utilities.rs:239-364](../../../crates/ui-egui/src/dubforge/utilities.rs#L239) | Dependency check, model folder chooser, hardware, recommendations |

There is **no** "Install", "Download", "Remove", "Repair", "Test", "Update" or "Check for updates" control anywhere in this overlay. The only lifecycle buttons are `Load`/`Unload` for rows with `manual_supported == true`, which today means VoxCPM2 and Fish Drama 3 ([dubforge.rs:1349-1377](../../../crates/ui-egui/src/dubforge.rs#L1349)).

## B2. HTTP surface

| Route | File | Purpose |
|---|---|---|
| `GET /api/models` | [system_api.py:302-307](../../../backend/forge/system_api.py#L302) | Derived descriptors + evaluation for every known model |
| `GET /api/models/{model_id}` | [system_api.py:309-315](../../../backend/forge/system_api.py#L309) | One descriptor |
| `POST /api/models/recommend` | [system_api.py:317-319](../../../backend/forge/system_api.py#L317) | Rank installed models for a task |
| `POST /api/models/validate` | [system_api.py:321-323](../../../backend/forge/system_api.py#L321) | Validate parameters against a descriptor schema |
| `GET /api/models/runtime` | [prepare_api.py:570-574](../../../backend/forge/prepare_api.py#L570) | Residency snapshot + retention |
| `POST /api/models/runtime/{engine}/{action}` | [prepare_api.py:578-587](../../../backend/forge/prepare_api.py#L578) | `load`/`unload`, only `voxcpm2` and `fish_drama3` |
| `PUT /api/models/runtime/retention` | [prepare_api.py:692-697](../../../backend/forge/prepare_api.py#L692) | Idle unload policy |
| `GET /api/system/setup` | [system_api.py:208-252](../../../backend/forge/system_api.py#L208) | ffmpeg/ffprobe/packages/writable checks + hardware + model count |
| `GET /api/system/hardware` | [system_api.py:268-272](../../../backend/forge/system_api.py#L268) | Hardware scan |
| `POST /api/system/setup/preview` | [system_api.py:283-285](../../../backend/forge/system_api.py#L283) | Recommendations per profile |
| `PUT /api/system/model-storage` | [system_api.py:287-299](../../../backend/forge/system_api.py#L287) | Persist an absolute model folder |
| `GET /api/separation/models` | [prepare_api.py:384](../../../backend/forge/prepare_api.py#L384) | UVR file discovery |
| `GET /api/asr/engines` | [prepare_api.py:475-477](../../../backend/forge/prepare_api.py#L475) | SenseVoice / MOSS availability |
| `GET /api/tts/engines` | [production_api.py:458-460](../../../backend/forge/production_api.py#L458) | Local + cloud TTS availability |
| `GET /api/voice-studio/engines` | [voice_studio_api.py:71-73](../../../backend/forge/voice_studio_api.py#L71) | Voice Studio engine list |
| `GET /api/transcription-studio/engines` | [transcription_studio.py:181-192](../../../backend/forge/transcription_studio.py#L181) | Standalone transcription engines |
| `GET /api/projects/{slug}/analysis/runtime` | [production_api.py:311-316](../../../backend/forge/production_api.py#L311) | LFM3 + WeMM runtime status |

**There is no route that accepts a model ID and installs it.** The OpenAPI snapshot (`backend/tests/openapi_snapshot.json`, 111 paths) contains no download/install path, and `system_api.py`/`prepare_api.py`/`production_api.py` contain no download implementation.

## B3. Registries and adapters

There are two registries, and they serve different jobs:

| Registry | Source | Role |
|---|---|---|
| `backend/forge/model_registry.py` | Derived from adapters at request time | The capability catalog shown in Models; categories `asr`, `tts`, `separation`, `vision` |
| `backend/forge/models.py` | `configs/default.toml` / `data/prepare.toml` `[[models]]` | Legacy path/runtime probe used by `model_runtime.snapshot()` |

The authoritative execution adapters are:

| Adapter | Module | Models |
|---|---|---|
| `tts_engines` | [tools/tts_engines.py](../../../backend/forge/tools/tts_engines.py) | Libra, VoxCPM2, KittenTTS2, Fish Drama 3, Maya 2; cloud providers via `cloud_tts` |
| `asr_engines` | [tools/asr_engines.py](../../../backend/forge/tools/asr_engines.py) | SenseVoice (+ WhisperX alignment), MOSS |
| `separation_runner` | [tools/separation.py](../../../backend/forge/tools/separation.py) + [worker/separation_runner.py](../../../backend/forge/worker/separation_runner.py) | UVR/MDX files discovered from disk |
| `vision_http` | [tools/ai_visual.py](../../../backend/forge/tools/ai_visual.py) | LFM3 over an HTTP server |
| `vision_native` | [tools/vision_models.py](../../../backend/forge/tools/vision_models.py) | WeMM native CUDA runtime |

`model_registry.ADAPTERS` is a closed set ([model_registry.py:30-36](../../../backend/forge/model_registry.py#L30)). Optional `models.d/*.toml` descriptors are parsed as data and can never execute ([model_registry.py:287-341](../../../backend/forge/model_registry.py#L287)).

## B4. Path and configuration model

- `data/prepare.toml` is the machine-specific config; if absent, `backend/configs/default.toml` is used ([paths.py:102-111](../../../backend/forge/paths.py#L102)).
- Relative `models/…` values are rewritten against `model_storage()`; other relative paths against `package_root()` ([paths.py:63-100](../../../backend/forge/paths.py#L63)).
- `model_storage()` is `data/model-storage.json`'s absolute `directory` if set; otherwise `<data>/models` in a packaged folder, or `<repo>/models` in a checkout ([paths.py:40-50](../../../backend/forge/paths.py#L40)).
- The portable data root is `<package>/data` when writable, else `%LOCALAPPDATA%\DubForge Studio` ([service.rs:24-40](../../../crates/ui-egui/src/dubforge/service.rs#L24)).
- `FORGE_CONFIG`, `FORGE_PACKAGE_ROOT`, `FORGE_PROJECTS_ROOT`, `FORGE_FFMPEG`, `FORGE_FFPROBE`, `DUBFORGE_PYTHON`, `DUBFORGE_STUDIO_DATA` are the environment overrides.

## B5. Backend launch and interpreter selection

`service.rs` walks up from the executable to the folder containing `scripts/backend.py` ([service.rs:11-17](../../../crates/ui-egui/src/dubforge/service.rs#L11)), then chooses:

1. `DUBFORGE_PYTHON`, else
2. `<package>/.venv/Scripts/python.exe`, else
3. `python.exe` on `PATH`
([service.rs:71-93](../../../crates/ui-egui/src/dubforge/service.rs#L71)).

It passes the ready-file, data folder and host PID, sets `DUBFORGE_STUDIO_DATA`, waits up to 15 s, and reports a startup error if any step fails ([service.rs:94-117](../../../crates/ui-egui/src/dubforge/service.rs#L94)).

## B6. Persisted state

| State | Location |
|---|---|
| Model folder override | `<data>/model-storage.json` |
| Per-project/global runtime retention | `<projects>/.runtime/model-preferences.json` ([model_runtime.py:128-138](../../../backend/forge/model_runtime.py#L128)) |
| VoxCPM2 ownership record | `%TEMP%/DubForge-model-runtime.json` ([model_runtime.py:48](../../../backend/forge/model_runtime.py#L48)) |
| Cloud providers + DPAPI credentials | `<data>/cloud-tts/providers.json` ([cloud_tts.py:44-46](../../../backend/forge/tools/cloud_tts.py#L44)) |
| UVR discovery cache | In-process, 60 s ([model_registry.py:52-72](../../../backend/forge/model_registry.py#L52)) |
| Vision probe cache | In-process, 30 s ([model_registry.py:206-221](../../../backend/forge/model_registry.py#L206)) |

Nothing records "this model was installed by DubCraft at version X from source Y with checksum Z." There is no install ledger.

---

# C. Complete Model Inventory

The inventory below distinguishes **implemented**, **partially integrated**, and **declared but unusable**. Sizes are from the Hugging Face API on 2026-12-12 unless marked local. VRAM figures are the code's advisory estimates unless marked unknown.

**Common facts for every local model** (to avoid repeating twenty rows):

- **13. Current download mechanism:** none. The app never fetches weights.
- **14. Current installation mechanism:** manual; edit `data/prepare.toml` + install the provider runtime by hand.
- **15. Current detection mechanism:** the owning adapter probes configured paths; `GET /api/models` composes the result.
- **16. Current UI availability:** appears in Models, and in the workspace picker where relevant; disabled with `state.reason` when missing.
- **17. Licensing:** upstream model licence; the registry only asserts a licence where code/documentation has verified one.
- **18. Works on a clean Windows install:** **no**, unless the user installs the runtime and weights manually.

## C1. Audio separation (UVR)

| Field | Value |
|---|---|
| **1. Name / ID** | Ultimate Vocal Remover models; IDs are the filenames, e.g. `Kim_Vocal_2.onnx`, `MDX23C-8KFFT-InstVoc_HQ.ckpt`, `UVR-MDX-NET-Inst_HQ_3.onnx` |
| **2. Category / workspace** | `separation`; Prepare |
| **3. Variants** | Any MDX/MDXC file the UVR runner can execute, discovered at runtime |
| **4. Status** | Implemented; discovery is live, execution is via UVR runner |
| **5. Official source** | The installed Ultimate Vocal Remover application's model folder (UVR distributes its own models) |
| **6. Exact repository URL** | Not asserted in DubCraft code; UVR project owns distribution |
| **7. Download size** | Per file; local install reports `size_mb` per discovered model |
| **8. Installed storage** | Wherever the UVR installation stores `.onnx`/`.ckpt` files |
| **9. GPU / VRAM** | CUDA by default; CPU only with the explicit `allow_cpu` flag |
| **10. CPU compatibility** | Yes, opt-in, loud warning ([separation_runner.py:687-697](../../../backend/forge/worker/separation_runner.py#L687)) |
| **11. Dependencies** | Ultimate Vocal Remover install, `uvr_python` with torch/onnxruntime/audio-separator |
| **12. Expected directory** | `uvr_root` (default `%LOCALAPPDATA%\Programs\Ultimate Vocal Remover`); `[paths].uvr_models` is documented but unused (see M-07) |
| **19. Missing / incomplete** | Discovery depends on an external UVR app; model download is inside UVR, not DubCraft; `uvr_models` ignored; default models are not bundled |
| **20. Recommended action** | Support a DubCraft-managed `models/uvr` folder, list the supported files with sizes/SHA and licences, and either download the approved set or import an existing UVR folder |

## C2. Speech recognition — SenseVoice

| Field | Value |
|---|---|
| **1. Name / ID** | `sensevoice` — SenseVoiceSmall + VAD; word alignment via WhisperX |
| **2. Category / workspace** | `asr`; Prepare, Transcription Studio |
| **3. Variants** | Whole-audio and windowed processing; single-speaker; word timestamps only for Chinese through WhisperX |
| **4. Status** | Implemented |
| **5. Official source** | `FunAudioLLM/SenseVoiceSmall` (Hugging Face) and `iic/speech_fsmn_vad_zh-cn-16k-common-pytorch` (ModelScope) |
| **6. Exact URL** | `https://huggingface.co/FunAudioLLM/SenseVoiceSmall`; VAD is a ModelScope model ID |
| **7. Download size** | 943,980,179 B total repo; `model.pt` 892.9 MiB; VAD size not verified |
| **8. Installed storage** | ~0.9 GB weights + shared Python runtime |
| **9. GPU / VRAM** | CUDA; worker guard uses a free-VRAM threshold (documented ≥2,500 MiB); exact requirement not asserted in the registry |
| **10. CPU compatibility** | Not implemented for the DubCraft worker |
| **11. Dependencies** | `voxcpm_python` (torch, funasr, numpy, soundfile); `whisperx_python` for alignment |
| **12. Directory** | `[asr.sensevoice].model`, `.vad_model`, `[paths].whisperx_python` |
| **19. Missing / incomplete** | No installer; alignment model auto-downloads from Hugging Face at runtime and is not registered; VAD is not in the catalog; no CPU path |
| **20. Recommended action** | Register SenseVoice + VAD + alignment model as one installable bundle with pinned revisions; decide whether WhisperX is optional or bundled |

## C3. Speech recognition + diarization — MOSS

| Field | Value |
|---|---|
| **1. Name / ID** | `moss` — MOSS-Transcribe-Diarize |
| **2. Category / workspace** | `asr`; Prepare (multi-speaker), Transcription Studio |
| **3. Variants** | Chinese-model installation; optional language hint; contiguous 300 s chunks |
| **4. Status** | Implemented |
| **5. Official source** | `OpenMOSS-Team/MOSS-Transcribe-Diarize` (Hugging Face) plus the `moss_transcribe_diarize` package/repo |
| **6. Exact URL** | `https://huggingface.co/OpenMOSS-Team/MOSS-Transcribe-Diarize` |
| **7. Download size** | 1,833,165,385 B repo; `model-00000-of-00001.safetensors` 1,732.9 MiB |
| **8. Installed storage** | ~1.8 GB weights + model repo + private venv |
| **9. GPU / VRAM** | GPU required by default; no silent CPU fallback |
| **10. CPU compatibility** | Only `--allow-cpu` in the runner; not a product feature |
| **11. Dependencies** | Private Python env with MOSS pinned dependencies; `moss_transcribe_diarize` package |
| **12. Directory** | `[asr.moss].model_dir`, `.python`; repo discovered via `AG_MOSS_REPO` or `<model-dir>/../repo` |
| **19. Missing / incomplete** | Highest per-provider dependency burden; no installer; no health check; `next_action` only says "set prepare.toml" |
| **20. Recommended action** | Ship a pinned MOSS environment or a guided installer with a health check; make the multi-speaker requirement explicit in the UI |

## C4. Word-level alignment — WhisperX / Wav2Vec2

| Field | Value |
|---|---|
| **1. Name / ID** | `whisperx-wav2vec2-zh` alignment stage; exact model chosen by `whisperx.load_align_model(language)` |
| **2. Category / workspace** | Alignment; Prepare (Chinese) |
| **3. Variants** | One per language; this build records only the Chinese route |
| **4. Status** | Implemented as an optional stage |
| **5. Official source** | WhisperX downloads from Hugging Face based on language |
| **6. Exact URL** | Not pinned in DubCraft; depends on WhisperX version and language |
| **7. Download size** | Not recorded |
| **8. Installed storage** | Hugging Face cache under the `whisperx_python` user profile |
| **9. GPU / VRAM** | Uses CUDA when available; otherwise **silently falls back to CPU** ([whisperx_align.py:74](../../../backend/forge/worker/whisperx_align.py#L74)) |
| **10. CPU compatibility** | Yes |
| **11. Dependencies** | `whisperx`, `torch`, language alignment model |
| **12. Directory** | `[paths].whisperx_python`; cache is external |
| **19. Missing / incomplete** | Not in the registry, not in Models, version/model unpinned, no checksum, silent device fallback |
| **20. Recommended action** | Either pin the alignment model in the registry or declare alignment-best-effort and report when it is unavailable; record the actual device in the transcript provenance |

## C5. Text-to-speech — Libra

| Field | Value |
|---|---|
| **1. Name / ID** | `libra` — Libra TTS · 0.3B |
| **2. Category / workspace** | `tts`; Script & Dub, Voice Studio |
| **3. Variants** | Official CUDA adapter; CPU/ONNX deferred; 8 built-in voices; no cloning |
| **4. Status** | Implemented; verified real inference in Task 011.3 |
| **5. Official source** | `Ekam/Libra-TTS` (Hugging Face), official package |
| **6. Exact URL** | `https://huggingface.co/Ekam/Libra-TTS`; source revision `2642632179db91866041ba1a90d0988705217a09` |
| **7. Download size** | Required model files 999,393,564 B (Task 011.3); full repo 2,743,685,327 B including ONNX |
| **8. Installed storage** | ~1.0 GB weights; local CUDA runtime venv measured 7.84 GiB |
| **9. GPU / VRAM** | CUDA only; advisory 3,400 MB |
| **10. CPU compatibility** | No |
| **11. Dependencies** | Python 3.11, `libra-tts` 0.1.1, PyTorch 2.8.0+cu128 |
| **12. Directory** | `[paths].libra_model` (default `models/Libra-TTS`), `[paths].libra_python` (default `runtimes/libra/Scripts/python.exe`); required files `model.safetensors`, `codec.safetensors`, `config.json`, `tokenizer.json`, `frontend/*` |
| **19. Missing / incomplete** | The default config advertises Libra but the release ships neither the model nor the runtime; no install action |
| **20. Recommended action** | Make Libra the reference "single-file family" install: two safetensors + tokenizer + frontend, pinned SHA, plus either a bundled CUDA runtime or a guided venv bootstrap |

## C6. Text-to-speech / voice cloning — VoxCPM2

| Field | Value |
|---|---|
| **1. Name / ID** | `voxcpm2` |
| **2. Category / workspace** | `tts`; Script & Dub, Voice Studio |
| **3. Variants** | `openbmb/VoxCPM2`; voice cloning + voice design |
| **4. Status** | Implemented; retained worker with Load/Unload |
| **5. Official source** | `openbmb/VoxCPM2` (Hugging Face) |
| **6. Exact URL** | `https://huggingface.co/openbmb/VoxCPM2` |
| **7. Download size** | 4,960,731,830 B repo; `model.safetensors` 4,367.9 MiB + `audiovae.pth` 359.5 MiB |
| **8. Installed storage** | ~4.7 GB weights + venv |
| **9. GPU / VRAM** | CUDA; advisory 8,000 MB; real allocation error is surfaced |
| **10. CPU compatibility** | No |
| **11. Dependencies** | `voxcpm_python` with torch/torchaudio/voxcpm and `soundfile` |
| **12. Directory** | `[paths].voxcpm_model`, `[paths].voxcpm_python`; no default path in `default.toml` |
| **19. Missing / incomplete** | No install; retained-worker ownership code is good but only VoxCPM2 and Fish support manual lifecycle |
| **20. Recommended action** | Install bundle: model repo + pinned Python runtime; health check by synthesizing a short line; expose Load/Unload |

## C7. Text-to-speech / voice cloning — KittenTTS2

| Field | Value |
|---|---|
| **1. Name / ID** | `kitten_tts2` — KittenTTS 2 |
| **2. Category / workspace** | `tts`; Script & Dub, Voice Studio |
| **3. Variants** | Repo also publishes `-pico`, `-nano`, `-mini`; the adapter expects one local model folder |
| **4. Status** | Implemented |
| **5. Official source** | `KittenML/kitten-tts-2` (Hugging Face) |
| **6. Exact URL** | `https://huggingface.co/KittenML/kitten-tts-2` |
| **7. Download size** | 8,235,318,662 B full repo; the subset the adapter needs is smaller but not declared |
| **8. Installed storage** | Model + private venv + HF cache |
| **9. GPU / VRAM** | CUDA; advisory 4,500 MB |
| **10. CPU compatibility** | No |
| **11. Dependencies** | `kittenml`, torch, private venv |
| **12. Directory** | `[paths].kitten_tts2_root` with `.venv/Scripts/python.exe`, `models/kitten-tts-2`, `models/hf-cache` |
| **19. Missing / incomplete** | The app cannot tell the user which subset of the 8.2 GB repo is required; no install |
| **20. Recommended action** | Declare the exact required files and size; offer the full repo or the minimal subset; health check |

## C8. Text-to-speech / voice cloning — Fish Drama 3

| Field | Value |
|---|---|
| **1. Name / ID** | `fish_drama3` — Fish Audio Drama 3 |
| **2. Category / workspace** | `tts`; Script & Dub, Voice Studio |
| **3. Variants** | External `audiocpp_server.exe` runtime; quantized `drama-3-backbone-8bit-experts-Q2_K.gguf`; CPU expert offload profiles |
| **4. Status** | Implemented; server lifecycle + orphan reporting |
| **5. Official source** | `fishaudio/drama-3` (Hugging Face); runtime distribution separately |
| **6. Exact URL** | `https://huggingface.co/fishaudio/drama-3` |
| **7. Download size** | Full repo 41,502,571,262 B; the app's quantized runtime file is a separate distribution (size not recorded) |
| **8. Installed storage** | Runtime folder + model file; single-digit GB |
| **9. GPU / VRAM** | CUDA; advisory 14,000 MB at 8 CPU-expert layers, 12,000 MB at 24 layers |
| **10. CPU compatibility** | CPU-expert offload is partial; not CPU-only |
| **11. Dependencies** | `audiocpp_server.exe`, matching runtime DLLs, model GGUF |
| **12. Directory** | `[paths].fish_drama3_root`, `.fish_drama3_exe`, `.fish_drama3_model` |
| **19. Missing / incomplete** | Runtime and quantized model are the hardest to obtain; no installer; licence is not asserted |
| **20. Recommended action** | Treat Fish as an "advanced/optional" provider with an explicit runtime bundle and licence gate; verify the exact runtime source before automating |

## C9. Text-to-speech / voice cloning — Maya 2 Native

| Field | Value |
|---|---|
| **1. Name / ID** | `maya2` — Maya 2 Native |
| **2. Category / workspace** | `tts`; Script & Dub, Voice Studio |
| **3. Variants** | `maya-research/maya2-native`; 12 Indic languages; per-speaker built-in voices |
| **4. Status** | Implemented |
| **5. Official source** | `maya-research/maya2-native` (Hugging Face) |
| **6. Exact URL** | `https://huggingface.co/maya-research/maya2-native` |
| **7. Download size** | 5,056,388,035 B repo; model shards 4,768.4 + 4.6 MiB + tokenizer 15.4 MiB |
| **8. Installed storage** | ~4.8 GB snapshot + private venv |
| **9. GPU / VRAM** | CUDA; advisory 9,200 MB |
| **10. CPU compatibility** | No |
| **11. Dependencies** | `maya3` package, torch, private venv, HF cache |
| **12. Directory** | `[paths].maya2_root`, `.maya2_python`, `.maya2_hf_home`; model ID `maya-research/maya2-native` |
| **19. Missing / incomplete** | No install; snapshot detection only checks for a non-empty snapshots folder |
| **20. Recommended action** | Register the snapshot + venv as one bundle; health check with a short Hindi line |

## C10. Cloud text-to-speech

| Field | Value |
|---|---|
| **1. Name / ID** | `cloud-<provider>-<hash>`; providers are OpenRouter (default preset) or a custom OpenAI-compatible endpoint |
| **2. Category / workspace** | `tts`; Script & Dub, Voice Studio |
| **3. Variants** | Dynamically discovered; verified routes include `fish-audio/s3-pro:free` and `heygen/heygen-voice-1-turbo:free` |
| **4. Status** | Implemented |
| **5. Official source** | The configured provider's API |
| **6. Exact URL** | `https://openrouter.ai/api/v1` by default; custom HTTPS endpoint |
| **7. Download size** | None (cloud) |
| **8. Installed storage** | Credentials only, DPAPI-encrypted |
| **9. GPU / VRAM** | None locally |
| **10. CPU compatibility** | Yes |
| **11. Dependencies** | Internet, provider account/credits, API key |
| **12. Directory** | `<data>/cloud-tts/providers.json` |
| **19. Missing / incomplete** | Free-model discovery depends on provider pricing; no offline mode; cannot be the default for privacy/local-first |
| **20. Recommended action** | Keep as an optional source; never require it; show it separately from local installation |

## C11. Declared but unavailable TTS entries

| Field | OmniVoice | MOSS TTS v1.5 |
|---|---|---|
| ID | `omnivoice` | `moss_tts_v15` |
| Category | tts | tts |
| Status | No installed adapter | No installed adapter |
| Source | Not asserted | Not asserted |
| UI | Listed as unsupported | Listed as unsupported |
| Action | Do not advertise as installable until an adapter exists | Same |

## C12. Vision — LFM3-Omni

| Field | Value |
|---|---|
| **1. Name / ID** | `lfm3_omni` / `LFM3-Omni-2B-Q8_0` |
| **2. Category / workspace** | `vision`; AI Visual (Dubbing + Explanation) |
| **3. Variants** | Q8_0 GGUF + Q8_0 mmproj |
| **4. Status** | Implemented over an HTTP runtime; native server not bundled |
| **5. Official source** | `LiquidAI/LFM3-Omni-2B-GGUF` (Hugging Face) |
| **6. Exact URL** | `https://huggingface.co/LiquidAI/LFM3-Omni-2B-GGUF` |
| **7. Download size** | Repo 13,897,454,175 B; required `LFM3-Omni-2B-Q8_0.gguf` 1,760.7 MiB + `mmproj-LFM3-Omni-2B-Q8_0.gguf` 483.4 MiB |
| **8. Installed storage** | ~2.2 GB in the HF cache |
| **9. GPU / VRAM** | CUDA; requirement not asserted in the registry (unknown) |
| **10. CPU compatibility** | Not implemented |
| **11. Dependencies** | A local llama.cpp-compatible server at `[vision].server` (default `http://127.0.0.1:9937`) |
| **12. Directory** | HF cache `models--LiquidAI--LFM3-Omni-2B-GGUF` ([ai_visual.py:344-352](../../../backend/forge/tools/ai_visual.py#L344)) |
| **19. Missing / incomplete** | Server is not shipped; no start/stop/install from Models; `state.status` is `unreachable` with no remedy |
| **20. Recommended action** | Treat the server + GGUF as one installable model; start/health-check it from Models; register the Q8 files and SHA |

## C13. Vision — WeMM Video 2B

| Field | Value |
|---|---|
| **1. Name / ID** | `wemm_video_2b` / `WeMM-Video-2B-Q4_K_M` |
| **2. Category / workspace** | `vision`; AI Visual (Dubbing + Explanation) |
| **3. Variants** | Q4_K_M GGUF bundle; native CUDA runtime pinned to revision `bc9a1064bc05bce321d55ab5054cb3beca83d9b9` |
| **4. Status** | Implemented native adapter |
| **5. Official source** | `tencent/WeMM-Video-2B-GGUF` (Hugging Face) |
| **6. Exact URL** | `https://huggingface.co/tencent/WeMM-Video-2B-GGUF` |
| **7. Download size** | Repo 5,342,799,417 B; required `language.gguf` 2,395.9 MiB + `mmproj.gguf` 637.3 MiB + `audio.gguf` 2,042.9 MiB |
| **8. Installed storage** | ~5.0 GB weights + runtime |
| **9. GPU / VRAM** | CUDA; not asserted in the registry |
| **10. CPU compatibility** | No |
| **11. Dependencies** | `runtimes/wemm-native` with `native_runtime.py`, `cuda-b11684/wemm-native.exe`, `cuda-13.4/cudart64_13.dll` |
| **12. Directory** | `[vision].wemm_runtime`, `[vision].wemm_models`; defaults under `model_storage()` |
| **19. Missing / incomplete** | The runtime DLL/EXE bundle is not in the release; no installer; licence asserted in code as Apache-2.0 |
| **20. Recommended action** | Register the three GGUF files + runtime bundle; install as one unit; health check |

## C14. Native FilmCraft models (present in the codebase, not wired to DubCraft)

These are important because they are a reusable pattern, not because they are DubCraft model-manager entries.

| Model | Catalogue | Size | State |
|---|---|---|---|
| Whisper tiny / base / small | [crates/speech/src/models.rs](../../../crates/speech/src/models.rs) | 151 MB / 290 MB / ~0.97 GB | `transcript.downloadModel`; feature `whisper`; **off by default** |
| Kokoro-82M natural voices | [crates/tts/src/catalog.rs](../../../crates/tts/src/catalog.rs) | 336 MB | `tts.downloadVoices`; feature `neural-voices`; **off by default** |

`apps/filmcraft/Cargo.toml` sets `default = []` ([apps/filmcraft/Cargo.toml:9-14](../../../apps/filmcraft/Cargo.toml#L9)), and the release was built with `cargo build --release --locked -p filmcraft` (release `BUILD.txt`), so neither downloader is in the shipped binary. The code still proves the desired pattern: pinned revision, exact size, SHA-256 per file, user confirmation, progress, checksum before atomic rename ([crates/speech/src/models.rs:245-300](../../../crates/speech/src/models.rs#L245)).

## C15. Categories with no model

| Category | Finding |
|---|---|
| Speaker embeddings | No standalone embedding model. MOSS performs diarization internally. |
| Translation | No model. Translation is an explicit exchange step; `translation.auto` is deferred with milestone `never` ([capabilities.py:99-104](../../../backend/forge/capabilities.py#L99)). |
| Audio QC | Structural WAV checks only (stdlib); no AI model ([audio_qc.py](../../../backend/forge/tools/audio_qc.py)). |
| Scene analysis | No model; compatibility layer over ASR/visual artifacts ([scene_analysis.py](../../../backend/forge/tools/scene_analysis.py)). |
| Narration | No model; imports externally written narration ([narration.py](../../../backend/forge/tools/narration.py)). |

---

# D. Confirmed Bugs and Root Causes

Each item states evidence, root cause, proposed solution and verification. "Confirmed" means the behaviour follows from the cited code or from a read-only probe.

## P0 — application or essential workflow blocked

### M-01 — No model download, installation or registration capability

**Evidence**
- Every registry descriptor hard-codes manual installation: [model_registry.py:93](../../../backend/forge/model_registry.py#L93), `:122`, `:161`, `:191`, `:201`, `:247`, `:268`, `:339`.
- The complete HTTP surface has no download route (`backend/tests/openapi_snapshot.json`, 111 paths; `system_api.py`, `prepare_api.py`, `production_api.py`).
- The Models overlay renders catalog rows and `Load`/`Unload` only ([utilities.rs:102-153](../../../crates/ui-egui/src/dubforge/utilities.rs#L102); [dubforge.rs:1349-1377](../../../crates/ui-egui/src/dubforge.rs#L1349)).
- The architecture document states the intent: "No download. `download_model` does not exist" ([03-MODEL-AND-HARDWARE-ARCHITECTURE.md:235-241](../handover/03-MODEL-AND-HARDWARE-ARCHITECTURE.md#L235)).
- A read-only `descriptors()` probe with the clean `backend/configs/default.toml` produced 59 rows (including 47 persisted cloud entries on this PC); every local row's `install.mode` is `manual`, and most local rows were `missing-runtime`/`unavailable`.

**Root cause:** the registry was designed as a *catalog over existing adapters*, and the install layer was deliberately deferred. No component owns the install lifecycle.

**Proposed solution:** add an install subsystem (Section J): registry install metadata, download job, verifier, extractor/registrar, health check, install ledger, UI.

**Verification:** from a clean data folder, `GET /api/models` shows supported-but-missing models with an `install` block containing files/size/SHA; `POST /api/models/{id}/install` starts a job; progress and terminal events are observable; after completion the workspace picker enables the model without restart.

### M-02 — Clean install still requires manual Python, pip, FFmpeg and model runtimes

**Evidence**
- Release `INSTALL.md`: install 64-bit Python 3.11, put FFmpeg/FFprobe on PATH, run `Setup-DubCraft.cmd`, optionally install VC++ ([release `INSTALL.md`, `Setup-DubCraft.cmd`]).
- `Setup-DubCraft.cmd` refuses unless `py -3.11` or `python` 3.11 is already present; it then creates `.venv` and runs pip.
- `setup-dubforge-alpha.ps1` only installs the five core packages; it does not install torch, ONNX Runtime, WhisperX, UVR, Fish, Maya, MOSS or any model weights ([setup-dubforge-alpha.ps1:11-18](../../../scripts/setup-dubforge-alpha.ps1#L11)).
- `requirements.txt` is five unpinned-ish ranges: `fastapi>=0.110`, `pydantic>=2,<3`, `uvicorn>=0.29`, `numpy>=1.26`, `soundfile>=0.12` ([backend/requirements.txt](../../../backend/requirements.txt)).
- `WINDOWS-ALPHA.md` confirms "The package requires a separately installed Python interpreter and FFmpeg" ([WINDOWS-ALPHA.md:11](../WINDOWS-ALPHA.md#L11)).

**Root cause:** the alpha is a developer checkpoint, not a self-contained runtime. The product has no bootstrap/installer layer.

**Proposed solution:** ship (a) a private Python 3.11 embeddable runtime or a vetted standalone distribution, (b) FFmpeg/FFprobe binaries, (c) a VC++ runtime check/install, and (d) a per-model environment factory. Fall back to guided manual installation only for drivers and gated models.

**Verification:** a fresh Windows VM with no Python and no FFmpeg launches the app, passes the setup checklist, and installs one model end-to-end without a terminal.

### M-03 — First-run cannot take a user from "no models" to a working model

**Evidence**
- `data/prepare.toml` is not created by Setup; the package ships only `backend/configs/default.toml`.
- `default.toml` has empty/commented model paths for VoxCPM2, Kitten, Fish and Maya, and Libra paths that point at folders absent from the ZIP ([backend/configs/default.toml](../../../backend/configs/default.toml)).
- `/api/system/setup` reports `ready` based only on ffmpeg, ffprobe, Python packages and a writable folder ([system_api.py:208-252](../../../backend/forge/system_api.py#L208)); it explicitly does not claim models are installed.
- Models shows `missing-runtime` and the hint "Install the engine's runtime and weights, then point data/prepare.toml [paths] at them" ([model_registry.py:122-124](../../../backend/forge/model_registry.py#L122)).

**Root cause:** the setup screen checks the *service*, not the *product*; model readiness is per descriptor and has no action.

**Proposed solution:** a staged first-run wizard: system check → choose language/quality profile → recommended model bundles → install queue → health tests → "Ready". Missing models remain visible with one-click install.

**Verification:** a user who has never seen the repository can reach a successful TTS/ASR/vision inference through the UI.

## P1 — major functionality unavailable

### M-04 — Registry has no install metadata for most models

**Evidence:** descriptors carry `installation.installed`, `managed`, `source`, `license`, `redistribution`, but no `files`, `url`, `sha256`, `size`, `dependencies`, `install_steps` or `health_check`. TTS/ASR/vision set `source` to "Configured installation (data/prepare.toml)" or "See upstream model licence" ([model_registry.py:104-124](../../../backend/forge/model_registry.py#L104), `:148-162`, `:230-247`).

**Root cause:** `model_registry.py` derives descriptors from adapters; the adapters know how to *run* a model, not how to *fetch* it.

**Proposed solution:** add an install manifest keyed by model ID/family, and merge it into the descriptor. Keep the adapter authoritative for execution.

**Verification:** `GET /api/models/{id}` returns a complete install block for every supported local model; no "unknown" source for a model the app recommends.

### M-05 — Manual `prepare.toml` authoring is required

**Evidence:** `MODEL-ADAPTERS.md` instructs users to copy and edit the TOML; `06-INSTALLATION...` gives a TOML sample; there is no HTTP route or UI to edit model paths (only `PUT /api/system/model-storage` for a base folder).

**Root cause:** configuration is treated as an operator concern.

**Proposed solution:** keep TOML as the interoperability format, but write it from the installer and expose per-model "Location" editing in Models. Add an import-existing-folder flow.

**Verification:** a user can install, relocate and remove models without opening a text editor.

### M-06 — No dependency bootstrap or isolated provider environments

**Evidence**
- The service requirements and model requirements are different sets; the model adapters import `torch`, `transformers`, `onnxruntime`, `audio_separator`, `moss_transcribe_diarize`, `voxcpm`, `funasr`, `kittenml`, `libra_tts`, `maya3`, `av`, `whisperx`, `onnx`, `scipy`, `yaml` (AST import scan of `backend/forge`).
- Each provider is expected to have its own interpreter (`voxcpm_python`, `uvr_python`, `whisperx_python`, `libra_python`, `kitten_tts2_python`, `maya2_python`, MOSS `python`).
- The libra runtime on this machine is 7.84 GiB; `runtimes/` totals 7.4 GiB and is gitignored. Model runtimes are not shipped.

**Root cause:** package conflicts between torch/transformers versions were solved by manually creating separate venvs; no product code creates them.

**Proposed solution:** an environment factory: per model family, create a private venv from a pinned lock file, install hash-verified wheels, record the environment in the install ledger, and delete it on uninstall. Reuse one base Python installer.

**Verification:** on a clean VM, installing two providers with conflicting dependencies succeeds without either environment breaking the other.

### M-07 — `[paths].uvr_models` is documented but ignored

**Evidence:** `paths.py` lists `uvr_models` as a path key ([paths.py:54-61](../../../backend/forge/paths.py#L54)), and `MODEL-ADAPTERS.md`/`06-INSTALLATION...` tell users to set it ([MODEL-ADAPTERS.md:5](../MODEL-ADAPTERS.md#L5)). `separation._runner_cfg()` reads only `uvr_root` ([separation.py:29-35](../../../backend/forge/tools/separation.py#L29)), and discovery passes only `--uvr-root` ([separation.py:60-61](../../../backend/forge/tools/separation.py#L60)). No other code reads `uvr_models` (grep).

**Root cause:** the documentation describes an intended shared model folder that was never wired.

**Proposed solution:** either implement `uvr_models` as an additional scan root (preferred, to support the "import existing models" goal) or remove the key and correct the docs. Do not leave a documented no-op.

**Verification:** place one `.onnx` model in the configured `uvr_models` and see it in Prepare/Models after refresh.

### M-08 — `recognized_storage()` recognises only WeMM and Libra

**Evidence:** it checks `WeMM-Video-2B-GGUF/{language,mmproj,audio}.gguf` and `Libra-TTS/config.json` only ([model_registry.py:272-284](../../../backend/forge/model_registry.py#L272)). Settings displays this list as "Recognized in this folder" ([utilities.rs:271-274](../../../crates/ui-egui/src/dubforge/utilities.rs#L271)).

**Root cause:** recognition was added for the two folders used during development, not generalized to the adapters.

**Proposed solution:** implement recognition per model family using the same manifest paths; report "recognized / incomplete / unknown" with missing file names.

**Verification:** VoxCPM2, Kitten, Maya, SenseVoice, MOSS and UVR folders are recognized, and a half-copied folder is reported as incomplete rather than absent or installed.

### M-09 — The existing Rust downloader is compiled out of the release

**Evidence:** `apps/filmcraft/Cargo.toml` has `default = []`; `whisper = ["filmcraft-engine/whisper", "filmcraft-engine/speech-download"]` and `neural-voices` are opt-in ([apps/filmcraft/Cargo.toml:9-14](../../../apps/filmcraft/Cargo.toml#L9)). The release `BUILD.txt` records `cargo build --release --locked -p filmcraft` with no `--features`. `transcript.downloadModel` therefore returns "model downloads are not available in this build" ([crates/engine/src/transcript.rs:82-88](../../../crates/engine/src/transcript.rs#L82)).

**Root cause:** the release used default features; DubCraft never calls these commands anyway.

**Proposed solution:** either enable and generalize the Rust downloader, or port its catalogue/SHA/atomic-rename pattern into the Python install service. Prefer one downloader, not two.

**Verification:** a packaged build can download a pinned file, verify its SHA, and expose progress.

### M-10 — No health/inference test; lifecycle limited to two engines

**Evidence:** `/api/models/runtime/{engine}/{action}` accepts only `voxcpm2` and `fish_drama3` ([prepare_api.py:578-580](../../../backend/forge/prepare_api.py#L578)). `model_runtime.snapshot()` marks other TTS engines `batch-managed`; there is no test route. Setup checks packages and binaries but never runs a model.

**Root cause:** model execution is only reachable by starting a real project job.

**Proposed solution:** per-model health check: load, run a 1–3 s synthetic inference, verify non-empty output and, where available, device evidence; then unload. Store the result in the install ledger.

**Verification:** Models can prove "installed and working" vs "files present, not tested".

### M-11 — Release provenance and repository sync are not reproducible

**Evidence**
- GitHub branch `studio` HEAD is `608273c40f7621682d7562c24f114e61480c3251`, a **root commit** ("Publish sanitized DubCraft Studio development baseline", no parents). This checkout's HEAD is `9f3094e` with different history and no remote.
- The release ZIP contains `Setup-DubCraft.cmd` and `Launch-DubCraft.cmd`; the repository's `scripts/package-dubforge-alpha.ps1` (local and published) does not generate them.
- The release backend is byte-identical to this working tree modulo CRLF (all 67 Python files compared), so the *audited backend code is representative*. The Rust source/feature set and packaging scripts are not provably identical.
- The working tree is far ahead of `HEAD`: many modified and untracked files (old B3), including whole features.

**Root cause:** publishing was done by copying a sanitized snapshot rather than releasing from the development branch; local history was never reconciled.

**Proposed solution:** define one canonical branch and a reproducible release job; build in CI from the tag; generate the ZIP and checksums from a committed packaging script; include a `BUILD.txt` with feature flags and commit.

**Verification:** the tag's commit is reachable from `studio`, `git archive` reproduces the ZIP contents, and `BUILD.txt` matches the tag.

## P2 — usability or reliability

### M-12 — False compatibility on CPU-only machines

**Evidence:** ASR descriptors set `vram_required_mb: None` ([model_registry.py:153](../../../backend/forge/model_registry.py#L153)); separation and vision do the same (`:185`, `:237`). `evaluate()` only adds a GPU blocker when `required` is truthy ([model_registry.py:380-400](../../../backend/forge/model_registry.py#L380)). Yet the adapters hard-code CUDA (`device: "cuda"` in TTS descriptors; `asr_engines` device `cuda`; MOSS "GPU is REQUIRED"; vision CUDA). On a CPU-only machine an installed SenseVoice/segment model can be reported `compatible` even though execution will fail.

**Root cause:** "unknown requirement" is conflated with "no requirement"; `device_types` is not used as a hard gate.

**Proposed solution:** model `required_device` separately from `vram_required_mb`; treat `device_types` as a blocker when the machine lacks that device, unless a CPU variant is declared. Add `vram_required_verified` and per-model measured values.

**Verification:** on a CPU-only VM, every CUDA-only model reports `incompatible` with "requires CUDA"; a model with a declared CPU variant reports `compatible`.

### M-13 — Disk-space preflight is effectively dead

**Evidence:** `evaluate()` checks `install.size_mb`; only separation descriptors set it ([model_registry.py:181-183](../../../backend/forge/model_registry.py#L181)). TTS/ASR/vision descriptors omit size, so a 5 GB download would not be preflighted.

**Root cause:** size was added ad hoc for UVR discovery.

**Proposed solution:** the install manifest supplies exact totals; preflight checks the target volume before the job starts and before each file.

**Verification:** a model larger than free space is refused before any bytes are written, with the numbers shown.

### M-14 — Catalog refresh is inconsistent

**Evidence:** the Models overlay refreshes on open; Script & Dub fetches engines once into `app.studio.data.engines` ([dubforge.rs:520](../../../crates/ui-egui/src/dubforge.rs#L520)); Prepare caches separation catalog in `studio.separation_models` until "Refresh models" ([prepare.rs:259-264](../../../crates/ui-egui/src/dubforge/prepare.rs#L259)); ASR catalog is fetched during initial data load ([dubforge.rs:79](../../../crates/ui-egui/src/dubforge.rs#L79)). There is no global invalidation event after an external change.

**Root cause:** each workspace owns its own fetch/cache; config is re-read by the backend but not pushed to the UI.

**Proposed solution:** a single `/api/models` snapshot with a generation/ETag, plus an SSE `models.changed` event after install/remove/relocate; every picker subscribes or refetches.

**Verification:** installing a model in Models enables it in an open workspace without restart or manual refresh.

### M-15 — No checksum/completeness verification for manual installs

**Evidence:** adapter checks are presence-based (file exists), with a few required-file lists (Libra checks 7 files; WeMM checks 5 paths; MOSS checks one safetensors). Corrupt or truncated weights are only discovered on inference.

**Root cause:** no manifest/checksum exists for external installs.

**Proposed solution:** optional "Verify" action using the manifest; for imported folders, hash the files the manifest names. Never delete user files on mismatch; report and offer repair.

**Verification:** truncate a model file; Models shows "incomplete/corrupt" with the failing file before inference.

### M-16 — `/api/models` is slow and synchronous

**Evidence:** a read-only call to `model_registry.descriptors()` with the default config took **3.05 s** and spawned UVR discovery plus per-engine `nvidia-smi`/availability probes. `/api/models` also runs `hardware.scan()` (nvidia-smi, PowerShell/WMI, ffmpeg -version, ffprobe -version) on every request ([system_api.py:302-307](../../../backend/forge/system_api.py#L302); [hardware.py:203-232](../../../backend/forge/hardware.py#L203)).

**Root cause:** expensive probes are composed on demand, some cached (separation 60 s, vision 30 s), hardware not cached.

**Proposed solution:** cache the composed catalog with a short TTL and invalidate on install/config change; run probes in a background refresh; keep the UI non-blocking (it already spawns a thread, but the response time is still seconds).

**Verification:** first call after launch < 1 s with a warm cache; explicit Refresh reports a progress state.

### M-17 — Most engines cannot be loaded/unloaded or tested

**Evidence:** `runtime_action` literal accepts only `voxcpm2`/`fish_drama3`; `snapshot()` marks others `batch-managed` or `adapter-managed / not measured`.

**Root cause:** retained-runtime support was built per engine.

**Proposed solution:** generalize a provider lifecycle interface (`probe`, `load`, `unload`, `health`) and expose it only where the adapter supports it; otherwise show "starts per job" explicitly (already done).

**Verification:** lifecycle controls appear only for engines that implement them; no dead buttons.

### M-18 — Python-version contract is contradictory

**Evidence:** docs say Python 3.11+; the backend uses `audioop` ([audio_qc.py](../../../backend/forge/tools/audio_qc.py)) which was removed in Python 3.13; Setup accepts only 3.11 (`py -3.11` or exact 3.11). `requirements.txt` uses ranges, not a lock.

**Root cause:** documentation drifted from the executable contract.

**Proposed solution:** declare and enforce one supported range (e.g. 3.11–3.12), include a runtime version check in the app, and replace `audioop` or keep the pin explicit.

**Verification:** the app refuses an unsupported interpreter with a clear message; the supported versions pass the backend tests.

### M-19 — Backend discovery can fall back to a compile-time developer path

**Evidence:** `service::root()` falls back to `CARGO_MANIFEST_DIR/../..` if no ancestor contains `scripts/backend.py` ([service.rs:11-17](../../../crates/ui-egui/src/dubforge/service.rs#L11)). In a misassembled package this points at the build machine.

**Root cause:** convenience fallback for development.

**Proposed solution:** in release builds, refuse with "package incomplete" instead of using a compile-time path; keep the fallback behind `debug_assertions`.

**Verification:** move the exe away from `backend/` and confirm a precise packaging error, not a developer path.

### M-20 — Data-folder fallback and relocation

**Evidence:** if `<package>/data` is not writable, the app uses `%LOCALAPPDATA%\DubForge Studio` ([service.rs:30-37](../../../crates/ui-egui/src/dubforge/service.rs#L30)) — the legacy name. There is no UI to move an existing data folder.

**Root cause:** branding/capability legacy plus no migration tool.

**Proposed solution:** keep the folder name stable for compatibility, but show the actual path in Setup and offer a supported relocation/import path with a copy-and-verify step.

**Verification:** a read-only install location still launches and shows where data lives; relocation preserves projects.

## P3 — minor improvements

- **M-21:** `WINDOWS-ALPHA.md` ("requires separately installed Python/FFmpeg") and the final acceptance goal ("no manual Python") describe different products. Mark the alpha as a developer build and publish the target experience separately.
- **M-22:** `python -m forge models` only lists/recommends; add `models install|verify|remove` when the service exists.
- **M-23:** rename `recognized_models` to `recognized_bundles` or make it comprehensive; today the name implies more than it does.

---

# E. Missing Dependency and Runtime Setup

## E1. What the packaged app ships vs needs

| Component | In release ZIP? | Installed by Setup? | Required by |
|---|---|---|---|
| `DubCraft.exe` (80.9 MB) | Yes | n/a | App |
| Python service (`backend/forge`, 67 modules) | Yes | n/a | App |
| `scripts/backend.py` | Yes | n/a | App |
| `backend/requirements.txt` | Yes | Yes, into `.venv` | Service |
| Python 3.11 interpreter | **No** | **No** — must pre-exist | Everything |
| pip / internet | **No** | Used by Setup | Service deps |
| `fastapi`, `uvicorn`, `numpy`, `soundfile`, `pydantic` | No | Yes | Service |
| PyTorch (+ CUDA wheels) | No | **No** | TTS, ASR, UVR, WhisperX |
| torchaudio / transformers / funasr / onnxruntime / audio-separator | No | **No** | Model adapters |
| FFmpeg / FFprobe | No | **No** — PATH required | Media, previews, audio extraction, Fish WAV normalize |
| Visual C++ x64 redistributable | No | **No** — guided only | PyTorch |
| NVIDIA driver / CUDA runtime | No | **No** — user | GPU inference |
| UVR application + models | No | No | Separation |
| VoxCPM2 venv + weights | No | No | Script & Dub |
| Libra venv + weights | No | No | Script & Dub |
| Kitten venv + weights | No | No | Script & Dub |
| Fish runtime + quantized model | No | No | Script & Dub |
| Maya venv + HF snapshot | No | No | Script & Dub |
| MOSS venv + package + weights | No | No | Multi-speaker ASR |
| WhisperX interpreter + model | No | No | Chinese alignment |
| LFM3 server + GGUF | No | No | AI Visual |
| WeMM runtime + GGUFs | No | No | AI Visual |
| Voice references / projects | No (by design) | n/a | User data |

## E2. Version pinning and reproducibility

| Area | Current state | Risk |
|---|---|---|
| Core service | `requirements.txt` ranges | A future release can install incompatible versions |
| Model runtimes | No lock files in repo; versions recorded only in task reports | Not reproducible |
| Torch / CUDA | Libra report records torch 2.8.0+cu128; VoxCPM runtime version not recorded | RTX 50-series needs CUDA 12.8+/PyTorch 2.7+; other providers may ship older torch |
| WhisperX alignment model | Chosen dynamically by language | Model can change without app change |
| UVR models | Discovered from external installation | Model set differs per machine |
| Cloud providers | Remote model list | Changes at provider discretion |

## E3. Dependency conflicts

The backend imports at least 18 third-party families (`torch`, `transformers`, `onnxruntime`, `audio_separator`, `funasr`, `whisperx`, `voxcpm`, `kittenml`, `libra_tts`, `maya3`, `moss_transcribe_diarize`, `av`, `scipy`, `yaml`, `onnx`, `soundfile`, `numpy`, `fastapi`/`pydantic`/`uvicorn`). These are not guaranteed compatible in one environment. The project already works around this by expecting separate interpreters per provider. The correct product design is **explicit per-family isolation**, not one shared global environment.

Recommended policy:

1. Base service environment: only the core five packages, pinned with hashes.
2. One environment per model family, created from a lock file, stored under `<data>/runtimes/<family>/`.
3. Never install model dependencies into the app's global Python.
4. Delete an environment with its model on uninstall; never delete a user-provided external environment.
5. Record the interpreter path and package versions in the install ledger.

---

# F. Clean Installation and Packaging Problems

## F1. What the published alpha actually is

| Fact | Value | Evidence |
|---|---|---|
| Release | `v0.1.0-alpha.1`, pre-release, 2026-12-11 | GitHub API |
| Asset | `DubCraft-Studio-Windows-x64.zip` | 30,438,717 B |
| Checksum asset | `SHA256SUMS.txt` | 175 B |
| Extract size | 88 files, 79 MB | Downloaded and listed |
| Exe | 80,881,664 B | Release inspection |
| Backend | 67 Python files, byte-identical to this working tree modulo CRLF | `diff -rq --strip-trailing-cr` |
| Models / runtimes | **none** | Release listing |
| Installer / updater / signing | **none** | Release listing |

## F2. First-launch trace and failure points

| Step | What happens | Fails when |
|---|---|---|
| 1. Download from GitHub | Private release; user verifies SHA manually | No in-app update/download |
| 2. Extract | Portable folder | Non-writable location → data in `%LOCALAPPDATA%` |
| 3. Run `Setup-DubCraft.cmd` | Requires Python 3.11 → creates `.venv` → pip installs 5 packages | No Python, no internet, pip blocked, disk full |
| 4. Run `Launch-DubCraft.cmd` | Sets `DUBFORGE_PYTHON` and starts exe | `.venv` missing → refuses |
| 5. Backend starts | `service.rs` spawns Python; waits for `/api/health` | Python/deps missing; port/lock issues; B12 stale lock still possible |
| 6. Hardware scan | `nvidia-smi`/WMI, RAM, disk, ffmpeg versions | GPU absent → reported honestly |
| 7. Setup check | ffmpeg/ffprobe/packages/writable | FFmpeg absent → not ready; model state unaffected |
| 8. Open Models | Catalog with all families, most `missing` | No install action |
| 9. Select a model | Workspace picker disables missing models | User cannot proceed |
| 10. Install a model | **No such step** | Blocked |
| 11. Configure paths | Edit `data/prepare.toml` by hand | File not created; no UI |
| 12. Inference test | Start a real job | No dedicated test; failure may be deep in the job |
| 13. Use in workspace | After restart/refresh, maybe | Caches inconsistent |

## F3. Scenario matrix (inspection, not executed natively)

| Scenario | Expected current behaviour | Verdict |
|---|---|---|
| Python not installed | Setup prints "Install 64-bit Python 3.11"; launching exe falls back to `python.exe` and fails with "Cannot start python.exe" | **Blocked** |
| FFmpeg not installed | App launches; Setup says missing; media/prepare jobs fail | **Core workflow blocked** |
| No models installed | Models lists families as missing; no remedy | **Blocked** |
| No existing config | `default.toml` used; model paths empty | **Expected**, but no path forward |
| Installed on another drive | Portable root; data beside exe; likely works | **Likely OK, untested** |
| Username with spaces/Unicode | Python/Rust paths generally support it; no test; model paths in TOML may need quoting | **Unverified** |
| Internet interrupted during setup | pip fails; partial `.venv` may remain; next run reuses it if `python.exe` exists | **Unverified / fragile** |
| Insufficient disk | No preflight for most models; pip failure late | **Poor** |
| Model download fails | No download exists | N/A |
| Corrupt model | Detected only at inference; some adapters check file presence | **Poor** |
| Provider missing deps | Engine shows `missing-runtime` with a path hint | **Honest but not actionable** |
| Restart during setup | No transactional install state | **Unverified** |

## F4. Packaging/provenance problems

1. **Unrelated published history.** `studio` on GitHub is a root commit; this checkout is a different history. A future fix cannot simply be pushed without deciding the canonical history.
2. **Release scripts not generated by the repo.** `Setup-DubCraft.cmd` / `Launch-DubCraft.cmd` are in the ZIP but not produced by `scripts/package-dubforge-alpha.ps1`.
3. **Feature flags unrecorded.** `BUILD.txt` records the cargo command but not that `whisper`/`neural-voices` are off; the downloader is compiled out.
4. **No lock/SBOM.** Model runtime versions are not reproducible.
5. **No installer/signing/auto-update.** Explicitly acknowledged in `06-INSTALLATION...` §6.

---

# G. Model Download and Installation Problems

The desired capability set, and its current state:

| Capability | Current state | Evidence |
|---|---|---|
| Central supported-model registry | Catalog exists, but no install metadata | `model_registry.py` |
| List all supported models | Yes, including missing | `/api/models` |
| Count available/installed | Count exists; no installed/missing split in UI | `model_catalog` |
| Identify missing models | Yes via `state.status`/`installation.installed` | descriptors |
| Select individual models | Selection exists for jobs, not for installation | workspace pickers |
| Download queue | **Absent** | no route/job |
| Progress / speed / remaining | **Absent** | no route/job |
| Pause / resume | **Absent** for downloads | job system has pause for TTS/stages only |
| Cancel / retry | **Absent** for installs | — |
| Checksum / integrity | **Absent** for model files | no manifest |
| Extraction | **Absent** | — |
| Automatic configuration | **Absent** | manual TOML |
| Automatic registration | **Absent** | — |
| Health check | **Absent** | no test route |
| Repair / reinstall | **Absent** | — |
| Uninstall | **Absent** | — |
| Custom model storage | Yes (base folder) | `PUT /api/system/model-storage` |
| Import existing model folder | Only WeMM/Libra recognized | `recognized_storage` |
| Persistent install state | **Absent** (no ledger) | — |
| Offline after setup | Works if manually provisioned | — |
| Clear errors | Good adapter-level reasons; no install errors | `state.reason` |

**Root cause:** the install lifecycle was never implemented; the registry is a read-only projection.

---

# H. Workspace Integration Problems

| Workspace | Model(s) | How selected | Missing-model behaviour | Opens Models? | Install → immediate availability? | Restart needed? |
|---|---|---|---|---|---|---|
| **Prepare — separation** | Discovered UVR files | `GET /api/separation/models`; vocal/background combos | "Unavailable"; start disabled with a reason | No | After external install + "Refresh models" in Prepare | Backend re-reads config; UI catalog cached until refresh |
| **Prepare — transcription** | SenseVoice / MOSS | `GET /api/asr/engines`; single/multi toggle | Engine rows filtered to `available`; "Choose an installed ASR model…" | No | Fetch happens at app data load; no per-workspace refresh | Likely restart or project reload |
| **Casting** | None (uses transcript + voice assignments) | n/a | n/a | n/a | n/a | n/a |
| **AI Visual / Explanation** | LFM3 / WeMM | `GET /api/projects/{slug}/analysis/runtime`; combo enabled when `installed` or `ready` | Row disabled; "installed/ready" false; analysis button blocked | No | No install path | Server must be started externally |
| **Script & Dub** | Libra, VoxCPM2, Kitten, Fish, Maya, cloud | `GET /api/tts/engines`; local/cloud + clone/builtin filters | Disabled row with `reason` on hover; "No registered models for this language" | No (cloud configure only) | Catalog cached in `app.studio.data.engines`; Retry button on error | Often yes |
| **Voice Studio** | Same TTS engines | `GET /api/voice-studio/engines` + `/api/models/runtime` | Engine list/availability; runtime row | No | Same cache | Often yes |
| **Transcription Studio** | SenseVoice / MOSS | `GET /api/transcription-studio/engines` | Missing engines reported; start blocked | No | Same ASR catalog | Likely yes |
| **Models overlay** | All | `/api/models` | Shows missing and reason | n/a | n/a | n/a |

**Problems**

1. **No deep link.** Every workspace says "install the model" but none can open Models or preselect the model.
2. **No invalidation.** Installing externally does not notify open workspaces; some catalogs are fetched once at startup.
3. **No shared model-management component.** Each workspace has its own picker/caching logic; fixes must be repeated.
4. **Inconsistent capability gating.** TTS uses `available`; AI Visual uses `installed || ready`; ASR filters `available`; separation uses catalog membership. A shared `selectable`/`reason` contract exists in the registry but is not used uniformly.
5. **Model-per-workspace duplication.** The same engine appears in Script & Dub and Voice Studio with separate fetches; cloud configuration lives only in Models.

**Recommended architecture:** one read model (`/api/models` + `models.changed` event), one install mutation (`/api/models/{id}/install`), one shared picker component, and per-workspace deep links `models?focus=<id>`.

---

# I. Proposed Model Manager UI and User Experience

## I1. Information architecture

```
Models
├─ Setup status
│   ├─ Core runtime: Python / FFmpeg / service        [Fix]
│   ├─ GPU: name, VRAM, driver, CUDA                   [Details]
│   └─ Disk: free on model volume                      [Change folder]
├─ Installed (N)                                       [Update all] [Verify all]
│   └─ model card: name, category, size, version, health, [Test] [Repair] [Remove]
├─ Available (N)
│   └─ model card: name, category, download size, VRAM, licence, source, [Install]
├─ Queue (N)
│   └─ download/install item: progress, speed, ETA, [Pause] [Cancel] [Retry]
├─ Advanced
│   ├─ Import existing model folder…
│   ├─ Add local descriptor (models.d)…
│   └─ Cloud API providers…
└─ Storage
    └─ model folder, per-family sizes, [Open folder] [Relocate]
```

## I2. Model card (required fields)

- Name, ID, category, workspace badges.
- Installed version / available version.
- Exact download size and installed size.
- Hardware fit: GPU/CPU, VRAM requirement and free VRAM, disk free.
- Licence + source link, with a required acceptance checkbox for non-permissive/gated models.
- Dependencies (auto-installed or external).
- Status: `not installed`, `downloading`, `installing`, `installed`, `needs repair`, `incompatible`.
- Primary action and one clear reason when disabled.
- "What this enables" sentence (e.g. "Hindi multi-speaker dubbing").

## I3. Install flow

1. Click Install → confirmation sheet: size, source, licence, target folder, dependencies, hardware verdict.
2. If hardware is incompatible, disable with the reason (do not download).
3. Start a job; show progress, speed, ETA, current file.
4. On completion: verify SHA-256, extract if needed, create/validate environment, write config, register in ledger, run health check.
5. On success: mark selectable; emit `models.changed`; offer "Use in <workspace>".
6. On failure: structured error with failing file/step, [Retry], [Open log], no partial model marked installed.

## I4. First-run wizard

- Page 1: system check (with fix buttons where safe).
- Page 2: profile (CPU-first / balanced / quality) and languages.
- Page 3: recommended bundles per category, with sizes and total disk.
- Page 4: queue and health tests.
- Page 5: "Open a project" / "Open Models".

## I5. UX rules

- Never hide a supported-but-missing model; show it with an Install action.
- Never claim "installed" or "working" without a recorded health result.
- Never mix cloud availability with local installation.
- Every disabled control has a visible or hover reason.
- All long operations are cancellable and survive navigation.
- No terminal/pip/TOML instructions in the primary flow; keep them under "Advanced".

---

# J. Proposed Automatic Setup Architecture

## J1. Layers

```
┌──────────────────────────────────────────────────────────────┐
│ Native UI: First-run wizard + Models manager + Queue          │
└───────────────▲───────────────────────────────┬──────────────┘
                │ /api/models, /api/install-jobs│ SSE events
┌───────────────┴───────────────────────────────▼──────────────┐
│ Python service                                               │
│  model_registry (catalog + install manifest)                 │
│  installer: resolver → downloader → verifier → extractor     │
│             → environment → config → ledger → health         │
│  job_control (durable jobs, progress, pause, cancel)         │
│  hardware (device/VRAM/disk)                                 │
└───────────────▲───────────────────────────────┬──────────────┘
                │ HTTPS (allowlisted)           │ filesystem
┌───────────────┴───────────────┐   ┌───────────▼──────────────┐
│ Official sources              │   │ <data>/models/<family>/  │
│ HF / provider releases        │   │ <data>/runtimes/<family>/│
│ (pinned revision + SHA-256)   │   │ <data>/install-state.json│
└───────────────────────────────┘   └──────────────────────────┘
```

## J2. Central registry (versioned, small, reviewable)

Add an install manifest to the existing descriptor, e.g. `backend/configs/models.registry.toml` (or a JSON asset served from the repo/release; not from a model host):

```toml
schema = 1
[[model]]
id = "voxcpm2"
family = "voxcpm2"
display = "VoxCPM2"
category = "tts"
workspace = ["script-dub", "voice-studio"]
source = "https://huggingface.co/openbmb/VoxCPM2"
revision = "<pinned commit>"
license = "Apache-2.0"
gated = false
required_device = "cuda"
vram_mb = 8000
installed_size_bytes = 4960731830
dependencies = { python = "3.11", lock = "voxcpm2.lock" }
files = [
  { name = "model.safetensors", url = ".../resolve/<rev>/model.safetensors", size = 4580179968, sha256 = "..." },
  { name = "audiovae.pth",      url = ".../resolve/<rev>/audiovae.pth",      size = 376996864,  sha256 = "..." },
]
health = { command = "synthesize", text = "health check", min_bytes = 4800 }
```

Rules:

- Pinned revision + per-file size + SHA-256 for every file.
- Allowlisted hosts only (`huggingface.co`, official provider release hosts).
- No remote scripts, installers or shell commands from the manifest.
- Licence and gating fields are required; a gated model requires user action.
- Descriptors without install metadata stay catalog-only and cannot be installed.
- Manifest itself is versioned and checksummed in the repo/release.

## J3. Download and install pipeline

1. **Resolve**: validate model, hardware, disk, licence, target volume.
2. **Plan**: list files, total size, target paths, required environment.
3. **Download** to `<target>/.staging/<job-id>/` with HTTP Range resume where supported.
4. **Verify** size + SHA-256 before accepting each file.
5. **Extract** archives with a safe extractor (no absolute/traversal paths).
6. **Environment**: create `<data>/runtimes/<family>/` from a pinned lock; hash-verify wheels; never touch the base service env.
7. **Configure**: write resolved paths into `data/prepare.toml` (atomic write) or a family-specific config fragment.
8. **Register**: update `install-state.json` with model ID, version, source, files, environment, install time, health.
9. **Health**: start the runtime, run a minimal inference, record device and output; unload.
10. **Notify**: emit `models.changed`; enable pickers immediately.

Failure at any step leaves the previous working install untouched and the staging folder removable.

## J4. Dependency bootstrap

| Component | Recommended |
|---|---|
| Python | Ship a private 3.11–3.12 embeddable runtime under `runtimes/python/`, or a signed standalone; detect and use it before PATH |
| Core packages | Install from a hash-pinned lock (`requirements.lock`) into the service venv |
| FFmpeg/FFprobe | Ship known-good binaries under `tools/ffmpeg/`; set `FORGE_FFMPEG`/`FORGE_FFPROBE`; let users override |
| VC++ runtime | Detect `vcruntime140.dll`/`msvcp140.dll`; if missing, guide to Microsoft's installer (can't silently install without elevation) |
| CUDA driver | Detect; direct to NVIDIA driver page; never bundle a driver |
| Per-model envs | `uv` or `venv` + lock; isolated per family; stored under data |
| Optional tools | UVR, WeMM runtime, LFM3 server: install as model-specific bundles, not global |

## J5. Reuse map

| Need | Reuse |
|---|---|
| Job/progress/cancel | `backend/forge/job_control.py` |
| Events to UI | Existing SSE `/api/projects/{slug}/events` pattern; add a global models event |
| Hardware | `hardware.py` (add disk per target volume, required device) |
| Registry | `model_registry.py` (add install manifest merge) |
| Checksums/atomic IO | `hashing.py`, `atomicio.py` |
| Download pattern | `crates/speech/src/models.rs` (pinned URL + size + SHA + progress) |
| Cloud credentials | DPAPI via `cloud_tts._protect` |
| Retention/lifecycle | `model_runtime.py` / `fish_runtime.py` |

## J6. Offline and portability

- All installed state lives under the model/data root and is portable.
- Export/import a model bundle: manifest + files + hashes; verify on import.
- No network needed after setup; cloud is optional.
- Import an existing folder: scan for known bundles, verify required files, adopt without copying.

---

# K. Security, Licensing and Download Integrity

## K1. Current positives

- `models.d/*.toml` is parsed as data only; no import/execute ([model_registry.py:16-17](../../../backend/forge/model_registry.py#L16)).
- Cloud keys are DPAPI-encrypted per user; no plaintext ([cloud_tts.py:56-80](../../../backend/forge/tools/cloud_tts.py#L56)).
- The backend binds loopback only; optional `FORGE_TOKEN`.
- Project take integrity uses SHA-256.
- The release provides `SHA256SUMS.txt`.
- The Rust speech catalogue verifies SHA-256 before atomic rename.

## K2. Gaps

| Gap | Risk | Fix |
|---|---|---|
| No manifest/checksum for manual model installs | Corrupt/tampered weights | Manifest + verify action |
| No allowlist for future downloads | Remote code/SSRF if implemented naively | Host allowlist + fixed URL templates |
| No gated-model flow | Users may paste tokens insecurely | Detect 401/403, explain licence, accept locally, store token with DPAPI |
| No licence inventory | Redistribution/compliance risk | Per-model licence + acceptance; never bundle non-permissive weights |
| UVR runner may fetch model data from GitHub | Unverified source | Keep UVR's own downloader inside UVR, or pin the metadata file |
| No SBOM | Supply-chain opacity | Generate lock/SBOM per release |
| No signed installer | SmartScreen/trust | Sign when distribution leaves the private alpha |

## K3. Licensing facts verified in this audit

| Model family | Licence asserted | Source |
|---|---|---|
| Libra-TTS | Apache-2.0 | HF tags + Task 011.3 |
| VoxCPM2 | Apache-2.0 | HF tags |
| Maya 2 Native | Apache-2.0 | HF tags |
| WeMM Video 2B | Apache-2.0 | HF tags + code |
| MOSS-Transcribe-Diarize | Apache-2.0 | HF tags |
| LFM3-Omni | `other` (review upstream LFM licence) | HF tags |
| KittenTTS 2 | `other` | HF tags |
| SenseVoiceSmall | `other` (review upstream) | HF tags |
| Fish Drama 3 | `other` | HF tags |
| UVR models | Per model (varies; some non-commercial) | UVR model cards |
| Whisper / Kokoro (FilmCraft) | MIT/Apache-2.0; Apache-2.0/BSD | Code comments |

**Do not redistribute any weight until its licence is reviewed and recorded.** The alpha correctly bundles none.

## K4. Integrity recommendation

- Pin every file to a revision, exact byte size and SHA-256.
- Download to a staging directory; verify before moving.
- Verify on every app start only if cheap (size) and on demand full SHA.
- Record hashes in the install ledger; "Verify" compares.
- Never execute anything from a downloaded archive.
- Sign the registry manifest; verify its signature before use (optional but recommended for public distribution).

---

# L. Hardware Compatibility

## L1. Detection

`hardware.scan()` reports OS/CPU/RAM, NVIDIA GPUs via `nvidia-smi`, other adapters via WMI (VRAM lower bound), disk, ffmpeg/ffprobe, and Python packages ([hardware.py:203-232](../../../backend/forge/hardware.py#L203)). It explicitly marks DirectML as detected-but-unused. Profiles (`compatibility`, `balanced`, `quality`, `custom`) change ranking only ([hardware.py:235-268](../../../backend/forge/hardware.py#L235)).

## L2. Per-model hardware

| Model | Device | VRAM estimate | CPU | Notes |
|---|---|---|---|---|
| Libra | CUDA only | 3,400 MB | No | torch 2.8.0+cu128; RTX 50-series compatible in the tested runtime |
| VoxCPM2 | CUDA only | 8,000 MB | No | retained worker; OOM surfaced |
| KittenTTS2 | CUDA only | 4,500 MB | No | — |
| Maya 2 | CUDA only | 9,200 MB | No | — |
| Fish Drama 3 | CUDA (8 CPU-expert layers) | 14,000 MB (12,000 at 24 layers) | Partial offload only | close to a 16 GB card's usable VRAM |
| SenseVoice | CUDA | not asserted; worker guard ~2,500 MB free | No | — |
| MOSS | CUDA | not asserted | Only `--allow-cpu` | GPU required by default |
| WhisperX align | CUDA if available | unknown | Yes, silent fallback | records device in output |
| UVR separation | CUDA or CPU | per model | Yes, explicit `allow_cpu` | no silent fallback |
| LFM3 | CUDA | not asserted | No | 2.2 GB Q8 files; runtime memory unknown |
| WeMM | CUDA | not asserted | No | ~5.0 GB Q4 files; runtime memory unknown |

## L3. Problems

1. **`evaluate()` conflates unknown VRAM with no requirement** → false compatibility on CPU-only machines (M-12).
2. **No per-model CPU variant declaration.** "CPU compatibility" cannot be answered from the registry.
3. **Silent fallback exists in WhisperX alignment** (CUDA if available, else CPU) and is not reported to the user except in the alignment result.
4. **AMD/Intel:** detected, but no adapter uses DirectML; the UI must not imply support.
5. **RTX 50-series:** the Libra runtime is known good (cu128); other provider runtimes may ship older torch and fail on `sm_120`. Each install must declare its runtime CUDA requirement and verify at load.
6. **No execution-device evidence.** The registry should record the device the health check actually used (`torch.cuda.is_available()`, model parameter device, provider-reported device).

## L4. Recommendation

- Add `required_device`, `supported_devices`, `cpu_variant`, `vram_mb`, `vram_verified`, `runtime_cuda`.
- Make `device_types` a hard gate.
- Record and display health-check device evidence.
- Offer a CPU-only profile that selects only models with a real CPU path (today: separation with `allow_cpu`, WhisperX alignment, cloud TTS).
- Never claim acceleration from GPU detection alone.

---

# M. Implementation Tasks and Dependencies

Recommended sequencing. Each task is independently reviewable; do not start the next until the owner accepts the previous, per `QA-09`.

| ID | Task | Depends on | Primary files | Done when |
|---|---|---|---|---|
| **I-01** | Reconcile release provenance and branch policy | — | `scripts/package-dubforge-alpha.ps1`, CI | One canonical branch; tag builds the ZIP; `BUILD.txt` records commit + features |
| **I-02** | Install manifest schema + entries for all supported families | I-01 | `backend/configs/models.registry.toml` (new), `model_registry.py` | Every local model has files, URL, size, SHA, licence, deps, health |
| **I-03** | Installer service: resolve, download, verify, extract, register, ledger | I-02 | new `backend/forge/installer.py`; `system_api.py`; `job_control.py` | Jobs with progress/cancel/resume; SHA verified; state persisted |
| **I-04** | Environment factory (pinned per-family venvs) | I-03 | new `backend/forge/environments.py`; lock files | Two conflicting providers install side by side |
| **I-05** | Config writer + import-existing-folder | I-03 | `paths.py`, `installer.py`, `MODEL-ADAPTERS.md` | No manual TOML; `uvr_models` honored |
| **I-06** | Health checks and repair | I-03/I-04 | `installer.py`, adapters | Test/repair/uninstall per model; ledger records device/result |
| **I-07** | Models UI: installed/available/queue/storage | I-03 | `utilities.rs`, `dubforge.rs`, `service.rs` | Install from UI; progress; errors; no dead controls |
| **I-08** | First-run wizard + dependency bootstrap | I-03, I-07 | `service.rs`, `utilities.rs`, packaging | Fresh VM reaches first successful inference |
| **I-09** | Workspace integration + `models.changed` | I-07 | each workspace picker | Install enables model without restart; deep links |
| **I-10** | Hardware/device correctness | I-02 | `model_registry.py`, `hardware.py` | CPU-only machines get correct verdicts; device evidence shown |
| **I-11** | Security/licence gate + registry signing | I-02 | `installer.py`, docs | Gated models, licence acceptance, allowlist, signed manifest |
| **I-12** | Clean Windows VM acceptance | all | test harness | Checklist in Section O passes |

**Reuse, don't duplicate:** do not build a second downloader if the Rust catalogue/downloader can be generalized. If the Python installer is chosen, port its pattern (pinned URL + size + SHA + atomic rename) and retire or ignore the Rust one for DubCraft models.

**Do not do yet:** auto-download all models, paid inference, cloud by default, model benchmarking claims, or a redesign of the editor. The existing native Rust/egui UI, project format and FilmCraft architecture stay intact.

---

# N. Acceptance Criteria

A release is acceptable only when all of the following are demonstrated on an independent clean Windows machine.

## N1. Installation

- [ ] Download, checksum verification and extraction require no terminal.
- [ ] Launching `DubCraft.exe` starts the backend without a preinstalled Python or FFmpeg.
- [ ] First-run wizard completes and reaches a usable project.
- [ ] At least one model from each of ASR, TTS, separation and vision installs from inside the app.
- [ ] No manual pip, Python, TOML or path editing is required.
- [ ] A user can choose a custom model folder and install there.
- [ ] Disk, network and permission failures produce actionable messages; no partial model is marked installed.

## N2. Model management

- [ ] Models lists all supported models, with counts of installed/available.
- [ ] Missing models are visible and installable.
- [ ] Download shows progress, speed and remaining size; pause/cancel/retry work where supported.
- [ ] Every file is size- and SHA-verified.
- [ ] Installed models are registered and immediately usable in their workspace.
- [ ] Health check proves real inference on the recorded device.
- [ ] Repair, reinstall and uninstall work; uninstall removes only app-managed files.
- [ ] Restarting the app preserves installed state and availability.

## N3. Hardware

- [ ] CUDA-only models are refused on a CPU-only machine with a clear reason.
- [ ] A model that fits the GPU installs and runs on the GPU; the device is shown.
- [ ] Insufficient VRAM is reported honestly, not as "compatible".
- [ ] AMD/Intel machines do not get CUDA claims.

## N4. Offline and portability

- [ ] After installation, the app works offline (local models).
- [ ] Cloud TTS remains optional and clearly labeled.
- [ ] The package runs from any writable drive and a path with spaces/Unicode.
- [ ] Importing an existing model folder works and does not move user files.

## N5. Quality gates

- [ ] `python -m pytest backend/tests -q` green.
- [ ] `cargo test` for touched crates green.
- [ ] OpenAPI snapshot updated only for deliberate routes.
- [ ] No hard-coded developer paths or credentials.
- [ ] Licence inventory complete for everything shipped or downloaded.

---

# O. Clean Windows Testing Checklist

Use a fresh Windows 11 VM (no Python, no FFmpeg, no models, no repository). Record each result as PASS/FAIL with a screenshot or log.

## O1. Baseline

| # | Step | Expected |
|---|---|---|
| 1 | Verify ZIP SHA-256 against `SHA256SUMS.txt` | Match |
| 2 | Extract to `C:\Users\<name with space>\DubCraft Test` | Extraction succeeds |
| 3 | Launch `DubCraft.exe` directly (no setup script) | App starts or gives a guided fix, not a bare Python error |
| 4 | Confirm backend health | `/api/health` OK |
| 5 | Open Settings → Local setup | Shows Python/FFmpeg/model-folder state with remedies |

## O2. Dependency scenarios

| # | Scenario | Expected |
|---|---|---|
| 6 | Python absent | App bootstraps its own runtime, or guides with one button |
| 7 | FFmpeg absent | Bundled FFmpeg is used; no manual PATH edit |
| 8 | VC++ runtime absent | Detected; guided install; no silent crash |
| 9 | No internet | Local install path explains; no hang |
| 10 | Internet drops mid-download | Resume or clean retry; no corrupt acceptance |
| 11 | Disk nearly full | Refused before write, with numbers |
| 12 | Data folder read-only | Falls back and explains; projects still work |

## O3. Model scenarios

| # | Scenario | Expected |
|---|---|---|
| 13 | No models installed | Models shows available models and Install buttons |
| 14 | Install SenseVoice | Progress, SHA check, registered, health test, usable in Prepare |
| 15 | Install Libra or VoxCPM2 | Health test synthesizes audio; usable in Script & Dub |
| 16 | Install a vision model | Server/runtime installed; AI Visual test run succeeds |
| 17 | Install a separation model | Discovered in Prepare; separation runs |
| 18 | Uninstall one model | Files removed; others unaffected; workspace disables it |
| 19 | Corrupt a model file | Verify reports corruption; repair works |
| 20 | Import an existing folder | Recognized without copying |

## O4. Workflow

| # | Scenario | Expected |
|---|---|---|
| 21 | Create a project from a disposable source | Prepare opens |
| 22 | Install a model while a workspace is open | Workspace picker enables it without restart |
| 23 | Run one real dub line | Real audio, correct device |
| 24 | Restart the app | Project and model state persist |
| 25 | Move the package to another drive | Models still resolve or are re-located |

## O5. Evidence to record

- Screenshots of the wizard, Models (before/after install), queue, health result, workspace picker.
- `backend.log`, install ledger, checksums.
- Device evidence from the health check.
- Exact Windows version, GPU/driver, username path, locale.

**Do not mark any item PASS from source inspection alone.** Each row needs a real VM run.

---

# P. GitHub Update and Release Plan

## P1. Repository hygiene

- Keep the source repository lightweight. Never commit weights, runtimes, `.venv`, `data/`, `qa/` or `target/`.
- The release ZIP is already ~30 MB; keep it that way. Models come from official sources at install time.
- Publish a small, versioned registry manifest (a few KB) with the app or as a release asset.
- Do not store credentials. Gated-model tokens are user-local, DPAPI-encrypted.
- Add a licence inventory and SBOM to the release assets.

## P2. Branch and provenance

1. Decide the canonical history. Today the published `studio` is root commit `608273c`; this checkout is an unrelated history.
2. Either:
   - make the sanitized snapshot canonical and port development commits into it, or
   - rewrite the public branch from the development history and force-push once, with owner approval.
3. Build releases from a tag in CI, not from a local folder.
4. Commit the packaging script that actually produces `Setup-DubCraft.cmd`, `Launch-DubCraft.cmd`, `INSTALL.md` and `SHA256SUMS.txt`.
5. Record in `BUILD.txt`: commit, cargo command, **feature flags**, Rust version, Python runtime version, registry schema version.

## P3. Release contents (target)

```
DubCraft-Studio/
  DubCraft.exe
  Launch-DubCraft.cmd
  INSTALL.md
  BUILD.txt
  SHA256SUMS.txt
  backend/…                 # service
  scripts/backend.py
  runtime/python/…          # private interpreter (new)
  tools/ffmpeg/…            # ffmpeg/ffprobe (new)
  backend/configs/default.toml
  backend/configs/models.registry.toml
  docs/dubforge/…
  licenses/…
```

## P4. Model distribution

| Model | Distribution |
|---|---|
| Libra | Hugging Face `Ekam/Libra-TTS`, pinned revision; model files + runtime |
| VoxCPM2 | HF `openbmb/VoxCPM2`, pinned |
| KittenTTS2 | HF `KittenML/kitten-tts-2`, pinned; declare the required subset |
| Fish Drama 3 | Official Fish runtime + quantized bundle; licence gate |
| Maya 2 | HF `maya-research/maya2-native`, pinned snapshot |
| SenseVoice + VAD | HF `FunAudioLLM/SenseVoiceSmall` + ModelScope VAD |
| MOSS | HF `OpenMOSS-Team/MOSS-Transcribe-Diarize` + pinned package |
| WhisperX align | Pin the alignment model or declare optional |
| UVR | Preferred: DubCraft-managed folder with approved models; fallback: import UVR |
| LFM3 | HF `LiquidAI/LFM3-Omni-2B-GGUF`, Q8 files |
| WeMM | HF `tencent/WeMM-Video-2B-GGUF` + native runtime bundle |
| Cloud | Provider API only; no weights |

## P5. Release cadence

- `alpha.2`: installer service + Models UI + clean VM proof (no all-model automation).
- `alpha.3`: dependency bootstrap + per-family environments + import/repair.
- `beta.1`: full supported catalogue, signed installer, licence review, offline verification.
- Every release: registry schema version, model compatibility matrix, checksums, known issues.

## P6. Stop conditions

Do not publish a new release until:

- the clean VM checklist in Section O passes for at least one model per category;
- no manual Python/pip/TOML step is required for the tested path;
- the published commit and ZIP contents are reproducible;
- the licence inventory covers every shipped/downloaded artifact.

---

# Appendix A — Evidence Log

| Action | Result |
|---|---|
| `git status` / `git log` | Branch `studio`, HEAD `9f3094e`; many modified/untracked files; no remote configured |
| `gh release list/view --repo golubhaiyaoffice-hue/dubcraft-studio` | One pre-release `v0.1.0-alpha.1`; assets ZIP (30,438,717 B), `INSTALL.md`, `SHA256SUMS.txt` |
| `gh api .../commits/608273c` | Root commit, 2026-12-11, "Publish sanitized DubCraft Studio development baseline" |
| `gh api .../branches` | `studio` = `608273c`; plus a dependabot branch |
| Download ZIP to `%TEMP%`, `unzip`, listing | 88 files, 79 MB, no models/runtimes/.venv; includes `DubCraft.exe` (80,881,664 B), backend, scripts, docs |
| `diff -rq --strip-trailing-cr backend/forge <release>/backend/forge` | **identical** (67 Python files); config, requirements, `scripts/backend.py` identical |
| `python -I` AST import scan of `backend/forge` | 18+ third-party families; model deps not in `requirements.txt` |
| Read-only `model_registry.descriptors()` with `backend/configs/default.toml` | 59 rows in 3.05 s; all local `install.mode=manual`; local engines mostly `missing-runtime`/`unavailable` |
| `grep` for download/install routes | None in the HTTP surface; OpenAPI snapshot has 111 paths, no install path |
| `grep` for `uvr_models` | Read by `paths.py` only; separation ignores it |
| `grep` for `<machine-local-model-root>` | None (old B17 closed) |
| HF API metadata for 9 repos | Repo IDs, file lists, sizes, licence tags recorded in Section C |
| Native app launch | **Not run** |
| Model inference | **Not run** |

# Appendix B — Unverified / Open

1. Native Models UI behaviour in the published binary (the backend matches, the Rust source does not).
2. Any clean Windows VM result.
3. Real inference on models other than those recorded in earlier task reports.
4. Exact VAD size, WhisperX alignment model and licence, and provider-specific runtime versions.
5. UVR model licences per file.
6. Unicode/spaces path behaviour on a clean machine.
7. Whether a partial `.venv` from an interrupted Setup is reusable.
8. Whether the B12 orphan-lock recovery is sufficient on a clean machine (unchanged by this audit).

# Appendix C — Key File Index

| Concern | File |
|---|---|
| Capability registry | [backend/forge/model_registry.py](../../../backend/forge/model_registry.py) |
| Legacy model config probe | [backend/forge/models.py](../../../backend/forge/models.py) |
| Hardware | [backend/forge/hardware.py](../../../backend/forge/hardware.py) |
| Model routes | [backend/forge/system_api.py](../../../backend/forge/system_api.py) |
| Runtime/lifecycle routes | [backend/forge/prepare_api.py](../../../backend/forge/prepare_api.py) |
| TTS engines | [backend/forge/tools/tts_engines.py](../../../backend/forge/tools/tts_engines.py) |
| ASR engines | [backend/forge/tools/asr_engines.py](../../../backend/forge/tools/asr_engines.py) |
| Separation | [backend/forge/tools/separation.py](../../../backend/forge/tools/separation.py) |
| Vision models | [backend/forge/tools/vision_models.py](../../../backend/forge/tools/vision_models.py), [ai_visual.py](../../../backend/forge/tools/ai_visual.py) |
| Cloud TTS | [backend/forge/tools/cloud_tts.py](../../../backend/forge/tools/cloud_tts.py) |
| Runtime ownership | [backend/forge/model_runtime.py](../../../backend/forge/model_runtime.py) |
| Paths/config | [backend/forge/paths.py](../../../backend/forge/paths.py) |
| Launcher | [scripts/backend.py](../../../scripts/backend.py), [crates/ui-egui/src/dubforge/service.rs](../../../crates/ui-egui/src/dubforge/service.rs) |
| Models UI | [crates/ui-egui/src/dubforge/utilities.rs](../../../crates/ui-egui/src/dubforge/utilities.rs), [dubforge.rs](../../../crates/ui-egui/src/dubforge.rs) |
| Packaging | [scripts/package-dubforge-alpha.ps1](../../../scripts/package-dubforge-alpha.ps1), [scripts/setup-dubforge-alpha.ps1](../../../scripts/setup-dubforge-alpha.ps1) |
| Existing Rust download pattern | [crates/speech/src/models.rs](../../../crates/speech/src/models.rs), [crates/tts/src/catalog.rs](../../../crates/tts/src/catalog.rs) |
| Architecture notes | [docs/dubforge/handover/03-MODEL-AND-HARDWARE-ARCHITECTURE.md](../handover/03-MODEL-AND-HARDWARE-ARCHITECTURE.md), [06-INSTALLATION-AND-RELEASE-READINESS.md](../handover/06-INSTALLATION-AND-RELEASE-READINESS.md) |
