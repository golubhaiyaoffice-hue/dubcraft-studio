# End-to-End and Regression Test Plan

Purpose: replace "it worked once on one clip" with a plan that can be executed
repeatedly, on disposable data, and that would have caught the defects in reports 01–04.

Nothing in this document was executed against the user's real projects. The mutation
policy for the whole audit is §1.

---

## 1. Safety rules (non-negotiable)

1. **Data root.** Every test that writes runs with
   `DUBFORGE_STUDIO_DATA=<repo>\qa\<suite>` (absolute). `scripts/backend.py` already
   refuses anything that is not `<repo>\data` or under `<repo>\qa`, which enforces this
   at runtime.
2. **Never** point a test at `data/projects`. The two live projects
   (`project`, `assam-train-accident-explainer`) are user state.
3. **Separate process.** Start a dedicated `filmcraft.exe --control <port>` (or the
   backend alone on an ephemeral port) per suite; never attach tests to the app the user
   is running.
4. **One GPU job at a time.** `gpu_lock` protects a project, not the machine. Serialize
   TTS/ASR/separation across the suite; do not run suites in parallel.
5. **No paid inference.** Fish-Drama3, VoxCPM2, MOSS, UVR and the vision server are
   local. Do not add any test that calls a hosted API.
6. **Fixtures are copies.** Copy a project directory (`project.json`, `studio.fcproj`,
   `work/`, `takes/`) into the suite root; never edit in place.
7. **Assertions on artifacts, not vibes.** A test passes on file existence, `sha256`,
   `ffprobe` fields, HTTP status/shape, and numeric tolerances — never on "looks right".

---

## 2. What exists to test against today

`[RUNTIME]`

| Fixture | Path | Contents | Usable for |
|---|---|---|---|
| Native QA project | `qa/native-pipeline/projects/import-egg-formation-qa` | `multi`, `moss` ASR, `fish_drama3` TTS, 12 takes (48 kHz mono, `qc.ok`), 6 visual blocks, stems present, `state.stage = analyzed`, `dubbing_sequences` seq 4 (`Dubbed edit`: 1 video + 5 audio tracks, 13 audio items) and seq 10 (`Source review`: 3 audio items) | Everything from transcript onward; no re-generation needed |
| E2E evidence | `target/qa/native-pipeline/e2e-evidence.json` | project path, clip lanes (47/54), 12 takes, visual dict, overruns 0.081 / 0.667 / 1.594 / 0.157 s | Regression baseline numbers |
| Source clip | `target/qa/import-egg-formation-qa.mp4` | 1080×1920, 60 fps, ~23.6 s | Media stage only (short) |
| Real projects | `data/projects/{project,assam-train-accident-explainer}` | — | **read-only reference**, never a test target |

Gaps that block full-coverage suites and need fixtures supplied by the owner:

- a **two-speaker** clip (~60 s) for diarization and casting;
- a **long-form** clip (≥20 min) for performance/fit;
- the **original source audio** for a listening test (the QA clip is synthetic).

---

## 3. Test tiers, in the order they should be built

The ordering is deliberate: each tier is cheaper than the next and catches the class of
defect that made the next tier fail in the first place.

### T0 — Contract tests (minutes, no GPU)

The cheapest possible insurance against A-01/B-02/B-03, and the tier that does not
exist at all today.

| ID | Test | Pass criteria |
|---|---|---|
| CT-01 | Every path the UI calls exists in the backend | Extract string literals from `crates/ui-egui/src/dubforge/**` (the script in §7 does this), resolve each against the FastAPI `app.routes`, fail on any unmatched. **Today: 1 failure** (`{route}/editor`) and 2 (`stages/timing_*`). |
| CT-02 | Every native route is covered by at least one test | Coverage report of route → test id; fail if a route has none. 46 routes, 0 covered today. |
| CT-03 | OpenAPI snapshot is stable | `GET /openapi.json` compared to a committed snapshot; fail on any added/removed path without a snapshot update (forces a review of vocabulary changes). |
| CT-04 | Error-code vocabulary matches docs | Parse `ProjectError("CODE"` literals; assert every code referenced in `AGENTS.md` exists, and every code raised is documented. **Today: `TARGET_LANGUAGE_LEAK` is documented but `SCRIPT_INVALID` is raised.** |
| CT-05 | `backend/` is tracked | `git ls-files backend | wc -l` > 0. **Today: fails (A-01).** |

