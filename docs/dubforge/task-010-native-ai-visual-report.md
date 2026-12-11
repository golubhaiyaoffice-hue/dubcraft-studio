# Task 010 native AI Visual integration

The implementation started on branch `studio` at `bb85d84`, with `f17cec0` in its history. Existing local changes to the project instructions and Casting header were preserved. The local Master Goal file was unavailable, so the owner's task and the approved architecture governed this integration.

The canonical Windows build is filmcraft.exe (local QA evidence), produced by `cargo build --offline -p filmcraft`. SHA-256 `618c438ccb9ad40c934c730f546f19fc1db260f2e51954e542c8b90b90540951`.

## Native UI and route wiring

The left panel shows Setup, Planned, Running and Done. It uses the existing dock, Program Monitor and shared review timeline. The list and timeline share block selection and seek through FilmCraft. Dragging a block edge previews the position and submits one range edit on release. An Explanation edge shared by two blocks moves both boundaries. Dubbing keeps the source dialogue IDs and times.

| Native action | Project API below `/api/projects/{slug}` |
|---|---|
| Select mode | `POST /analysis/visual/mode` with project revision |
| Save mode-specific settings | `POST /settings` with project revision |
| Probe LFM3 | `GET /analysis/runtime` |
| Plan, start, resume, retry, re-analyze or skip | `POST /analysis/visual` or `POST /analysis/explain`, with the relevant plan fingerprint for block-specific actions |
| Poll state | `GET /analysis/visual`, `GET /analysis/explain`, existing project progress and jobs |
| Resize | `PUT /analysis/visual/{id}/range` or `PUT /analysis/explain/blocks/{id}/range` |
| Open, edit and approve a result | Existing mode-specific block detail and review routes, using the review token |
| Cancel | Existing mode-specific cancel route. The panel remains in Running until the runner exits. |
| Reset | `POST /analysis/{mode}/blocks/{id}/reset`, archiving the result and review while keeping the plan |
| Continue | Existing Script & Dub navigation. Explanation also uses `POST /analysis/explain/export` for the existing narration contract. |

The backend changes are limited to the existing registry and GPU coordination, per-batch runtime ownership, bounded status updates, stale-plan checks and result reset. Dubbing and Explanation keep separate artifacts. Narration publication and delivery protection retain the existing contract. Backend regression tests cover unique narration IDs, speaker binding, restoring Dubbing timing through source-segment rebuild, stale inputs and delivery protection. Selecting Dubbing remains a mode preference. Restoring published narration timing to source dialogue still requires the existing explicit source-segment rebuild.

## Windows evidence

Automation used FilmCraft's native control channel for pointer, wheel, keyboard and button events. Read-only API queries checked durable results and timings. The projects were disposable copies under `qa/ai-visual-task010-real/`. The application rendered these 1600 × 900 screenshots. The files are available locally under this report's screenshot directory. The displayed source footage has unverified licensing, so the screenshots are excluded from the Git commit under the FilmCraft repository rules.

| State | Dubbing | Explanation |
|---|---|---|
| Setup | Dubbing Setup (local QA evidence) | Explanation Setup (local QA evidence) |
| Planned | Dubbing Planned (local QA evidence) | Explanation Planned (local QA evidence) |
| Running | Dubbing Running (local QA evidence) | Explanation Running (local QA evidence) |
| Done | Dubbing Done (local QA evidence) | Explanation Done (local QA evidence) |

| Native mouse operation | Before, in seconds | After, in seconds |
|---|---|---|
| Dubbing right handle (local QA evidence) | `0–15.012` | `0–17.149138`. Both assigned dialogue IDs and their `0.260–8.066` and `8.066–15.012` ranges stayed unchanged. |
| Explanation right handle (local QA evidence) | `0–31.483334`, `31.483334–62.966667` | `0–27.868493`, `27.868493–62.966667` |
| Explanation left handle (local QA evidence) | `0–27.868493`, `27.868493–62.966667` | `0–29.700013`, `29.700013–62.966667`. List selection then sought the Program Monitor to the second block. |

