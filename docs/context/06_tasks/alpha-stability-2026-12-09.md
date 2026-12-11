---
type: handoff
scope: DubCraft Studio Alpha stability
updated: 2026-12-09
status: verified with remaining acceptance checks
---

# Alpha stability handoff — 2026-12-09

The local `studio` branch remains uncommitted at `9f3094e` with the existing working tree and this pass layered over it. The canonical Windows build is `target/debug/DubCraft.exe`, version 0.20.1, SHA-256 `42b176e025f8bf3c6641fd394a0b6c030a617a3171fa97d1f4e35c72ae724392`. It was left running on Home. The new process owned a healthy backend launched from the checkout’s `scripts/backend.py` and successfully served the new Transcription Studio route.

## Implemented and verified

| Phase | Result |
| --- | --- |
| 1. Backend | Windows waits on the actual parent process handle. The sidecar holds the data-root lock until exit, reports bounded lock contention through private startup state and shuts down only owned processes. A disposable app closed normally and after forced termination. Its backend exited in both cases. Relaunch succeeded with the lock file still present. A live second owner kept its lock. The service starts a fresh owned sidecar after release instead of sharing another window's writer. |
| 2. Native shell | DubCraft labels replaced current-facing legacy names. Home card geometry stayed in place and the shell uses theme tokens. Native rectangles passed overlap checks at 904, 1084, 1366 and 1600 px. Light and Dark Home screenshots confirmed different theme palettes. The anchored monitor showed RTX 5080 telemetry of 2,323 MiB used and 16,303 MiB total. The strip uses a compact monitor button where there is insufficient room for numbers. |
| 3. Evidence ZIP | Full-source contact sheets use the configured interval. Original plan blocks and transcript references remain separate. Native ZIP rebuild passed with no analysis and with one current QA observation plus one pending block. Both 15-second cases contained frames at 0, 2.5, 5, 7.5, 10 and 12.5 seconds. ZIP integrity passed. The partial check used a stored fixture and did not run a visual model. |
| 4. Prepare | The compact actions menu copied actual plain, timed and JSON content. Saved TXT, SRT and JSON from the native file dialog and verified the files. Clear archived the disposable transcript and preserved media. Existing retranscription failure and cancellation rollback tests passed. |
| 5. Script | A new Explanation project entered Script & Dub directly and imported without Prepare, Casting or AI Visual. A real 24 kHz Hindi Libra take lasted 3.52 seconds. Continue to Edit created and saved Edit 02 with that take. Invalid replacement left the published script intact. Valid replacement gave changed content a new ID and retained the WAV. Selective removal survived reopen. A manually renamed native clip preserved its ID, name and timing after replacement. |
| 6. Transcription Studio | Native file-mode SenseVoice produced timestamped Chinese speech from a 7.67-second fixture. Mic chunk logic passed a deterministic test for natural pauses, ordering, maximum length and final flush. A real replay queued three speech chunks while one SenseVoice worker remained resident, then flushed the final chunk on Stop. Result starts were 0.25, 12 and 24 seconds. Standalone records stayed in `.studio/transcription`. Physical input remains unverified. |
| 7. Model portability | Removed the compiled-in drive fallback. Explicit absolute installations remain valid and relative model paths resolve within the selected storage. The native download destination now uses that storage. Existing native speech downloads report byte progress and failure through the job registry in feature builds. Actual weights were not downloaded. The standard setup without configured ASR weights reported an actionable unavailable-model error. A local, ignored `data/prepare.toml` entry keeps the verified existing WeMM runtime and GGUF paths available on this PC. |

## Source and contract changes

- Backend startup, jobs and shared worker. `scripts/backend.py`, `backend/forge/prepare_api.py`, `backend/forge/transcription_studio.py`, `backend/forge/tools/common.py`, `backend/forge/worker/gpu_worker.py`, `backend/forge/worker/spawn.py`.
- Evidence, narration and paths. `backend/forge/tools/visual_evidence.py`, `backend/forge/tools/narration.py`, `backend/forge/tools/tts.py`, `backend/forge/production_api.py`, `backend/forge/paths.py`, `backend/forge/system_api.py`, `backend/forge/model_registry.py`, `backend/forge/tools/asr_engines.py`, `backend/forge/tools/vision_models.py`.
- Native shell and workflow. `crates/ui-egui/src/dubforge.rs`, `header.rs`, `app.rs`, `app/frame.rs`, `dubforge/service.rs`, `dubforge/resources.rs`, `dubforge/evidence_ui.rs`, `dubforge/prepare.rs`, `dubforge/workflow_ui.rs`, `dubforge/sequence.rs`, `dubforge/transcription.rs`, `dubforge/transcript_io.rs`, `dubforge/utilities.rs`.
- User-facing labels. `crates/ui-egui/src/links.rs`, `menus.rs`, `updates_ui.rs`, `panels/dialogs.rs`, `panels/file_dialogs.rs`, `panels/keyboard.rs`, `panels/settings.rs`, `panels/sequence_settings.rs`.
- Native model resolution. `crates/engine/src/lib.rs`, `transcript.rs`, `narration.rs` and `crates/ui-egui/src/panels/tts.rs`.
- Focused regressions. `backend/tests/test_visual_evidence.py`, `test_ai_explain.py`, and the four added Transcription Studio routes in `openapi_snapshot.json`.

## Evidence and release blockers

- Focused backend regression command for Visual Evidence, AI Explanation, Prepare, startup and resources passed 73 tests plus 3 subtests. Rust transcript formatting and deterministic chunking passed. The default offline Windows build passed.
- Existing Voice Studio route inventory failures remain. A literal includes `?limit=30` and twelve Voice Studio routes remain absent from the pre-existing snapshot. New Transcription Studio routes match their added entries.
- The optional native speech-download feature passed a locked Cargo check after its missing crate dependency was fetched. Real model download behavior and a clean Windows installation remain acceptance checks.
- Physical microphone and noisy-room behavior await owner verification. The deterministic replay validates buffering/worker behavior, not the actual microphone signal. Owner acceptance remains separate.
- The clean-clone reproduction gate remains open because the working tree has substantial uncommitted history. No commit, push or publish was made.
- On a fresh Windows install, use the bundled backend or Python 3.11+ and the backend requirements, a writable data directory, and FFmpeg/FFprobe on PATH or configured explicitly. Set the installed local model paths and matching Python/CUDA runtimes in setup. The current PC uses existing external models and has not proven a second-PC install.
- A later cleanup can review `target/debug/incremental` (11.30 GiB measured), `target/debug/build` (0.21 GiB), and three older `DubCraft.pre-*.exe` backups (249.1 MiB total). None were removed. Active build dependencies and model files are outside this cleanup candidate list.

Native screenshots, fixture exports and logs are under `target/qa/alpha-2026-12-09`. The [System Map](../../../map/AGENTS.md) links to the [Transcription Studio contract](../../../map/objects/studio/transcription-studio.md). The [Master Goal](../../dubforge/DUBFORGE-MASTER-GOAL.md) records PR-12, AV-14, SD-10 and TS-03.
