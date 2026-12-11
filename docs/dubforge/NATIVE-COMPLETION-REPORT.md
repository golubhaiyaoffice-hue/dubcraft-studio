# DubForge Studio native implementation and verification

## Starting point

Work began on `studio` at `e2402005f67523b15143db13064da64c9abaac52`, with a clean checkout and a local ref at `refs/dubforge/checkpoints/completion-before`. The previous backend had 35 contract tests. Its Windows UI integration logs had 32 and 33 failures across two revisions, with 31 in common. An independent `e240200` run returned 759 passed, 38 failed and 5 ignored. These logs distinguish pre-existing failures from this implementation's results.

The canonical Windows build opened a fresh QA project from a 15-second excerpt of the supplied Chinese video. The app used its repository-local Python service with Bearer authentication. The first Windows file-drop attempt was blocked by an obscured window, so the QA harness registered the source through the authenticated project API and opened it in the native UI. The original video was used as an input to FFmpeg. All processing and editing wrote into QA directories.

## Native utilities and backend

- **Home and Projects.** Kept the approved dashboard design, extended the recent list to eight, labeled the two standalone studios as in development, and added search, creation and file opening to Projects. FilmCraft still owns its save and reopen path. Rename, archive and project removal remain open.
- **Models and setup.** Connected the registry to a filterable native catalog, with actual compatibility, runtime and install details and the existing runtime controls. Settings exposes detected hardware and dependencies, model recommendations, and a model folder selector. The selector changes resolution of relative `models/…` configurations and leaves configured absolute locations in use. No weights are copied or downloaded. An alpha folder opens local setup on first launch. Model-specific installation and runtime configuration still use the adapter configuration and installation instructions.
- **Voice Library.** Global and Casting views share the same profiles. The global view supports search, WAV import and creation, transcript editing with revisions, favorites, usage and moving eligible references to the library trash. Voice verification remains deferred. Audition decodes the managed WAV with FilmCraft's reader and plays it through FilmCraft's audio output. Playback supports mono voice review and does not need `ffplay` or a second audio device.
- **Jobs and synchronization.** The native Jobs overlay reads real status, elapsed time and errors. It supports Cancel for separation, transcription and TTS, and Pause for TTS, via the job identified by the row. The backend refuses stale IDs. Native Cancel stopped a real Fish regeneration and kept the prior WAV. Project SSE notifications produce scoped progress reads and refresh project data on completion, with reconnect and polling fallback. Global Jobs has its own bounded refresh.
- **Runtime fix.** During Fish inference the Windows backend disappeared. Fish's process-owner probe called `os.kill(pid, 0)` on Windows. It now uses the existing non-signaling liveness check. A regression test runs against an owned subprocess and checks both live and exited states. Fish produced a real take on retry.

## Production and FilmCraft handoff

- **Prepare.** The new-project form uses an explicit Single or Multi Speaker choice. Existing separation and transcription settings, source preview and waveforms stay in Prepare. Real UVR separation and MOSS diarization ran on the short QA source. MOSS produced seven timed review segments, with `S01` as the only detected speaker on this excerpt. The installed MOSS adapter is Chinese-only. The mode is no longer inferred from the source language.
- **Casting.** Added separate Speakers and Voices tabs and persistent canvas scale. Speaker nodes can originate a voice connection, and saved voices can still be dragged to nodes or selected from the list. Speaker results and assigned voices were visibly present in native screenshots. The short QA fixture used MOSS detection followed by a published human mapping and a saved QA voice reference.
- **AI Visual.** The Visual Blocks lane sits above the transcript. Custom prompts use the backend’s existing validated options and inference path. The app separates ruler scrubbing and block-edge hit targets. LFM3-Omni-2B-Q8_0 produced a completed block and persisted its real scene summary. The synthetic edge-drag check did not change the actual range. The Windows computer-use tool refused the selected HWND due to an owner mismatch, so OS pointer input remains unverified.
- **Script & Dub.** The QA translations were written manually in Hindi. The second translation passed the real script exchange validation and save endpoints. One Fish take was generated directly via the local service and the second via native Generate Audio. The rendered review timeline showed both waveforms. It offers waveform selection and native audition. Successive take updates are wired to add new clips without replacing existing dialogue placements. A full batch with several clips appearing one by one was not independently observed. The native take approval persisted. Ordinary batch generation preserves approved audio. The generated review lanes show clips from Edit and still need a separate review mix for track mute and solo independent of the delivery sequence.
- **History and Edit.** Removed the automatic 40-version deletion because saved `.fcproj` files and in-memory undo snapshots can still refer to older backend versions. The regression test restores an early version after 41 further edits. Reference-aware retention and a general cross-document migration protocol are still open. Edit keeps its existing FilmCraft sequence and receives immutable, full-length WAV copies at dialogue anchors. Playback was exercised. Both WAVs and the approval persisted after save, quit and reopen. Fit controls show the backend's deferred status.

