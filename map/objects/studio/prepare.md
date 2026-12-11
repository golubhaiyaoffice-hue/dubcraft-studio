---
type: object
scope: studio
title: Prepare
cites: [crates/ui-egui/src/dubforge/prepare.rs, crates/ui-egui/src/dubforge/prepare_history.rs, backend/forge/prepare_api.py]
updated: 2026-12-07
summary: Import, separation, transcript, dialogue ranges, Final Segments.
status_verified: 2026-12-07
---

# Prepare

## Is

The first screen: import source media, separate vocals/background, transcribe and time-align
dialogue, and produce **Final Segments** — the authoritative `lines[]` (id/start/end) every later
stage consumes. Native side `prepare.rs` (40 KB) + `prepare_history.rs` (4.5 KB); service side
[prepare_api.py](../../../backend/forge/prepare_api.py) (44 KB) driving
`backend/forge/tools/{separation,asr,segment,source_pauses,smart_chunk}.py`.

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| Import, wrong media, import failure | `prepare.rs` import flow; service `prepare_api.py` |
| Separation stems missing or wrong | `backend/forge/tools/separation.py`; native stem placement is [edit-sequence](edit-sequence.md) |
| Transcript quality, speakers, timestamps | `backend/forge/tools/asr.py`, `speakers.py`, `segment.py` |
| Dialogue ranges / Final Segment boundaries | `segment.py`, `smart_chunk.py`, `source_pauses.py` |
| Prepare history / undo of transcript edits | [prepare_history.rs](../../../crates/ui-egui/src/dubforge/prepare_history.rs) |
| A range edit not reaching Script & Dub | `metadata_edits.rs` (13 KB) — it owns line edits after Prepare |

## If you change this…

| You touch | Also move |
| --- | --- |
| `lines[]` shape or segment ids | `mixing_plan.rs` `read_inputs` (:235), `smart_fit.rs`, `dubbed_edit.rs` in `crates/project`, script-exchange routes |
| Segment end/start semantics (seconds vs ticks) | [04_decisions D10](../../../docs/context/04_decisions/CONTEXT.md); ticks are converted once, at the boundary |
| `prepare_api.py` routes | `service.rs` callers; `backend/tests/openapi_snapshot.json` must be regenerated |

## Persisted shape

- `data/projects/<slug>/work/segments/scene_001.json` → `lines[{id,start,end}]` in **seconds**.
  This is decision D5: authoritative over any script mirror.
- Stems under `work/`; take WAVs are snapshotted later by [edit-sequence](edit-sequence.md).

## Notes

- Transcript **correction** UI is listed as pending in
  [IMPLEMENTATION-STATUS.md](../../../docs/dubforge/IMPLEMENTATION-STATUS.md); not re-verified.
  Treat correction behavior as Unverified ([02_status](../../../docs/context/02_status/CONTEXT.md)).
- An ASR segment can end a frame past the container. That is normal input, not corrupt data —
  see [05_bugs B1](../../../docs/context/05_bugs/CONTEXT.md) and [mixing-plan](mixing-plan.md).

## Surfaces

Native UI; service routes in `prepare_api.py`; media on disk under the project. Owns the transcript and Final Segments records, not the takes.

## See

[prepare.rs](../../../crates/ui-egui/src/dubforge/prepare.rs), [prepare_api.py](../../../backend/forge/prepare_api.py), `backend/forge/tools/{asr,segment,separation,narration}.py`. Requirement IDs: `PR-01…11`.

## If you change this — does not hit

the Edit sequence and Smart Fit (they consume the transcript, never rewrite it) and the TTS pipeline.

The Prepare transcript menu uses the [shared transcript formatter](../../../crates/ui-egui/src/dubforge/transcript_io.rs) for plain text, timed text, SRT and JSON. Clear still uses the guarded Prepare reset.
