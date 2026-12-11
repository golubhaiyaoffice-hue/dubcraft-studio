---
type: object
scope: platform
title: Render and export
universe: live
status: verified
status_date: 2026-12-07
cites: [crates/render/src/lib.rs, crates/export/src/lib.rs, crates/export/src/job.rs, crates/export/src/encoders.rs, crates/ui-egui/src/panels/export_mode.rs, crates/engine/src/lib.rs]
updated: 2026-12-07
summary: FilmCraft render + export pipeline; DubCraft has no export path of its own.
---

# Render and export — `crates/render`, `crates/export`, `panels/export_mode`

## Is

The native composition renderer (`crates/render`) and the encoder/export subsystem
(`crates/export`), driven by the Export UI (`panels/export_mode`) and run as engine jobs. For
DubCraft, "export" means exactly this: the final timeline, rendered by FilmCraft.

## Why this shape

`ED-05` makes the **native timeline authoritative**: what the editor shows is what is exported, so
DubCraft must not build a second mixer or renderer (`AR-08`). Takes are placed as clips with gain,
Smart Fit fixes duration, and export consumes the sequence — there is no studio-specific export path
to keep in sync.

## Shape

| Piece | Owner |
| --- | --- |
| Composition / frame render | [render/src/lib.rs](../../../crates/render/src/lib.rs) (40 KB) |
| Export job, queue, progress, cancellation | [export/src/job.rs](../../../crates/export/src/job.rs) (37 KB), `export/src/lib.rs` |
| Encoders, formats, audio out | `export/src/{encoders,format,audio_out,aac_out,convert}.rs`, `crates/{h264,h264enc,av1,vp9,prores,mxf,mpegts,isobmff,matroska,mp3enc}.rs` |
| Determinism guarantees | `export/src/determinism_tests.rs`, `crates/golden` |
| Export UI / queue | [panels/export_mode.rs](../../../crates/ui-egui/src/panels/export_mode.rs) + `panels/export_mode/` |
| Job lifecycle | `crates/engine/src/lib.rs` (jobs), `filmcraft-cli export`, MCP `file.exportMedia` |

Determinism is enforced by test, not by convention: identical inputs must produce identical bytes
(`determinism_tests.rs`, `crates/golden` frames). Tick-exact timing (`crates/time`, 254 016 000 000
ticks/s) is what makes that possible.

## Connected to

- Owns: rendering, encoding, export queue and progress.
- Owned by: the engine's sequence/session; UI owns nothing but the queue view.
- Joins: [edit-sequence](../studio/edit-sequence.md) (produces the sequence that gets exported),
  [editor-infra](editor-infra.md) (Export UI, jobs panel), `crates/scopes`/`crates/captions` for
  overlays and sidecars.
- Looks-like-but-is-not: `crates/render` renders frames for the monitor too — seeing render output
  does not prove an export ran.

## If you change this

**Hits:** every export format and preset, the golden/determinism tests, the preview path (the monitor
uses the same renderer), the export queue contract used by `filmcraft-cli` and the MCP bridge, and
`AR-05` (release builds must not depend on studio UI).

**Does not hit:** `backend/forge/**` (Python never renders), `dubforge/mixing_plan.rs`, or
`.fcproj` structure. Changing an encoder does not change DubCraft's placement or mix decisions.

## Latest evidence

`cargo xtask ci` includes these suites; **no export was run in this audit** and the DubCraft
end-to-end export (dubbed takes → final file) has no post-Task-013 recorded run. Treated as
UNVERIFIED for DubCraft composition, implemented as FilmCraft behavior.

## Surfaces

Owner and agents (CLI/MCP/control channel), release packaging. Writes media files and sidecars next
to the chosen output path; owns no project state.

## See

[crates/render/src/lib.rs](../../../crates/render/src/lib.rs),
[crates/export/src/job.rs](../../../crates/export/src/job.rs). Requirement IDs: `ED-05`, `ED-01`,
`AR-08`, `QA-10`.
