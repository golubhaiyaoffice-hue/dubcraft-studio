---
type: handoff
scope: standalone Transcription Studio repair
updated: 2026-12-09
status: implementation and native verification recorded
---

# Transcription Studio repair

## Root causes

The previous Start action could create a job. Baseline MOSS ran the installed model on a nine-second Hindi excerpt from the owner's selected MP3 and produced Hindi speech. Standalone MOSS reported one generic label for approximately 44 seconds and assigned Chinese metadata to the result. The adapter exposed only Chinese and sent no language argument. Empty MOSS output could finish as a successful job. The native view used an unpainted background and one left-aligned scroll area for controls and results.

The repair connects standalone MOSS to the existing worker progress stream, exposes actual chunk and generated-token counts, and makes empty timed output and start failures actionable. Model inventory comes from the same ASR registry as Prepare. MOSS Auto Detect leaves the source language unconstrained, and explicit choices pass the validated language code as a prompt hint. The installed MOSS runner does not return a detected language code. SenseVoice keeps its supported languages and stage messages. WhisperX remains a forced-alignment stage in Prepare.

The workspace paints the shared native theme across its full bounds and uses separate setup and transcript surfaces with a persistent export row. Recognition results remain available across a failed retry. Recorded phrases use the same editable rows, timestamps and exports as file recognition.

## Verification

- Native explicit Hindi MOSS rendered two editable Hindi rows at 0.000–6.480 and 6.480–8.880 seconds.
- The final canonical build ran MOSS with Auto Detect on the same Hindi fixture and displayed three timed rows. The native status showed actual 32, 64, 96 and 128 decoded tokens. The result did not fabricate a detected language code.
- Native SenseVoice Auto Detect rendered a timed Chinese result from the existing speech fixture.
- Verified native plain, timed and JSON copies and Windows TXT, SRT and JSON saves. Tested edited Hindi and Chinese text, original timestamps and order.
- A native window passed at 940×700 and was also maximized through Windows automation. QA screenshots are under `target/qa/transcription-polish`.
- Replayed two real speech chunks through a resident MOSS worker. Published text while the second phrase waited. Stop finished the queue, released the process and preserved ordered offsets. The worker reported 1.47 seconds for first load and 0 seconds for the second. Physical microphone hardware and noisy-room behavior remain pending.
- Native Prepare launched existing MOSS on the disposable source and produced three timed review lines. The prior Prepare flow used its existing source prompt.
- Focused backend regressions passed 55 tests plus 3 subtests. The canonical build passed on `studio`. No model weights were downloaded.

## Source changes

- [transcription.rs](../../../crates/ui-egui/src/dubforge/transcription.rs), [transcript_io.rs](../../../crates/ui-egui/src/dubforge/transcript_io.rs) and [dubforge.rs](../../../crates/ui-egui/src/dubforge.rs) for native workflow, theme, result and export presentation.
- [transcription_studio.py](../../../backend/forge/transcription_studio.py), [asr_engines.py](../../../backend/forge/tools/asr_engines.py) and [asr.py](../../../backend/forge/tools/asr.py) for model capabilities, errors, progress and language.
- [moss_runner.py](../../../backend/forge/worker/moss_runner.py) and [gpu_worker.py](../../../backend/forge/worker/gpu_worker.py) for the existing file and resident chunk inference paths.
- [test_transcription_studio.py](../../../backend/tests/test_transcription_studio.py) for empty-result failure and language validation.

Canonical path `target/debug/DubCraft.exe`, SHA-256 `f81448ec54ee25ff3e84e90d5e44fa1891351b35eaa149f6a63bbe833f298617`. The release and cleanup remain on hold for owner acceptance.

The final executable was left on Transcription Studio with MOSS and Auto Detect selected. Verified its app-owned backend health and model inventory.
