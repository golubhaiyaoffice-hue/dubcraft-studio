# DubForge Studio — Master Audit Report

**Audit type:** independent, evidence-based, read-only review of the DubForge Studio
surface inside the FilmCraft fork. No production source was modified.

**Date:** 2026-11-28
**Auditor:** OpenCode agent (text-only; no image interpretation)
**Reports:** `01`–`06` in `docs/dubforge/audit/`

---

## 0. Evidence labels used across all six reports

Every claim in this set carries one of these labels. Anything unlabelled should be
treated as unverified.

| Label | Meaning |
|---|---|
| `[SOURCE]` | Read directly in the current working tree (file + line). |
| `[RUNTIME]` | Observed from the running app/backend during this audit (HTTP status, process, file on disk). |
| `[TREE]` | Read from git history/refs, not from a file on disk. |
| `[PRIOR-REPORT]` | Asserted by an earlier `docs/dubforge/*.md` document; re-checked where practical. |
| `[USER-REPORTED]` | Supplied by the user; not independently reproduced. |
| `[INFERENCE]` | Follows from the above but was not directly observed. |
| `[VISUAL-REVIEW-REQUIRED]` | Cannot be settled without a human (or vision-capable) reviewer looking at a screenshot. |

Status vocabulary is fixed by the brief: **VERIFIED**, **IMPLEMENTED — UNVERIFIED**,
**PARTIAL**, **BROKEN**, **MISSING**, **INHERITED LIMITATION**, **FUTURE / DEFERRED**,
**NOT APPLICABLE**. Severity is **P0–P3**.

---

## 1. Ground truth: what state was actually audited

### 1.1 Repository

`[RUNTIME]` `[TREE]`

| Item | Value |
|---|---|
| Repo | `<repo>` |
| Branch | `studio` |
| HEAD | `bf4f0f194190447faa373ba62378634c4d86670f` — *"Verify native playback, transcription and fitted take export"*, 2026-11-22 07:43:41 +0530 |
| Commits in repo | 4 (`git rev-list --count HEAD`) |
| Working tree | dirty: **44** `git status --porcelain` entries → **63** individual untracked files |
| Canonical executable | `target\debug\filmcraft.exe` |
| Legacy reference | `<legacy-workspace>` (`src/forge`, `frontend/`) |
| Upstream fork base | `<upstream-0.20.1>` |

**The single most important repository fact in this audit:**

`[TREE]` The checkpoint that the prior verification documents describe —
`refs/dubforge/checkpoints/native-pipeline-after` = `3dd79b47dd98c818cb643c9ba71195466acbe158` —
is **not an ancestor of `studio` HEAD**. It is a *child* of HEAD (`bf4f0f1`) living
only on a private ref. No branch contains it (`git branch -a --contains 3dd79b4` is
empty).

Consequences, verified rather than inferred:

- `backend/` contains 53 files in checkpoint `3dd79b4` and **0 files in HEAD**
  (`git ls-tree -r --name-only HEAD -- backend` → 0). In the working tree all 53
  exist on disk (`0` missing), but git tracks none of them (`git ls-files backend`
  → 0 matches). Every Python line of the migration is therefore **unversioned on
  the branch under test**.
- `git log 3dd79b4..HEAD` is empty, so HEAD did not advance past the checkpoint;
  the checkpoint advanced past HEAD and then was dropped from the branch graph.
- Earlier report metadata that says "verified at `3dd79b4…`" is accurate about the
  contents of that commit, but that content is **not** what a fresh clone of
  `studio` gives you.

This is finding **A-01 (P0)**.

### 1.2 Runtime

`[RUNTIME]`

| Item | Value |
|---|---|
| App process | `filmcraft.exe` and its backend `python` were both running during probing; both exited normally before the reports were written |
| Backend launcher | `scripts/backend.py` spawned by `crates/ui-egui/src/dubforge/service.rs` |
| Loopback port | read from the temp dir written by the app (`<temp>/.tmp*/port`) |
| Live data root | `<repo>/data` (real projects `project`, `assam-train-accident-explainer`) |
| QA data root | `<repo>/qa/native-pipeline` (disposable project `import-egg-formation-qa`) |
| Auth | none set: `FORGE_TOKEN` unset → `authenticate` middleware is a pass-through `[SOURCE]` |

Route probes executed against the live backend `[RUNTIME]`:

