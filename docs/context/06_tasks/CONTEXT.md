---
type: section
scope: tasks
updated: 2026-12-11
---

# 06 Tasks — what is active, what is next, who handed off what

Owns: the current task, its acceptance check, the queue, and the append-only handoff log.
Does not own: status of finished work ([08_history](../08_history/CONTEXT.md)) or defects
([05_bugs](../05_bugs/CONTEXT.md)).

## Current — Private GitHub development baseline (2026-12-11)

The local audit and source-only checks are recorded in the
[GitHub development baseline handoff](github-development-baseline-2026-12-11.md).
Publication is blocked on footage visible in screenshots already reachable from `studio`.
The local branch, index and history remain in place.

## Historical — Owner QA and release audit (2026-12-09, reported; no code changed)

The owner asked for a final owner-QA and release audit before fixing anything. It ran read-only and is
reported in full: **[qa-audit-2026-12-09](qa-audit-2026-12-09.md)** (evidence per item, screenshots,
native run, log trace) and **[codex-fix-checklist-2026-12-09](codex-fix-checklist-2026-12-09.md)** (the
prioritised fix queue, P0→P2, each with proof and risk).

Result in one line: **7 confirmed bugs, 4 missing features, 14 PASS** — the release blockers are a
backend that a stale lock can make unstartable (B12), a working tree far ahead of `HEAD` (B3), and the
Evidence ZIP's frame coverage following planned blocks instead of the full source (B13).

**Next agent:** pick items from the checklist top-down; item 1 (B12) is what makes an installed copy
unusable today. Do not restructure the Home screen or the studio top bar — the owner asked for the
layout to be preserved; the fixes there are clipping and token wiring only.

## Older task — TASK 016.2 (code complete, runtime verification outstanding)

**Goal.** "Continue to Edit" and "Apply Cuts" must work for a project whose last Final Segment
overruns the source by a frame, without redesigning Mixing Plan or Smart Fit.

