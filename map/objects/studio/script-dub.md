---
type: object
scope: studio
title: Script & Dub
cites: [crates/ui-egui/src/dubforge/workflow_ui.rs, crates/ui-egui/src/dubforge/voice_studio.rs, crates/ui-egui/src/dubforge/cloud_ui.rs, backend/forge/production_api.py, backend/forge/tools/tts.py, backend/forge/tools/tts_engines.py, backend/forge/tools/cloud_tts.py, backend/forge/tools/dubbing_workflow.py]
updated: 2026-12-07
summary: Script editing, translation, TTS generation, takes, Voice Studio, cloud TTS.
status_verified: 2026-12-07
---

# Script & Dub

## Is

Where words become audio: edit/translate the script per line, generate takes, pick the best take,
manage history — plus the standalone **Voice Studio** and **cloud TTS** surfaces. Native
`workflow_ui.rs` (74 KB), `voice_studio.rs` (66 KB), `cloud_ui.rs` (21 KB). Service
[production_api.py:244](../../../backend/forge/production_api.py#L244) registers the routes;
engines in `tools/{tts,tts_engines,cloud_tts}.py` (46+44+31 KB), orchestration in
`tools/dubbing_workflow.py` (41 KB).

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| **Continue to Edit** handoff | `workflow_ui.rs` ~1029: `app.auto.add_response("studio.takes.handoff", …)` → `fresh_working_edit` → [edit-sequence](edit-sequence.md) |
| Script edit / translation not saving | `tools/script.py` (16 KB) + revision-checked `PUT script/line/{id}`; `metadata_edits.rs` |
| Generation (local engines, Libra, Fish) | `tools/tts_engines.py`, `tts.py`, `tts_config.py`; `backend/forge/fish_runtime.py` |
| Cloud TTS | `tools/cloud_tts.py`, native `cloud_ui.rs` (Task 016.0) |
| Take history / regenerate / retired takes | `production_api.py` takes routes; `retired` rows feed `sync_edit_takes` |
| Voice Studio (standalone voices) | `voice_studio.rs` + `backend/forge/voice_studio.py` + `voice_studio_api.py` |
| Explanation narration import, stable IDs and timing | [narration.py](../../../backend/forge/tools/narration.py); published readiness in [dubbing_workflow.py](../../../backend/forge/tools/dubbing_workflow.py). Use cached source duration or probe the video during import. The Script panel can select Explanation before import. AI Visual fingerprints and block IDs are optional evidence metadata. |

## If you change this…

| You touch | Also move |
| --- | --- |
| Take record shape (`takes[]`, `retired[]`) | [edit-sequence](edit-sequence.md) `sync_edit_takes`, [mixing-plan](mixing-plan.md) `read_inputs`, event poller row shaping in `dubforge.rs` |
| Line revision / expected-revision rules | `tools/script.py`, `dubbing_exchange.py`, `metadata_edits.rs` |
| Engine ids or capabilities | `tools/tts_config.py`, `backend/forge/capabilities.py`, models panel (`dubforge.rs` :1303) |
| `studio.takes.handoff` automation id | QA harnesses; [continue-to-edit](../../processes/continue-to-edit.md) |

## Persisted shape

- Takes under `data/projects/<slug>/`; script revisions are concurrency-checked (expected revision
  on write), so a stale editor fails loudly instead of overwriting.
- The native snapshot copy is made later, in Edit: `work/filmcraft-takes/<line>/<sha256>.wav`
  (decision D6).

## Notes

- This screen owns text and generation; it does **not** own timeline placement. The moment audio
  enters the Edit sequence, [edit-sequence](edit-sequence.md) takes over.
- Voice Studio is a rewrite with no recorded end-to-end pass ([02_status](../../../docs/context/02_status/CONTEXT.md)).
  Verify before relying on it.

## Surfaces

Native UI; service `production_api.py` + `tools/tts*.py`; takes stored content-addressed under `work/filmcraft-takes/<line-id>/<sha256>.wav`. Owns take generation and the take list.

## See

[workflow_ui.rs](../../../crates/ui-egui/src/dubforge/workflow_ui.rs), [voice_studio.rs](../../../crates/ui-egui/src/dubforge/voice_studio.rs), `tools/{tts,tts_engines,cloud_tts}.py`. Requirement IDs: `SD-01…09`, `VS-01…05`.

## If you change this — does not hit

`mixing_plan.rs` allocation (it reads finished takes as records, it does not generate them) or the source-cutting decisions.

[Narration publication](../../../backend/forge/tools/narration.py) validates Explanation JSON before changing the current revisions. Selective removal and replacement archive affected takes while preserving their audio files and manually edited native placements. Dubbing removal retains its separate protection.
