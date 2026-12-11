# 06 — Installation and release readiness

**Classification of this build: development checkpoint. Not releasable.**
Section 6 lists exactly what blocks a release, and section 4 lists what was and was
not verified. Nothing here is a marketing claim.

---

## 1. What has to exist on a machine

| Requirement | Needed for | Notes |
|---|---|---|
| Windows 10/11 x64 | the desktop app | macOS/Linux were never run |
| A built `target\debug\filmcraft.exe` | the app | `cargo build` (debug) — the canonical executable |
| Python 3.11+ | the DubForge backend | `tomllib` is used, so 3.11 is the floor |
| `fastapi`, `uvicorn`, `numpy`, `soundfile` | the backend | `backend/requirements.txt`; nothing else is imported by the service |
| `ffmpeg` and `ffprobe` | media inspect, audio extraction, previews | `FORGE_FFMPEG` / `FORGE_FFPROBE` override the names |
| Model installations | TTS, ASR, separation, vision | **not bundled**; see §3 |
| A GPU with enough VRAM | practical TTS/ASR/separation | the app runs and reports honestly without one |

There is **no dependency on `<legacy-workspace>`**. That tree is now
reference-only. `DUBFORGE_LEGACY_SOURCE` is an opt-in development mount: when it
is set and contains `src/forge`, the legacy package is appended to the import path
so the two can be compared side by side. When it is unset — the default — nothing
from that tree is imported.

`REPO_ROOT` is derived from the file location (`backend/forge/paths.py` →
`parents[2]`), so the checkout can live on any drive or user profile. Config paths
that are relative are resolved against `package_root()` (`FORGE_PACKAGE_ROOT`, or
`REPO_ROOT` in a checkout), so a relocated tree does not need its TOML rewritten.

---

## 2. Running it

### From source (the only path that has been exercised)

```powershell
cd <repo>
cargo build                     # produces target\debug\filmcraft.exe
.\target\debug\filmcraft.exe    # the app starts the backend itself
```

The app spawns `scripts/backend.py <ready-file> <data-root> <pid>`, waits for the
ready file, and reads the loopback port from the sibling `port` file. It never
assumes a fixed port.

### Backend alone (for development and for an agent)

```powershell
cd <repo>
python -m forge serve                          # 127.0.0.1:7873
python -m forge doctor                         # health + setup readiness
python -m forge capabilities                   # implemented vs deferred
```

`python -m forge` is a client/server pair in one module: `serve` runs the API,
everything else is an HTTP client of a running instance. `--url`, `FORGE_URL`,
then `http://127.0.0.1:<FORGE_PORT or 7873>`.

### Environment variables

| Variable | Meaning | Default |
|---|---|---|
| `FORGE_PORT` | backend port | `7873` |
| `FORGE_TOKEN` | if set, every request needs `Authorization: Bearer …` | unset (no auth) |
| `DUBFORGE_STUDIO_DATA` | data folder the app may use outside the repo | unset |
| `FORGE_PROJECTS_ROOT` | project store | `<repo>/data/projects` |
| `FORGE_VOICE_LIBRARY_ROOT` | managed voice library | `<repo>/data/voices` |
| `FORGE_CONFIG` | explicit config file | `<repo>/data/prepare.toml`, else `backend/configs/default.toml` |
| `FORGE_PACKAGE_ROOT` | base for relative config paths | repo root |
| `FORGE_FFMPEG` / `FORGE_FFPROBE` | binary names or paths | `ffmpeg` / `ffprobe` |
| `DUBFORGE_LEGACY_SOURCE` | **development only**: mount the legacy package | unset |

The data-root guard in `scripts/backend.py` refuses any folder that is not the app
data folder, a QA subfolder, or the folder named by `DUBFORGE_STUDIO_DATA`. A typo
cannot make it write elsewhere.

### Data layout

```
data/
  projects/<slug>/        project.json, state.json, takes/, work/, exports/, logs/
  voices/<profile>/       managed voice references
  imports/                the only folder a voice reference may come from
  prepare.toml            this machine's model paths (user-owned)
  models.d/               optional extra model descriptors (*.toml)
```

`data/`, `qa/`, generated audio, voice references, model weights, `.venv` and
`target/` are **not** committed and must never be put in a release archive or a
support bundle.

---

## 3. Models: installed by the operator, never bundled

The registry lists 10 models on this machine because the operator installed them.
A fresh clone lists the same *families* but reports `installation.installed:
false` / `state.status: missing-config` until `data/prepare.toml` names real
paths.

What a `data/prepare.toml` entry looks like (keys are the ones `paths.py`
absolutises — relative values are allowed):

```toml
[paths]
voxcpm_model  = "models/VoxCPM2"
voxcpm_python = "runtimes/voxcpm/python.exe"
uvr_root      = "tools/UVR"
uvr_runner    = "backend/forge/worker/separation_runner.py"
uvr_models    = "models/uvr"
kitten_tts2_root  = "models/kitten-tts2"
kitten_tts2_python = "runtimes/kitten/python.exe"
maya2_root    = "models/Maya2"
fish_drama3_root = "models/FishDrama3"
whisperx_python  = "runtimes/whisperx/python.exe"

[asr.sensevoice]
model      = "models/SenseVoiceSmall"
vad_model  = "models/fsmn-vad"

[vision]
server = "http://127.0.0.1:9937"
```