| Probe | Result |
|---|---|
| `GET /api/projects` | 200 |
| `GET /api/jobs` | 200 |
| `GET /api/models/runtime` | 200 |
| `GET /api/tts/engines` | 200 |
| `GET /api/asr/engines` | 200 |
| `GET /api/separation/models` | 200 |
| `GET /api/voice-library` | 200 |
| `GET /` | **404** |
| `GET /api/projects/project/editor` | **404** |
| `POST /api/projects/project/stages/timing_validate/run` | **404** |
| `POST /api/projects/project/stages/timing_apply/run` | **404** |
| `POST /api/projects/project/tts/control` | **404** |
| `GET /api/projects/project/render/settings` | **404** |
| `GET /api/projects/project/export/settings` | **404** |
| `GET /api/projects/project/script/export` | **404** |

The OpenAPI document served by the running instance listed 44 paths; the two
FastAPI modules declare **46 unique path templates** (49 decorators, 3 duplicated
by the `prefix` loop). The 44 figure is what a client sees; 46 is what was written.

### 1.3 Test baselines re-run during this audit

`[RUNTIME]`

| Suite | Command | Result |
|---|---|---|
| Python (native) | `PYTHONPATH=backend .venv\Scripts\python.exe -B -m unittest discover -s backend/tests` | **12 passed** |
| Rust engine | `cargo test --offline -p filmcraft-engine --lib` | **903 passed, 0 failed, 3 ignored** (21.39 s) |

Both match the numbers in `docs/dubforge/TEST-RESULTS.md`, so that document's
counts are still accurate. Its *coverage* claim is not: see §5.

---

## 2. How complete is the migration, measured

Counting is a coverage proxy, not a quality score. Three independent denominators:

### 2.1 HTTP surface

`[SOURCE]`

| | Legacy (`src/forge/server/*`) | Native (`backend/forge/{prepare,production}_api.py`) |
|---|---|---|
| Route decorators | 119 | 49 |
| Unique path templates | 112 | 46 |
| Project-scoped templates | 78 | 38 |
| Modules owning routes | 3 | 2 |

**40 project-scoped endpoints have no native equivalent** — 51% of the legacy
project surface. They are not uniformly unimportant; the missing set includes every
route that finishes a dub.

### 2.2 Python package

`[SOURCE]`

| | Legacy | Native |
|---|---|---|
| `.py` files | 64 | 48 |
| Lines | 18,675 | 13,964 |
| `tools/*.py` modules | 39 | 25 |

**Only in legacy (21 files)** — these are the functional gaps:

```
cli.py                      server/app.py            server/studio_routes.py
__main__.py                 server/voice_routes.py
tools/edit_sequence.py      tools/export.py          tools/filmcraft.py
tools/mix.py                tools/premiere_xml.py    tools/qc.py
tools/render_preflight.py   tools/timing.py          tools/video_encoding.py
tools/voice.py              tools/studio_reference.py tools/studio_transcript.py
tools/studio_voice.py       tools/voice_reference_transcribe.py
worker/reference_whisper.py
```

**Only in native (5):** `prepare_api.py`, `prepare_history.py`, `production_api.py`,
`worker/moss_runner.py`, `worker/separation_runner.py`.
**Shared (43)** — but they are *forks*, not links: e.g. `tools/ai_visual.py` is
+5/−63 lines versus legacy, `tools/separation.py` +34/−39, `job_control.py` +4/−11.

### 2.3 Stage surface

`[SOURCE]` Legacy `frontend/js/app.js:696` defines an 11-stage rail; the native shell
defines 5 pages.

| # | Legacy stage | Native page | State |
|---|---|---|---|
| 1 | Input | Prepare | present |
| 2 | Separate | Prepare | present |
| 3 | Transcribe | Prepare | present |
| 4 | Script | Script & Dub | present (as exchange) |
| 5 | Generate & Fit | Script & Dub | generation only |
| 6 | Fit | — | **absent** |
| 7 | Edit | Edit (NLE) | replaced by the NLE |
| 8 | Export | — | **absent** |
| 9 | Speakers | Casting | present |
| 10 | AI Visual | AI Visual | present |
| 11 | Voices | Casting + overlay | partial |

Stage counts: 6 fully present (1–4, 9, 10), 2 partial (5 generation-only, 11),
1 replaced by the NLE (7), 2 absent (6 Fit, 8 Export).

---

## 3. Finding register

41 findings. IDs are stable and reused verbatim in reports 02–06.

