# 03 — Model and hardware architecture

The goal of this layer is narrow and boring: **the app must decide what it can do
on this machine from facts, not from the developer's machine.** No auto-download,
no paid inference, no cloud call, no silently executing third-party code.

Three modules do the work:

| Module | Answers |
|---|---|
| `backend/forge/hardware.py` | What is this machine? (OS, CPU, RAM, GPU, VRAM, disk, ffmpeg, Python packages) |
| `backend/forge/model_registry.py` | What models exist, what can they do, will they run here, what are their parameters? |
| `backend/forge/prepare_api.py` (`/api/models*`, `/api/system/*`) | The same, over HTTP |

Everything is read-only and best-effort. A fact that cannot be established is
reported as `null` **with a reason** — never as a guess. That rule is the whole
design.

---

## 1. Adapters are authoritative, descriptors are derived

The existing runtime adapters stay exactly where they are:

| Adapter name | Module | Kind |
|---|---|---|
| `tts_engines` | `tools/tts_engines.py` | registry of TTS engines, run through `gpu_worker` |
| `asr_engines` | `tools/asr_engines.py` | registry of ASR engines |
| `separation_runner` | `tools/separation.py` + `worker/separation_runner.py` | UVR/MDX models discovered from disk |
| `vision_http` | `tools/ai_visual.py` | HTTP call to the configured vision server |

`model_registry.ADAPTERS` is the closed set of adapters this build can execute.
A model descriptor names one of them. If it names anything else, the descriptor is
still listed (so the operator can see it) but marked:

```json
"state": {"available": false, "selectable": false,
          "status": "unsupported-adapter",
          "reason": "No adapter named 'whisper_cpp' in this build",
          "next_action": "Ship an adapter for this architecture first."}
```

That is the "extensible without editing source elsewhere" rule: **to add a model
of a known family, add a descriptor; to add a new family, add an adapter.** The
UI never needs a change for either.

Built-in descriptors are *derived from* the adapters at request time — the TTS
list comes from `tts_engines`, the ASR list from `asr_engines`, the separation
list from whatever `.onnx`/`.ckpt` files the configured UVR models folder
actually contains, the vision entry from `[vision]`. So the registry cannot drift
away from what the app can run.

`models.d/*.toml` files (looked up in `<package>/models.d` and
`backend/configs/models.d`) add descriptors. They are parsed as data. **Nothing
from that directory is imported or executed.**

---

## 2. The built-in catalog on this machine

Reported by `GET /api/models` (10 descriptors):

| id | category | capabilities | adapter | evaluated state |
|---|---|---|---|---|
| `voxcpm2` | tts | tts, voice_clone | tts_engines | ready |
| `kitten_tts2` | tts | tts, voice_clone | tts_engines | ready |
| `fish_drama3` | tts | tts, voice_clone | tts_engines | **blocked-vram** (needs 14 000 MB) |
| `maya2` | tts | tts, voice_clone | tts_engines | ready |
| `sensevoice` | asr | transcription, transcription.single, alignment | asr_engines | available |
| `moss` | asr | transcription, transcription.multi, diarization | asr_engines | available |
| `Kim_Vocal_2.onnx` | separation | separation | separation_runner | installed |
| `MDX23C-8KFFT-InstVoc_HQ.ckpt` | separation | separation | separation_runner | installed |
| `UVR-MDX-NET-Inst_HQ_3.onnx` | separation | separation | separation_runner | installed |
| `LFM3-Omni-2B-Q8_0` | vision | video_understanding | vision_http | **unreachable** (server not running) |

Read the last column carefully before writing UI copy:

- `ready` / `available` / `installed` means the adapter and the artifacts were
  found **on this machine**.
- `blocked-vram` means the model is installed but needs more VRAM than is free.
- `unreachable` means the vision HTTP server did not answer.
- `missing-config` means this data root has no `prepare.toml` entry for it.

`available: false` always means **do not offer it**, and `state.reason` says why.
`selectable: false` mirrors it.

### Descriptor shape

```json
{
  "id": "voxcpm2", "display": "VoxCPM2", "category": "tts",
  "capabilities": ["tts", "voice_clone"],
  "languages": ["zh", "hi", "en"],
  "runtime": {"adapter": "tts_engines", "device": "cuda", "kind": "worker"},
  "installation": {"installed": false, "managed": "external",
                   "source": "Configured installation (data/prepare.toml)",
                   "license": "See upstream model licence",
                   "redistribution": "not bundled; user-supplied"},
  "hardware": {"vram_required_mb": 8000, "vram_required_verified": false,
               "device_types": ["cuda"], "free_vram_mb": 13212, "total_vram_mb": 16303},
  "parameters": {"seed": {"label": "Seed", "default": 123, "min": 0,
                          "max": 2147483647, "step": 1, "type": "integer"}},
  "state": {"available": true, "selectable": true, "resident": false, "status": "ready"},
  "evaluation": {"model": "voxcpm2", "state": "compatible",
                 "blockers": [], "unknowns": [], "requirement_verified": false}
}
```

`installation` is deliberately explicit about licensing and redistribution:
**DubForge bundles no weights.** A release ships code; the operator installs
models under their own licences. No descriptor may claim otherwise.

`hardware.vram_required_verified: false` is honest: the numbers are the models'
documented/observed footprints, not measurements taken by this build. The UI
should show a requirement, not a guarantee.

---

## 3. Hardware scan

`GET /api/system/hardware` → `{hardware, profiles}`. Fields:

