---
type: object
scope: studio
title: Casting
cites: [crates/ui-egui/src/dubforge/casting.rs, crates/ui-egui/src/dubforge/casting/canvas.rs, crates/ui-egui/src/dubforge/voices.rs, backend/forge/tools/speakers.py, backend/forge/tools/voice_assignments.py, backend/forge/tools/voice_library.py]
updated: 2026-12-07
summary: Speaker detection, voice assignment, voice library, casting canvas.
status_verified: 2026-12-07
---

# Casting

## Is

Maps detected speakers to voices. Native: `casting.rs` (29 KB) + `casting/canvas.rs` (11 KB,
drag-to-map canvas), `voices.rs` (8.8 KB) voice-library client. Service:
`tools/speakers.py` (31 KB), `voice_assignments.py` (21 KB), `voice_library.py` (14 KB).

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| Wrong speaker split / merged speakers | `backend/forge/tools/speakers.py` |
| A speaker mapped to the wrong voice, assignment not persisting | `voice_assignments.py`; native `casting.rs` |
| Canvas drag/drop, drop targets | `casting/canvas.rs` |
| Voice library search / preview | `voice_library.py`; native `voices.rs` |
| Voice Studio instead (custom voices, standalone) | [script-dub](script-dub.md) — `voice_studio.rs` is a different surface |

## If you change this…

| You touch | Also move |
| --- | --- |
| Speaker id scheme | Final Segments (speaker field per line), `tts_config.py`, script generation in `tools/tts.py` |
| Assignment persistence format | `voice_assignments.py` readers in `prepare_api.py` / `production_api.py` |
| Voice library entry shape | `voices.rs`, `voice_studio.rs`, `models` panel in `dubforge.rs` |

## Persisted shape

- Speaker → voice assignments live with the project under `data/projects/<slug>/`; lines keep stable
  dialogue ids regardless of speaker remapping (decision D4).

## Notes

- Two "voice" surfaces exist and are easy to confuse: **Casting** (assign library voices to
  speakers in a project) and **Voice Studio** (train/edit voices, standalone). Casting edits project
  state; Voice Studio edits the library. See [script-dub](script-dub.md).
- Cross-speaker full-scenario coverage is Unverified ([02_status](../../../docs/context/02_status/CONTEXT.md)).

## Surfaces

Native UI; clone audio and voice records through `voice_studio.py` / `tools/voice_assignments.py`. Owns the speaker→voice mapping.

## See

[casting.rs](../../../crates/ui-egui/src/dubforge/casting.rs), [canvas.rs](../../../crates/ui-egui/src/dubforge/casting/canvas.rs), `tools/speakers.py`. Requirement IDs: `CA-01…10`.

## If you change this — does not hit

TTS take generation, the script text, or the Edit sequence.
