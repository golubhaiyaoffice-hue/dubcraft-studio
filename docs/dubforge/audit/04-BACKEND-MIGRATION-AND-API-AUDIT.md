# Backend Migration and API Audit

Target: `backend\forge` (native) versus
`<legacy-workspace>\src\forge` (legacy), plus the launcher and the Rust-side
bridge that starts and talks to it.

Method: route decorators were extracted from both trees with a script (no manual
transcription), module sets were diffed file-by-file with `--ignore-cr-at-eol`, and
the live API was probed with HTTP requests while the app was running. Test suites were
re-executed rather than trusted.

---

## 1. What exists, counted

`[SOURCE]`

| Measure | Legacy | Native | Delta |
|---|---|---|---|
| Route decorators | 119 | 49 | −70 |
| Unique path templates | 112 | 46 | −66 |
| Project-scoped templates | 78 | 38 | **−40** |
| FastAPI modules owning routes | 3 (`app`, `studio_routes`, `voice_routes`) | 2 (`prepare_api`, `production_api`) | −1 |
| Python files | 64 | 48 | −16 |
| Python lines | 18,675 | 13,964 | −4,711 |
| `tools/*.py` modules | 39 | 25 | **−14** |
| Python tests | 36 files / 5,480 lines | 3 files / 218 lines | −33 / −5,262 |

The −40 project-scoped endpoints are the substance of this report. They are not a
uniform 51% shave: the native set keeps everything up to audio generation and drops
almost everything after it.

---

## 2. A-01 (P0): the migration is not in the branch

Repeated here because it is a backend fact, not a process nit.

`[TREE]`

```
HEAD                                   bf4f0f1  (2026-11-22)  ← branch `studio`
refs/dubforge/checkpoints/native-pipeline-after  3dd79b4  (2026-11-24, parent = bf4f0f1)
```

- `git merge-base --is-ancestor 3dd79b4 HEAD` → **false** (exit 1).
- `git branch -a --contains 3dd79b4` → **empty**.
- `git ls-tree -r --name-only HEAD -- backend` → **0 files**.
- `git ls-tree -r --name-only 3dd79b4 -- backend` → **53 files**.
- `git ls-files backend` → **0**; working tree has 48 `.py` + configs, all untracked.
- Every file that exists in `3dd79b4:backend` also exists on disk (`0` missing), so no
  work has been *lost* — yet. It is simply unreferenced by any branch.

Practical consequences, in order of likelihood:

1. `git checkout .` / `git clean -fdx` on `studio` deletes the entire backend.
2. A fresh clone or a new worktree of `studio` has no backend at all, so
   `filmcraft.exe` starts and reports *"Isolated Python backend did not start. See
   data/backend.log."* (`service.rs:90`).
3. Rebasing or squashing `studio` orphans the checkpoint ref, and `git gc --prune`
   eventually collects it.
4. Any review of "the migration" against the branch reviews nothing.

The fix is one commit of `backend/` (plus `backend/configs/`), not a code change. It
should happen before any other work in report 06, because every other fix inherits the
risk.

---

## 3. Route inventory: what migrated, what did not

### 3.1 Native routes (46 unique)

`[SOURCE]` `backend/forge/prepare_api.py` and `production_api.py`

