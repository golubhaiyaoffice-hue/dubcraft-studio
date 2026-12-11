---
type: object
scope: standalone transcription
updated: 2026-12-09
universe: live
---

# Transcription Studio

The Home card opens an independent native workspace for file recognition and incremental voice typing.

| Change | Start with |
| --- | --- |
| Native controls, microphone buffering, Stop and flush | [transcription.rs](../../../crates/ui-egui/src/dubforge/transcription.rs) |
| TXT, timed text, SRT and JSON | [transcript_io.rs](../../../crates/ui-egui/src/dubforge/transcript_io.rs), shared with Prepare |
| Sessions, model availability and cancellation | [transcription_studio.py](../../../backend/forge/transcription_studio.py) and [prepare_api.py](../../../backend/forge/prepare_api.py) |
| Actual ASR and resident live worker | [asr.py](../../../backend/forge/tools/asr.py) and [gpu_worker.py](../../../backend/forge/worker/gpu_worker.py) |

File mode normalizes readable audio with FFmpeg and runs the selected SenseVoice or MOSS adapter. The standalone UI uses segment or turn timestamps. Live mode uses native audio capture and a 3.5-second silence boundary. It keeps brief pauses, queues ordered WAV chunks independently of inference and flushes the remaining voiced audio on Stop. The live worker keeps SenseVoice with VAD, or MOSS with its processor, resident until pending chunks finish. MOSS supports Auto Detect and explicit language hints. The registry describes WhisperX as a Prepare alignment stage. Empty file or live results surface an actionable error.

Session metadata stays under `<projects_root>/.studio/transcription/<session-id>/`. Each run owns its normalized audio or chunk WAVs, result JSON and status. It never writes Dubbing project state. Original media stays at its selected path. Editable native text is copied or exported explicitly.

See the [repair verification](../../../docs/context/06_tasks/transcription-studio-repair-2026-12-09.md) for actual file inference, replay results and the pending physical microphone check.
