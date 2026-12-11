---
type: section
scope: storage and artifact lifecycle
updated: 2026-12-08
status: static-inspection
---

# 11 Storage — where every artifact lives and who owns it

One job: answer "where is this file, who may delete it, and what survives a crash?" without reading
`backend/forge/**`. Verified by static inspection on 2026-12-08 plus a read-only listing of one real
project (`data/projects/<qa-project>`); **no native run, no build, no project mutation**. That project was
the owner's, and the owner has since confirmed (2026-12-09) that they deleted the completed projects
from `data/projects` themselves — so the listing is evidence of the layout at that date, not a file to
reopen. The reconciliation and its closure are in
[09_cleanup](../09_cleanup/CONTEXT.md#follow-up-reconciliation--2026-12-08-second-pass).

The default root is live again: `data/projects/<qa-project>` (created
2026-12-09 10:04) holds `studio.fcproj`, `project.json`, `state.json`, `Auto-Save/`, `takes/`,
`voices/`, `work/`, `logs/` and `exports/` — the layout below, observed in place. Read-only audit
2026-12-09: `data/` 19 MB, no project mutated.

Canonical requirement: `AR-03` (one coherent project folder holding native + backend domain files),
`AR-06` (portable, configurable, Unicode/spaces), `AR-08` (user-selected folders, copies,
portability and backup are **future separately reviewed requirements** — not current bugs).

## The project folder (as found on disk)

```
<projects_root>/<slug>/                     projects_root = FORGE_PROJECTS_ROOT | <repo>/data/projects
├── studio.fcproj          native sequence — authoritative for composition (`crates/project`)
├── project.json           backend settings, source provenance, revision (atomic, revision-guarded)
├── state.json             backend job/stage state, revision, errors, approvals
├── artifacts.jsonl        append-only artifact log (backend)
├── mixing_plan.json       canonical Mixing Plan for the active sequence
├── mixing-plan-<seq>.json per-sequence plan snapshots — never pruned
├── takes/<line>.json      take metadata: provider, model, seed, cfg, fingerprint, qc, status
├── takes/audio/           backend-produced wavs (3.1 layout; see filmcraft-takes below)
├── work/audio/            source_48k.wav, source_16k.wav, peaks.json (waveform cache), media_meta.json
├── work/separation/       vocals.wav, background.wav
├── work/asr/              input.json, transcript.json, engine-output(.raw).json, validation.json
├── work/segments/         scene_001.json (Final Segments, seconds), narration-ids.json, archives/
├── work/speakers/         pending-edit.json, review/
├── work/script/           dubbed.json, revisions/, archives/
├── work/ai_explain|ai_visual/  plan.json, manifest.json, blocks/, runs/, exports/, master_*.json
├── work/filmcraft-takes/<line>/<sha256>.wav   content-addressed take audio read by the edit sequence
├── work/jobs/  work/locks/gpu.lock  work/prepare-history/  work/preview/  work/*.log
├── voices/                per-project voice copies
├── exports/               QC report only (`qc.json`); final renders go to the user's export path
├── logs/
└── Auto-Save/             <stem>-YYYY-MM-DD_HH-MM-SS-<unix>.fcproj ring, next to the project
```

The source media is **referenced, not copied**: `project.json.source = {video_path (absolute),
sha256, size_bytes}` (`project.py:62`). A project folder may also hold the owner's own source
clips; the two `.mp4` files in the sample project were there because
the owner imported them from that folder — the project would work identically with the source on
another drive. `system_api.py:161` re-hashes it and reports "hash matches project.json" or
"source hash changed".

## Ownership classes

| Class | Lives in | May be deleted by | Examples |
| --- | --- | --- | --- |
| **Project-owned** | the project folder | project lifecycle / explicit in-app delete with confirmation | `studio.fcproj`, `project.json`, `state.json`, `mixing_plan*.json`, `takes/`, `work/**`, `Auto-Save/` |
| **Externally referenced** | wherever the owner keeps it | **never** by DubCraft | `source.video_path`, export destinations, imported reference audio |
| **Shared / global** | `<repo>/data/**`, `models/`, `runtimes/`, `%APPDATA%` | owner only; never a project action | voice library, model weights, runtimes, job history, Voice Studio workspace |
| **Temporary** | `work/jobs/`, `work/locks/`, `work/preview/`, `*.log` | safe to lose; rebuilt on demand | GPU lock, job scratch, engine logs |

## Files that live outside their project

Measured on 2026-12-08. These are **correct by design**, not escapes — recorded so nobody "fixes"
them into the project folder:

| Path | What | Why outside |
| --- | --- | --- |
| `<repo>/data/jobs.jsonl` (171 records, 72 KB) | cross-project job history | one history for the whole install |
| `<repo>/data/voice-studio/{work,takes,exports}` | standalone Voice Studio workspace | `VS-01` "no video/project requirement", `VS-04` "output separate from dubbing artifacts" |
| `<repo>/data/voices/legacy-*` | global Voice Library profiles | `HG-04` — shared by Casting and Voice Studio |
| `<repo>/data/cloud-tts/` | cloud provider config + `preview.wav` | global service state |
| `<repo>/data/{backend.lock,backend.log,prepare.toml}` | service lock, log, prepare config | service lifetime, not project lifetime |
| `<repo>/models/`, `<repo>/runtimes/`, `target/` | weights, interpreters, builds | shared, re-downloadable, gitignored |
| `%APPDATA%\DubForge FilmCraft Studio\` | preferences + `Recovery\` journal; portable installs use `<exe>/data` | per-user state, `FILMCRAFT_DATA_DIR` overrides |

One real escape-candidate: `work/preview/source.mp4` is **read** as a proxy
(`prepare_api.py:439`) and nothing in the tree writes it — a dead branch (B10), harmless.

## Save, AutoSave and recovery (what actually exists)

**Native.** `file.save` / `file.saveAs` write `studio.fcproj`; Save As picks an arbitrary path via the
project save dialog (`project_switch.rs:130`). Writes are atomic (temp file + `persist` + fsync).

**Auto Save** (real, Premiere-shaped, `crates/engine/src/autosave.rs`): worker started for the app
(`apps/filmcraft/src/main.rs:334`) with the user data dir. Defaults `interval_minutes: 5`
(clamped 1–1440), writes a **copy** into `<project>/Auto-Save/`, then deletes the oldest versions of
that project beyond "Maximum Project Versions". Observed on disk: 20 auto-saves of ~570 KB each (15 MB), written every 5
minutes while the app ran — the gaps (15, 36, 10 min) are sessions that were closed or idle. Saving the project itself is a separate opt-in ("Auto Save also saves the current project").

**Crash recovery journal** (FilmCraft addition, separate from Auto Save): while the project has
unsaved changes a snapshot is journaled after a 1 s debounce, never holding edits out of the journal
longer than `recovery_interval_seconds` (default 5 s). It lives at `<data_dir>/Recovery`, is dropped
on a clean save/open, and is offered back through `file.recover`. Consequence: **timeline edits,
scripts, mappings and take selections survive a crash**, and they are recovered as a *copy of the
project*, not merged into it.

**Backend.** `project.json` / `state.json` use `atomic_write_json` with a revision guard — a stale
writer gets `REVISION_CONFLICT` and must re-read (`project.py`). `state.json` is authoritative for
recovery of job/stage state (`job_history.py`), with job leases so a dead backend PID is reconciled.

**Deletion.** No project-delete, rename or archive route exists in the backend (no `rmtree` over
`data/projects`) and no studio UI control — projects are removed only by the file manager today.
`HG-02` ("safe delete, rename/archive where supported") is therefore a **gap**, not a bug. Voice
Library deletion moves the profile to a trash target instead of unlinking (`system_api.py:593-606`).

**Undo history** is in-memory session state; it does not survive a restart, and the recovery journal
restores the *document at a revision*, not the undo stack. Untested natively (unverified).

## Portability: what works, what is missing

| Behaviour | State |
| --- | --- |
| Unicode + spaces in paths and project names | **works** (978 MB Chinese-named source in a live project) |
| Relative paths inside the install (`package_root`, `_PATH_KEYS`) | **works** — no absolute path required in configs |
| `FILMCRAFT_DATA_DIR`, `FORGE_PROJECTS_ROOT`, `FORGE_VOICE_LIBRARY_ROOT` overrides | **works**, env-only |
| Default project location kept | **works** — `<repo>/data/projects` (or the configured root) |
| Custom project folder at creation | **missing** — `POST /api/projects` has no folder field (`prepare_api.py:322`) |
| Whole-project relocation / portable project bundle | **missing** — the source path is absolute; a moved project still points at the old media |
| External export destination | **works** — final renders go where the user exports; only `exports/qc.json` is project-owned |
| Project deletion that never touches external media, models, runtimes or the voice library | **no delete feature exists**, so nothing external can be destroyed by it today; the guarantee must hold *when* delete is built |

## Owner direction, 2026-12-08 (recorded, not yet in the Master Goal)

These are the owner's stated intent. They are **not** Master Goal IDs — no `AR/HG/ED` ID is
renumbered or reinterpreted, and `AR-08` already declares this area "future separately reviewed
requirements". Proposed local IDs, pending the owner folding them into the goal:

| ID | Direction |
| --- | --- |
| ST-01 | Keep the existing default project location |
| ST-02 | Offer a custom project folder when creating a project |
| ST-03 | Keep every project-owned generated artifact inside that project's directory |
| ST-04 | Support portable project storage without owner-specific absolute paths |
| ST-05 | Allow export destinations outside the project |
| ST-06 | Deleting a project must never delete external source media, shared models, runtimes or global voice profiles |

Until the owner ratifies them, treat `ST-*` as guidance: they must not be cited as approved
requirements, and implementing them must not contradict `AR-03`/`AR-08`/`VS-01`.

## Rules that follow from this

- A new generated artifact belongs under the project's `work/` (or a documented sibling), never in
  `data/` root, `models/`, or the repo.
- Never write a project-owned file into `%APPDATA%` — that is per-user state, not project state.
- Anything content-addressed (`work/filmcraft-takes/<line>/<sha>.wav`) is safe to re-create; its
  **metadata** in `takes/<line>.json` is the authority for "which take is current".
- Deleting or regenerating artifacts must not silently invalidate `studio.fcproj` references: the
  Edit sequence holds take hashes, so a missing wav surfaces as a missing take, not a crash.

## See

[storage card](../../../map/objects/studio/project-storage.md) · `backend/forge/{paths,project,manifest,job_control,voice_studio}.py` ·
`crates/engine/src/autosave.rs` · `crates/format/src/autosave.rs` ·
[crates/ui-egui/src/dubforge/project_switch.rs](../../../crates/ui-egui/src/dubforge/project_switch.rs) ·
[08_history](../08_history/CONTEXT.md) · [05_bugs](../05_bugs/CONTEXT.md) for B10/B11.

## Alpha standalone transcription and model storage

The [Transcription Studio contract](../../../map/objects/studio/transcription-studio.md) locates owned session, chunk, and result files. The [Alpha handoff](../06_tasks/alpha-stability-2026-12-09.md) records the model folder and portable setup behavior.