### T1 — Route-level integration (minutes each, one stage per test)

Each test starts from a **copy** of the fixture, calls one route, and asserts on both
the HTTP response and the artifact on disk.

| ID | Route under test | Assertions |
|---|---|---|
| IT-01 | `POST /stages/prepare_input/run` | 200 + `job_id`; `work/audio/*.wav` exists at 16 kHz mono and 48 kHz stereo; `state.stage == "prepared"` |
| IT-02 | `POST /stages/separation/run` | 200; `work/separation/{vocals,background}.wav` exist; both non-silent (`audio_qc.inspect` flags empty); `work/separation/.cache_key` written |
| IT-03 | `POST /stages/transcribe_review/run` | 200; `work/asr/transcript.json` has >0 units; engine name recorded in provenance; a second identical call reuses the cache (no mtime change) |
| IT-04 | `POST /stages/final_segments/run` | 200; `work/segments/scene_001.json` line count == transcript line count; both `review_lines` and `lines` shapes present |
| IT-05 | `PUT /script/line/{id}` | 200; `revision` increments; a CJK string in a Hindi line returns 400 `SCRIPT_INVALID`; a stale `expected_revision` returns 409 `REVISION_CONFLICT` |
| IT-06 | `POST /script/exchange/{export,validate,save}` | export returns JSON with `validation_token`; save with an unknown `line_id` returns 400 `LINE_UNKNOWN`; save with a changed token returns 400 |
| IT-07 | `POST /tts/regenerate` | 200; new take revision; previous take preserved in `takes/{lid}/history`; `wav_sha256` matches the WAV on disk; `qc.ok` |
| IT-08 | `POST /tts/generate` (missing only) | only missing/failed lines are produced; an already-valid take is not regenerated (mtime + sha unchanged) |
| IT-09 | `POST /speakers/{action}` | create → rename → assign → validate; validate returns `final_segments`; a stale `expected_revision` returns 409 |
| IT-10 | `POST /analysis/visual` + `PUT …/range` | status object has `blocks`; `range` updates that block's start/end and bumps the fingerprint; `analysis/cancel` on a running job yields `cancelled` |
| IT-11 | `GET /editor` | **expected to fail today** — this is the test that proves B-02; once implemented, assert `fit_stale`, `fit.segments[]` shape matches what `production.rs:1031-1041` reads |
| IT-12 | `POST /stages/timing_validate/run`, `POST /stages/timing_apply/run` | **expected to fail today** (B-01/B-03); once implemented, assert classify report and `takes/audio/fitted/{lid}.wav` |
| IT-13 | `POST /tts/control` `{action:"pause"}` then `{action:"cancel"}` | **expected to fail today** (B-04); once implemented, assert `state.status` transitions to `paused`/`cancelled` and `progress.label` says "Resume available" |

### T2 — End-to-end (one full run per release)

| ID | Test | Pass criteria |
|---|---|---|
| E2E-01 | create project → prepared → separated → transcribed → segments → script (agent-written Hindi) → TTS → fit → place in `Dubbed edit` → mix → SRT → XML → QC | Every stage artifact exists and is non-empty; 0 untranslated lines; every line fit within its slot **or** explicitly waived; final MP4 has audio+video streams, duration within ±1 frame of the plan, no silent tail; `report.md` emitted |
| E2E-02 | Same as E2E-01 but `sync_mode = video_stretch` | Retime plan produced; CFR output verified; no audio rate outside the policy |
| E2E-03 | `background = keep` vs `mute` vs `voice_only` | `voice_only` render contains no source-dialogue band (compare spectral energy in a dialogue-only window vs the same window in the source); `keep` preserves the bed |

**Current status: impossible.** E2E-01 cannot pass because fit, mix, SRT, XML and QC
have no routes. The most that can be executed today is E2E-00:

