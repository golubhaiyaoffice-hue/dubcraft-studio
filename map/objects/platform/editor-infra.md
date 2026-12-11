---
type: object
scope: platform
title: Shared editor infrastructure
universe: live
status: verified
status_date: 2026-12-07
cites: [crates/ui-egui/src/panels/timeline.rs, crates/ui-egui/src/panels/monitor.rs, crates/ui-egui/src/dock.rs, crates/ui-egui/src/dock_ui.rs, crates/ui-egui/src/control.rs, crates/ui-egui/src/scrub.rs, crates/ui-egui/src/app.rs, crates/ui-egui/src/header.rs]
updated: 2026-12-07
summary: Timeline, monitor, docks, scrubbing, control channel, header — the FilmCraft editor UI. The infra is verified, and TL-01 reuse holds: the studio renders through these panels (B6 withdrawn).
---

# Shared editor infrastructure — `crates/ui-egui/src/` (outside `dubforge/`)

## Is

FilmCraft's own editor UI, which the truth source for `AR-02` ("reuse the FilmCraft timeline,
monitor, playback, mixer, waveform cache, commands, sequence, project system"). Product name is
"timeline/monitor"; the code calls them `panels::timeline::Timeline`, `panels::monitor::Monitor`,
and the window is assembled from docks.

## Why this shape

The NLE is a mature, tested subsystem; DubCraft is a studio layered on top of it. Re-implementing a
timeline would break `AR-02`/`AR-08` (no duplicate editor / rendering pipeline) and split undo,
playback and export semantics in two. So the studio reuses the app shell and, per `TL-01`, renders
through the same monitor and review timeline — see the reuse note below.

## Shape

| Piece | Owner | Size |
| --- | --- | --- |
| Program/source monitor | `panels/monitor.rs`, `panels/monitor_view.rs` | 70 KB |
| Timeline (ruler, tracks, clips, volume) | `panels/timeline.rs` + `panels/timeline/` (clips, volume) | 65 KB |
| Docks and panel layout | `dock.rs` (46 KB), `dock_ui.rs` (39 KB) | 85 KB |
| Scrubbing / shuttle / play-ahead | `scrub.rs` (14 KB), `shuttle.rs`, `play_ahead.rs` (8 KB), `source_playback.rs` (16 KB) | — |
| **Control channel** (automation + QA) | `control.rs` (47 KB) | — |
| App assembly / state | `app.rs` (29 KB), `state.rs` | — |
| Shared header incl. resource strip | `header.rs` (`right_cluster`, used by the studio at [dubforge.rs:1089](../../../crates/ui-egui/src/dubforge.rs#L1089)) | — |
| Export UI | `panels/export_mode.rs` + `export_mode/` (`state.rs:524` holds `ExportUi`) | 10 KB + |

## Connected to

- Owns: the editor's screens, docks, playback and the control channel transport.
- Owned by: app assembly (`apps/filmcraft/src/main.rs` → `ui-egui`).
- Joins: [studio-shell](../studio/studio-shell.md) (embeds the header; draws its own review/edit
  timeline), [export-render](export-render.md), `crates/engine` (commands, sessions, jobs).
- Looks-like-but-is-not: the studio's review/edit timeline lives in
  `dubforge/{sequence,production}.rs`; it is **not** `panels::timeline`.

## If you change this

**Hits:** every screen (FilmCraft's own NLE screens *and* the studio pages that share the header and
dock layout), the control-channel method table (`ui.elements`, `ui.screenshot`, `ui.click` — used by
all QA harnesses), and any automation id consumed by `target/qa/*.py`.

**Does not hit:** `dubforge/mixing_plan.rs` or `smart_fit.rs` (pure logic over Final Segments/takes),
the Python service, or `.fcproj` schema.

## Reuse note — `TL-01` holds (B6 withdrawn 2026-12-08)

Panels are dispatched by kind, not by module call from the studio: `panels.rs:145`
`PanelKind::Program → monitor::show`, `:147` `PanelKind::Timeline → timeline::show`. `production::draw`
intercepts only `DialogueStrip`, `SpeakerMap`, `Production`, `DubDialogue`
([production.rs:128](../../../crates/ui-egui/src/dubforge/production.rs#L128)), so Program and Timeline are the **shared** components in
every review workspace. The studio's own panel is `PanelKind::DialogueStrip` — labelled "Review
Timeline" at `dock.rs:115` — which reuses the shared panel and draws its dialogue lanes inside it.
`production::empty_monitor` ([production.rs:108](../../../crates/ui-egui/src/dubforge/production.rs#L108)) has no callers and is dead code
for an empty import.

Still unverified: no native run has confirmed the studio's monitor image, scrub behavior or shortcuts
(`TL-02`). See [05_bugs B6](../../../docs/context/05_bugs/CONTEXT.md#b6--withdrawn-2026-12-08-tl-01-reuse-is-implemented-false-positive).

## Surfaces

Owner and agents (control channel), upstream FilmCraft users, and the export pipeline. No file format
owned here.

## See

[control-protocol.md](../../../docs/control-protocol.md) for the channel, `control.rs` for its
implementation. Requirement IDs: `TL-01…06`, `UX-01…09`, `AR-02`.