| Family | Endpoints |
|---|---|
| Projects | `GET /api/projects`, `POST /api/projects`, `GET /{slug}`, `GET /{slug}/state`, `GET /{slug}/media`, `GET /{slug}/audio/{name}` |
| Prepare | `POST /{slug}/prepare/settings`, `/prepare/retranscribe`, `/prepare/remove-transcript`, `/prepare/remove-stem/{role}`, `PUT /prepare/transcript/{line_id}`, `POST /prepare/history/checkout` |
| Stages | `POST /{slug}/stages/{prepare_input,separation,transcribe_review,final_segments}/run` |
| Segments/script | `GET /{slug}/segments`, `GET /{slug}/script`, `PUT /{slug}/script/line/{line_id}`, `POST /{slug}/script/exchange/{export,validate,save}` |
| Speakers | `GET /{slug}/speakers`, `POST /{slug}/speakers/{action}`, `GET /{slug}/workflow/impact` |
| Voices | `GET /api/voice-library`, `GET /api/voice-library/{id}/audio`, `GET/POST /{slug}/voice-assignments` |
| Visual | `GET/POST /{slug}/analysis/visual`, `PUT /{slug}/analysis/visual/{block}/range`, `POST /{slug}/analysis/cancel`, `GET /{slug}/analysis/runtime` |
| TTS | `GET /api/tts/engines`, `GET /{slug}/tts/config`, `POST /{slug}/tts/generate`, `POST /{slug}/tts/regenerate` |
| Takes | `GET /{slug}/takes`, `GET /{slug}/takes/{lid}/audio`, `GET /{slug}/takes/{lid}/history`, `GET /{slug}/takes/{lid}/history/{take}`, `POST /{slug}/takes/{lid}/history/{take}/restore` |
| Settings | `POST /{slug}/settings` |
| Runtime | `GET /api/models/runtime`, `POST /api/models/runtime/{engine}/{action}`, `GET /api/asr/engines`, `GET /api/separation/models`, `GET /api/jobs` |

### 3.2 What has no native equivalent

`[SOURCE]` (legacy route list diffed against the table above)

| Family | Missing endpoints | Consequence |
|---|---|---|
| **Timing/fit** | `/timing/options`, `/timing/line/{id}/diagnostics`, `/timing/line/{id}/maximum-fit/{preview,confirm,revert}`, `/timing/line/{id}/maximum-fit/preview-audio`, and the generic `POST /stages/{stage}/run` dispatcher | The whole fit stage. Note the UI calls `stages/timing_validate/run` and `stages/timing_apply/run` — verbs that only ever existed *through the dispatcher*. |
| **Export/render** | `POST /export/{premiere,preview,reset}`, `GET|PUT /export/settings`, `GET /exports`, `GET /exports/{name}`, `GET|PUT /render/settings`, `GET /script/export`, `GET /report` | No deliverable, no settings, no artifact list, no QC report. |
| **Editor** | `GET /editor`, `GET /peaks`, `GET /preview`, `GET /edit/sequence`, `POST /edit/op`, `POST /edit/{direction}` | `editor` is still called every 2 s by the UI (B-02). The rest are correctly superseded by the NLE. |
| **Voice/reference** | `POST /voice`, `/voice/reference`, `/voice/source-reference`, `/voice/test[/{id}]`, `/voice/verify`, `/voice-assignments/{validate,test,transcribe-references}`, `/voice-assignments/reference-transcripts`, `GET /voices`, `POST /voices/save`, `GET /voices/{name}/audio`, `GET /voice-library/{id}`, `PUT /voice-library/{id}/reference-transcript`, `POST /voice-library/{id}/favorite` | A reference can be assigned but never verified, transcribed, tested, or corrected. |
| **Script history** | `GET /script/revisions`, `POST /script/revisions/{rev}/restore`, `GET /script/archive`, `POST /script/put` | Bulk script edits are not undoable. |
| **Line control** | `POST /segments/{line_id}/toggle`, `POST /takes/{line_id}/approve` | No exclusion, no approval. |
| **Visual review** | `GET /analysis/master`, `GET /analysis/visual/{block}`, `POST /analysis/visual/{block}/review` | No human review state, though `ai_visual.py` still implements version history for it. |
| **Project admin** | `POST /{slug}/rename`, `POST /{slug}/archive`, `GET /{slug}/events`, `GET /{slug}/workflow/rebuild-report` | No SSE (U-12), no rename/archive. |
| **Model admin** | `GET /api/models`, `POST /api/models/runtime/{engine}/recover` | No recover from a wedged model process. |
| **Imports/misc** | `POST /api/imports`, `GET /api/voices` | Bulk import path absent. |

### 3.3 Confirmed at runtime, not just in source

`[RUNTIME]` against the live backend:

```
GET  /                                           404
GET  /api/projects/project/editor                404
POST /api/projects/project/stages/timing_validate/run  404
POST /api/projects/project/stages/timing_apply/run     404
POST /api/projects/project/tts/control           404
GET  /api/projects/project/render/settings       404
GET  /api/projects/project/export/settings       404
GET  /api/projects/project/script/export         404
```