| Field | Source | Honesty rule |
|---|---|---|
| `os`, `os_version`, `arch`, `cpu` | `platform` | always present |
| `ram_bytes` | `psutil` if installed, else the OS API | `null` + `reason` if unknown |
| `gpu[]` | `nvidia-smi --query-gpu` when present | per-adapter `vram_bytes` |
| `gpu[]` without NVIDIA tooling | `Win32_VideoController` (PowerShell, else `wmic`) | `vram_bytes` is a **lower bound**, `"vram_is_lower_bound": true` |
| `unified_memory` | GPU name heuristics (Apple/AMD APU) | reported, not assumed |
| `acceleration.cuda` | adapter + driver present | `"note": "per-model CUDA support is decided by that model's adapter"` |
| `acceleration.directml` | AMD/Intel adapter present | explicitly says **no adapter in this build uses it** |
| `disk` | `shutil.disk_usage(data_root)` | `none` when unavailable |
| `binaries.ffmpeg` / `ffprobe` | `shutil.which` | — |
| `python_packages` | `importlib.util.find_spec` | boolean per package |

Why the WMI path matters: Windows caps `AdapterRAM` at 4 GB, so a 16 GB card
reported through WMI looks like 4 GB. The scan says so instead of quietly routing
a 12 GB model into a 4 GB budget.

### Profiles

Four policies, applied by `recommend`:

| id | Intent | Policy |
|---|---|---|
| `compatibility` | CPU-first, low VRAM | `require_gpu: false, prefer_low_vram: true, quality: low` |
| `balanced` (default) | best local fit | `require_gpu: false, prefer_low_vram: false, quality: medium` |
| `quality` | prefer the best that fits | `require_gpu: true, prefer_low_vram: false, quality: high` |
| `custom` | no recommendation | all false, user picks |

The profile changes ranking only. It never overrides a hard blocker.

---

## 4. Recommendation

`POST /api/models/recommend`

```json
{"task": "tts_clone", "profile": "balanced", "language": "hi"}
```

Known tasks: `transcription_single`, `transcription_multi`, `tts`, `tts_clone`,
`separation`, `vision`.

The response explains itself:

```json
{"task": "tts_clone", "profile": "balanced", "language": "hi",
 "requires": {"category": "tts", "capabilities": ["tts", "voice_clone"]},
 "recommended": "voxcpm2",
 "candidates": [{"model": "voxcpm2", "state": "compatible", "score": 115,
                 "reasons": [], "blockers": [], "unknowns": [],
                 "required_vram_mb": 8000, "free_vram_mb": 13212,
                 "requirement_verified": false,
                 "display": "VoxCPM2", "languages": ["zh","hi","en"]}],
 "policy": {"require_gpu": false, "prefer_low_vram": false, "quality": "medium"}}
```

Scoring is deliberately simple and visible: compatible +100, unverified +40,
language match +15, language mismatch −30, GPU-required-but-absent −20,
low-VRAM policy with a >8 GB model −25. `recommended` is `null` when nothing
scores above zero — the UI must then say "nothing here fits", not pick the first
row.

An unknown task returns **HTTP 200** with
`{"task": …, "error": "Unknown task …", "known": [...]}`. It does not guess.

---

## 5. Parameter validation

`POST /api/models/validate` checks values against the descriptor's declared
schema before anything is submitted:

```json
{"model_id": "voxcpm2", "values": {"seed": 5, "cfg_value": 2.0}}
→ {"ok": true, "values": {"seed": 5, "cfg_value": 2.0}}

{"model_id": "voxcpm2", "values": {"bogus": 1}}
→ {"ok": false, "code": "MODEL_PARAMETER_UNKNOWN", "unknown": ["bogus"], "reason": "…"}
```

Rules: unknown key → refuse; out of `min`/`max` → refuse; wrong `type` (integer /
number / boolean / enum) → refuse. The UI should bind controls to
`parameters` from `GET /api/models/{id}` rather than hardcoding a form, so a new
model appears with a working form and no UI change.

---

## 6. First-run setup

`GET /api/system/setup`:

```json
{"ready": false,
 "blocking": ["ffmpeg"],
 "checks": {"ffmpeg": false, "ffprobe": true,
            "python_packages": true, "data_root_writable": true},
 "hardware": {…}, "profiles": [ … ],
 "data_root": "D:\\…\\data", "voice_library": "D:\\…\\data\\voices",
 "models": {"count": 10, "categories": ["asr","tts","separation","vision"]}}
```

`ready` is **only** the four checks. It is not a claim that models are installed —
that is per descriptor (`installation.installed`). A setup screen must show both:
"ffmpeg found" and "VoxCPM2: not configured".

`POST /api/system/setup/preview {"profile": "quality"}` returns the model
recommendations for that policy so the operator can see the consequence of a
choice before starting a stage.

---

## 7. What this layer deliberately does not do

- **No download.** `download_model` does not exist. Installing weights is a
  documented manual step (`06-INSTALLATION-AND-RELEASE-READINESS.md`).
- **No paid API.** No provider keys, no cloud inference.
- **No benchmarking.** `vram_required_verified` stays `false` until someone
  measures it; a fabricated "verified" flag would be worse than the honest `false`.
- **No dynamic plugin import.** `models.d/*.toml` may only name an adapter that
  already exists in `ADAPTERS`.
- **No silent fallback.** If the vision server is down, `state.status` is
  `unreachable` and AI Visual refuses with that reason. It does not switch to a
  different model.

## 8. How the UI should use it

1. On first launch (and on demand) call `GET /api/system/setup`; render blocking
   checks with a remedy, not a red dot.
2. Render model pickers from `GET /api/models?category=…`; disable rows where
   `state.selectable` is false and show `state.reason` on hover.
3. Bind parameter widgets to `parameters`; validate with `/api/models/validate`
   on submit and render the structured refusal.
4. Offer "recommend for this task" via `/api/models/recommend` instead of
   hardcoding a default model name.
5. Never write the words "installed", "ready" or "verified" from anything other
   than the descriptor itself.