| ID | Sev | Status | Title |
|---|---|---|---|
| A-01 | P0 | BROKEN | Migration is unversioned on `studio`: `backend/` untracked at HEAD; verified state exists only on a private ref |
| A-02 | P1 | MISSING | No `forge` CLI in the native backend; the documented operating contract cannot be executed |
| A-03 | P1 | INHERITED LIMITATION | 43 modules are forked copies, not a shared package; native and legacy drift apart |
| A-08 | P1 | BROKEN | Two project models with no transaction: `project.json` (Python) and `studio.fcproj` (Rust) |
| A-04 | P2 | BROKEN | Legacy fallback is a path injection with no version pin and mixed module shadowing |
| A-05 | P2 | INHERITED LIMITATION | `data/prepare.toml` hardcodes machine-absolute model paths; one key is dead |
| A-06 | P2 | INHERITED LIMITATION | `scripts/backend.py` refuses any data root outside repo `data/` or `qa/` |
| A-07 | P3 | PARTIAL | No schema/version handshake between the Rust project file and the Python pipeline state |
| B-01 | P0 | MISSING | Ten pipeline stages have no native route: fit, mix, export, QC, Premiere, editor, TTS control |
| B-02 | P1 | BROKEN | `/editor` missing → `read()` stores an error object forever; fitted-audio affordance is dead |
| B-03 | P1 | BROKEN | `timing_validate`/`timing_apply` 404 although the UI renders buttons that call them |
| B-04 | P1 | MISSING | No cancel/pause for separation, ASR, TTS or export; only AI-visual cancel exists |
| B-11 | P2 | PARTIAL | Route coverage is 12 Python tests for 46 routes (218 LOC) |
| B-05 | P2 | PARTIAL | `_jobs` is an in-process dict; job history and SSE subscribers vanish on restart |
| B-06 | P2 | MISSING | No QC/report/verification route; the app cannot check its own output |
| B-07 | P2 | INHERITED LIMITATION | Auth is optional; the loopback API is unauthenticated by default but still binds `127.0.0.1` |
| B-08 | P2 | PARTIAL | `ai_visual` fork removed config-driven vision server and project save helpers |
| B-10 | P2 | PARTIAL | Prepare history digests every tracked file per edit with no retention policy |
| B-12 | P3 | MISSING | Low-risk legacy CRUD not migrated: script revisions/restore/archive, project rename/archive, speaker portraits, model `recover` |
| B-09 | P3 | PARTIAL | `state.job` lost `tool`/`pid`/`started_at`; job identity lives only in `active-run.json` |
| U-01 | P1 | BROKEN | Home "Voice Studio"/"Transcription" cards link to `/#/voice`, `/#/transcription`; `/` is 404 |
| U-02 | P1 | BROKEN | Dubbing "Settings" opens FilmCraft Preferences, not project settings (which the backend supports) |
| U-04 | P1 | PARTIAL | Jobs overlay is read-only: no cancel, pause, retry or per-job log |
| U-13 | P1 | IMPLEMENTED — UNVERIFIED | Accessibility of the custom DubForge widgets is unverified; only dock tabs register explicit roles |
| U-03 | P2 | PARTIAL | Voice Library is read-only (no create/import/favourite/assign), and the verify/transcribe/test reference routes behind it were not migrated |
| U-05 | P2 | PARTIAL | New-project form exposes 4 of the 8 fields `CreateProject` accepts; speaker mode is guessed from `source_lang == "zh"` |
| U-06 | P2 | BROKEN | Fit/timing panel failures are silent on the Edit page and only reach the status bar |
| U-07 | P2 | PARTIAL | 5 pages vs 11 legacy stages; no Export or QC stage in the shell |
| U-09 | P2 | MISSING | No approval or human-review acceptance anywhere: `set_approval` and `/analysis/visual/{block}/review` are unreachable from UI and API |
| U-15 | P2 | MISSING | No way to exclude a line: `/segments/{line_id}/toggle` was not migrated and the UI has no toggle |
| U-12 | P2 | PARTIAL | 14 unconditional GETs every 2 s; the backend's event bus has no subscriber endpoint (dead `publish()`) |
| U-08 | P3 | BROKEN | The error banner is suppressed precisely on the Edit page |
| U-10 | P3 | BROKEN | `add_stems` mutes `A1` unconditionally, without recording that the source was muted |
| U-11 | P3 | INHERITED LIMITATION | Audition and speaker preview shell out to `ffplay` (PATH dependency, no seek/volume) |
| U-14 | P3 | INHERITED LIMITATION | No i18n for DubForge strings (legacy had none either — parity, not a regression) |
| Q-01 | P0 | MISSING | No automated coverage of any dub-pipeline route end-to-end |
| Q-02 | P1 | PARTIAL | All end-to-end evidence is one 1080×1920 clip, 12 takes, one speaker profile |
| Q-03 | P2 | PARTIAL | Fit overruns up to 1.594 s are recorded but never gated |
| Q-04 | P2 | MISSING | No legacy-vs-native equivalence harness for SRT, timing plan or mix |
| Q-06 | P2 | MISSING | No test covers recovery from a failed separation (the real project is in exactly that state) |
| Q-05 | P3 | PARTIAL | No script rebuilds the QA project from scratch |