Rules this build enforces:

- **No download.** Nothing in the app fetches weights. Installing a model is a
  manual step and its licence is the operator's to comply with.
- **No redistribution.** `installation.redistribution` says
  `"not bundled; user-supplied"` for every external family. Check each upstream
  licence before shipping anything else; several common TTS/ASR weights are
  non-commercial or research-only.
- **No silent remote code.** A `models.d/*.toml` descriptor may only name an
  adapter in `model_registry.ADAPTERS`; anything else is listed but not
  selectable.
- **No paid inference.** No provider keys, no cloud endpoints.

Packaging note: `load_config()` looks for `data/prepare.toml` relative to
`REPO_ROOT` (two levels above `backend/forge`). A packaged layout must preserve
that relative structure, or set `FORGE_CONFIG` explicitly.

---

## 4. What was verified, and how

| Claim | Evidence | Strength |
|---|---|---|
| The backend starts from this repository with no legacy tree | `scripts/backend.py` + `python -m forge serve` runs; `_mount_legacy()` returns early when the variable is unset | **verified on this machine** |
| The API contract matches the UI | route-literal parity test + OpenAPI snapshot gate, 35 passing Python tests | verified on this machine |
| Jobs survive a restart without lying | durable `jobs.jsonl`, reconciliation test | verified (unit/contract level) |
| A dead owner does not lock a project | Q-06 recovery test reproduces the real project's state | verified (contract level) |
| The app builds | `cargo check`/`cargo build`, engine 903 tests, UI lib 357 tests | verified on this machine |
| A clean-machine install works | no second machine was available | **NOT verified** |
| macOS / Linux | never run | **NOT verified** |
| Installer, code signing, auto-update | do not exist | **absent** |
| Real inference end-to-end | not run by automated tests | **NOT verified** |

---

## 5. Upgrade and data safety

- An update replaces **code only**. `data/` is user data and is never touched by
  the build or by this pass.
- The project store is forward-compatible by convention (`state.schema_version`),
  not by a migration framework. There is no downgrade support. Back up `data/`
  before moving a project between builds.
- Deleting a project folder is destructive and has no undo. There is no archive
  or restore route yet (`project.archive` is deferred).
- Deleting a voice moves it to `<library>/_trash`; it is not erased.
- The only destructive path the app itself takes is removing *partial* artifacts
  from a cancelled or failed stage. Completed artifacts are kept.

---

## 6. Release blockers

Release readiness is a list, not a percentage. Every row is required.

| # | Blocker | Owner | Done when |
|---|---|---|---|
| 1 | **No clean-machine install test.** Only this developer machine has run the app. | Owner | A fresh Windows VM (no Python, no models, no repo) installs and reaches the Prepare page with honest "model not configured" states. |
| 2 | **No installer.** The build is a `target\debug` binary plus a source tree. | Owner/Codex | A signed installer or a documented portable bundle with a fixed layout, `data/` beside the exe, and a first-run setup screen wired to `/api/system/setup`. |
| 3 | **FilmCraft integration suite is red.** 32–33 failures at baseline and after this pass. | Codex (FilmCraft) | `cargo test -p filmcraft-ui-egui --test it` green on a clean machine, or a documented list of environment-dependent skips. |
| 4 | **No automated DubForge UI tests.** Rust `dubforge*` has none. | Codex | At least the Home cards, Jobs overlay and error banner have UI tests. |
| 5 | **U-13 accessibility unverified.** No screen-reader pass. | Codex + a human | Roles/labels/focus added and one screen-reader session recorded. |
| 6 | **Real inference unverified in this build.** No GPU run of TTS/ASR/separation was performed in this pass. | Owner | One real dub on the QA fixture, logged, with output listened to. |
| 7 | **Deferred features are visible but disabled.** Fit, mix, SRT/Premiere export, QC of a rendered file, line exclusion, voice verification. | Owner (milestone) | Either implemented in the Edit milestone or not visible at all. |
| 8 | **Licensing review missing.** Model weights, FFmpeg build, fonts, and the FilmCraft code all carry licences. | Owner | A written licence inventory for everything in the archive. |
| 9 | **No auto-update / version handshake.** `A-07` is partial: the Rust project file and Python state carry revisions but no explicit schema version exchange. | Codex | A version handshake that refuses to open an incompatible project with a clear message. |
| 10 | **Auth is optional.** `FORGE_TOKEN` works but is off by default. | Owner | A decision: keep loopback-only and document it, or enable a per-install token by default. |

Until all ten are closed, the honest label is **development checkpoint** — which is
exactly what the commit message says.

---

## 7. Building a developer package (what exists today)

```powershell
cd <repo>
cargo build                                    # target\debug\filmcraft.exe
python -m pip install -r backend\requirements.txt
python -m forge doctor                         # expect ffmpeg/ffprobe true, models per install
```

Ship, if you must hand someone a build: `target\debug\filmcraft.exe`, `backend\`,
`scripts\`, `backend\configs\default.toml`, and these docs. **Do not** ship `data\`
(except an empty skeleton), `qa\`, `models`, runtimes, `.venv`, `target\` (other
than the exe), `jobs.jsonl`, logs, or any `.toml` containing machine paths.