The 404 for `/` matters beyond aesthetics: see §5.3.

---

## 4. Module migration map and fork drift

`[SOURCE]` file-set diff:

**Only in legacy (21)**
`cli.py`, `__main__.py`, `server/{__init__,app,studio_routes,voice_routes}.py`,
`tools/{edit_sequence,export,filmcraft,mix,premiere_xml,qc,render_preflight,timing,video_encoding,voice,studio_reference,studio_transcript,studio_voice,voice_reference_transcribe}.py`,
`worker/reference_whisper.py`

**Only in native (5)**
`prepare_api.py`, `prepare_history.py`, `production_api.py`,
`worker/moss_runner.py`, `worker/separation_runner.py`

**Shared (43)** — and every shared file is a *copy*, not a link. Measured drift
(`git diff --no-index --ignore-cr-at-eol`):

| Module | Native vs legacy | What changed |
|---|---|---|
| `tools/ai_visual.py` | +5 / **−63** | Removed `load_config()`-driven vision server (now hardcoded `SERVER = "http://127.0.0.1:9937"`, `:27-28`), removed `load_project`/`save_project` imports |
| `tools/separation.py` | +34 / −39 | Runner path resolved from `__file__` instead of config (`:27`), model discovery refactored |
| `job_control.py` | +4 / −11 | Owner/worker token handling tightened |
| `model_runtime.py` | +19 / −0 | Adds a studio reference-ASR row to the runtime inventory |
| `tools/script.py`, `tools/tts.py`, `tools/dubbing_workflow.py` | shared | No native-only fixes applied; single copy |

Two of these are **regressions disguised as portability fixes**:

- `ai_visual.py` lost the ability to point at a different vision endpoint. The deleted
  `scripts/start-lfm3.ps1` at HEAD (present in the checkpoint) is the launcher that
  made the hardcoded port usable. A user with the model on another port now has to edit
  source.
- `separation.py` ignores the `uvr_runner` key that `data/prepare.toml` still defines
  (`uvr_runner = "backend/forge/worker/separation_runner.py"`). The key is dead
  configuration; the code hardcodes `Path(__file__).parents[1]/"worker/separation_runner.py"`.
  A stale key that looks authoritative is worse than no key (A-05).

Because there are two copies, the legacy tree will keep receiving fixes that the
native tree never sees (and vice versa). That is A-03 (P1), and it has no test that
would detect divergence.

---

## 5. Process and runtime architecture

### 5.1 How the backend starts

`[SOURCE]` `crates/ui-egui/src/dubforge/service.rs:37-84`:

1. Locate the repo root by walking up from `current_exe()` until a directory contains
   `scripts/backend.py`. The exe at `target/debug/filmcraft.exe` resolves to the repo
   root; a copied exe with no repo beside it falls back to `CARGO_MANIFEST_DIR/../..`.
2. Pick the interpreter: `DUBFORGE_PYTHON` → `.venv/Scripts/python.exe` → `python.exe`.
3. Create a temp dir; the backend writes its chosen port into `<temp>/port`.
4. Spawn `python scripts/backend.py <portfile> <data_root> <host_pid>` with a hidden
   window, `stderr` → `<data_root>/backend.log`.
5. Poll `/api/projects` up to 150 × 100 ms; on failure return
   *"Isolated Python backend did not start. See data/backend.log."*
6. On `Drop`, write a `stop` sentinel, wait 20 × 75 ms, then kill.

`scripts/backend.py` then:

- resolves `data`, defaulting to `<repo>/data`;
- **refuses** any data root that is neither the default nor inside `<repo>/qa`
  (`:13-14`) — see A-06;
- exports `FORGE_PROJECTS_ROOT` and `FORGE_VOICE_LIBRARY_ROOT` from it;
- `chdir`s to the repo root (so relative config paths resolve);
- binds `127.0.0.1:0`, hands the socket to uvicorn, writes the port, and runs a watcher
  thread that shuts down when the stop file, the temp dir, or the host process
  disappears (`:61-67`).

