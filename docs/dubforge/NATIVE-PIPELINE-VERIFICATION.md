# Native dubbing pipeline verification

The disposable QA project is `qa/native-pipeline/projects/import-egg-formation-qa/studio.fcproj`. The app runs from the canonical `target/debug/filmcraft.exe` on branch `studio`. The test host used `DUBFORGE_STUDIO_DATA=qa/native-pipeline` (an absolute path in the launched process) and cleared `DUBFORGE_LEGACY_SOURCE`, `DUBFORGE_PYTHON_ROOT`, `FORGE_CONFIG` and `PYTHONPATH` before launch. The native process started the fork's Python service with its local `data/prepare.toml`. The separately installed model weights, runtimes and FFmpeg were read in place.

## Migration

These modules came from the legacy `src/forge` package and now live under `backend/forge`:

- `tools/ai_visual.py` and `tools/scene_analysis.py` for analysis planning and the multimodal request pipeline.
- `tools/dubbing_exchange.py` for legacy-compatible exchange and validation.
- `tools/voice_assignments.py`, `tools/voice_library.py`, `tools/studio_store.py` and `worker/voice_import.py` for saved voices, references and library utilities.
- `tools/tts.py`, `tools/tts_engines.py`, `tools/tts_config.py`, `tools/speech_recipe.py`, `tools/audio_qc.py`, `worker/tts_diagnostics.py`, `worker/kitten_tts_worker.py` and `worker/maya2_worker.py` for synthesis, configuration and worker execution.
- `model_runtime.py` and `fish_runtime.py` for discovery, load/unload and coordination with the installed model runtimes.

`production_api.py` exposes native production routes through Prepare's existing FastAPI process and shared job guard. It reuses the migrated speaker registry, dialogue grouping, project configuration, artifact directories and Prepare history. Workflow files live in the Python project directory. FilmCraft owns the `.fcproj`, sequence items and editor history. Workflow changes that have recoverable artifacts use FilmCraft resource history and backend versions. The edition sequence references immutable copies by dialogue ID and WAV hash. Updating the active take leaves an existing placement in Edit available until a replacement is explicitly selected.

The production pages reuse the native header, Program Monitor and shared review timeline. The timeline uses the established wheel decoder and waveform pipeline. Each page remembers its visible lanes and view, and generated audio only contributes lanes when real assets exist. Edit continues to use its original workspace. The handoff opts in to audio-only tick placement with `exactAudioTime` on FilmCraft's existing `timeline.place` command. Frame-based placement remains the default for other callers.

## Windows QA

| Stage | Evidence |
| --- | --- |
| Prepare | Imported the supplied 93-second Chinese video through native drag-and-drop. Played the source. UVR generated real vocal and background stems. MOSS produced 46 timed review units and one detected speaker, `S01`. |
| Casting | Published 12 dialogue lines for `S01`, tested Previous/Next and assigned the saved `QA source narrator` reference in the QA-only voice library. A separate real multi-speaker fixture has 15 turns and three detected speakers. |
| AI Visual | Six planned ranges, six completed model results with LFM3-Omni-2B-Q8_0. The sixth range was changed from 80.63 to 80.08 seconds and reanalyzed. The five unaffected results were kept. |
| Script & Dub | Exported the legacy exchange input. Imported and natively validated all 12 manually translated Hindi lines, then corrected the first line in the native inspector. Used the installed Fish Audio Drama 3 engine with the assigned reference. Native batch generation produced 12 WAVs in 65 seconds. Regenerating the first line took 9 seconds and preserved the prior valid take. |
| Edit | The original source stays in the Edit sequence. All 12 audio clips start at the source dialogue anchors. Measured durations match the complete decoded WAV lengths within one sample. All WAVs contain signal, hashes match backend records, and audio clips on the same lane do not collide. Playback and Save → Quit → Reopen passed. |

An additional native multi-speaker test used the real three-speaker, 15-turn QA fixture. Ctrl+Click selected two dialogue blocks, one assignment changed both to another speaker, Ctrl+Z restored both original assignments, and Ctrl+Shift+Z reapplied the new speaker. The fixture and the Chinese source QA project are isolated under `qa/`; neither overwrites the supplied source video. Undo and Redo are ignored while a native production request is still pending, so a key cannot target a previous history step before the new artifact version reaches FilmCraft.

On project open, if the saved FilmCraft project references an older immutable DubForge artifact version than the backend's current version, the local service checks out the version saved in that `.fcproj` before further edits. This keeps reopening and later native undo on one consistent artifact version. The application was opened from the current `target/debug/filmcraft.exe` after the final Rust build.

The program muted the source audio track in the QA Edit sequence to make the dub easy to hear. It left all source media in place. Source SHA-256 before and after was `00717e970d19ffcf5755a5dc782257d01aadfbfdf5d2764e07ace6352254f0d5`. Four generated lines exceed their source windows by 0.081, 0.667, 1.594 and 0.157 seconds. The handoff keeps natural full-length takes on overlap-safe lanes. Timing fit and final delivery are later Edit milestones.

The first Fish cold-load attempt was interrupted, and the running model survived its backend host. A Windows job-owner liveness fix lets the native host recover the lock when the previous process has terminated even if a handle remains open. The restarted host completed batch generation and regeneration. Translation was performed manually through the actual exchange workflow. Automatic translation and other TTS engines were outside the exercised QA path. The optional legacy route mount can still serve unrelated standalone tools.

The actual Windows screenshots and machine-readable evidence are under `target/qa/native-pipeline`:

- `casting.png`, `visual-planned.png`, `visual-completed.png`, `script-translated.png`, `script-generated.png`, `edit-handoff.png` and the final running-app capture `edit-handoff-final.png`.
- `prepare-separation.png`, `prepare-transcript.png`, `exchange-validated.png` and `edit-reopened.png`.
- `e2e-evidence.json` lists all clip times, source ends, RMS measurements, paths, visually analyzed blocks and take metadata. The active audio files are `takes/audio/L500001.wav` through `L500012.wav` within the QA project directory. FilmCraft references the hashed paths under `work/filmcraft-takes` listed in the evidence.

The final build used `cargo build --offline -p filmcraft`. Final verification ran `cargo test --offline -p filmcraft-engine --lib` (903 passed, 3 ignored) and `PYTHONPATH=backend python -B -m unittest discover -s backend/tests` (12 passed).

## Verification limits

The six completed Visual analysis results and their persisted text were exercised. A final synthetic drag of a Visual range boundary did not change its range, so native pointer dragging of analysis boundaries remains unverified. Automatic translation, every available TTS engine, and final duration fitting/render delivery were not exercised. Track-height dragging and node-to-speaker wire dragging were not proven by the native input harness; multi-selection and the assignment action were proven.
