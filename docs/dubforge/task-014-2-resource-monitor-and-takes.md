# Task 014.2 — Resource Monitor and take controls

The canonical Windows build passed on \`studio\`. The local Master Goal document was unavailable. Implementation followed the task requirements and the repository’s local instructions. The work stays uncommitted for owner review.

## Resource Monitor and engine lifecycle

The native header popup reads CPU, GPU, RAM, dedicated VRAM and system-wide shared GPU memory in the background. It shows owned runtime status and active job progress, uses existing unload and cancellation operations, and reports how much memory Windows and the GPU driver still see after cleanup.

Native QA ran real VoxCPM2 and Libra synthesis on a disposable project. Switching the preference to Libra preserved the Vox take and initially left the idle worker running. Starting the Libra batch released that worker before generation. The Vox worker’s PID disappeared and its WAV remained usable. An independent Force Cleanup trial cancelled a real VoxCPM2 regeneration job. The current take WAV checksums, take history, and Final Segments were preserved. Total dedicated GPU usage read 9,284 MiB with Vox retained in the first trial and 2,262 MiB after the cleanup trial. These are system totals from separate readings.

## Dialogue timeline and live audio

The review viewport now accepts its existing wheel gestures below the last track. Native QA verified zoom and horizontal scroll in that empty area. All four display options were saved through native application preferences and verified after close and reopen.

Two real takes of the same dialogue kept their T1 and T2 identities. One take showed no arrows, T1 showed only Next, and T2 showed only Previous. The native Take History submenu checked the active take and restored the other take. Edit handoff carried the selected T2 identity and number.

The playback mixer previously read an updated timeline through a media provider bound to the startup project snapshot. The raw-take projection also bypassed the usual live snapshot publication. The update now publishes the final projection and rebinds the provider in the existing mix callback. Native playback remained running as two real Libra takes arrived. A separate native live switch from a shorter Vox take to a longer Libra take produced meter readings from −13.6 to −18.6 dB after the shorter take ended, on the existing audio clock. A focused Rust test verified nonzero output at the correct time for media imported after the stream started, and verified mute.

## Verification and limits

- \`cargo build --offline -p filmcraft\` passed.
- \`cargo test --offline -p filmcraft-ui-egui --lib live_mix_reads_media_imported_after_playback_started\` passed.
- \`python -m pytest -q backend/tests/test_resource_take_controls.py backend/tests/test_runtime_liveness.py\` passed all 5 tests.
- The route snapshot check still flags the pre-existing Voice Studio route inventory mismatch. The new resource routes are recorded in the snapshot.
- Hardware usage was verified on Windows with an RTX 5080. Fish, LFM3 and hardware without NVIDIA telemetry were outside the native QA run. Cleanup reports any jobs still releasing resources.

## Screenshots

- Live Resource Monitor (local QA evidence)
- T2 with Previous only (local QA evidence)
- Native Take History (local QA evidence)
- Dialogue Timeline display settings (local QA evidence)
- Force Cleanup result (local QA evidence)
- Edit handoff with T2 (local QA evidence)

## Changed files

- Resource readings and runtime actions — \`backend/forge/hardware.py\`, \`model_runtime.py\`, \`prepare_api.py\`, \`tools/ai_visual.py\`, \`tools/tts_engines.py\`, and \`tools/tts.py\` under \`backend/forge/\`. UI in \`crates/ui-egui/src/header.rs\`, \`dubforge.rs\`, and \`dubforge/resources.rs\`.
- Take identity and display — \`backend/forge/production_api.py\`, \`backend/forge/tools/tts.py\`, \`crates/engine/src/settings/prefs.rs\`, and \`crates/ui-egui/src/dubforge/{production,sequence,workflow_ui}.rs\` plus \`crates/ui-egui/src/panels/timeline/clips.rs\`.
- Continuous audio and wheel interaction — \`crates/ui-egui/src/audio.rs\`, \`crates/ui-egui/src/dubforge/sequence.rs\`, and \`crates/ui-egui/src/dubforge/production.rs\`.
- Targeted backend coverage and contract inventory — \`backend/tests/{test_resource_take_controls.py,openapi_snapshot.json}\`.