| ID | Test | Pass criteria | Status |
|---|---|---|---|
| E2E-00 | generation path only: prepared → separated → transcribed → segments → script → TTS → place takes | 12/12 takes generated and `qc.ok`; `Dubbed edit` has one audio item per take; `Source review` has the two stems | **PASSED** on 2026-11-24 (see `e2e-evidence.json`); re-verified structurally this audit |

### T3 — Regression / legacy equivalence

There is no test today that compares native output to what legacy produced for the same
input. Without it, "the migration works" means "it produced something".

| ID | Test | Pass criteria |
|---|---|---|
| RG-01 | Same transcript + same script → identical segment line IDs, start/end within 1 ms, and identical SRT text order | byte-identical SRT except timestamps |
| RG-02 | Same takes + same policy → fit decisions match legacy `timing.classify_all` action per line | ≥99% identical actions; any difference explained by a documented policy change |
| RG-03 | Same project → artifact manifest contains an entry per produced file, `manifest.verify()` reports 0 missing / 0 mismatched | exact |

RG-01/RG-02 require keeping a legacy run as a golden fixture. Both should be run once
now, while `<legacy-workspace>` still exists, because it is the only oracle.

### T4 — Failure paths and recovery

The real project in `data/` is currently sitting in a failed-separation state with a
stale `state.job`; that is the state arithmetic the product gets wrong most often.

| ID | Scenario | Pass criteria |
|---|---|---|
| FR-01 | Kill the backend mid-TTS | Restart → `state.status` is not left `running`; `job_control.reconcile` marks the run failed with a retryable error; already-written takes remain valid (`wav_sha256` matches); resuming regenerates only the missing lines |
| FR-02 | Separation returns no stems (the live-project failure) | `SEPARATION_FAILED` recorded once, `next_action` points at `separation.log`, UI offers retry, no half-written `vocals.wav` |
| FR-03 | Model process wedged (no heartbeat) | `GET /api/models/runtime` reports the engine unstable; `POST /models/runtime/{engine}/recover` exists (**today: 404**) and clears it |
| FR-04 | `REVISION_CONFLICT` on script save | 409, no partial write, draft preserved in the UI |
| FR-05 | Prepare checkout with a damaged version | `PREPARE_VERSION_DAMAGED`, active version untouched, journal cleaned up |
| FR-06 | Two job starts in a row | second returns 409 `PROJECT_BUSY`; no second worker thread |
| FR-07 | App killed while `add_stems` is running | session saves or refuses cleanly; no half-placed clip |
| FR-08 | Disk full during TTS | atomic write leaves no zero-byte take; error recorded, not a crash |

### T5 — Manual/human (cannot be automated here)

| ID | Test | Why manual | Status |
|---|---|---|---|
| MN-01 | Import exported Premiere XML into a disposable sequence | needs Premiere | **NOT RUN** |
| MN-02 | Listen to 10 dubbed lines against their source | perceptual | **NOT RUN** |
| MN-03 | Listen to a `voice_only` render for bed leakage | perceptual | **NOT RUN** |
| MN-04 | Screen-reader pass over Prepare → Casting → Script & Dub | needs NVDA/Narrator | **NOT RUN** |
| MN-05 | Visual review of every screenshot in `docs/dubforge/screenshots/` at 1280×800 and 1024×700 | **this agent cannot see images** | **NOT RUN** |
| MN-06 | Pointer drag, wire drag, track-height drag in the timeline | prior baseline lists them unverified | **NOT RUN** |
| MN-07 | Auto-translation of a line (if product intends it) | no evidence it exists | **NOT RUN** |

### T6 — Performance / long-form

| ID | Test | Pass criteria |
|---|---|---|
| PF-01 | 40-min source, full prepare (extract → separate → transcribe) | completes without OOM; peak RSS recorded; no timeout > 2 h |
| PF-02 | 300-line TTS batch | progress advances monotonically; UI poll does not degrade (see U-12); cancel works (blocked on B-04) |
| PF-03 | UI idle with a project open | measure requests/minute — **today ~420** (14 GETs / 2 s); target < 60 after SSE |

---

## 4. What this audit actually ran

`[RUNTIME]` — executed, with results:

