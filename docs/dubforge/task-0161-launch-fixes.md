# Task 016.1 — DubCraft Studio launch fixes

Branch `studio`. Starting HEAD `9f3094e`. Task 016.0 and concurrent changes were already present in the working tree. Task 016.1 is uncommitted for owner review. The canonical Windows executable is `target/debug/DubCraft.exe`.

## Cloud TTS and model selection

The provider selector depended on discovered engine rows. An empty registry offered no way to reach setup from Script & Dub. The selector now lists providers independently, starts with OpenRouter and Custom Provider, and opens the existing Models registry directly. Saving credentials starts discovery in the background. The same registry exposes Test Connection, Refresh Models, Test Voice and editable manual speech models. Exact OpenRouter route and zero-price checks still run before free synthesis.

Model selection now refreshes project and TTS settings without refetching the engine catalog or inspecting unrelated model runtimes. Switching back to a model restores its active provider and category. Model and voice selection preserve active takes. Native verification used a clean profile and a disposable Explanation project.

| Native operation | Observed outcome |
| --- | --- |
| OpenRouter setup | Entered the temporary key through the masked field. Save discovered both exact free routes. Test Connection succeeded. |
| Fish S3 Pro free | Provider Default, without a saved preset assignment. Hindi take T4 on `L500005`, 3.422 s. The WAV appeared in Script & Dub and replaced the managed Edit media under clip ID 36. |
| HeyGen Voice Turbo free | Verified `nadine` voice. Hindi take T3 on `L500003`, 3.585 s. The waveform appeared and Edit retained clip ID 33. |
| Take History and playback | Restored the archived take and then HeyGen T3. Native output meters responded during playback with the original track muted. Switching between local Libra and cloud HeyGen retained the active take identities. |
| Custom provider | A disposable OpenAI-compatible provider remained configurable after a refused discovery connection. Entered and saved manual model ID `qa/manual-voice` and explicit voice ID `qa-sample`. The registry marked its pricing as unverified. A focused backend test verifies the free-only check rejects an ineligible exact route before synthesis. |
| Custom Voice | Opened the Windows chooser with Agent Desktop, imported a WAV synthesized from a public QA preset, saved it to the Voice Library and assigned it to the narrator. Left the transcript empty. Native Test Voice wrote a validated preview and Regenerate produced real HeyGen reference-clone T4, 3.248 s, on `L500003`. The true WAV duration carried into a fresh native Edit sequence. |
| Credential removal | Removed both disposable providers through Models. The QA credential registry was empty afterward. All active WAV hashes remained the same. |

Both exact free routes reported zero prompt and completion pricing and supported inline references. Fish exposed Provider Default with MP3 and PCM. HeyGen exposed 24 verified IDs through its matching speech endpoint, with PCM. The exact free routes exposed no language roster. Hindi was verified by the native generation runs. Output WAVs were 48 kHz mono. The API uses the documented speech endpoint and reference fields. [OpenRouter TTS guide](https://openrouter.ai/docs/guides/overview/multimodal/tts) · [Create speech](https://openrouter.ai/docs/api/api-reference/tts/create-speech)

## Native sequences

Workspace navigation previously invoked the same native command that opened a timeline tab. The native sequence remains in the project when its tab is closed. Edit navigation uses an already open valid sequence. Timing & Fit can explicitly reopen a closed working sequence or create a fresh one. Export can use the intended working sequence by ID while leaving its tab closed. Native Delete Sequence participates in existing project Undo/Redo. Continue to Edit creates a fresh numbered sequence with current resources and cuts.

The native QA closed `Edit 01`, switched to Script & Dub and Export, confirmed that Export targeted the original ID and that the tab stayed closed, then explicitly reopened it. Continue to Edit created `Edit 02` with current takes and cuts and preserved `Edit 01`. Delete, Undo, Redo, navigation and project Save/Reopen preserved the correct sequence identities and contents. A second Continue to Edit constructed a fresh cut sequence after the working sequence had been deleted.

## Resource Monitor

The strip reserves separate fixed-width text cells and falls back to a compact launcher when space is limited. The popup interpolates bars over 280 ms and colors them by the current measured utilization band. Numeric values remain unsmoothed. Observed at 1880 and 1450 pixels using the Windows build. The live readings reported a GeForce RTX 5080, 16,303 MiB dedicated capacity, 2,569 MiB dedicated usage and approximately 242 MiB shared usage in one sample. The strip was hidden at 1340 pixels to keep room for the existing header controls.

## Focused checks

- `cargo build --offline -p filmcraft` passed. Native QA exposed a picker interaction and a stale engine browse filter, which were corrected before publishing the final canonical build.
- `cargo test --offline -p filmcraft-engine --lib sequence_tabs_tests` passed all 6 tests.
- `python -m pytest -q backend/tests/test_cloud_tts.py backend/tests/test_resource_take_controls.py` passed all 9 tests.
- Two existing Voice Studio contract checks failed. The OpenAPI snapshot is missing 12 Voice Studio routes, and the literal checker treats `/api/voice-studio/jobs?limit=30` as a route path. Task 016.1 adds no endpoint paths.
- Native cloud cloning was verified with HeyGen and a WAV. Local custom-voice inference, MP3/FLAC reference upload, Force Cleanup during an active job, a full export render, and controlled measurements at all four utilization bands remain unverified.
- The owner's running instance kept its previous Windows image mapped. Its on-disk image is temporarily named `DubCraft.running-task0161`. Launching the canonical path starts the new build. The mapped image can be removed after that instance exits.

## Files changed

- Backend provider registration, discovery, settings refresh and reference assignment in `backend/forge/production_api.py`, `prepare_history.py`, `system_api.py`, `tools/cloud_tts.py`, `tools/voice_assignments.py`, and `tools/voice_library.py`.
- Native workflow and shared UI in `crates/ui-egui/src/dubforge.rs`, `menus.rs`, and `dubforge/{cloud_ui,production,project_events,resources,sequence,voices,workflow_ui}.rs`.
- Native sequence command and view restoration in `crates/engine/src/{commands,lib}.rs`.
- Focused cloud regressions in `backend/tests/test_cloud_tts.py`.

## Screenshots

- Clean Cloud API setup (local QA evidence) · Discovered OpenRouter models (local QA evidence) · Manual model setup (local QA evidence)
- Cloud takes and waveforms (local QA evidence) · Assigned Custom Voice (local QA evidence)
- Native Edit sequences (local QA evidence) · Cloned take in a fresh Edit sequence (local QA evidence)
- Live Resource Monitor (local QA evidence) · Compact Resource Monitor (local QA evidence)