This is a sound design: ephemeral port, no fixed port collision, no orphan server,
host-death detection. The two weak points are the data-root restriction (A-06) and the
fact that `root()` depends on `scripts/backend.py` existing next to the exe — which,
because `scripts/backend.py` is tracked but `backend/` is not, is a pairing that can
silently break (A-01).

### 5.2 A-06 (P2): the data-root guard is too strict

`[SOURCE]` `scripts/backend.py:11-14`

```python
default = (root / "data").resolve()
qa = (root / "qa").resolve()
if data != default and not data.is_relative_to(qa):
    raise ValueError("Native data must use the application data folder or a QA subfolder.")
```

The guard exists for a good reason — it stops an accidental run from writing into a
user's real project tree, and it is what makes the mutation-testing discipline in
report 05 possible. But `service.rs` advertises `DUBFORGE_STUDIO_DATA` as a general
override (`:18`), and the guard silently narrows it to two locations. A user who wants
projects on `<projects-root>` (which is exactly what `AGENTS.md` §10 documents)
cannot use the native app at all. Either the guard should be relaxed to "must not be
the legacy workspace's `data/`" or the env var should be documented as QA-only.

### 5.3 A-04 (P2): the legacy mount is a path injection, and it changes `/`

`[SOURCE]` `scripts/backend.py:27-44`, `prepare_api.py:72-75`

```python
legacy = os.environ.get("DUBFORGE_LEGACY_SOURCE") or os.environ.get("DUBFORGE_PYTHON_ROOT")
forge.__path__.append(str(legacy_package))
tools.__path__.append(...); worker.__path__.append(...)
...
def use_legacy(legacy):
    app.mount("/", legacy.app)
```

Three separate mechanisms are being conflated:

1. **Module fallback.** Appending to `forge.__path__` lets `import forge.tools.mix`
   succeed by finding the legacy file. Local modules win per module name, so the
   process ends up with a *mixture*: native `tools` package (whose `__path__` was then
   extended) containing mostly native modules and a few legacy ones. Every one of the
   43 shared modules can be shadowed in either direction depending on import order.
2. **Route mounting.** Mounting the legacy FastAPI app at `/` makes all 112 legacy
   templates reachable — *except* where a native route already claims the path, in
   which case native wins. So with legacy enabled, `GET /editor` runs **legacy** code
   against a project whose files were written by **native** code. There is no format
   check.
3. **Frontend serving.** The legacy app mounts `StaticFiles(directory=FRONTEND_DIR)` at
   `/`, and `paths.py` only points `FRONTEND_DIR` at the legacy `frontend/` when
   `DUBFORGE_LEGACY_SOURCE` is set. So `/` exists **only** in legacy mode.

That third point explains U-01 completely: the Home cards' `/#/voice` links are not
broken by accident, they are correct **in legacy mode** and broken in the default mode.
The native launcher never sets `DUBFORGE_LEGACY_SOURCE` (`service.rs` sets no legacy
env at all; `[RUNTIME]` both `DUBFORGE_LEGACY_SOURCE` and `DUBFORGE_PYTHON_ROOT` are
unset), so the default product has no `/`, no voice web UI, and no transcription web UI.

The real risk is not the dead link; it is that turning the fallback on changes the
meaning of a URL with no version or compatibility check between the two codebases.

### 5.4 B-07 (P2): authentication is opt-in and unset

`[SOURCE]` `prepare_api.py:67-71`

```python
token = os.environ.get("FORGE_TOKEN")
if token and request.headers.get("authorization") != f"Bearer {token}": 401
```

The server binds `127.0.0.1` only (`scripts/backend.py:57`), which is the real control.
But any local process — an extension, another agent, a browser page with a
`localhost` fetch and no CORS preflight block — can drive the pipeline, read every
transcript, and invoke model load/unload. The UI never sends the header (`Api` in
`service.rs` sets only `Content-Type`), so enabling `FORGE_TOKEN` today would break the
app. Auth is therefore simultaneously optional *and* unimplementable without a
coordinated change. Worth recording as a P2 rather than a P1 because loopback binding
is the primary defence.

