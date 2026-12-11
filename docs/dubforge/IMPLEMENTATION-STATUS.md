# Implementation status

| Milestone | Status | Evidence or remaining work |
| --- | --- | --- |
| 0. FilmCraft baseline | Tested | Local native build launched. Demo sequence seek, three cuts, play and pause were exercised. |
| 1. Native application shell | Tested | Home opens an isolated dubbing project. Five native layouts and Edit open in the desktop application. Independent Voice Studio and Transcription integration is pending. |
| 2. Prepare | Partial | Import, backend separation, waveform and mixer controls, source selection and transcription are wired. A fresh 16-second source ran through media preparation, separation and MOSS transcription via the adapter, producing two stems and three valid timed dialogue blocks. Transcript correction still needs backend and UI integration. |
| 3. Casting | Partial | Speaker creation, rename, assignment, undo/redo, validation and voice search/preview/assignment, multiselect and rebuild impact are wired. A three-dialogue rebuild passed via the backend API. A freeform movable canvas and the full cross-speaker regeneration scenario remain pending. |
| 4. AI Visual | Partial | Existing plan, resume, retry, cancel and results are wired. Per-block range edits require the corresponding backend operation. Existing backend produced time range B0001 on an isolated fixture. A model inference run remains pending. |
| 5. Script & Dub | Partial | Revision-aware text save, translated JSON import, generation, history and native take placement are wired. Single-line Kitten regeneration passed on the isolated project. Per-line voice overrides and the complete Script Exchange UI remain pending. |
| 6. FilmCraft Edit | Tested in part | Seventeen existing takes seed a QA sequence. Both archived and newly regenerated take replacements preserved the full edited clip. Native MP4 export was probed and a WAV correlation verified placement. Fitted WAV replacement and export passed. Applying Python video retiming to the native sequence remains pending. |
| 7. Integrated QA | Partial | Native navigation, screenshots and focused replace/export acceptance are available. Full multi-speaker reassignment through generation, long-media performance and final UI acceptance remain open. |

### Changed modules

- apps/filmcraft/src/main.rs sets the native application title.
- crates/engine/src/autosave.rs isolates native preferences and recovery.
- crates/project/src/lib.rs persists the backend link and sequence IDs.
- crates/ui-egui/src/app.rs, app/frame.rs, app/input.rs, dock.rs, header.rs, lib.rs and panels.rs integrate navigation, native docking, import and panel events.
- crates/ui-egui/src/dubforge.rs and dubforge/{production,sequence,service}.rs implement the production pages, adapter and sequence bridge.
- scripts/backend.py hosts the original backend with isolated project and voice roots.
- scripts/smoke-native.py and scripts/native_edit_proof.py exercise the desktop shell and edited export.
