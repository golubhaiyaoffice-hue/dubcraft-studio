# 01 — Backend implementation report

Scope: repairs to the native DubForge backend after the 41-finding audit
(`../audit/`). Owner decisions D-01…D-06 are in `../audit/01-MASTER-AUDIT-REPORT.md`;
D-01 (FilmCraft is the renderer/editor) governs almost every "not implemented"
below.

Everything in this report was executed in this repository. Nothing is a proposal.

---

## 1. What was broken, in one paragraph

The product could create a project, separate stems, transcribe, cast, translate,
generate takes and push them into a FilmCraft sequence. It could not do anything
after that, and it lied about the gap in three ways: routes the UI called did not
exist (`404`), errors were stored as data (`{"error": …}` cached forever), and
capabilities that no code implemented were advertised as available. Two large
subsystems were absent from version control, the launcher refused to run outside
one hardcoded layout, and nothing tested any dub route.

---

## 2. New backend modules

| File | Role |
|---|---|
| `backend/forge/errors.py` | The single `ProjectError`, now carrying `http_status`. Extracted so `paths.py` can raise `PROJECT_NOT_FOUND` without an import cycle. `project.ProjectError` is re-exported, so the 30+ existing imports are unchanged. |
| `backend/forge/capabilities.py` | `DEFERRED` (13 entries), `DeferredError` (HTTP 501, `code: CAPABILITY_DEFERRED`), `describe()`, `manifest()`. This is the machine-readable "we do not do that yet, and here is why". |
| `backend/forge/events.py` | Server-sent events: per-project channels, bounded replay buffer with `Last-Event-ID` support, heartbeat, dead-subscriber reaping. Replaces the dead in-process `_subscribers` list that had no route. |
| `backend/forge/hardware.py` | Read-only machine scan: OS, CPU, memory, GPUs (`nvidia-smi`, falling back to Win32 with a *lower-bound* VRAM note), disk, `ffmpeg`/`ffprobe`, Python packages. Unknown values are `null` with a reason. Four profiles. |
| `backend/forge/model_registry.py` | Capability-driven model descriptors (10 built in, plus `data/models.d/*.toml`), evaluated against hardware; recommendation and parameter validation. Adapters are resolved by import, never executed blindly. |
| `backend/forge/job_history.py` | Append-only `jobs.jsonl` under the data root. Safe rotation, tolerant of a torn last line, `recent()`, `reconcile_interrupted()`. A job still marked `running` after a restart is reported `interrupted` — never as success. |
| `backend/forge/system_api.py` | 30 routes: capabilities, health, system, models, `/editor`, job list/control/history, SSE, deferred stage/mix/export refusals, QC and integrity, script revisions/restore/export, take approve/metadata/get, analysis block get/review, voice-library CRUD. |
| `backend/forge/cli.py`, `__main__.py` | `python -m forge …` — a thin client of the same HTTP API (A-02). Not the legacy CLI (D-03). |

---

## 3. Repairs to existing modules

### `prepare_api.py`
- `publish()` now delegates to `events.publish()` (per-project channels, replay
  buffer) instead of pushing into a list nothing read (U-12).
- The project error handler honours `http_status`, so `501` (deferred) and `404`
  (missing project) are real HTTP statuses, not `400` for everything.
- Job lifecycle writes to `job_history` (`job.started`, completion, failure,
  cancellation), so the Jobs overlay survives a restart (B-05).
- `/api/jobs` merges durable history with the in-memory table; live rows win on
  the same id.
- A cancelled job no longer writes an unresolved project error and no longer
  reports `failed`; it reports `cancelled` (B-04).
- `lifespan` reconciles interrupted jobs and project state at start-up (Q-06).

### `paths.py`
- `require_project()` raises `PROJECT_NOT_FOUND` (HTTP 404) with a next action
  instead of a bare `FileNotFoundError`; `project_dir()` rejects a path-shaped
  slug with `PROJECT_SLUG_INVALID` (HTTP 400). This closes an error-vocabulary
  hole and blocks a traversal attempt before any filesystem call.
- Config path keys (including `uvr_runner`, `whisperx_python`,
  `kitten_tts2_python`) are absolutised against the package root, so a portable
  install needs no absolute paths (A-05/A-06).

### `job_control.py`
- `request()`: **cancel** is accepted for any running stage that polls the
  control channel (TTS, ASR, separation); **pause** only for TTS. Pausing a
  separation run now gets `JOB_CONTROL_UNSUPPORTED` with an explanation instead
  of a silent no-op.
- `begin()` records `tool`, `pid` and `started_at` in `state.job`, so a reader
  that never opens `active-run.json` still knows what is running (B-09).

### `prepare_history.py`
- `_prune()` bounds Prepare history at 40 self-contained versions (B-10). The
  active version is never pruned; every kept version restores without its
  parent.

### `tools/common.py`
- `run_watched()` rewritten: both pipes are drained by reader threads (a chatty
  tool can no longer deadlock on a full pipe buffer while the parent polls), it
  polls the control channel, terminates the child on cancel/timeout, removes the
  partial artifacts it was given, and returns a dict
  `{returncode, stdout, stderr, cancelled}`.