### 5.5 Job architecture

`[SOURCE]` `prepare_api.py:120-176`, `job_control.py:99-139`

- `run_job()` refuses to start if any job for the project is `running`, or if
  `state.status == "running"` (409). One job per project, enforced twice.
- The job record lives in the module-level `_jobs` dict, keyed by
  `f"{tool}-{epoch_ms}"`. It is **in memory**: restart the backend and `GET /api/jobs`
  returns only jobs re-derived from disk by `job_control.reconcile` (none — reconcile
  only rewrites `state.json`).
- Durability lives elsewhere: `work/jobs/active-run.json` (session, run_id, owner pid +
  creation token, worker pid + token, heartbeat) and `owner.lock`. `reconcile()` uses
  those tokens to decide whether a `running` state is genuinely owned by a live process;
  if not, it marks the state failed/idle rather than resuming inference. That is the
  correct conservative choice and is genuinely well built.
- `job_control.request(slug, action)` writes `work/jobs/control.json`, and `tts.py`
  polls it between lines (`:420`, `:443`) and even hands the control file to the engine
  (`:371`). `run_job`'s `durable_runner` converts a `pause`/`cancel` flag into a
  `paused`/`cancelled` state.
- **No native route calls `job_control.request()`.** The legacy `/tts/control` did
  (`app.py:212-215`). So the entire cancellation path exists, is tested by construction,
  and is unreachable from HTTP. This is the cheapest P1 in the register (B-04).

### 5.6 B-09 (P3): job identity is split across two documents

Legacy `state.json` carried `job: {id, tool, pid, started_at, heartbeat_at,
lease_expires}`. Native `job_control.begin()` writes only
`state['job'] = {'run_id': ..., 'session': ...}` (`job_control.py:113`) and keeps
`tool`/`pid`/`started_at`/`heartbeat` in `work/jobs/active-run.json`. The default state
template still has the old `job` shape with nulls (`project.py:90-95`), so readers get a
structurally valid object whose fields are meaningless. The live project in `data/`
shows exactly this (`id: asr-1795412643, pid: null`). Anything (agent, script, legacy
route) that reads `state.job.tool` to decide what is running now reads `null`.

---

## 6. Data contracts

`[SOURCE]`

| Artifact | Writer | Contents | Risk |
|---|---|---|---|
| `project.json` | `project.save_project` | `schema_version`, slug, languages{source,target}, speaker_mode, dubbing_workflow, content_profile, sync_mode, asr_engine, tts_engine, background, voice, voice_assignments, ai_visual_ranges, revision | `revision` CAS is enforced on script and prepare settings, **not** on voice assignments (`POST /voice-assignments` takes `expected_revision` but `voice_assignments.save` is the only guard) |
| `state.json` | `project.save_state` | stage, status, progress{done,total,label}, current_line, job, errors[≤50], approvals | `job` shape drifted (§5.6); `approvals` is never populated |
| `takes/L######.json` | `tts.py` | engine params, voice/ref hashes, `text_sha256`, `qc{ok,flags,metrics}`, `natural_duration_s`, `wav_sha256`, status | status can be `generated/fitted/placed/approved`, but `approved` and `fitted` are unreachable natively |
| `takes/audio/L######.wav` | TTS | 48 kHz mono | 48 kHz everywhere (verified on all 12 QA takes) |
| `work/asr/transcript.json` | `asr.py` | units, speakers, provenance | |
| `work/speakers/*.json` | `speakers.py`/`dubbing_workflow.py` | registry, human mapping, workflow approval, review file | |
| `work/script/dubbed.json` | `script.py` | lines with `target_text`, `target_annotations`, `speaker_ref`, `validation{script_leak,timing}`, `revision` | `validation.timing` stays `"pending"` forever without the fit stage |
| `artifacts.jsonl` | `manifest.record` | append-only ledger: tool, path, sha256, bytes, inputs[{path,sha256}], note | `manifest.verify` exists; no route exposes it |
| `work/prepare-history/versions/*` | `prepare_history.capture` | 13 tracked files + settings + stage snapshot; hardlinks unchanged files, copies changed ones | unbounded growth (B-10) |
| `studio.fcproj` | Rust `filmcraft-project` | sequences, tracks, items, `dubbing_sequences: [slug, ids…]`, `prepare_version` | see A-08 |

