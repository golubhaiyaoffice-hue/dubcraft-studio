---
type: contract
scope: platform
updated: 2026-12-07
---

# Platform cluster — how this folder is read

One job: everything that is FilmCraft-the-editor rather than DubForge-the-studio. These are upstream
crates an agent touches only when a studio feature truly needs engine support.

## Layout (Rust LOC in `src/`)

| Crate | ~LOC | Owns |
| --- | --- | --- |
| `ui-egui` | 80 590 | the app shell *and* all DubForge screens (`src/dubforge/`) — studio cards own the latter |
| `engine` | 69 999 | Session, command registry, undo, media pool, prefs |
| `render` / `export` | 26 066 / 11 610 | preview rendering, Media Encoder/export jobs |
| `project` | 12 166 | `.fcproj` documents; `dubbed_edit.rs` is the one studio-owned file here |
| `edit` | 5 164 | razor, retime, join-through primitives used by [smart-fit](../studio/smart-fit.md) |
| `time` | 1 102 | Tick: 254 016 000 000 ticks/s (decision D10) |
| codec crates (`h264`, `hevc`, `av1`, `vp9`, `vp8`, `prores`, `dnx`, `mpeg2v`, `mp3enc`, `apv`, `audio-dsp`, `codecs`, `media`, `mxf`, `mpegts`, `avi`, `dng`, `cfb`, `bitstream`) | — | decode/encode; not edited for studio features |
| `apps/filmcraft` | 6 423 | GUI binary; `cargo build -p filmcraft` → `target/debug/filmcraft.exe`, published as `DubCraft.exe` |
| `apps/filmcraft-cli`, `apps/filmcraft-web` | 1 296 / 2 985 | headless CLI/MCP, web build |

Full inventory: `cargo metadata` / workspace `default-members = ["crates/*","apps/*","xtask"]`,
edition 2024, rust-version 1.95, version 0.20.1.

## Cards

| Card | Owns |
| --- | --- |
| [editor-infra](editor-infra.md) | timeline, monitor, docks, scrubbing, header, control channel |
| [export-render](export-render.md) | render, encoders, export queue, determinism |

## Do not

- Do not edit codec/render crates for a dubbing-UI symptom; the fault is almost always in
  `dubforge/` or the service.
- Do not treat upstream docs (`README.md`, `ROADMAP.md`, `docs/agents.md`, `docs/architecture.md`)
  as DubForge truth; they describe FilmCraft.
- Do not run `cargo fmt` across the workspace with uncommitted work in flight (99 paths modified).
