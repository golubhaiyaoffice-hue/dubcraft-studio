---
type: contract
scope: studio
updated: 2026-12-07
---

# Studio cluster — how this folder is read

One job: the dubbing studio's Rust code in `crates/ui-egui/src/dubforge/` (28 modules). It owns
screens, the Edit handoff, cutting and fitting. It must never own text analysis or audio generation
— that is the Python service ([backend](../backend/CONTEXT.md)).

## Cards

One card per screen or durable record. Read only the card for the surface you are changing.

| Card | Owns |
| --- | --- |
| [studio-shell](studio-shell.md) | pages, navigation, document lifecycle, readiness |
| [prepare](prepare.md) | import, separation, transcript, Final Segments |
| [casting](casting.md) | speakers → voices, casting canvas, clones |
| [ai-visual](ai-visual.md) | ranges, blocks, Dubbing/Explanation analysis |
| [script-dub](script-dub.md) | script exchange, TTS takes, take list, Voice Studio |
| [edit-sequence](edit-sequence.md) | the Edit sequence and take placement |
| [mixing-plan](mixing-plan.md) | source cutting, gaps, persisted plan |
| [project-storage](project-storage.md) | the project folder on disk: artifacts, ownership, AutoSave ring, recovery journal |
| [smart-fit](smart-fit.md) | retiming a take into its slot |
| [home-utilities](home-utilities.md) | Home, Projects, Models, Voice Library, Settings, Jobs |
| [utilities](utilities.md) | in-workspace model/resource/evidence panels |

## Do not

- Do not put a new page in `dubforge.rs` inline; a page is a module plus a card.
- Do not add fitting logic to [mixing-plan](mixing-plan.md); fitting is [smart-fit](smart-fit.md)
  (decision D7).
- Do not read `docs/dubforge/ARCHITECTURE.md` for current module boundaries; it predates half the
  modules (see [05_bugs B4](../../../docs/context/05_bugs/CONTEXT.md)).