**Done.** Validity relaxed and trail clamped in
[mixing_plan.rs](../../../crates/ui-egui/src/dubforge/mixing_plan.rs) (see
[05_bugs B1](../05_bugs/CONTEXT.md#b1--mixing-plan-rejected-a-final-segment-that-ends-past-the-source));
two unit tests added/updated; `cargo test -p filmcraft-ui-egui mixing_plan` → 15 passed;
`cargo build -p filmcraft` → `target/debug/DubCraft.exe` republished. The previous build is kept
as `target/debug/DubCraft.old-0800.exe` (88 605 184 B). Current published binary measured
2026-12-07: 88 613 888 B, sha256 `c60bbab8…ec8` (a later rebuild superseded the first copy; the
unit-test result above is unaffected).

**The check that has not run** (this is the acceptance, not a suggestion):

1. Copy the owner's project to a **disposable** folder under `target/qa/` first. Never mutate it.
2. Launch `DubCraft.exe --empty --no-recover --control <port> --data-dir <prefs>` with
   `FILMCRAFT_CONTROL_TOKEN` set, open the copy.
3. Script & Dub → **Continue to Edit**. Pass: no `Final Segment … has an invalid or out-of-range
   interval.` message; a new `Edit NN` sequence exists; `mixing-plan-<seq>.json` has
   `"status": "Applied"`; `dubbed_edit.cuts` and `cut_clips` are populated.
4. Same project → **Apply Cuts** on the Edit page. Pass: cuts applied, timeline unchanged in count
   of dialogue clips.
5. Regression: a project with an overlong final WAV, and a normal short project, both still cut.
6. Then **Calculate** / **Apply Fit** on the cut timeline (Smart Fit) still work.

**Out of scope for 016.2** unless the owner asks: Smart Fit tuning, receipt reconciliation (Q1),
the `sync_raw_review(&[])` question (Q2), cleanup of `target/qa`.

## Queue (owner priorities, in order)

| # | Item | Why it is next |
| --- | --- | --- |
| N1 | Run the TASK 016.2 acceptance scenario above | the fix is unverified in the UI, which is the only surface that failed |
| N2 | Restore the Master Goal document | every scope decision currently falls back to the prompt ([05_bugs B2](../05_bugs/CONTEXT.md)) |
| N3 | Settle Q1 (take placement on a fresh sequence) | decides whether a real placement bug exists |
| N4 | Commit the working tree in reviewable slices; track `FILMCRAFT-RULES.md` and `.agents/` | 61 modified + 41 untracked paths are one `git checkout` from being lost (re-measured 2026-12-07; an earlier note said 99/38 — that was wrong) |
| N5 | Refresh `docs/dubforge/ARCHITECTURE.md` + `IMPLEMENTATION-STATUS.md`, or mark them historical | they currently contradict the tree |
| N6 | Owner-approved cleanup of `docs/dubforge/screenshots/` and `qa/` | 429 MB + 2.7 GB on disk; needs the audit approved first |

Nothing else is authorized. Do not start new features, do not redesign, do not "tidy" source.

## Handoff

Append one entry per finished turn. Newest last. Keep it short: what changed, what ran, what is
unverified, what the next agent must not repeat.

### 2026-12-07 · TASK 016.2 boundary fix + context reconstruction

- Changed: `crates/ui-egui/src/dubforge/mixing_plan.rs` (validity predicate, last-segment clamp,
  two tests). Nothing else in source.
- Built: `cargo build -p filmcraft` (1m08s) → republished `target/debug/DubCraft.exe`; old build
  moved to `DubCraft.old-0800.exe`, delete it once the owner's session exits. Binary re-measured
  2026-12-07: 88 613 888 B, sha256 `c60bbab8…ec8`.
- Ran: `cargo test -p filmcraft-ui-egui mixing_plan` → 15 passed.
- Added: `docs/context/**` (this memory), `map/**` (system map), `.agents/skills/icm-architect/`.
  ~~`docs/dubforge/DUBFORGE-MASTER-GOAL.md` is a stub~~ — **superseded 2026-12-07**: the owner supplied
  v1.3 and it is now installed verbatim (120 requirement IDs). See the entry below.
- Unverified: every native UI claim. No app scenario was executed.
- Do not repeat: the `data/` project must not be opened for testing; copy it under `target/qa/`.

### 2026-12-07 · ICM Walk Test (cold-start agent, root AGENTS.md only)

- A fresh-context subagent answered all 7 walk questions (product, workflow, B1 location/status,
  implemented-vs-tested-vs-unverified, decisions D7, next task N1 + acceptance, link validity)
  using only routed files. No question failed.
- Spot-checked 11 cited path:lines — all exact. Two honest FAILs by design at the time: the Master
  Goal stub (path existed, document missing — **superseded 2026-12-07, goal installed, B8 closed**)
  and `FILMCRAFT-RULES.md` untracked in git (B3, still open).
- Link validation: `links.py` → map 128 links / 0 broken; docs/context 87 links / 0 broken.
- Unverified remains unchanged: no native UI scenario ran this session.

### 2026-12-07 · Independent ICM audit + Master Goal restoration (this task)

- Restored the owner's **Master Goal v1.3** verbatim to `docs/dubforge/DUBFORGE-MASTER-GOAL.md`
  (75 357 B, sha256 `da4f82c5…ce53`; 120 IDs defined and 120 referenced — verified). This closes B2.
- Renamed the product to **DubCraft Studio** in every current-facing document (root `AGENTS.md`,
  `docs/context/**`, `map/**`). No source, crate, path, executable or runtime id was renamed.
- Added `docs/context/10_requirements/` (status vocabulary + 120-ID traceability) and four map
  cards the previous map lacked: `home-utilities` (HG/ML), `editor-infra` (TL),
  `export-render` (ED-05), `backend/api-and-runtime`. Filled the empty `## Cards` sections in three
  cluster contracts and added card-level **Surfaces** / **See** / **does-not-hit**.
- Corrected real errors found by reading source: `TL-01` monitor/timeline reuse is **not**
  implemented (new B6); Edit is implemented but **never owner-accepted**; Transcription Studio does
  not exist (TS is a ghost).
- Ran: `links.py` → docs/context **118 links / 0 broken**, map **209 / 0**. `index.py` regenerated.
  Fresh-context Walk Test with 10 questions — result in
  [the audit report](../ICM-INDEPENDENT-VERIFICATION-REPORT.md).
- Not run: any native UI scenario, any build, any model inference. No source file was modified —
  the source-integrity baseline in `_meta/baseline-2026-12-07.txt` still holds (re-hashed at the end
  of the audit).
- Do not repeat: do not re-add "the Master Goal is missing" anywhere; do not rebuild the docs that
  were kept because they were already correct.

### 2026-12-08 · TASK storage/lifecycle — artifact ownership, AutoSave, portability

- Read: Master Goal `AR-03/AR-06/AR-08/HG-02/VS-01/VS-04/TL-01`, [11_storage](../11_storage/CONTEXT.md),
  the storage card, `backend/forge/{paths,project,manifest,job_control,voice_studio}.py`,
  `crates/engine/src/autosave.rs`, `crates/format/src/autosave.rs`, `dubforge/{project_switch,mixing_plan,sequence}.rs`.
- Established: the on-disk project tree, four ownership classes (project-owned / externally
  referenced / shared / temporary), the Auto Save ring (5 min, `<project>/Auto-Save/`) and the crash
  recovery journal (`<data_dir>/Recovery`, 1 s debounce / 5 s max staleness), backend revision-guarded
  atomic writes, and that **no project delete/rename/archive exists** (HG-02 gap).
- Corrected this memory: **B6 withdrawn** — `TL-01` reuse is real, panels dispatch by kind
  (`panels.rs:145-147`), the studio only intercepts `DialogueStrip`/`SpeakerMap`/`Production`, and
  `empty_monitor` is dead code. Voice Studio's global workspace is by design (`VS-01`, `VS-04`).
- Files: [11_storage](../11_storage/CONTEXT.md) (new), [project-storage](../../../map/objects/studio/project-storage.md) (new),
  plus edits to [02_status](../02_status/CONTEXT.md), [05_bugs](../05_bugs/CONTEXT.md) (B10, B11),
  [10_requirements](../10_requirements/CONTEXT.md) (`ST-*` direction), [03_architecture](../03_architecture/CONTEXT.md),
  [editor-infra](../../../map/objects/platform/editor-infra.md), `map/AGENTS.md`, `map/effects`.
- Verified by: read-only listing of `data/projects/<qa-project>` and source greps. No build, no native
  run, no project mutation, no migration, no cleanup.
- Not run: native save/autosave/recovery behavior (`QA-04` — static only). Do not claim AutoSave was
  observed working; only that its code paths and its files on disk exist.
- Do not repeat: do not conclude "the monitor is a placeholder" from `empty_monitor`; do not move
  `data/voice-studio` or `data/jobs.jsonl` into a project; do not add a second autosave mechanism.

### 2026-12-08 · AV-08 character identity, story continuity and motion benchmark

- Ran WeMM 2B GGUF and LFM3 Q8 offline on B0010/B0011 with audio. Generated B0007–B0009 first
  for the continuity branches. Three historical stills were encoded as separate inputs in C.
- Verified 18 final requests, 12 scored outputs, and unchanged current-clip frame sampling
  within each model. See the [task card](ai-visual-continuity-benchmark.md) for the raw evidence,
  token counts, actual runtime settings and claim-by-claim comparison.
- Result: the current-A/V Visual Evidence V2 baseline was most reliable. Neither context
  configuration recovered the repeated slaps or kick. Keep AV-08 design open.
- Scope: benchmark artifacts and ICM documentation. Native wiring and owner acceptance remain unverified.

### 2026-12-08 · SD-08 independent Explanation import

- Root cause: publishing required a current AI Visual Master and plan, and downstream readiness required their fingerprints. Import now validates against inspected source duration and publishes stable Final Segment IDs independently. Exported provenance is still accepted.
- Ran 55 focused Python tests across Explanation, Dubbing exchange, Evidence Pack and resource/take controls. Built with `cargo build -p filmcraft`.
- Native Script & Dub imported the exact 165-segment attachment on a disposable copy with 12 of 60 blocks analyzed. All supplied IDs, start/end times and text remained aligned. A second copy with zero analysis imported the same narration without external IDs through the native app's backend. A single native-session Libra job for L500001 produced a real 8.64-second, 24 kHz WAV and a visible waveform.
- QA evidence is under `target/qa/explanation-import/`. The updated executable is `target/debug/filmcraft.exe`. It remains open on the disposable project. Owner acceptance and a fresh native Edit handoff were not part of this check.

### 2026-12-08 · SD-08 source-only native project follow-up

- Fresh project creation recorded the source path without duration. Narration validation still used the AI Visual duration guard. The importer now reads available metadata or probes the video directly. Script & Dub exposes the Explanation workflow selector before import, and the evidence panel states that evidence is optional.
- Built with `cargo build --offline -p filmcraft`. Ran `python -m pytest backend/tests/test_ai_explain.py backend/tests/test_visual_evidence.py backend/tests/test_local_production.py backend/tests/test_resource_take_controls.py -q` → **56 passed**.
- Created a genuinely new project through the running app's source import endpoint, then opened it directly in Script & Dub using the saved destination preference. No Prepare, Casting or AI Visual workspace was opened. Two narration clips at 1.25–4.50 s and 6.00–8.00 s kept their IDs, text and placement after a full application restart. One Libra take produced a 3.52-second, 24 kHz WAV and appeared in the native waveform lane. No upstream artifacts were produced.
- Republished and launched `target/debug/DubCraft.exe` with the normal project store and verified that its child backend was this checkout's `scripts/backend.py`. QA screenshot and logs are in `target/qa/explanation-fresh/`.

### 2026-12-08 · SD-08 rounded source-end correction

- The reported JSON contained 165 valid segment objects. N000165 ended at 1632.000000 s and the matching source probed at 1631.921633 s. Previous validation rejected this 78.367 ms overrun.
- Explanation now clamps only the last segment's end when it exceeds the source by up to 100 ms and still has a valid duration. The original end remains in provenance. The published adjustment identifies the segment and both timestamps, and Script & Dub displays it. Larger overruns and invalid intervals still fail.
- Built with `cargo build --offline -p filmcraft`. 54 focused tests passed. Native QA imported the original 165-segment file on a disposable copy of the matching project and verified the single adjustment. The canonical build was republished. QA artifacts and a corrected JSON copy are under `target/qa/narration-source-tail/`.

### 2026-12-08 · Libra Pace selection

- Script & Dub lets users select Libra Slow or Fast before selecting Speaking style. The draft prompts for a named style and Save stays disabled until the model-supported combination is complete. The worker and backend validation continue to honor explicit settings.
- Checked the installed model manifest. The UI has all 12 named styles plus Default, all eight preset voices, Seed and Sentence gap. Libra's lower-level sampling options are outside the project UI.
- Native QA saved Fast with Calm and verified it after reopening, then saved Slow. Identical Hindi text with Sam produced a 6.64 s Fast take and an 8.96 s Slow take. Both takes recorded the chosen settings. 40 focused tests passed and the canonical build was republished.

### 2026-12-08 (second pass) · TASK pre-release cleanup

- Read: `AGENTS.md`, Master Goal `AR-08`/`HG-02` context, [11_storage](../11_storage/CONTEXT.md),
  [09_cleanup](../09_cleanup/CONTEXT.md), [05_bugs](../05_bugs/CONTEXT.md), [map](../../../map/AGENTS.md),
  and the previous handoff.
- Did: re-measured the tree instead of trusting the 2026-12-07 table (working tree had grown to
  65 modified; `data/projects/` was already empty — the owner moved the projects out), scanned all
  227 `.md` files plus code/config for references, moved 7 277 files to
  `D:/DubCraft-Archive-2026-12-08/` with a sha256 manifest and restore guide, added one `.gitignore`
  rule, and wrote `docs/dubforge/screenshots/README.md` explaining why per-task captures stay local.
- Verified: 6/6 sampled archive files re-hash to their manifest digest; both `links.py` gates pass
  (169 and 226 links, 0 broken); `data/`, `models/`, `runtimes/`, production source and all owner
  files untouched; **no build, no app run, no deletion, no commit**.
- Not done on purpose: `cargo clean`, the three `pre-*.exe` rollback points from today, and the
  `qa/` folders kept by the substring guard — all listed as proposed in
  [09_cleanup](../09_cleanup/CONTEXT.md#still-only-proposed-needs-the-owner).
- Do not repeat: do not re-derive the cleanup list from the 2026-12-07 sizes; do not archive
  `qa/fit`, `qa/acceptance`, `qa/native-pipeline` or `qa/completion-baseline` (reports and harnesses
  name them); do not re-add the removed screenshot folders to git.

#### Proposed commit groups (not committed)

| Group | Contents | Why separate |
| --- | --- | --- |
| 1. Studio implementation | 65 modified + 12 new files under `crates/`, `backend/`, `apps/`, `scripts/` (incl. the Explanation import fixes, `cloud_tts.py`, `dubbed_edit.rs`, `mixing_plan.rs`, `smart_fit.rs`, `resources.rs`) | reviewable as behaviour, not mixed with docs |
| 2. Canonical goal + ICM memory | `docs/dubforge/DUBFORGE-MASTER-GOAL.md`, `docs/context/**`, `map/**`, plus the `docs/dubforge/task-*.md` reports and `audit/07,08,10` | the memory must land with the rules that cite it |
| 3. Rules and agent skills | `FILMCRAFT-RULES.md`, `.agents/**` | a fresh clone cannot read the mandated rules without it |
| 4. Release hygiene | `.gitignore`, `docs/dubforge/screenshots/README.md` | small, self-explaining, safe to review alone |

### 2026-12-08 (third pass) · TASK cleanup reconciliation and public-release hygiene

- Read: the previous cleanup report, [09_cleanup](../09_cleanup/CONTEXT.md),
  [11_storage](../11_storage/CONTEXT.md), `MANIFEST.csv`, `backend/forge/paths.py`, `NOTICE`.
- Reconciled: `data/projects/` (19 648 MB, project `<qa-project>`) **no longer exists**; it was absent
  before the cleanup (directory mtime 16:27, cleanup 21:44), the manifest has 0 rows under `data/`,
  `paths.py:31` still defaults to it, no config or log records a relocation, and no `studio.fcproj`
  or `<qa-project>` exists on `D:`/`E:`. Where it went is **unestablished** — owner's call, nothing
  restored or deleted.
- Verified: all **7 277** archive rows re-hashed — 7 277 match, 0 mismatches (was a 6-file sample).
  `qa/regeneration` was **retained**, never in the manifest (correction of the earlier duplicate
  reporting).
- Fixed: 15 tracked and 4 untracked historical documents rewritten to portable placeholders
  (`<repo>`, `<legacy-workspace>`, `<models-root>`, `<upstream-0.20.1>`, `<baseline-worktree>`,
  `<local>/<name>`); technical claims untouched. Added the missing `.agents/skills/` third-party entry
  to `NOTICE`.
- Verified: `docs/context` and `map` link gates pass; no secrets, media, weights or runtime artifacts
  in the publishable set; no file over 5 MB among the 125 untracked paths.
- Not done: no build, no app run, no deletion, no commit, no push.

#### Exact commit inventory — 206 paths, no path in two groups

| Group | Paths | Where |
| --- | --- | --- |
| 3 rules and skills | 38 | `.agents/skills/` (37), `FILMCRAFT-RULES.md/` (1) |
| 4 release hygiene | 3 | `.gitignore/` (1), `NOTICE/` (1), `docs/dubforge/` (1) |
| 2 goal, memory and reports | 73 | `docs/context/` (30), `map/objects/` (20), `docs/dubforge/` (9), `map/processes/` (4), `map/_templates/` (3) |
| 1 studio implementation | 77 | `crates/ui-egui/` (35), `backend/forge/` (19), `backend/tests/` (5), `crates/engine/` (4), `crates/project/` (4) |
| 5 portable paths | 15 | `docs/dubforge/` (15) |

Publisher checks per group: group 1 is product code only; group 2 is markdown memory and reports;
group 3 is MIT-licensed skills plus the owner rules; group 4 changes two ignore/licence lines and
adds the screenshots reader note; group 5 is a mechanical path-prefix rewrite. Nothing tracked is
ignored by `.gitignore`, and `target/`, `qa/`, `data/`, `models/`, `runtimes/` stay out of Git.

### 2026-12-09 · Owner QA and release audit (read-only, reported)

- Changed: **documentation only** — [qa-audit-2026-12-09](qa-audit-2026-12-09.md),
  [codex-fix-checklist-2026-12-09](codex-fix-checklist-2026-12-09.md), new bugs B12–B18 in
  [05_bugs](../05_bugs/CONTEXT.md), two ledger rows in [02_status](../02_status/CONTEXT.md), the
  cleanup closure in [09_cleanup](../09_cleanup/CONTEXT.md) and [11_storage](../11_storage/CONTEXT.md).
  **No production code, no build, no model download, no deletion, no commit.**
- Ran: static reads across `crates/ui-egui`, `backend/forge`, `scripts/backend.py`; one disposable
  native session (`target/debug/DubCraft.exe`, closed after); `Get-CimInstance`, `netstat -ano`;
  `data/backend.log`; `git status`; `target`/`~/.cargo` sizing.
- Found: 7 confirmed bugs (B12 orphaned backend locks the app out; B13 ZIP frames follow blocks not
  duration; B14 top bar overpaints under ~1150 px; B15 legacy branding; B16 VRAM used-only/unclipped;
  B17 hardcoded `<machine-local-model-root>`; B18 Home bypasses theme tokens), 4 missing features (transcript
  copy/export, per-segment transcript delete, registering existing model weights, startup preflight),
  and 14 PASS verdicts (narration import gates, TTS readiness + Edit handoff, Evidence ZIP with
  zero/partial/complete analysis, Dubbing's dependencies, transcript delete/regenerate, script
  replacement safety, undo/media safety, model registration/runtime discovery/storage config).
- Owner clarification recorded: the completed projects in `data/projects` were **deleted by the
  owner**; that investigation is closed, not unexplained loss.
- Unverified and left open: narration *audio* import (only timed-script import exists), the exact
  `job_control` branch that failed for PID 12624, the egui Settings field for model storage, and the
  `project.json`↔`studio.fcproj` autosave coupling.
- Next agent must not: re-run the audit, "fix" `dubbing_workflow.py:552`'s narration early return,
  rename `dubforge/service.rs:36`'s data folder, or rename/re-lay-out Home and the top bar.
- Owner action still needed for the stuck backend: end orphaned PID 12624 (or delete
  `data/backend.lock` once no backend runs) and relaunch; checklist item 1 makes it unnecessary.

## Alpha stability handoff, 2026-12-09

The [Alpha stability record](alpha-stability-2026-12-09.md) supersedes the relevant open items in the dated audit and checklist. Earlier findings remain as historical evidence.

## Standalone Transcription Studio repair

The [repair handoff](transcription-studio-repair-2026-12-09.md) supersedes the Alpha acceptance status for this workspace.