### Counts by severity

| Severity | Count | IDs |
|---|---|---|
| P0 | 3 | A-01, B-01, Q-01 |
| P1 | 11 | A-02, A-03, A-08, B-02, B-03, B-04, U-01, U-02, U-04, U-13, Q-02 |
| P2 | 19 | A-04, A-05, A-06, B-11, B-05, B-06, B-07, B-08, B-10, U-03, U-05, U-06, U-07, U-09, U-12, U-15, Q-03, Q-04, Q-06 |
| P3 | 8 | A-07, B-09, B-12, U-08, U-10, U-11, U-14, Q-05 |
| **Total** | **41** | |

### Counts by status

| Status | Count | IDs |
|---|---|---|
| VERIFIED | 0 findings | Verified items are requirements, not defects — see report 02 |
| IMPLEMENTED — UNVERIFIED | 1 | U-13 |
| PARTIAL | 14 | A-07, B-09, B-10, B-11, B-05, B-08, U-03, U-04, U-05, U-07, U-12, Q-02, Q-03, Q-05 |
| BROKEN | 10 | A-01, A-04, A-08, B-02, B-03, U-01, U-02, U-06, U-08, U-10 |
| MISSING | 10 | A-02, B-01, B-04, B-06, B-12, U-09, U-15, Q-01, Q-04, Q-06 |
| INHERITED LIMITATION | 6 | A-03, A-05, A-06, B-07, U-11, U-14 |
| FUTURE / DEFERRED | 0 | Nothing is documented as deferred anywhere in the repo |
| NOT APPLICABLE | 0 findings | Two *requirements* are N/A (legacy timeline endpoints; see report 02 R-40/R-41) |

---

## 4. The three P0 findings, stated plainly

**A-01 — the migration is not under version control where it matters.**
The branch that every prior document names as the working branch does not contain
`backend/` at all. Reverting to HEAD, cloning, or switching branches destroys
13,964 lines of Python and the 53 files the pipeline depends on. Any future agent
that runs `git checkout .` or `git clean -fd` while on `studio` deletes the only
copy of the backend that is not in a ref. The fix is a commit, not code.
(Detail: report 04, §2.)

