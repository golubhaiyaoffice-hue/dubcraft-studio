---
type: catalog
scope: studio system map
updated: 2026-12-07
---

# System Map — DubCraft Studio

The nouns an agent would edit, their files, and what a change there breaks. `docs/context/` says
*why* and *when*; this map says *where* and *what else moves*. Every card cites the source it
describes and separates **Hits** from **Does not hit**.

Three universes, marked on each card: **live** (in force — implement against it), **leftover**
(still present, no longer the main path), **ghost** (named or filed but not wired — do not implement
against it).

## Start here

| You are changing… | Requirement IDs | Card |
| --- | --- | --- |
| Pages, navigation, document lifecycle | `WF-01…07`, `UX-01…04` | [studio-shell](objects/studio/studio-shell.md) |
| Source import, separation, transcript, Final Segments | `PR-01…11` | [prepare](objects/studio/prepare.md) |
| Speakers → voices, casting canvas, clones | `CA-01…10` | [casting](objects/studio/casting.md) |
| Range analysis, blocks, Dubbing/Explanation modes | `AV-01…13` | [ai-visual](objects/studio/ai-visual.md) |
| Script exchange, TTS takes, take list, Voice Studio | `SD-01…05`, `VS-01…05` | [script-dub](objects/studio/script-dub.md) |
| Standalone audio/video ASR, microphone capture, transcript formats | `TS-01…03`, `PR-12` | [transcription-studio](objects/studio/transcription-studio.md) |
| The dubbed Edit sequence and take placement | `ED-01`, `SD-06` | [edit-sequence](objects/studio/edit-sequence.md) |
| Cutting the source, gaps, Mixing Plan records | `ED-02`, `ED-03` | [mixing-plan](objects/studio/mixing-plan.md) |
| Where the project folder's files come from, who owns them, AutoSave and recovery | `AR-03`, `AR-06` | [project-storage](objects/studio/project-storage.md) |
| Retiming a take into its slot | `ED-04`, `SD-06` | [smart-fit](objects/studio/smart-fit.md) |
| Home, Projects, Models, Library, Settings, Jobs | `HG-01…07`, `ML-01…05` | [home-utilities](objects/studio/home-utilities.md) |
| Model/resource/evidence details inside a workspace | `ML-05`, `HG-03` | [utilities](objects/studio/utilities.md) |
| Timeline, monitor, docks, scrubbing, control channel | `TL-01…06`, `UX-05` | [editor-infra](objects/platform/editor-infra.md) |
| Render, encoders, export queue, determinism | `ED-05`, `AR-08` | [export-render](objects/platform/export-render.md) |
| HTTP routes, jobs, model runtime, capability gating | `AR-03`, `AR-04`, `ML-01…05` | [backend/api-and-runtime](objects/backend/api-and-runtime.md) |

Cluster contracts (read before adding a card): [studio](objects/studio/CONTEXT.md) ·
[platform](objects/platform/CONTEXT.md) · [backend](objects/backend/CONTEXT.md).
Crate-by-crate ownership: [platform cluster](objects/platform/CONTEXT.md).

## Verbs

| Movement | Card |
| --- | --- |
| Source → prepared → cast → analysed → dubbed → edited → exported | [pipeline](processes/pipeline.md) |
| "Continue to Edit": fresh Edit sequence, cut it, place takes | [continue-to-edit](processes/continue-to-edit.md) |
| Mixing Plan records persisted under the project and re-read on reopen | [plan-persistence](processes/plan-persistence.md) |

## Impact

[effects](effects/CONTEXT.md) answers "I am changing X — which cards must I open, and which are the
obvious wrong ones". It is derived from the cards; if it and a card disagree, fix the card.

## Name collisions (state them every time)

| Name | Really means |
| --- | --- |
| `dubforge` everywhere in code | DubCraft Studio's module folder — **do not rename** (`§17 v1.3`) |
| `filmcraft` crates/app | the upstream NLE this product is a fork of |
| `backend/forge` | DubCraft's Python service, **not** RustForge |
| `docs/AGENTS.md` | **upstream FilmCraft's** agent guide; it is injected whenever an agent reads anything under `docs/` |
| `docs/*.md` (top level), `README.md`, `ROADMAP.md` | upstream FilmCraft docs, not DubCraft requirements |

## Maintenance

Run after adding or renaming a card or moving a file:

```
python -I map/_tools/index.py map/objects/studio map/objects/backend map/objects/platform map/processes
python -I map/_tools/links.py map --skip target,data
```

Schema for a card: [_meta/schema.md](_meta/schema.md). Templates: `_templates/`.
