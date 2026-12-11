---
type: section
scope: architecture
updated: 2026-12-07
---

# 03 Architecture — layers, interfaces, pipeline

Owns: the layer map, the dependency direction, the interfaces between them, and the end-to-end
pipeline. Does not own: per-module detail (`map/objects/`), decisions
([04_decisions](../04_decisions/CONTEXT.md)).

## Layers

```
native UI (Rust, egui + wgpu)                      python service (loopback HTTP)
┌──────────────────────────────────────┐          ┌────────────────────────────────────┐
│ crates/ui-egui  (~81 kLOC)            │          │ backend/forge (~1.3 MB)            │
│  app shell: dock, panels, monitor,    │  HTTP    │  prepare_api  production_api       │
│  keys, playback, autosave             │ ───────► │  system_api   voice_studio_api     │
│  dubforge/: the dubbing studio (28    │  JSON    │  model_registry / model_runtime    │
│  modules, see map/objects/studio)     │ ◄─────── │  tools/: asr, separation, tts,     │
└──────────────┬───────────────────────┘          │  ai_visual, ai_explain, speakers…  │
               │ engine commands                   └────────────────────────────────────┘
┌──────────────▼───────────────────────┐                        │ writes
│ crates/engine (~70 kLOC)             │                        ▼
│  Session, command registry, edit     │          data/projects/<slug>/  (owner data)
│  groups, undo, prefs, media pool     │          work/, takes/, mixing-plan-*.json
└──────────────┬───────────────────────┘
┌──────────────▼───────────────────────┐
│ crates/project  (documents, .fcproj) │   crates/edit   razor, retime, join-through
│ crates/time     Tick (254 016 000 000 │   crates/render, export, codecs, media
│                 ticks per second)    │   crates/gpu, frame, color, scopes …
└──────────────────────────────────────┘
```

Dependency direction is one-way: UI → engine → project/edit/time → media/render/export. The Python
service is reached **only** over HTTP from `dubforge/service.rs`; Python never links Rust, and Rust
never imports Python. The two sides agree on two identities: the **project slug** and the
**dialogue (line) id**, which is embedded in every imported take's path
([FILMCRAFT-INTEGRATION.md](../../dubforge/FILMCRAFT-INTEGRATION.md)).

Where each generated file lands, who may delete it, and what survives a crash:
[11_storage](../11_storage/CONTEXT.md).

## The pipeline

```
Prepare ──► Casting ──► AI Visual ──► Script & Dub ──────────► Edit ──► Export
 import      speaker→    Dubbing or    script / translation    fresh sequence,
 separation  voice       Explanation    per-line takes          cuts, takes, fit
 transcript  assignment  analysis       take history            timeline
   │            │           │               │                      │
   └ stems + timed segments (work/segments/scene_001.json, "lines": id/start/end)
                           │               └► takes + work/filmcraft-takes/<line>/<sha>.wav
                                           └► Continue to Edit  = fresh_edit
                                                1 new Edit sequence (Edit NN)
                                                2 source layers + optional stems
                                                3 take placement   (sync_edit_takes)
                                                4 Mixing Plan apply (mixing_plan::apply)
                                                5 Smart Fit        (calculate / apply)
```

## Interfaces (the contracts other code depends on)

| Interface | Shape | Where |
| --- | --- | --- |
| Engine commands | `engine.execute {id, params}`, undoable, registry-discoverable | `crates/engine/src/commands.rs` |
| Control channel | one JSON line per request on `127.0.0.1:<port>`, `FILMCRAFT_CONTROL_TOKEN`, methods `ui.*`, `engine.execute`, `timeline.*` | [control-protocol.md](../../control-protocol.md) |
| Backend HTTP | JSON routes registered per area | `prepare_api.py:…`, `production_api.py:244` |
| Project file | `.fcproj` JSON; dubbing link + sequence ids; `dubbed_edit` state | `crates/project/src/lib.rs`, `dubbed_edit.rs` |
| Mixing Plan file | `mixing-plan-<sequence>.json`; `status`, `segments[]`, `cuts[]`, `revision` | `mixing_plan.rs:182` |
| Final Segments | `work/segments/scene_001.json`, `lines[].start/end` in seconds — **authoritative** over the script mirror | backend `segment.py` |

## Time

All native timing is integer **ticks**, 254 016 000 000 per second (`crates/time`), so any frame
rate divides exactly. Seconds appear only at the backend boundary and in Final Segments. A razor or
clip boundary that is not on a tick is a bug, not a rounding detail.

## Where to look next

- A screen: `map/objects/studio/<module>.md`
- The service: `map/objects/backend/<module>.md`
- A movement (handoff, fit, export): `map/processes/`
- What a change hits: `map/effects/CONTEXT.md`
