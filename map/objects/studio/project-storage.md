---
type: object
scope: studio
title: Project folder — storage and artifact lifecycle
universe: live
status: verified
status_date: 2026-12-08
cites: [backend/forge/paths.py, backend/forge/project.py, crates/engine/src/autosave.rs, crates/format/src/autosave.rs, crates/ui-egui/src/dubforge/mixing_plan.rs, crates/ui-egui/src/dubforge/sequence.rs]
updated: 2026-12-08
summary: The on-disk project directory — what each file is, who owns it, and which code writes or reads it.
---

# Project folder — storage and artifact lifecycle

## Is

The folder `<projects_root>/<slug>/` that holds one DubCraft project. In code it is a *slug* resolved
by `backend::project_dir`; on disk it is a directory with a native sequence, backend state, per-stage
work products and an auto-save ring. The artifact-by-artifact contract is
[11_storage](../../../docs/context/11_storage/CONTEXT.md); this card is the code ownership.

## Why this shape

`AR-03` asks for one coherent folder holding both domain files, because the native editor owns
composition while the Python service owns processing metadata. Splitting them would need a lookup
service and would break portability. Everything generated for a project therefore lands beside
`studio.fcproj` instead of in a central cache.

## Shape

| File / dir | Written by | Read by |
| --- | --- | --- |
| `studio.fcproj` | `crates/project` via `file.save`/`file.saveAs` (`project_switch.rs:130`) | engine, export |
| `project.json` | `project.py` (`atomic_write_json`, revision guard) | every route via `load_project` |
| `state.json` | `manifest.py`/`job_control.py` | recovery, Prepare panel, `prepare_api` |
| `artifacts.jsonl` | backend, append-only (`project.py:73`) | audit/QC |
| `mixing_plan.json`, `mixing-plan-<seq>.json` | [mixing-plan](mixing-plan.md) `write_plan` :182, atomic | reopen path |
| `takes/<line>.json` | [script-dub](script-dub.md) / backend | take list, `sync_edit_takes` |
| `work/filmcraft-takes/<line>/<sha>.wav` | take generation, content-addressed | [edit-sequence](edit-sequence.md) `sequence.rs:293` |
| `work/audio/`, `work/separation/`, `work/asr/`, `work/segments/`, `work/speakers/`, `work/script/`, `work/ai_*` | backend tools | each workspace card |
| `Auto-Save/*.fcproj` | `engine::autosave` ring (5 min default) | `file.recover` |
| `exports/qc.json` | `system_api.py:446` | QC only — final renders are user-path |

Creation: `project.py:44 create_project` makes the subdirectory set and never clobbers an existing
slug (appends `-2`, `-3`). Root: `paths.py projects_root()` = `FORGE_PROJECTS_ROOT` or
`<repo>/data/projects`.

## Connected to

- Owns: the artifact layout, the auto-save ring, the recovery journal location.
- Owned by: the project lifecycle in [studio-shell](studio-shell.md) (create/open/switch),
  [backend/api-and-runtime](../backend/api-and-runtime.md) (state and routes).
- Joins: every studio card writes into it; [export-render](../platform/export-render.md) reads
  `studio.fcproj` but writes outside.
- Looks-like-but-is-not: `data/voice-studio/` is **not** project storage (`VS-01`, `VS-04`), and
  `%APPDATA%\DubForge FilmCraft Studio` holds preferences and `Recovery`, not project data.

## If you change this

**Hits:** every stage's resume path, `file.recover`, the Open/Save dialogs, the QC report location,
and anything that resolves a take hash to audio.

**Does not hit:** `models/`, `runtimes/`, the global voice library or `data/jobs.jsonl` — those are
shared and must survive project deletion (`ST-06` direction).

## Surfaces

The native UI (Prepare → Casting → AI Visual → Script & Dub → Edit), the Python service, `filmcraft-cli`,
and the owner's file manager. Moving or renaming a project folder by hand breaks the absolute
`source.video_path` reference, not the project file.

## See

[11_storage](../../../docs/context/11_storage/CONTEXT.md) (artifact table, ownership classes,
AutoSave/recovery contract, portability gaps). Requirements: `AR-03`, `AR-06`, `AR-08`, `HG-02`,
`QA-11`; owner direction `ST-01…ST-06` (not yet ratified into the Master Goal).