| Run | Command | Result |
|---|---|---|
| Python unit tests | `PYTHONPATH=backend .venv\Scripts\python.exe -B -m unittest discover -s backend/tests` | **12 passed** |
| Rust engine tests | `cargo test --offline -p filmcraft-engine --lib` | **903 passed, 0 failed, 3 ignored** (21.39 s) |
| Route probes | `Invoke-WebRequest` against the live backend | 7 × 200, 1 × 404 (`/`), 7 × 404 (missing routes) |
| Artifact verification | read `project.json`, `state.json`, 12 take JSONs, `studio.fcproj`, `e2e-evidence.json` | consistent; `qc.ok` true on all 12 takes; 48 kHz mono |
| Git state verification | `git status`, `ls-tree`, `merge-base --is-ancestor`, `cat-file` | A-01 confirmed |

## 5. What this audit did **not** run, and why

| Not run | Reason |
|---|---|
| Any mutation of a project (regenerate, fit, re-separate) | prohibited: no writes to user data; no expensive GPU work during the audit |
| E2E-01 (full pipeline) | impossible — routes absent (B-01) |
| Two-speaker diarization | no fixture |
| 40-minute long-form | no fixture; heavy GPU |
| Premiere/DaVinci import | manual step, no NLE interaction allowed |
| Listening tests | cannot hear |
| Screenshot visual review | cannot see images |
| Accessibility pass | no screen reader |
| Legacy-vs-native equivalence (RG-01/02) | would require running the legacy app; out of scope for a read-only audit |

---

## 6. Definition of done for the pipeline (acceptance gate)

A release is testable-complete when all of these hold **on a disposable QA project**:

1. CT-01 .. CT-05 pass (no dead UI route, every route tested, snapshot stable,
   vocabulary consistent, backend tracked).
2. E2E-01 passes with **zero** manual steps between "video file" and "MP4 + SRT + XML".
3. Every line is either fitted within policy or explicitly waived in `report.md`.
4. `qc` verifies: streams present, duration ±1 frame, audio non-silent, no black/silent
   tail, no source-language text in the script.
5. FR-01 (crash mid-batch) leaves a resumable project and no corrupt take.
6. MN-01 and MN-02 have been performed by a human and recorded in the report.

Until (2) holds, the product is a generation tool with an NLE escape hatch, and no test
plan can make it a dubbing pipeline.

---

## 7. Harness notes (so the next person does not rebuild this)

**Contract extraction** (implemented during this audit, ~20 lines of Python):

```python
# every route literal in the UI, resolved against app.routes
ui = set()
for p in glob('crates/ui-egui/src/dubforge*.rs') + glob('crates/ui-egui/src/dubforge/*.rs'):
    for m in re.finditer(r'"([a-z][a-zA-Z0-9_\-/{}]*)"', open(p, encoding='utf-8').read()):
        if '/' in m.group(1): ui.add(m.group(1))
```

then normalize `{slug}`/`{id}` placeholders and subtract from
`{r.path for r in app.routes}`.

**Serving the app for tests.** Prefer the backend alone:

```powershell
$env:FORGE_PROJECTS_ROOT = "$repo\qa\<suite>\projects"
$env:FORGE_VOICE_LIBRARY_ROOT = "$repo\qa\<suite>\voices"
$env:PYTHONPATH = "$repo\backend"
& "$repo\.venv\Scripts\python.exe" -m uvicorn forge.prepare_api:app --port 0
```

or drive the real app through the control protocol
(`filmcraft --control <port>` + `FILMCRAFT_CONTROL_TOKEN`, see
`docs/control-protocol.md`) — `scripts/smoke-native.py` is the working example and
already launches with `--data-dir target/qa/studio-prefs`.

**Rebuilding the fixture** (no script exists — Q-05): copy
`qa/native-pipeline/projects/import-egg-formation-qa` to a new slug, rewrite
`project.json.slug`/`name`, delete `state.json` (it is regenerated), and re-point
`studio.fcproj`'s `dubbing_sequences` tuple at the new slug. Everything downstream
(takes, history, artifacts) remains valid because paths are relative to the project
folder.