### `tools/separation.py`
- Uses `run_watched()`, so separation is genuinely cancellable (B-04) and its
  log is still written on both paths.
- `_runner_cfg()` honours `paths.uvr_runner` with a portable default.

### `tools/asr.py`
- `_cancel_check()` / `_check_cancelled()`: transcription now observes the same
  cancel channel the API writes, in both the single-pass and the windowed
  runners. Previously the only cancel path was a Studio-attempt control file that
  no native route ever created, so "cancel" would have changed a label and
  nothing else.

### `tools/ai_visual.py`
- The fork had dropped the config-driven vision server; `server()` now reads
  `[vision].server` with a loopback default (B-08), and `runtime_status()`
  reports what that server says instead of a hardcoded URL.

### `worker/*.py`
- Docstrings no longer embed this machine's absolute interpreter/model paths;
  every path a worker uses comes from the job JSON (A-05).

### `crates/ui-egui/src/dubforge.rs`
- `read()` no longer stores an HTTP error object as data (B-02). A failed
  sub-request leaves the previous value in place and records a notice that
  reaches the status line. A project switch seeds the read with a fresh `Data`,
  so one project's documents can never be shown under another's name.
- Home cards: "Voice Studio" and "Transcription" opened `/#/voice` and
  `/#/transcription` in a browser, and `/` has no route (U-01). They now open the
  in-app Voice Library overlay and the Prepare page, and their button labels
  describe what actually happens.

### `crates/ui-egui/src/dubforge/service.rs`
- The client sends `Authorization: Bearer $FORGE_TOKEN` when the variable is set
  (B-07), and the startup probe is `GET /api/health` rather than `/api/projects`
  (which succeeded even when the project store was unreadable).

### `scripts/backend.py`
- Data-root guard accepts the folder named by `DUBFORGE_STUDIO_DATA`; the legacy
  mount is opt-in via `DUBFORGE_LEGACY_SOURCE`, validates that the source really
  contains `src/forge`, and never injects a path into `sys.path` unless asked
  (A-04/A-06).
- Cross-platform file lock (`msvcrt` / `fcntl`).

---

## 4. What the API now answers

82 paths. The full contract is `02-API-CONTRACTS-FOR-CODEX.md`. Summary:

- **Implemented** (31 capability keys in `manifest()["implemented"]`): media and
  prepare settings, separation, transcription, transcript editing, prepare
  history, speakers, voice assignment, visual analysis and review, script
  exchange/edit/revisions, TTS generate/regenerate/take history/approve/control,
  jobs (list/control/history), events, voice library CRUD, model registry and
  parameters, hardware/profiles/setup.
- **Deferred** (13 keys, HTTP 501 with `milestone` + `next_action`):
  `fit.validate`, `fit.apply`, `mix.render`, `export.srt`, `export.premiere`,
  `edit.sequence` (never — the Python timeline editor is replaced by FilmCraft),
  `qc.verify` (delivery verification of a *rendered* file), `diarization.cross_engine`,
  `translation.auto`, `dialogue.exclude`, `voices.verify`, `project.rename`,
  `project.archive`.

  Note what `qc.verify` means here: `GET /api/projects/{slug}/qc` really verifies
  the stored artifacts (manifest hashes, source hash, take WAVs, state) and
  `POST …/qc/verify` writes `exports/qc.json`. The deferred part is checking a
  rendered deliverable, which FilmCraft produces.

---

## 5. Security review of the new surface

| Risk | Handling |
|---|---|
| Path traversal in `{lid}` / `{profile_id}` / `{block_id}` | `_line_id()` enforces `L` + six digits; voice ids are validated by `voice_library.profile_dir()`; block ids are looked up in the analysis plan, never joined into a path. `require_project()` rejects path-shaped slugs. |
| Arbitrary file read via "add voice reference" | The WAV must resolve inside `<data>/imports`; the WAV header is parsed before publishing; anything else is `REFERENCE_PATH_INVALID`. |
| Deleting a voice that a project uses | `VOICE_IN_USE` with the project list; otherwise the folder is *moved* to `_trash`, never erased. |
| Concurrent edits | Existing revision/CAS rules are untouched; new mutating routes call `idle(slug)` first and reuse the tools' own locks. |
| Auth | `FORGE_TOKEN` is honoured by the backend and now sent by the client. Still optional, still loopback-only — documented as a known limitation, not a solved problem. |
| Prompt-injection style content | Analysis text, transcripts and model output are treated as data. No route executes anything derived from project content. |

---

## 6. Deliberately not done

- No second timeline, mixer, renderer, exporter or project manager. D-01 stands.
- No automatic model download, no paid inference, no cloud call. The registry
  *recommends*; the operator installs.
- No CLI parity with the legacy `forge` command set (D-03). The native CLI covers
  what the API covers.
- No UI redesign and no theme work — `04` lists the UI work instead.
- No mutation testing against `data/projects`. The fixture store is a temporary
  directory.

---

## 7. Evidence

- `05-TEST-RESULTS-AND-REGRESSION-REPORT.md` — commands and counts.
- `07-AUDIT-FINDINGS-RESOLUTION-MATRIX.md` — finding-by-finding status.
- `backend/tests/openapi_snapshot.json` — the route inventory this build serves.