## Inference and lifecycle

- Dubbing completed a real two-dialogue block and re-analyzed it from the native block inspector. LFM3 described an anatomical chicken animation with developing yolks. Runtime PID 29324 advertised audio and video, served the real inference requests and was released after completion.
- Explanation completed real inference on the 15-second project with existing MOSS transcript context. LFM3 described the animated anatomical cutaway and its chronological changes. Native review edited and approved the observations, exported the narration contract, then reset the result. The planned interval stayed at `0–15` seconds. Analyze Selected and per-block re-analysis regenerated it.
- The 62.966667-second video with no transcript exercised real native Cancel and Resume. The canceled job recorded `paused: true`. The resumed batch completed two blocks on a single owned runtime, PID 3656, and released it. The model described a railway platform, train cab, route map and later a derailed train. Two-block Explanation result (local QA evidence)
- A separate deterministic test occupied the local runtime port with an incompatible test service. The native re-analysis reported the conflict, retained its previous result and left the service available. It succeeded with the real model after the fixture exited. This was a runtime-failure test. The inference observations above came from the installed model.
- Another test service advertised the required capabilities and returned controlled inference errors. The selected block became Failed. The application left the service running. After the fixture exited, native Retry Failed completed the one failed block with real LFM3 and left the two unrequested blocks pending.
- Startup and release evidence is in each QA project's `work/lfm3-runtime.log`. The native QA launcher and focused logs are in `target/qa/task010-native/`. Stopping an owned llama-server on Windows produced exit code 1 after the successful job. No llama-server process remained after the real batches.

## Verification and limits

- Native Windows interactions verified mode switching, the registered LFM3 selector, changing the preferred duration, Advanced settings, custom prompt save and Restore Default, Plan Blocks, list/timeline selection, mouse edge drags, Analyze All, Analyze Selected, Cancel/Resume, re-analysis, review and approval (local QA evidence), reset, contract export, Continue to Script & Dub and Dubbing Skip. Both modes restored their own results after project reopen and subsequent mode switching. Prepare and Casting were opened as native smoke checks.
- `python -m pytest -q` from `backend` passed 72 tests and 3 subtests. The two known Voice Studio contract tests still failed. The route-literal check includes the query string on the Voice Studio jobs URL. The route snapshot is missing 12 Voice Studio routes. The new reset route is recorded.
- The targeted Rust command `cargo test --offline -p filmcraft-ui-egui --lib review` passed four playback/waveform regression tests. Full `cargo xtask ci` stopped at the workspace-wide format gate. It reported differences in the edited shared UI files and in untouched files such as `crates/engine/src/source_placement_tests.rs` and `crates/ui-egui/src/updates_ui.rs`.
- The planner was also tested with synthetic durations of 3, 12, 30, 31, 32, 44, 62, 65, 93.065 and 300 seconds and stale or invalid boundary edits. These deterministic coverage checks are separate from the real native and LFM3 runs.
- LFM3 is the sole supported vision adapter in this build. Cancellation waits for an in-flight request where applicable. The full Script & Dub narration frontend and full Prepare/Casting processing regressions remain outside this verification.

## Changed files

- `crates/ui-egui/src/dubforge/visual_ui.rs` contains the native panel and block inspector. `dubforge.rs` integrates mode state and progress polling. `production.rs` wires the shared timeline. `workflow_ui.rs` removes the superseded Dubbing-only controls. All four paths are under `crates/ui-egui/src/`.
- `backend/forge/tools/ai_visual.py` and `ai_explain.py` contain runtime ownership, plan checks and block operations. `backend/forge/production_api.py`, `model_runtime.py` and `prepare_history.py` wire the existing API, registry and settings history.
- `backend/tests/test_ai_explain.py` adds the planner and reset regressions. `backend/tests/openapi_snapshot.json` records the reset route.
- `docs/dubforge/AI-VISUAL-APPROVED-ARCHITECTURE.md` records the native hand-off and runtime integration.
