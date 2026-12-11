# Native acceptance results

These checks used the FilmCraft desktop executable and its authenticated local control interface. The QA project and outputs used the fork's qa and target/qa directories.

| Check | Result | Evidence |
| --- | --- | --- |
| Baseline on FilmCraft 0.20.1 | Passed | Built and opened the original editor. A seek to 3 s resolved to the sequence frame boundary and Add Edit reported 3 cuts across the demo tracks. Play and pause controls received clicks. |
| Windows fork build | Passed | cargo build --offline -p filmcraft |
| Project regression suite | Passed | cargo test --offline -p filmcraft-project, 90 passed |
| Dubbing page layouts | Tested | Opened two QA projects and navigated to the five native workspaces. Captured 1600×980 and 1350×729 client areas. The native app resized a dock and restored its new proportions after switching away and back. |
| Source and stems | Tested in part | Program Monitor play and stop advanced the playhead in Prepare, Casting, AI Visual, Script & Dub, Edit and then Prepare again. Page switches kept it within one 30 fps frame. Source review loaded cached original, vocals and background waveforms for the 110-second fixture. Interactive stem gain and solo output still require listening acceptance. |
| Fresh separation | Passed at API level | The existing separation stage processed the isolated 16 s source. Both generated stems measured 16.000 s at 44.1 kHz. |
| Fresh project and MOSS transcription | Passed at API level | Imported a 16 s disposable source through the fork service, prepared source media, then transcribed original audio. Review returned L000001 at 4.54–6.82 s, L000002 at 8.41–9.82 s and L000003 at 10.71–12.02 s. |
| Speaker correction and scoped rebuild | Passed at API level | On an isolated three-dialogue multi-speaker project, corrected raw dialogue L000002 from S02 to S03. Preview and rebuild agreed on 1 retired ID and 1 new ID. L500004 and L500006 remained. This fixture carried no translated lines or generated takes. |
| AI Visual planning | Passed at API level | The isolated three-dialogue fixture planned block B0001 from 4.04 to 12.52 s. Live visual-model analysis remains pending. |
| Native take replacement with archived audio | Passed | Moved L500002 by 0.5 s and set clip gain to -6 dB. Restored a distinct archived take via the Python API. The native Use take in Edit action changed the audio snapshot hash. The serialized edited clip was equal before and after replacement. |
| Live Kitten regeneration and native replacement | Passed | Job tts-regenerate-1795312954001 regenerated L500002 on a second disposable project. The native replacement changed WAV SHA-256 from 8b54354586673044e7e5af079a62f07814be07577942d8491f6dce497beb2132 to 33a3f2293bd79370ed44ac2b2233b93869b30f4fe39f22e6f05eeb0a9dc1001f. Clip 27 retained its position, gain, trim, and all serialized clip fields. |
| Native H.264 export of the regenerated WAV | Passed | target/qa/regenerated-dialogue.mp4. FFprobe measured 120 frames, 30 fps, 720×480, and 4.000 s of H.264 video with 44.1 kHz stereo AAC. FilmCraft reported zero offline media and zero warnings. PCM cross-correlation located the edited take 1.0666875 s into the export versus 1.0666667 s expected. The AAC stream reports 4.017007 s. |
| Fit calculation and WAV artifacts | Passed at API level | timing_validate and timing_apply produced 17 fresh fitted WAVs on the 110-second fixture. The fixture had no exported video retime plan. |
| Native fitted audio replacement and export | Passed | Linked fitted L500002 WAV by its SHA-256 and confirmed the full clip record was unchanged. FilmCraft exported 120 frames at 30 fps over 4 s. The fitted dialogue was found 0.5666875 s into the output versus 0.5666667 s expected. Output target/qa/fitted-dialogue.mp4. |
| D024 complete acceptance | Partial | Speaker mapping and live edit-preserving regeneration were tested on separate fixtures. The combined cross-speaker voice change through regeneration and export remains pending. |
| Perceptual audio and long-form performance | Pending | Audio placement was measured. Listening, long-timeline performance, physical drag/drop and extended shortcut acceptance remain pending. |

### Native screenshots

- Original FilmCraft baseline (local QA evidence)
- Home (local QA evidence)
- Prepare (local QA evidence)
- Casting with mapped QA dialogue (local QA evidence)
- AI Visual with the real B0001 plan (local QA evidence)
- Script & Dub (local QA evidence)
- FilmCraft Edit (local QA evidence)
- Compact layout (local QA evidence)

### QA notes

The first regeneration run surfaced VOICE_PROFILE_MISSING because the fixture's sandbox Voice Library had no matching profile. The replay copied the existing QA voice and used the same production API validation. It completed with a newly generated WAV. The Windows Vulkan loader also reports a missing optional layer manifest on startup. Native screenshots and export succeeded.

Native automation is in scripts/smoke-native.py and scripts/native_edit_proof.py. Use DUBFORGE_STUDIO_DATA pointing to the disposable fork-local QA root. The live regeneration script expects the Kitten QA project and its QA reference profile. Captured artifacts and the exact export measurements reside under target/qa.
