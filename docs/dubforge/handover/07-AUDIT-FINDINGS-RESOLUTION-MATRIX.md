# 07 — Audit findings resolution matrix

The 41 findings from `../audit/01-MASTER-AUDIT-REPORT.md`, updated after the
native Windows implementation and QA pass. New native findings follow the original matrix.

**FIXED AND VERIFIED** · **IMPLEMENTED BUT UNVERIFIED** · **PARTIALLY FIXED** ·
**STILL OPEN** · **DEFERRED BY OWNER** · **REPLACED BY EXISTING FILMCRAFT
FUNCTIONALITY** · **NOT APPLICABLE**

"Verified" identifies a check run against the backend test service or the running
Windows application. See [native completion verification](../NATIVE-COMPLETION-REPORT.md)
for the scope and remaining gaps.

## 1. Matrix

| ID | Sev | Finding | Status | Evidence / remaining work |
|---|---|---|---|---|
| A-01 | P0 | `backend/` unversioned on `studio` | **FIXED AND VERIFIED** | `59e8f96` tracks `backend/` (53 files), `crates/`, `scripts/`, `apps/`, docs; the test suite runs from the repo checkout |
| A-02 | P1 | No `forge` CLI; documented contract unexecutable | **PARTIALLY FIXED** | `python -m forge …` added (7 verbs over 20 subcommands) + `test_operator_cli_speaks_the_same_api`. Legacy command parity is deferred by D-03 — the native CLI is not a re-implementation of the old one |
| A-03 | P1 | 43 forked modules drift from legacy | **PARTIALLY FIXED** | The native tree is now the only runtime (D-02); no shared package and no drift check, but the legacy tree can no longer affect behaviour |
| A-04 | P2 | Legacy mount = path injection, no pin, module shadowing | **FIXED AND VERIFIED** | `_mount_legacy()` is opt-in, validates `src/forge`, appends *after* local paths; nothing is imported when `DUBFORGE_LEGACY_SOURCE` is unset (the default, and how every test runs) |
| A-05 | P2 | `data/prepare.toml` hardcodes absolute paths; one key dead | **PARTIALLY FIXED** | Relocated alpha starts with its package defaults. Per-profile configuration and a selectable base for relative `models/…` paths are supported. Fresh model installation on another PC remains unverified. |
| A-06 | P2 | Launcher refuses any data root outside `data/`/`qa/` | **FIXED AND VERIFIED** | Live run: `DUBFORGE_STUDIO_DATA=<temp>` + `scripts/backend.py` started, `/api/health` returned `data_root=<temp>`, clean shutdown via `stop`. An unnamed outside folder still raises the guard (run and confirmed) |
| A-07 | P3 | No schema/version handshake between `.fcproj` and Python state | **STILL OPEN** | Both carry revisions; no explicit schema exchange/refusal. Codex task (release blocker #9) |
| A-08 | P1 | Two project models, no transaction | **STILL OPEN** | `project.json` (Python) and `studio.fcproj` (Rust) remain independent documents. Structural; needs an owner decision on the source of truth |
| B-01 | P0 | Ten pipeline stages had no native route | **PARTIALLY FIXED** | `/editor`, `/jobs/control`, `/tts/control`, `/qc`, `/qc/verify`, `/integrity`, voice/script/take CRUD now exist. Fit/mix/SRT/Premiere answer `501 CAPABILITY_DEFERRED`. Mix, export and the timeline editor map to FilmCraft (D-01) |
| B-02 | P1 | `/editor` 404 → `read()` caches the error forever | **FIXED AND VERIFIED** | Route exists; `read()` keeps the previous value and records a notice instead of storing `{"error":…}`; `test_editor_declares_deferred_fit` |
| B-03 | P1 | `timing_validate`/`timing_apply` 404 though the UI calls them | **PARTIALLY FIXED** | Both answer `501 CAPABILITY_DEFERRED`. The native inspector reads availability and provides the reason. See U-06 for interaction coverage. |
| B-04 | P1 | No cancel/pause for separation, ASR, TTS, export | **FIXED AND VERIFIED** | Cancel honoured by TTS, ASR (both runners) and separation via `job_control`; pause limited to TTS with `JOB_CONTROL_UNSUPPORTED` elsewhere; `test_asr_cancel_channel_…`, `test_job_control_refuses_idle_…`, `test_run_watched_cancels_child_…`. Export is deferred, so there is nothing to cancel. The **button** is U-04 |
| B-05 | P2 | `_jobs` in-process; history and subscribers vanish | **FIXED AND VERIFIED** | Durable `jobs.jsonl`, rotation, `reconcile_interrupted()`, SSE replay buffer; `test_job_history_survives_and_is_not_optimistic`, `test_events_stream_replays_published_event` |
| B-06 | P2 | No QC/report/verification route | **FIXED AND VERIFIED** | `GET /qc`, `POST /qc/verify` (writes `exports/qc.json`), `GET /integrity`; checks manifest hashes, source hash, takes, state; `test_qc_checks_artifacts_and_writes_report`, `test_integrity_and_qc_agree_on_scope`. Scope is stored artifacts, not a rendered deliverable (that stays deferred) |
| B-07 | P2 | Auth optional; loopback unauthenticated | **PARTIALLY FIXED** | Backend already honoured `FORGE_TOKEN`; `service.rs` now sends `Authorization: Bearer …` and probes `/api/health`. Default remains unauthenticated loopback — documented, release blocker #10 |
| B-08 | P2 | `ai_visual` fork dropped the config-driven vision server | **PARTIALLY FIXED** | `server()` reads `[vision].server` with a loopback default and `runtime_status()` reports the real server state (registry shows `unreachable` honestly). The dropped project-save helpers were not restored |
| B-09 | P3 | `state.job` lost `tool`/`pid`/`started_at` | **FIXED AND VERIFIED** | `job_control.begin()` writes all three; asserted in `test_recovery_from_a_failed_separation_…` |
| B-10 | P2 | Prepare history digests every file per edit, no retention | **PARTIALLY FIXED** | Removed blind pruning. A test restores the oldest version after 41 edits. Reference-aware retention and digest throughput remain open. |
| B-11 | P2 | Route coverage was 12 tests for 46 routes | **PARTIALLY FIXED** | 38 backend tests, a route-literal contract, and the 83-path OpenAPI snapshot pass. Dedicated route and real-inference coverage are separate. |
| B-12 | P3 | Low-risk legacy CRUD not migrated | **PARTIALLY FIXED** | Script revisions/restore, take approve/metadata/history, voice-library CRUD, analysis review, job history added. Project rename/archive are in `DEFERRED`; speaker portraits and model `recover` remain missing |
| U-01 | P1 | Home cards link to `/#/voice`, `/#/transcription`; `/` is 404 | **FIXED AND VERIFIED** | Standalone cards show “In development.” Verified at three Windows sizes. |
| U-02 | P1 | Dubbing "Settings" opens FilmCraft Preferences | **PARTIALLY FIXED** | Settings now opens Local setup and offers FilmCraft Preferences separately. A consolidated project settings panel is still open. |
| U-03 | P2 | Voice Library read-only; verify/transcribe/test routes missing | **PARTIALLY FIXED** | Native search, import, reference text edit, favorite, usage and trash are connected. Native view opened on real profiles. A complete native CRUD pass and verification remain open. |
| U-04 | P1 | Jobs overlay read-only | **PARTIALLY FIXED** | History and job-specific controls are connected. Native Cancel stopped a real Fish job and kept the existing take. Pause and resume were not verified in the desktop app. |
| U-05 | P2 | New-project form exposes 4 of 8 fields; speaker mode guessed | **PARTIALLY FIXED** | Explicit speaker mode and no language heuristic. A clean native import pass using both modes after the change remains open. |
| U-06 | P2 | Fit/timing failures silent on the Edit page | **IMPLEMENTED BUT UNVERIFIED** | Deferred fit controls are gated by `fit.available`. Backend contract tests pass. Direct inspector interaction with the disclosure was not verified. |
| U-07 | P2 | 5 pages vs 11 stages; no Export/QC stage | **PARTIALLY FIXED** | FilmCraft supplies export. The backend’s QC and integrity routes are tested. A dedicated native QC surface remains open. |
| U-08 | P3 | Error banner suppressed on the Edit page | **FIXED AND VERIFIED** | The shared notice is visible in Edit, including the native handoff confirmation. |
| U-09 | P2 | No approval or analysis review anywhere | **PARTIALLY FIXED** | Native take approval persisted in the QA project. Analysis review and take notes still lack native controls. |
| U-10 | P3 | `add_stems` mutes `A1` unconditionally, records nothing | **STILL OPEN** | `sequence.rs` unchanged. Task U-10 has the exact fix |
| U-11 | P3 | Audition shells out to `ffplay` (PATH, no seek/volume) | **PARTIALLY FIXED** | Current and archived takes use FilmCraft WAV playback. Native audition invoked on a real take. Human listening and a dedicated seek control remain open. |
| U-12 | P2 | 14 GETs every 2 s; event bus had no subscriber route | **PARTIALLY FIXED** | Native per-project event subscription and scoped progress refresh are connected. Complete reconnection and idle traffic measurements remain open. |
| U-13 | P1 | Accessibility of custom widgets unverified | **PARTIALLY FIXED** | Added accessible names to Home studio buttons. Broader screen-reader and keyboard coverage remains open. |
| U-14 | P3 | No i18n (legacy had none either) | **NOT APPLICABLE** | Parity, not a regression; out of scope for this pass (no i18n framework was requested) |
| U-15 | P2 | No way to exclude a line | **DEFERRED BY OWNER** | `dialogue.exclude` is in `DEFERRED` (Edit milestone, D-01). The API refuses with a reason; the disabled toggle is task U-15 |
| Q-01 | P0 | No automated coverage of any dub-pipeline route | **FIXED AND VERIFIED** | 23 contract tests over 82 paths on a real socket, including deferred refusals, job control, recovery, takes, voices, SSE, CLI. Scope: routes and contracts; **inference is still manual** |
| Q-02 | P1 | All e2e evidence is one 1080×1920 clip, 12 takes, one speaker | **PARTIALLY FIXED** | Short native QA run with real MOSS, UVR, LFM and Fish on a fresh project. Still needs a multi-speaker, landscape, longer source. |
| Q-03 | P2 | Fit overruns recorded but never gated | **DEFERRED BY OWNER** | Fit is the Edit milestone; no fit implementation exists to gate (D-01) |
| Q-04 | P2 | No legacy-vs-native equivalence harness for SRT/timing/mix | **DEFERRED BY OWNER** | Legacy is reference-only (D-02/D-03) and delivery formats belong to FilmCraft (D-01); an equivalence harness has no target |
| Q-05 | P3 | No script rebuilds the QA project from scratch | **STILL OPEN** | The fixture is still hand-maintained under `qa/native-pipeline` |
| Q-06 | P2 | No test covers recovery from a failed separation | **FIXED AND VERIFIED** | `test_recovery_from_a_failed_separation_the_project_is_not_stuck` reproduces the real project's exact stuck state (stale pid, `running`, `SEPARATION_FAILED`), asserts `interrupted`, keeps the error, and re-runs |

### Additional native requirements

| ID | Finding | Status | Evidence / remaining work |
|---|---|---|---|
| N-01 | Relocated Windows setup | **PARTIALLY FIXED** | Fresh preferences, data and repository-local backend passed on the same PC. A second-PC dependency installation and inference run remain open. |
| N-02 | Visual range and track drag | **IMPLEMENTED BUT UNVERIFIED** | Independent targets implemented. The synthetic boundary test did not move the range, and Windows automation could not bind to the window. |
| N-03 | Casting canvas and voice wires | **PARTIALLY FIXED** | Separate tabs and canvas scale observed. Actual pointer connections in both directions remain unverified. |
| N-04 | Progressive review audio | **PARTIALLY FIXED** | Completed WAVs and native review clips observed. A several-line progressive generation run and independent review audio mix remain open. |
| N-05 | Windows Fish owner probe | **FIXED AND VERIFIED** | Non-signaling liveness passed the process regression test. Fish succeeded on the same disposable project after the fix. |

## 2. Original finding counts

| Status | Count | IDs |
|---|---|---|
| FIXED AND VERIFIED | 12 | A-01, A-04, A-06, B-02, B-04, B-05, B-06, B-09, U-01, U-08, Q-01, Q-06 |
| IMPLEMENTED BUT UNVERIFIED | 1 | U-06 |
| PARTIALLY FIXED | 20 | A-02, A-03, A-05, B-01, B-03, B-07, B-08, B-10, B-11, B-12, U-02, U-03, U-04, U-05, U-07, U-09, U-11, U-12, U-13, Q-02 |
| STILL OPEN | 4 | A-07, A-08, U-10, Q-05 |
| DEFERRED BY OWNER | 3 | U-15, Q-03, Q-04 |
| REPLACED BY EXISTING FILMCRAFT FUNCTIONALITY | 0 | (sub-items of B-01: mix, export, Premiere, timeline editor) |
| NOT APPLICABLE | 1 | U-14 |
| **Total** | **41** | |

By severity:

| Severity | Total | Fixed & verified | Requires UI | Partial | Open | Deferred | N/A |
|---|---|---|---|---|---|---|---|
| P0 | 3 | 2 | 0 | 1 | 0 | 0 | 0 |
| P1 | 11 | 3 | 1 | 4 | 3 | 0 | 0 |
| P2 | 19 | 5 | 4 | 6 | 2 | 2 | 0 |
| P3 | 8 | 0 | 0 | 1 | 5 | 1 | 1 |

Both P0 findings that could be closed without a product decision are closed. The
third (B-01) is now a scoped, honest list rather than a void: three stages
implemented, four refused with a milestone, four owned by FilmCraft.

## 3. What would change a status (so nobody re-declares it)

| Status | Only becomes "fixed" when |
|---|---|
| A-02 | the owner asks for legacy CLI parity (currently refused by D-03) |
| A-03 | the forks are replaced by a shared package, or the legacy tree is deleted |
| A-05 | the operator's `prepare.toml` is rewritten relative (their call) and every key has a preflight check |
| A-08 | the owner names one source of truth for project state and the other becomes a projection |
| B-01 | fit/mix/export land in the Edit milestone — or are removed from the UI entirely |
| B-03 / U-06 | the Edit page renders `fit.available: false` and the 501 reason inline |
| B-07 | auth is on by default, or the loopback-only decision is written down as final |
| B-08 | the dropped project-save helpers are restored or confirmed unnecessary |
| B-10 | per-edit digesting is replaced by a cheap change stamp |
| B-11 | every path has at least a smoke test (currently 35 tests, 82 paths) |
| B-12 | rename/archive, speaker portraits and model recover are migrated or refused in `DEFERRED` |
| U-01 | a human looks at the Home page |
| U-02 | the Settings button opens the project settings overlay |
| U-03/04/07/09/12 | Codex ships the widgets and a human exercises them |
| U-05 | the form posts every field it shows |
| U-08 | the banner is not suppressed on Edit |
| U-10 | stem muting targets the real track and records intent |
| U-11 | audition does not depend on PATH |
| U-13 | a screen-reader session is recorded |
| A-07 | a schema handshake refuses incompatible projects |
| Q-02 | a second, longer, multi-speaker end-to-end run is logged |
| Q-05 | a script builds the QA fixture from scratch |

## 4. Findings that were **not** quietly dropped

Three findings changed shape rather than status, and the shape change is the
deliverable:

- **B-01** is not "ten missing stages" any more; it is three implemented, four
  refused with a milestone, and four owned by FilmCraft. `GET /api/capabilities`
  is the machine-readable version.
- **Q-01** is green for *routes and contracts*. It is not evidence that a dub
  sounds right. `05` §7 lists what remains unverified.
- **U-14** is marked **NOT APPLICABLE** as a *regression* finding only. There is
  still no i18n; this pass did not add one and does not claim to.

## 5. Findings raised and closed by the refinement pass

The pass that followed Codex's native implementation found six further defects in
the native shell. They are numbered `R-nn` so they cannot be confused with the 41
original findings. Evidence for each is in
[`04-VERIFICATION-EVIDENCE.md`](../refinement-handover/04-VERIFICATION-EVIDENCE.md).

| ID | Sev | Finding | Status | Evidence / remaining work |
|---|---|---|---|---|
| R-01 | P0 | Workers and the Python service outlived the app; VRAM and model ports stayed held after a crash or a force-quit | **FIXED AND VERIFIED** | `6986147`: kill-on-close job object plus a portable `DUBFORGE_SERVICE_PID` parent-death guard on every worker entry point, `cancel_all()` on exit, 45 s forced-exit ceiling. Proven by `app.quit`, by `Stop-Process -Force`, and by `test_worker_stops_when_the_service_that_started_it_dies`. Not proven during a live GPU job |
| R-02 | P1 | `model_runtime.service()` read `retention_seconds` into a local that was discarded, so every restart reverted to 300 s and the panel's choice was a lie | **FIXED AND VERIFIED** | `501c7c7`: `load_retention()` on start and per snapshot, live global in the sweeper, `PUT /api/models/runtime/retention`; choosing 1 s survived a restart. The timer's effect on real VRAM is still unproven |
| R-03 | P2 | The Models utility opened on eight registry rows, pushing the retention selector and every Load/Unload button below the fold of its 420 px window; it also offered Unload for a server another process owned | **FIXED AND VERIFIED** | `443a6cb`: runtime controls first, states in the panel's own words, a shared server's Unload disabled with the reason on hover. Rows, selector and both buttons are registered with the control channel |
| R-04 | P2 | AI Visual could hold a plan made from different inputs without saying so, and its block range handles still worked against the new inputs | **FIXED AND VERIFIED** | `501c7c7`/`443a6cb`: `stale` and `prompt_update` notices, range handles withdrawn, registered as `studio.visual.stale` / `studio.visual.prompt-update`. Proven by changing `ai_visual_options` and restoring it |
| R-05 | P2 | Casting and Script & Dub disagreed about shared chrome: the timeline settings row was in the body on one page and the header on the other, canvas zoom sat in the body, and "Detected" vs "Manual" mapping had no explicit switch | **FIXED AND VERIFIED** | `501c7c7`: gear in the `Dialogue timeline` header, wheel-zoom `100%` indicator in the `Speaker Mapping` header, Detected/Manual switch over the two existing registries. Pointer evidence only; appearance was not judged |
| R-06 | P3 | Runtime and catalog labels repeated raw adapter states (`batch-managed`, `adapter-managed / not measured`, `external runtime / not measured`) that the owner cannot act on, and one multi-line value collapsed onto a single line | **FIXED AND VERIFIED** | `443a6cb`: readable states, newline-preserving `show_value`. Verified by reading the panel's labels over the control channel |

None of these change a status in sections 1 and 2; they are additional defects
introduced by the native rewrite, found and closed before handover.
