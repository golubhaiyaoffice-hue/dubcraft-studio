# Task 010.2 — AI Visual refinement

Branch `studio` started at `08ec976`, with backend checkpoint `bb85d84` in its history. The local Master Goal was unavailable. The task brief and approved AI Visual architecture governed the changes. The native build is filmcraft.exe (local QA evidence).

Verified executable SHA-256 `75B97014F73324D1B977507C4A71862073D21699F651C753F45FDE6572AA994E`.

## Native UI

The existing control panel contains an equal-width mode selector, collapsible Setup, aligned duration and advanced controls, and a reusable prompt preset picker. The main action changes with the workflow state. Setup has Plan Blocks, Planned has Analyze All and contextual Analyze Selected, Running has Cancel, and Results exposes the actions the current outcome supports. The result details, review and approval are part of the selected card. Card and timeline selection use the existing FilmCraft seek and viewport behavior.

During a run, status and progress come from the existing backend job. Saved results keep their observations during replacement and display as Saved while the active block displays as Processing. The track-level trash icon and card trash icon require confirmation. They archive the requested results and keep the plan. The other mode and the source artifacts remain available.

The preset library uses FilmCraft preferences. Applying a named preset copies its current text into the appropriate mode's project settings. Renaming, editing or deleting a library entry leaves each project's effective prompt snapshot intact. Selecting an edited preset and applying settings is what updates that snapshot. The existing staleness checks handle changed prompt text.

## Screenshots

These captures are from the canonical Windows executable on disposable QA copies. The state captures use 1600 × 900, with separate dock-resizing and owner-review captures. They stay in the local workspace because the source footage has unverified licensing.

| State or control | Dubbing | Explanation |
|---|---|---|
| Before the refinement | Dubbing Setup (local QA evidence) | Explanation Done (local QA evidence) |
| Setup expanded | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Setup collapsed / Planned | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Advanced settings | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Preset editor | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Running | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Done, collapsed | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Done, expanded | Dubbing (local QA evidence) | Explanation (local QA evidence) |
| Failed and retry | Dubbing, injected failure (local QA evidence) | Explanation, injected failure (local QA evidence) |
| Timeline trash and selection | Dubbing (local QA evidence) | Explanation (local QA evidence) |

Card reset confirmation (local QA evidence) · Track reset confirmation (local QA evidence) · Explanation approval (local QA evidence)

Nine blocks at default width (local QA evidence) · Narrow dock (local QA evidence) · Wide dock (local QA evidence) · Reduced height (local QA evidence)

Running with a previous result retained (local QA evidence) · Timeline selection revealing an off-screen card (local QA evidence)

Long preset at narrow width (local QA evidence) · Final owner review view (local QA evidence)

## Verification

Native interaction used the existing debug control channel to send egui pointer, wheel and keyboard events. Read-only API queries checked the saved ranges, options and job results. QA data and model lifecycle logs live under `qa/ai-visual-task010-2-real/`. Automation logs are under `target/qa/task010-2-native/`.

- Dubbing verified Plan Blocks and Analyze Selected with installed LFM3. The resulting observations described an animated anatomical cutaway. Explanation verified Analyze All, Cancel, Resume and real inference using the source transcript. Both modes captured the actual startup and result states. LFM3 PIDs 25868, 11716 and 33756 advertised audio and video and were released after the jobs.
- Controlled inference errors came from a temporary local fixture. Both modes surfaced a failed block and Retry Failed. Explanation then retried successfully with the real installed model once the fixture exited.
- The numeric duration and slider shared the same saved Dubbing value. Entering 17.5 s and then moving the slider saved 17.3 s. Both modes had distinct named presets after an app restart. Renaming and editing the Explanation preset left the applied prompt and completed block intact. A second project selected the renamed preset, saved the updated text, deleted the library entry while retaining the saved text, and restored its built-in default explicitly.
- Explanation review editing and approval persisted. The narration contract exported through the existing route. Continue opened Script & Dub. Prepare and Casting opened in the same QA session. Dubbing Skip remained functional.
- The individual Explanation reset kept its plan fingerprint and Dubbing's result. The Dubbing track reset retained its planned time range and left the completed Explanation result available on switching back. Focused backend tests covered Explanation track reset and stale-fingerprint rejection.
- Native mouse drags extended the first Dubbing window from 15.012 s to 16.721711 s with its dialogue contained. The Explanation shared boundary moved from 10.340620 s to 12.050331 s. The adjacent block moved with it and the full plan still ended at the exact source duration. Dubbing edge drag (local QA evidence) · Explanation edge drag (local QA evidence)
- The real nine-block plan was inspected at approximately 247, 406 and 625 logical pixels of available dock width at 1600 × 900, and at 1366 × 690. The panel retained vertical scrolling and the primary action stayed within the dock.
- The native combo treats its configured width as a minimum. Laying out a single elided text line before constructing the control kept both preset buttons within the dock at 247 and 406 logical pixels. The narrow Edit button opened the full preset editor.
- `cargo build --offline -p filmcraft` built the canonical executable. `python -m pytest -q` from `backend` returned 73 passes, three passing subtests and two existing Voice Studio route-contract failures. `cargo test --offline -p filmcraft-ui-egui --lib review` passed four focused tests. Full `cargo xtask ci` stopped at the repository-wide format check, including existing differences in unrelated files such as `crates/engine/src/lib.rs`.

## Changed files

- `crates/ui-egui/src/dubforge/visual_ui.rs` and `visual_ui/prompts.rs` implement Setup, state-dependent actions, the result cards and preset editor. `production.rs` reuses the shared timeline for the block status, reveal and track reset affordance.
- `crates/engine/src/autosave.rs` adds the preset list to the existing preferences file.
- `backend/forge/production_api.py` and `prepare_history.py` preserve mode-specific preset selection alongside the project's existing settings. `tools/ai_visual.py` and `tools/ai_explain.py` reuse the existing reset operation for every block in the selected mode.
- `backend/tests/openapi_snapshot.json` and `test_ai_explain.py` record the track reset route and its regression checks.
- `AI-VISUAL-APPROVED-ARCHITECTURE.md` records the preset and reset behavior.

## Limits

LFM3 remains the installed supported vision model for this build. Cancellation still waits at the existing safe runtime boundary. Prepare and Casting received native smoke checks. This task exercised the existing Script & Dub hand-off and left its redesign for the next milestone.