## Windows tests and artifacts

| Check | Command or evidence |
| --- | --- |
| Build | `cargo build --offline -p filmcraft` completed and produced `target/debug/filmcraft.exe`. |
| Python | `python -m pytest backend/tests -q` passed 38 tests. Contracts use ordinary loopback HTTP, and do not use inference models. |
| Engine | `cargo test --offline -p filmcraft-engine --lib` passed 903 tests, with 3 ignored. |
| UI library | `cargo test --offline -p filmcraft-ui-egui --lib` passed 357 tests, with 1 ignored. |
| UI integration | Normal invocation of `cargo test --offline -p filmcraft-ui-egui --test it --no-fail-fast` exited with Windows `STATUS_STACK_OVERFLOW`. With `RUST_MIN_STACK=8388608` it finished with 766 passed, 31 failed and 5 ignored. All 31 failure IDs were also in the independent 38-failure baseline run. The default-stack failure is unresolved. |
| Repository-wide gate | `cargo xtask ci` stopped at `cargo fmt --check`. The output includes formatting differences in untouched FilmCraft engine files. |
| Model inference | UVR stems, a MOSS transcript with diarization, an LFM analysis block, and two Fish synthesis results were generated locally. |
| Native QA | Home and utilities at 1366×768, 1600×900, and 1920×1080. Prepare, Casting, AI Visual, Script & Dub and Edit at 1600×900. Native generation, selected take audition, take approval and Edit placement were exercised. |

Artifacts live under `target/qa/completion`. `final-home-1366.png`, `final-home-1600.png` and `final-home-1920.png` record the desktop sizes. The utility captures are `final-projects.png`, `final-models.png`, `final-settings.png`, `relocated-setup.png`, `final-voice-library.png` and `final-jobs.png`. Production is captured in `final-prepare-separation.png`, `final-prepare-transcript.png`, `final-casting-speakers.png`, `final-casting-voices.png`, `final-ai-visual.png`, `final-script-generated.png`, `final-handoff.png` and `verified-edit.png`. The real inference summaries are `baseline-visual-result.json`, `baseline-tts-result.json`, `inference-2.log`, and `inference-tts-fixed.log`.

The test project is `qa/completion-baseline/projects/baseline-source/studio.fcproj`. To review it through the native shell, launch the canonical executable with `DUBFORGE_STUDIO_DATA` set to the absolute `qa/completion-baseline` directory, then open **baseline-source** through Recent Projects. The test instance uses a separate FilmCraft settings directory via `--data-dir`.

## Independent setup

The local alpha assembly and second-PC procedure are in [WINDOWS-ALPHA.md](WINDOWS-ALPHA.md). The package ran from a folder with spaces on this Windows machine using a fresh data directory and an installed Python interpreter. No legacy source mount or owner config was used in that launch. There was no fresh Python install or second-PC test. Redistribution review is limited to retaining the repository's FilmCraft license notices and excluding models and external runtimes. Full dependency, model and runtime license verification remains a release gate.

## Remaining verification and implementation

1. Prove Visual edge resizing, per-track resize and Casting wires with actual Windows pointer input. Exercise a genuine multi-speaker fixture, the review-only generated audio mix, the progressive batch UI, and broader recovery scenarios.
2. Complete the native project lifecycle operations, model installation and registration for known adapters, remaining voice metadata and verification tools, and explicit schema and history reference management.
3. Run a second-PC install and inference test. Resolve or classify the full UI integration failures and complete the redistribution review before packaging for publication.
4. Keep Fit, stretching, source video cuts and dubbing-specific delivery in the later Edit milestone.
