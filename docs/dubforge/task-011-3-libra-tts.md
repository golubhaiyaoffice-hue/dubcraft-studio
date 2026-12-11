# Task 011.3 — Libra TTS final acceptance

Baseline `b6e64a6` on `studio`. This checkpoint includes the interrupted Libra integration, OpenCode's Script & Dub scroll and model-switch fixes, and the final acceptance refinements. The local Master Goal was unavailable. The task requirements and local engineering rules governed the work.

## Changes

- Dialogue Properties stays mounted and can be collapsed manually. It shows the last dialogue read-only in playback gaps and shows placeholders before any selection. Generation and assignment use the current dialogue or explicit clip target. Overruns use the native warning color.
- Voice Cloning and Built-in Voices use equal-width category controls backed by adapter capabilities. Model settings remain collapsible and align labels and values. Libra's Slow and Fast pace require a named speaking style. The UI and backend reject the invalid combination and let existing projects repair it.
- Libra uses the existing TTS jobs, voice binding, takes, waveform and Edit handoff. Preset bindings are scoped by model and workflow. Switching models keeps cloning references, preset assignments and the underlying WAVs. Incompatible takes are marked stale and excluded from active playback until their configuration matches or new audio is generated.

## Final Windows verification

| Check | Result |
| --- | --- |
| Gap behavior | Before the fix, the generation action moved upward by 183 px in a gap. The final executable crossed two short gaps during native playback, with 85 playback samples and no observed shift. Manual collapse stayed in effect while scrubbing. The empty state, disabled voice editing in gaps and explicit clip Regenerate Audio action were checked separately. |
| Engine changes | Switched Libra to VoxCPM2, canceled the built-in-voice confirmation, then confirmed a switch back to Libra. The four takes became stale under VoxCPM2 and valid again under matching Libra settings. All four WAV hashes, cloning references, speaker assignments and source timings matched before and after. |
| Parameters and history | Verified equal category widths, disabled Slow/Fast with Default style, refusal to save an invalid draft, and acceptance of Calm + Slow. Saving the changed parameters marked existing audio stale. Native Undo restored validity, Redo reapplied the change, and a final Undo restored the baseline. |
| Save/Reopen | Ctrl+S, quit, relaunch and reopen restored Libra, the three speaker preset bindings and all four waveform clips in the disposable QA project. |
| Raw overrun | A disposable fixture extended an existing generated WAV beyond the source. The native review sequence reached 18.57 s and displayed the full raw clip. Source duration stayed at 15.00 s, and the authoritative Final Segments file remained byte-identical. |

The native checks used timed pointer input, real playback, and screenshots in the canonical app, with project API and persistence reads for assertions. A synthetic modal click initially missed. The existing modal accepted ordinary pointer press and release, and both decisions passed without a production-code change for the automation issue.

## Libra installation and earlier inference evidence

- Model `models/Libra-TTS`, revision `a29b9e64155bffd08966f180502ca412cb358c92`, 999,393,564 bytes of required model files. Official Libra Python package 0.1.1, source revision `2642632179db91866041ba1a90d0988705217a09`, installed under `runtimes/libra/` with Python 3.11.15 and PyTorch 2.8.0+cu128. The CUDA wheel was 3,461,420,395 bytes. The source and model are Apache-2.0. [Official model card](https://huggingface.co/Ekam/Libra-TTS) · [Pinned source](https://github.com/ekambrar100/Libra-TTS/tree/2642632179db91866041ba1a90d0988705217a09)
- Presets are Nina, Sofia, Aliya, Maya, Omar, Jon, Bob and Sam. The model supports Arabic, Bengali, Chinese, English, French, German, Hindi, Indonesian, Italian, Japanese, Korean, Portuguese, Punjabi, Russian, Spanish and Urdu. Libra uses the project's target language and exposes documented style, pace, seed and sentence gap. The isolated adapter uses CUDA. CPU/ONNX is deferred. [Official model card](https://huggingface.co/Ekam/Libra-TTS)
- Earlier RTX 5080 inference generated the same short Hindi sentence with Omar and Nina as 24 kHz mono WAVs. The respective durations were 2.56 s and 2.64 s. Load took 12.20 s, first synthesis 5.89 s and warm synthesis 0.42 s. Peak CUDA allocator reservation was 1.44 GiB. An offline ASR check recognized the intended sentence in both takes.
- Earlier native QA generated three Explanation narrator takes and four Multi Speaker Dubbing takes using three different presets. It exercised context regeneration, Next N, remaining generation and verified a 48 kHz VoxCPM2 take after restoring its cloning reference. The final pass reused those generated takes for acceptance and ran no new inference.

## Build and tests

- `cargo build --offline -p filmcraft` passed. Canonical executable `target/debug/filmcraft.exe` SHA-256 `3A0AF99DA3E9164C51B026A900FFB3E4FBEC2CB5605C272283B8CB35D4ABAB6E`.
- `python -m pytest -q tests/test_ai_explain.py` from `backend` passed all 32 tests. `cargo test --offline -p filmcraft-ui-egui --lib review` passed all 4 filtered tests.
- `cargo xtask ci` stopped at existing repository-wide formatting drift, starting in the engine. The earlier broad backend run reported 77 passed, 3 subtests passed and 2 existing Voice Studio route-contract failures (`test_every_ui_route_literal_is_registered` and `test_openapi_route_snapshot`).
- Native captures are in `docs/dubforge/screenshots/task-011-3-native/`. The latest captures include `final-properties-gap.png`, `final-aligned-settings.png`, `final-cloning-switch.png`, `final-compatibility-modal.png`, `final-source-end-overrun.png` and `final-owner-review.png`. Screenshot and generated audio artifacts stay local. The app was left open on the disposable Dubbing project in Script & Dub.

## Changed files

- `backend/configs/default.toml`, `backend/forge/paths.py` and `backend/forge/tools/tts_engines.py` register Libra and resolve its isolated environment.
- `backend/forge/production_api.py`, `backend/forge/tools/tts.py`, `backend/forge/tools/tts_config.py` and `backend/forge/tools/voice_assignments.py` connect scoped presets, validation, staleness and generation to existing routes.
- `backend/forge/worker/libra_worker.py` calls the official local inference API. `backend/tests/test_ai_explain.py` covers scoped presets and style/pace validation.
- `crates/ui-egui/src/dubforge/production.rs` and `crates/ui-egui/src/dubforge/workflow_ui.rs` contain the native updates.