### A-08 (P1): two project models, no transaction

The Python side owns `data/projects/<slug>/project.json`; the Rust side owns
`projects/<slug>/studio.fcproj` with a `dubbing_sequences` back-reference and a
`prepare_version` stamp. They are written by different processes at different times:

- Creating a project creates `project.json` first, then the UI builds the fcproj
  (`bind()`), then `prepare_history` stamps `prepare_version`.
- Checkout restores prepare files and rewrites `project.json`, then Rust re-reads and
  re-binds the sequences (`prepare_history::apply`).
- Nothing rolls back if the second write fails. A crash between them leaves an fcproj
  pointing at takes that `project.json` no longer describes, or a `prepare_version` that
  does not match the files.

There is no schema/version handshake (A-07): `studio.fcproj` has
`schema_version: 17` and `prepare_version: <hex>`; `project.json` has its own
`schema_version` and `revision`. Neither validates the other. The failure would present
as "the app lost my audio" rather than as a mismatch, which is the worst kind of
integrity bug to debug.

### B-10 (P2): prepare history grows without bound

`prepare_history.capture()` runs on **every** edit (`production_api.edit()`:
`prepare_history.capture(slug, label)` before and after the operation). It tracks 13
files including `work/separation/vocals.wav` and `background.wav`. Unchanged files are
hardlinked from the previous version (good), but any change copies the stems. A 40-minute
project has ~400 MB of stems; a handful of separation re-runs plus one settings change
per edit can produce gigabytes. There is no pruning, no retention count, and no
"compact history" route. The only bound is the filesystem.

---

## 7. Cross-workspace inconsistencies

Five classes were confirmed, plus one vocabulary drift. This is the table that a
"shared architecture" question actually needs.

| # | Class | Evidence | Effect |
|---|---|---|---|
| 1 | **Module identity** | 43 shared modules with independent content; `ai_visual.py` −63, `separation.py` ±39/34, `job_control.py` ±11/4 | Fixes do not propagate; behaviour differs by launch mode |
| 2 | **Route vocabulary** | Legacy `/script/put`, `/script/revisions/*`, `/takes/{id}/approve`, `/tts/control`; native `/script/exchange/*`, no revisions, no approve, no control | Clients written for one cannot talk to the other |
| 3 | **Stage vocabulary** | Legacy `POST /stages/{stage}/run` for any stage name; native four hardcoded stage routes | The UI imitates the generic verb (`stages/timing_validate/run`) and gets 404 |
| 4 | **Job control semantics** | Legacy `/tts/control` sets `control.json`; native never sets it, but `tts.py` still reads it | Cancellation plumbing exists and is unreachable |
| 5 | **Config source** | Legacy `load_config()` for the vision server and runner paths; native hardcodes both | Two sources of truth; `uvr_runner` in `prepare.toml` is dead |
| 6 | **Error vocabulary** | `AGENTS.md` documents `TARGET_LANGUAGE_LEAK`; native raises `SCRIPT_INVALID` with a `SOURCE_LANGUAGE_LEAK` message. `FORGE_PROJECTS_ROOT` guard raises `ValueError`, not a `ProjectError` (so it surfaces as a launcher failure, not an API error) | Automation keyed on codes breaks silently |

The shared pieces that *are* genuinely shared and worth keeping: `project.py`,
`atomicio.py`, `hashing.py`, `manifest.py`, `speakers.py`, `dubbing_workflow.py`,
`script.py`, `tts_engines.py`, `audio_qc.py`, `speech_recipe.py`, `voice_library.py`.
These define the data formats and should be a single package with the two API layers on
top; today they are duplicated and drifting.

---

## 8. Failure semantics

`[SOURCE]` `safe to keep as-is`

- All expected failures are `ProjectError(code, reason, next_action, retryable)`.
- `ProjectError` → HTTP **409** for `REVISION_CONFLICT`, otherwise **400**; body is
  `as_dict()` (code/reason/next_action/retryable).
