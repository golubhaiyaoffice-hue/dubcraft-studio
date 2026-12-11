# Task 016.0 — Cloud TTS and Windows development cleanup

Worked on `studio` at HEAD `9f3094e`. Existing uncommitted work was preserved. A local Master Goal copy did not turn up. The supplied task and repository instructions defined the scope. Changes are uncommitted for review.

## Cloud TTS

Models → Cloud API manages provider URLs, Windows DPAPI credentials, discovery, manual speech models, connection checks, voice tests and removal. Script & Dub displays Local Models and Cloud API with the existing voice-category controls. A cloud model that supports both voice sources appears under Voice Cloning and offers both a library reference and a built-in voice.

The adapter uses the existing job, cancellation, take validation and history flow. It converts provider audio to 48 kHz mono PCM WAV through the existing FFmpeg path. Cloud jobs bypass the local TTS GPU lock and runtime startup. OpenRouter synthesis pins the selected endpoint with fallback disabled. Free requests recheck the exact route’s zero pricing before sending dialogue or a reference. Discovery sends neither dialogue nor reference recordings. Generic compatible providers can use `GET /models` or a manually configured speech model with voice IDs and format. Their API controls stay within the common speech request fields.

## OpenRouter capability checks

The general catalog and exact endpoint data listed both requested models at zero prompt and completion price. The speech-detail endpoint returned 404 for both free IDs, so the adapter combines price verification with explicit capability records for those exact routes.

| Exact model | Verified capability | Native Hindi result |
| --- | --- | --- |
| `fish-audio/s3-pro:free` | Fish Audio endpoint. Provider-default voice and inline cloning worked. MP3 and PCM worked in direct requests. Discoverable named voice roster and language list were unavailable for the exact free route. | `L500005`, 2.220 s, 48 kHz mono. Edit clip 36 kept its identity. |
| `heygen/heygen-voice-1-turbo:free` | HeyGen endpoint. PCM at 44.1 kHz mono upstream. Built-in voice or inline reference required. The matching HeyGen speech-capability record lists 24 voice IDs. Nadine and inline cloning worked. | `L500003`, 3.376 s, 48 kHz mono. Edit clip 33 kept its identity. |

Each endpoint accepted an explicit direct clone request using a newly synthesized test sample. No voice-library recording was sent during QA. Native cloning controls were inspected. The native synthesis runs used built-in voices. [OpenRouter speech guide](https://openrouter.ai/docs/guides/overview/multimodal/tts) · [Create speech API](https://openrouter.ai/docs/api/api-reference/tts/create-speech)

## Native verification

- Test Connection and Refresh Models exposed both free engines. Test Voice created a validated WAV. The Script & Dub timeline drew both generated waveforms.
- The native audio meter registered HeyGen dialogue with Original Audio muted. The existing local take remained in the same project. Take History restored the local take and the exact HeyGen T3.
- Continue to Edit created sequence 57 from working sequence 4 with the mixed-engine takes and native source cuts. Both cloud generations had already synchronized live to sequence 4.
- An actual OpenRouter HTTP 401 during regeneration preserved the active take identity and WAV SHA-256. Removing the test provider via Models cleared the DPAPI credential. All three active audio hashes still matched afterward.
- Agent Desktop CLI 1.4.0 reported Windows accessibility granted. The installer registered the universal skill for Codex and OpenCode. A compact accessibility lookup found Models on the disposable native window. A semantic click opened it, confirmed in a fresh snapshot. The existing native control channel verified timeline waveforms, exact timing and playback meters. [Official Agent Desktop repository](https://github.com/vercel-labs/agent-desktop)

## Storage and executable

Repository directory contents went from **48.09 GiB to 33.33 GiB**, a net reduction of **14.76 GiB** after the new build and QA. `target` went from **33.00 GiB to 18.24 GiB**. The targeted Cargo clean removed 14.7 GiB from the two largest relevant package caches. Old task executables and generated logs were also removed. Older QA folders containing media and take history were retained.

The canonical Windows GUI is `target/debug/DubCraft.exe`. Cargo linked the new binary and then hit Windows error 5 when publishing over the running `filmcraft.exe`. I placed the linked artifact at `DubCraft.exe`, verified its checksum and exercised that executable in native QA. The previous session was left alone. Its old executable was removed after the session exited. Internal Cargo package and target identities remain `filmcraft`. The public window title and Windows product metadata use DubCraft Studio. The packaging helper emits `DubCraft.exe`.

## Checks and limits

- Seven focused Python tests passed, covering Cloud TTS and existing take controls. All new routes matched the updated OpenAPI inventory. The full route snapshot still reports the pre-existing unrelated Voice Studio additions.
- Native tests used a disposable Explanation project. Custom-compatible PCM and common request fields were tested with a deterministic provider response. An external custom provider, the packaging output, and a native cloud clone were outside the run.
- The packaging PowerShell parsed, the smoke script passed Python syntax checking, and `git diff --check` passed.

## Changed files

- Cloud adapter, generation and registry in `backend/forge/tools/{cloud_tts,tts,tts_config,tts_engines,voice_assignments}.py`, `backend/forge/{production_api,model_registry}.py` and `backend/tests/{test_cloud_tts.py,openapi_snapshot.json}`.
- Native provider controls and speech selection in `crates/ui-egui/src/dubforge.rs` and `crates/ui-egui/src/dubforge/{cloud_ui,sequence,workflow_ui}.rs`.
- Public app name and executable handling in `apps/filmcraft/{build.rs,src/main.rs}`, `crates/ui-egui/src/product.rs` and `scripts/{package-dubforge-alpha.ps1,setup-dubforge-alpha.ps1,smoke-native.py}`.

## Screenshots

- Models and cloud provider settings (local QA evidence)
- Cloud-generated waveforms and native playback meters (local QA evidence)
- Mixed takes in the new native Edit sequence (local QA evidence)
- Cloud model, voice source and waveform controls (local QA evidence)

