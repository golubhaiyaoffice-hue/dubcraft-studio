---
type: object
scope: studio
title: Home and global utilities
universe: live
status: verified
status_date: 2026-12-07
cites: [crates/ui-egui/src/dubforge.rs, crates/ui-egui/src/dubforge/utilities.rs, crates/ui-egui/src/dubforge/project_switch.rs, backend/forge/model_registry.py, backend/forge/model_runtime.py, backend/forge/job_control.py]
updated: 2026-12-07
summary: Home dashboard, Projects, Models Manager, Voice Library, Settings, Jobs — the overlay layer.
---

# Home and global utilities — `dubforge.rs` overlays + `utilities.rs`

## Is

The always-available layer around the pipeline: the Home dashboard, the Projects manager, Models
Manager, Voice Library, Settings and the Jobs panel. Product name is "Home"; the code calls the
state `app.studio.home` / `overlay` — they are the same thing.

## Why this shape

`PV-*` and `HG-*` treat these as *global* concerns, not stages: a model can be installed without a
project, a job survives navigation, and settings are app-wide. So they live as overlays drawn over
whatever page is active, dispatched from one `match` on the overlay name — one home per surface,
no per-page duplicates.

## Shape

| Overlay / control | Entry point |
| --- | --- |
| Overlay names and dispatch | [dubforge.rs:1265](../../../crates/ui-egui/src/dubforge.rs#L1265)–[:1353](../../../crates/ui-egui/src/dubforge.rs#L1353) (`Projects`, `Settings`, `Models`, `Jobs`, …) |
| Global button cluster | [dubforge.rs:1032](../../../crates/ui-egui/src/dubforge.rs#L1032) — `["Jobs", "Settings", "Voice Library", "Models", "Projects"]`, automation ids `studio.<label>` |
| Home dashboard | [dubforge.rs:1877](../../../crates/ui-egui/src/dubforge.rs#L1877) — three cards, incl. Transcription "In development" |
| Projects manager | [dubforge.rs:1194](../../../crates/ui-egui/src/dubforge.rs#L1194) `fn projects(…, limit)`; open/switch in [project_switch.rs](../../../crates/ui-egui/src/dubforge/project_switch.rs) |
| Models Manager | `utilities::models` (+ filter ids `studio.models.filter.<id>`, `studio.models.catalog.<id>`, window `studio.models.window` [dubforge.rs:1155](../../../crates/ui-egui/src/dubforge.rs#L1155)); service `model_registry.py`, `model_runtime.py` |
| Settings | `utilities::settings` — runtime retention (`studio.runtime.retention.<s>`), model folder reset (`studio.settings.model-folder.*`), "FilmCraft Preferences…" ([utilities.rs:240](../../../crates/ui-egui/src/dubforge/utilities.rs#L240)) |
| Jobs | `utilities::jobs` — per-job actions `studio.jobs.<id>.<action>`, resume missing audio `studio.jobs.<id>.resume` ([utilities.rs:418](../../../crates/ui-egui/src/dubforge/utilities.rs#L418)) |
| Voice Library | `voice_library.py` + `voices.rs` + the `Voice Library` overlay |
| Idle model unload | `utilities.rs` retention control + [model_runtime.py](../../../backend/forge/model_runtime.py) |

## Connected to

- Owns: the overlay dispatch and the global button cluster.
- Owned by: [studio-shell](studio-shell.md) (state, page switching).
- Joins: [utilities](utilities.md) card (model/evidence details), [script-dub](script-dub.md) (Voice
  Library feeds casting/voice selection), `backend/forge/job_control.py` (job records).
- Looks-like-but-is-not: **Models Manager ≠ model picker.** `HG-03` is explicit: install/availability
  is global; choosing a model per job happens inside each workspace (Prepare/Casting/Script & Dub).

## If you change this

**Hits:** `dubforge.rs` overlay dispatch, the automation-id contract used by QA harnesses
(`studio.jobs.*`, `studio.models.*`, `studio.settings.*`), `service.rs` request shapes, and the
service routes behind each panel (`system_api.py` for models/jobs).

**Does not hit:** the pipeline stages, `mixing_plan.rs`, `project_switch.rs` project loading (it
calls into the manager, not the reverse), or any `.fcproj` structure.

## Surfaces

Native UI (owner + agents via the control channel). Service reads/writes model state and job records;
`data/` holds downloads and job history. No direct file format owned here.

## See

[dubforge.rs](../../../crates/ui-egui/src/dubforge.rs), [utilities.rs](../../../crates/ui-egui/src/dubforge/utilities.rs),
[model_registry.py](../../../backend/forge/model_registry.py). Requirement IDs: `HG-01…07`, `ML-01…05`.