- `FileNotFoundError` → 404 with `{"detail": ...}`.
- Terminal job failures are recorded twice: `state.errors` (capped at 50) via
  `push_job_error`, and the job record in `_jobs`. The `_record_failure` helper labels
  `PAUSED`/`CANCELLED` as "Resume available", which is only true because the control
  path is half-wired.
- `run_job` catches `Exception`, stores the last 2,000 chars of traceback in the job
  record, and records `INTERNAL` durably. Good.

The one gap is on the client side: `service.rs:139-146` decodes a non-2xx response by
looking for `detail` then `reason`/`message`, and appends `hint`/`next_action`. If the
body is not JSON (e.g. uvicorn's plain 500 page), the status text becomes the message.
That is a reasonable fallback and not worth changing.

---

## 9. Backend test coverage

`[SOURCE]` `[RUNTIME]`

```text
backend/tests/            3 files, 218 lines
  -> 12 tests passed  (PYTHONPATH=backend .venv\Scripts\python.exe -B -m unittest discover -s backend/tests)
legacy tests/            36 files, 5,480 lines
```

What the 12 tests cover (names read from the three files): prepare-history
capture/checkout/conflict/damage, atomic write behaviour, and one script-validation
case. **None of the 46 routes is exercised over HTTP.** There is no test that would
fail if `stages/timing_validate/run` disappeared, because there is no test that calls
it. B-11 and Q-01 are the same fact seen from two sides.

The Rust suite (903 tests) is a genuine asset, but it tests the editor: timeline maths,
project serialisation, command dispatch, engine settings. It cannot see the Python
service. The two halves of the product have no integration test between them.

---

## 10. Backend finding summary

| ID | Sev | Status | One line |
|---|---|---|---|
| A-01 | P0 | BROKEN | `backend/` untracked at HEAD; only on private ref `3dd79b4` |
| B-01 | P0 | MISSING | Fit, mix, export, QC, Premiere, editor, TTS-control route families absent (−40 project endpoints) |
| A-02 | P1 | MISSING | No `cli.py`; the documented `forge` contract cannot run |
| A-03 | P1 | INHERITED LIMITATION | 43 forked modules, drifting |
| A-08 | P1 | BROKEN | Two project documents, no transaction or version handshake |
| B-02 | P1 | BROKEN | `GET /editor` absent; UI slot poisoned; fitted-audio button dead |
| B-03 | P1 | BROKEN | `timing_validate`/`timing_apply` 404 for buttons the UI draws |
| B-04 | P1 | MISSING | Cancellation plumbing complete except the route that sets it |
| B-05 | P2 | PARTIAL | `_jobs` in memory; history lost on restart (durable state is fine) |
| B-06 | P2 | MISSING | No QC/report/verify route |
| B-07 | P2 | INHERITED LIMITATION | Auth optional, unimplementable by the current UI client |
| B-08 | P2 | PARTIAL | `ai_visual` fork hardcodes the vision server and dropped config |
| B-10 | P2 | PARTIAL | Prepare history unbounded, copies stems |
| B-11 | P2 | PARTIAL | 12 tests for 46 routes |
| B-12 | P3 | MISSING | Legacy CRUD dropped: script revisions/restore/archive, rename/archive, portraits, model recover |
| A-04 | P2 | BROKEN | Legacy mount is path injection + route precedence + format mismatch |
| A-05 | P2 | INHERITED LIMITATION | Absolute model paths; dead `uvr_runner` key |
| A-06 | P2 | INHERITED LIMITATION | Data-root guard contradicts the documented projects root |
| B-09 | P3 | PARTIAL | `state.job` lost its tool/pid/timing fields |
| A-07 | P3 | PARTIAL | No schema handshake between fcproj and project.json |

What is genuinely well built and should be preserved: the ephemeral-port launcher with
host-death detection, the token-based job ownership and conservative reconcile, the
atomic-write/append-only manifest discipline, the revision CAS on script and prepare
settings, and the prepare-history hardlink scheme.