**B-01 — the pipeline cannot finish inside the product.**
Generation exists end-to-end (12 takes produced and QC'd on the QA project).
Everything after it is absent from the native backend: no fit (`tools/timing.py`
did not migrate), no mix, no SRT/XML export, no QC, no Premiere audit.
The last mile is "export from the NLE by hand". This is a deliberate architectural
choice in one respect (the NLE is the editor) and an unfinished migration in the
other (the legacy mix/export/QC stages were not ported and are not orchestrated).
(Detail: reports 02 §3.7–3.10 and 04 §3.)

**Q-01 — nothing tests the pipeline.**
12 tests cover 3 files. None of them touches a route that generates audio, and
none exercises the state machine that spans separation → ASR → segments → script →
TTS. The 903 Rust tests are engine/UI-unit tests; they cannot see a 404 from a
route the UI calls. The two 404s in B-03 are exactly the class of bug a route-level
contract test would have caught on day one.
(Detail: report 05, §2.)

---

## 5. What the prior documents claimed, and what still holds

`[PRIOR-REPORT]` re-checked against source:

| Prior claim | Verdict |
|---|---|
| "903 engine tests pass; 12 Python tests pass" | **Holds.** Re-ran both. |
| "Native pipeline verified: 12 takes, 48 kHz mono, QC ok" | **Holds** for the QA project; the take JSONs and WAVs are present with `qc.ok = true`. |
| "6 visual blocks analyzed" | **Holds** in `target/qa/native-pipeline/e2e-evidence.json`. |
| "Fitted audio export verified" | **Does not hold on the current branch.** The commit message says "fitted take export", but `tools/timing.py` (the only fit engine) is absent from `backend/forge/tools/`, and both fit routes 404 at runtime. Whatever that commit verified lives in `3dd79b4`, not in HEAD's tree. |
| "Prepare refinement complete" | **Holds** for the routes that exist (transcript edit, retake, history checkout, remove stem/transcript). |
| "Legacy parity tracked in IMPLEMENTATION-STATUS" | **Does not hold** — the status document lists stages as done that have no route (see report 02, column *prior claim*). |

### Overruns recorded in the E2E evidence

`[RUNTIME]` `target/qa/native-pipeline/e2e-evidence.json` records four lines over
slot: 0.081 s, 0.667 s, **1.594 s**, 0.157 s. Nothing in the app or the backend
flags them, because the fit stage that would decide them is missing. Q-03.

---

## 6. Cross-workspace consistency (native vs legacy)

Five classes of inconsistency were confirmed, plus one vocabulary drift; full table in
report 04 §7.

1. **Module identity.** 43 modules exist twice with different content. A bug fixed
   in one side does not reach the other, and there is no test that compares them.
2. **Route vocabulary.** Legacy has `/script/put` + `/script/line/{id}` + revisions;
   native has `/script/line/{id}` + exchange only. A client written against legacy
   cannot talk to native.
3. **Stage vocabulary.** Legacy dispatches `POST /stages/{stage}/run` for any stage;
   native hardcodes four stage routes and has no dispatcher. This is why the UI's
   `stages/timing_validate/run` call fails: the generic verb it imitates does not
   exist.
4. **Job control.** Legacy had `/tts/control` with pause/cancel; native has only
   `analysis/cancel`. Job semantics diverged.
5. **Config.** Legacy read `data/prepare.toml` through `load_config()`; the native
   `ai_visual.py` fork dropped that and hardcodes `SERVER`. Two identical features
   now get their vision endpoint from different sources.

---

## 7. What this audit could not settle

Honest boundaries, all `[VISUAL-REVIEW-REQUIRED]` or blocked by the no-mutation rule:

- **Visual quality** of Home / Prepare / Casting / AI Visual / Script / Edit. Text
  review of the egui code cannot tell you whether a panel reads well, overflows, or
  collides at 1280×800. Screenshots exist in `docs/dubforge/screenshots/` for a
  human reviewer; this audit makes **no** claim about how they look.
- **Perceptual audio**: whether the dubbed Hindi actually sounds like the source
  speaker, whether separation leaves artefacts, whether 1.59 s of overrun is
  audible. Nothing here listens.
- **Long-form performance**: QA media is a single ~23.6 s vertical clip. No 40-minute
  project was processed.
- **Premiere / DaVinci import** of the exported XML or the `studio.fcproj`.
- **Multi-speaker dialogue**: the only evidence is one `S01` assignment.
- **Accessibility**: no screen-reader session was run.
- **Anything requiring mutation of the real project** — the audit never wrote to
  `data/projects/`.

---

## 8. Reading order

| Report | Answers |
|---|---|
| `02-WORKSPACE-REQUIREMENTS-MATRIX.md` | Which product requirements exist, which are broken, in a 51-row matrix with status + severity + evidence. |
| `03-FRONTEND-NATIVE-UI-AUDIT.md` | Whether the egui shell is a real product surface or a thin adapter over an NLE; navigation, dead ends, state handling. |
| `04-BACKEND-MIGRATION-AND-API-AUDIT.md` | Exactly what migrated, what forked, what is missing, route by route; the process/versioning risk. |
| `05-END-TO-END-AND-REGRESSION-TEST-PLAN.md` | What to test, in what order, with pass criteria, on disposable data only. |
| `06-PRIORITIZED-IMPLEMENTATION-HANDOFF.md` | The repair sequence, sized and sequenced, with acceptance criteria per item. |

---

## 9. Bottom line

The native UI is real: 4,656 lines of purpose-built egui for DubForge, driving a
real Python service, producing real audio that passes QC. That part works and is
verified.

The product is not shippable as a dubbing tool yet, for three independent reasons
that must be fixed in this order: the work is not committed (A-01), the pipeline
stops at generation and cannot export or verify anything (B-01), and there is no
test that would notice either (Q-01). Everything else in this register is a
consequence or a detail.

No completion percentage is offered here on purpose: the denominator depends on
whether "done" means "the five screens work" (largely yes) or "the eleven dubbing
stages work" (roughly half, and not the half that produces a deliverable).
