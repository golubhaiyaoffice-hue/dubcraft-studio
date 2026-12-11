---
type: section
scope: bugs
updated: 2026-12-07
---

# 05 Bugs — confirmed defects, limitations, open questions

Owns: what is actually broken, with the reproduction. A row is **Confirmed** only when the
reproduction is written down; a suspicion is **Unverified** and says what would settle it.
Does not own: the fix plan ([06_tasks](../06_tasks/CONTEXT.md)).

IDs are stable: never renumber, never reuse. Retired bugs keep their row and say how they closed.

## Alpha fix status

B12 through B18 have scoped changes in the Alpha working tree. The [Alpha handoff](../06_tasks/alpha-stability-2026-12-09.md) records the tests, remaining hardware and packaging checks, and Voice Studio route-check failures. The entries below retain the original audit evidence.

## Transcription Studio owner rejection follow-up

The [repair record](../06_tasks/transcription-studio-repair-2026-12-09.md) records the actual Start pipeline, MOSS language metadata defect, missing stages, revised native layout and pending physical mic check.

## Confirmed

### B1 — Mixing Plan rejected a Final Segment that ends past the source

| | |
| --- | --- |
| Symptom | `Final Segment L500078 has an invalid or out-of-range interval.` after "Continue to Edit"; "Apply Cuts" did nothing |
| Severity | High — blocked the Edit path for a project whose last ASR segment overran the container by one frame |
| Cause | `compute()` invalidated any segment with `end > length + 1e-6`. L500078 was 758.5 → 768.510839 s on a 768.466667 s source: **+0.044172 s** (1.33 frames at 30 fps). One bad tail invalidated the whole plan, so `apply()` aborted before razoring |
| Fix (working tree, **not committed**) | validity is now `start < length` plus finite / `start>=0` / `start<end`; the last segment's effective trail is clamped with `.min(length)`; the segment keeps its original `end_s` so `matches_segments()` still matches, and the remaining duration difference is left to Smart Fit (`ED-02` direction, decision D7) |
| Evidence | [mixing_plan.rs:466](../../../crates/ui-egui/src/dubforge/mixing_plan.rs#L466) `compute`, [:357](../../../crates/ui-egui/src/dubforge/mixing_plan.rs#L357) `allocate` |
| Verified | unit: `cargo test -p filmcraft-ui-egui mixing_plan` → **15 passed**, incl. `a_turn_past_the_source_end_still_cuts_and_leaves_the_fit_to_smart_fit` |
| Not verified | the native UI. See [06_tasks](../06_tasks/CONTEXT.md) N1 for the exact scenario |

### B3 — Working tree is far ahead of `HEAD`, and load-bearing files are untracked

`HEAD` is `9f3094e` ("Task 011.3"). 61 tracked files are modified and 41 paths untracked, including
whole features: `dubforge/{mixing_plan,smart_fit,edit_foundation,resources,cloud_ui,evidence_ui}.rs`,
`project/src/dubbed_edit.rs`, `backend/forge/tools/{cloud_tts,vision_models,visual_evidence}.py`.
`FILMCRAFT-RULES.md` and `.agents/skills/**` are **untracked while `AGENTS.md` links them**: a fresh
clone cannot read the rules this repo mandates. Severity: medium. Evidence: `git status --porcelain`,
`git ls-files FILMCRAFT-RULES.md` (empty).

### B4 — Product docs describe a smaller, older app

[ARCHITECTURE.md](../../dubforge/ARCHITECTURE.md) says the binary is `target/debug/filmcraft.exe` and
lists `dubforge/{production,sequence,service}.rs` as the architecture;
[IMPLEMENTATION-STATUS.md](../../dubforge/IMPLEMENTATION-STATUS.md) predates Mixing Plan, Smart Fit,
Voice Studio, cloud TTS and the resource monitor. Both are now **history**, superseded by
[03_architecture](../03_architecture/CONTEXT.md) and the `map/`. Severity: medium — an agent citing
them will look for files that are not the whole truth.

### B5 — The running app locks the published binary

`cargo build -p filmcraft` writes `target/debug/filmcraft.exe`; copying it over
`target/debug/DubCraft.exe` fails with `Permission denied` while the owner's session runs that file.
Workaround on Windows: `mv DubCraft.exe DubCraft.old-<hhmm>.exe` (renaming a running image is
allowed), then copy. Severity: low, operational. Recorded because it costs an hour if unknown.

### B6 — WITHDRAWN 2026-12-08: `TL-01` reuse **is** implemented (false positive)

The 2026-12-07 audit reported `TL-01` as unimplemented because `dubforge.rs` never calls
`panels::monitor` / `panels::timeline` and because `production::empty_monitor` looked like the
studio's monitor. Both inferences were wrong:

- Panels are rendered by kind, not by module call from the studio. `panels.rs:145` maps
  `PanelKind::Program → monitor::show` and `:147` maps `PanelKind::Timeline → timeline::show`
  ([panels.rs:145](../../../crates/ui-egui/src/panels.rs#L145)). `production::draw` intercepts only
  `DialogueStrip`, `SpeakerMap`, `Production` and `DubDialogue`
  ([production.rs:128-155](../../../crates/ui-egui/src/dubforge/production.rs#L128)), so **Program
  and Timeline fall through to the shared renderer** — the studio uses the real FilmCraft monitor
  and the real timeline.
- `empty_monitor` has **zero callers** (`grep -rn empty_monitor` → definition only). It is dead code
  for an empty-import state, not the live monitor.
- The studio's own panel is `PanelKind::DialogueStrip`, labelled "Review Timeline"
  ([dock.rs:115](../../../crates/ui-egui/src/dock.rs#L115)); the shared panel supplies its frame and
  behavior, the studio supplies its lanes. That is the reuse `TL-01` asks for.

Lesson recorded because it generalised: **a placeholder function does not prove the active UI is
broken**, and "module X is never called" only means something once the dispatch mechanism is checked.
`TL-01` is now IMPLEMENTED (static inspection); native behavior is still unverified.

### B7 — Documentation identity drift (closed by this task)

Every current-facing document named the product **DubForge Studio** while the owner-approved name is
**DubCraft Studio** (`PV-01`, `§17 v1.3`). Closed on 2026-12-07 by rewriting `AGENTS.md`,
`docs/context/**` and `map/**` to the approved name; historical reports, legacy paths, crate names,
`DubForge` runtime identifiers and the `docs/dubforge/` folder are kept unchanged on purpose.

### B8 — The Master Goal was missing from the tree (closed)

`AGENTS.md` pointed at `docs/dubforge/DUBFORGE-MASTER-GOAL.md`, which did not exist; earlier reports
(`task-0160`, `task-0161`) recorded the same absence. Closed 2026-12-07: the owner supplied v1.3 and
it is installed verbatim (75 357 B, sha256 `da4f82c5…ce53`, 120 requirement IDs verified).

### B10 — `work/preview/source.mp4` is read but nothing writes it (low)

`prepare_api.py:439` serves the project's source video from `work/preview/source.mp4` when that file
exists, preferring it over `project.json.source.video_path`. No writer for that path exists in
`backend/` or `crates/` (2026-12-08 grep), so the branch is dead: every request falls back to the
original. Harmless today; becomes a real inconsistency the moment a proxy generator is added without
invalidating it on source change. Detail: [11_storage](../11_storage/CONTEXT.md).

### B11 — per-sequence Mixing Plan snapshots are never pruned (low)

[`mixing_plan.rs:197`](../../../crates/ui-egui/src/dubforge/mixing_plan.rs#L197) writes
`mixing-plan-<sequence-id>.json` beside `mixing_plan.json` and nothing ever removes the older files;
the sample project holds `mixing-plan-5794.json` and `mixing-plan-6163.json` from sequences it no
longer opens. ~62 KB per abandoned sequence — cosmetic growth in the project root, not a
correctness defect, but it means the project folder is not self-pruning.

### B12 — an orphaned backend locks the app out (critical, reproduced natively)

A launch on 2026-12-09 showed only *"Local Python backend did not start"*: `data/backend.log` held
`PermissionError: [Errno 13]` at [`backend.py:107`](../../../scripts/backend.py#L107) because an
**orphaned backend** (PID 12624, parent 30096 already gone, listening on 55237) still held
`data/backend.lock`. Chain: [`backend.py:105-112`](../../../scripts/backend.py#L105) takes an exclusive
`LK_NBLCK` and a stale holder is indistinguishable from a live one; the parent-death watch
[`backend.py:118-131`](../../../scripts/backend.py#L118) relies on
[`job_control.liveness`](../../../backend/forge/job_control.py#L25), whose `_process_gone` ends with
`except Exception: return False`, so it answers `unverified` — never `dead` — and the service keeps
the lock forever. [`service.rs:85-96`](../../../crates/ui-egui/src/dubforge/service.rs#L85) has no
adoption, retry or stale-lock recovery, so every later launch fails the same way. Recovery is manual.
Full evidence and the two-file fix: [qa-audit-2026-12-09](../06_tasks/qa-audit-2026-12-09.md#e1--confirmed-bug-blocking-an-orphaned-backend-locks-the-app-out-native--log).

### B13 — Evidence ZIP frames cover only planned blocks (high)

[`visual_evidence.py:250-251`](../../../backend/forge/tools/visual_evidence.py#L250) bounds the FFmpeg
`select` expression to each block's `[start, end)` and `:428` loops over the plan's blocks, so gaps
between blocks and unplanned regions get **zero** frames. The owner's requirement is full source
duration × selected interval; today's coverage is block coverage (and unrelated to analysis status —
a pending block still gets frames). [B4 in the audit](../06_tasks/qa-audit-2026-12-09.md#b4--zip-frame-coverage--confirmed-bug-static).

### B14 — the studio top bar overpaints below ~1150 px (high, reproduced natively)

The bar is one non-wrapping row of fixed-size widgets —
[`dubforge.rs:912-916`](../../../crates/ui-egui/src/dubforge.rs#L912) `horizontal_centered` over
`add_sized([144., 28.])` (`:957`), `min_size(62., 29.)` per page (`:990`) and `70.` for Export (`:1012`)
— while the document title is painted separately into a "gap" computed from the row's own end
([`header.rs:149-168`](../../../crates/ui-egui/src/header.rs#L149)) and the PREPARE badge sits at a fixed
pitch that ignores the monitor offset ([`header.rs:209`](../../../crates/ui-egui/src/header.rs#L209)).
At 1084 px "Untitled" lands on "Prepare" and "Script & Dub" on the badge; at 904 px every page label is
overprinted. Screenshots:
`qa/audit-2026-12-09-native/03-topbar-1084x661-overlap.png`,
`…/04-topbar-904x601-overlap.png`.

### B15 — the UI still paints "DubForge Studio" (medium)

Home brand [`dubforge.rs:925`](../../../crates/ui-egui/src/dubforge.rs#L925) and the About/Help/Updates
windows ([`menus.rs:157`](../../../crates/ui-egui/src/menus.rs#L157),
[`dialogs.rs:41`](../../../crates/ui-egui/src/panels/dialogs.rs#L41),
[`keyboard.rs:136-137`](../../../crates/ui-egui/src/panels/keyboard.rs#L136),
[`updates_ui.rs:149`](../../../crates/ui-egui/src/updates_ui.rs#L149)) still use the old product name,
while the window title is already "DubCraft Studio" (`main.rs:287`). The data folder
`service.rs:36` **must keep** its old name. Same class, lower priority: six user-facing "FilmCraft"
strings listed in [A1](../06_tasks/qa-audit-2026-12-09.md#a1--home-still-says-dubforge-studio--confirmed-bug-native--static).

### B16 — the CPU/GPU/VRAM strip reports used-only VRAM and never clips (medium)

[`resources.rs:106`](../../../crates/ui-egui/src/dubforge/resources.rs#L106) renders VRAM as
`"{:.1}G"` from `used_mib` with no total, although the fuller panel shows the pair (`:140`); the three
`painter.text` calls draw into fixed `[50, 50, width-100]` columns with no clip rect, and the strip
collapses to an icon below 390 px ([`dubforge.rs:1087`](../../../crates/ui-egui/src/dubforge.rs#L1087)).
With the backend down every reading is `—` with no stated reason (B12 made that visible natively).

### B17 — `<machine-local-model-root>` is hardcoded as a model root (medium)

[`vision_models.py:61`](../../../backend/forge/tools/vision_models.py#L61)
`roots.append(Path("<machine-local-model-root>"))` — an owner-specific absolute path inside the search list, so on any
other PC the scan looks at a directory that does not exist. Line `:59` already adds the configured
`model_storage()`. Delete line 61.

### B18 — Home bypasses the theme tokens (low, design debt)

[`dubforge.rs:1385-1394`](../../../crates/ui-egui/src/dubforge.rs#L1385) defines a private
`HOME_HEADER/HOME_CARD/HOME_LINE/HOME_TEXT/HOME_DIM/HOME_BLUE/HOME_GREEN/HOME_AMBER` palette, and the bar
switches on `if app.studio.home { HOME_HEADER } else { app.tokens.header_bg }` (`:899-911`). Nothing on
Home follows `Tokens`, so an appearance change cannot reach it. Colours were compared and do **not**
contradict the editor theme today (dark-only); the fix is to point the constants at `app.tokens` without
touching any size or spacing.

### B9 — Upstream FilmCraft instructions inject into `docs/`

[docs/AGENTS.md](../../AGENTS.md) is **upstream FilmCraft's** agent guide. Harnesses that apply
directory-scoped instructions therefore load FilmCraft MCP/CLI/Definition-of-Done rules the moment an
agent touches anything under `docs/` — including this memory. It is legitimate content for upstream
FilmCraft work and must not be deleted; the trap is mistaking it for DubCraft rules. Mitigation:
every agent-facing file that links into `docs/` states the collision explicitly
([03_architecture](../03_architecture/CONTEXT.md), `map/AGENTS.md`).

## Unverified questions (settle before you "fix" them)

### Q1 — Do the 78 receipts on a fresh Edit sequence really place every clip?

`sync_edit_takes` skips a line with a tombstone comment "a deleted Edit clip is not a missing take":
`[] if state.placed_dialogue.contains(line) => {}`
([sequence.rs:522](../../../crates/ui-egui/src/dubforge/sequence.rs#L522)). Against that,
`edit_foundation::init` rebuilds `placed_dialogue` from the clips actually present in the sequence
([edit_foundation.rs:24](../../../crates/ui-egui/src/dubforge/edit_foundation.rs#L24)), so a brand-new
sequence starts empty. The owner's project reports `placed_dialogue: 78, cuts: 0`. **Both readings fit
the data.** Settle by opening a fresh Edit sequence and counting placed dialogue clips
(`ui.elements` / `sequence.inspect`), never by reading a screenshot of the last 12 s.

### Q2 — Does an unready workflow clear the review lanes?

`dubforge.rs:852` calls `sequence::sync_raw_review(&mut app.session, &u.slug, take_rows)` where
`take_rows` is `&[]` unless the workflow is ready; `sync_raw_review` removes lanes it was not given.
Whether that deletes a human's review lanes on an un-ready project is **unknown** — settle with one
run on a partially generated project.

## Not bugs, known limitations

- AI Visual model inference has no recorded end-to-end run since Task 010.
- `data/` (19.6 GB), `qa/` (2.7 GB), `runtimes/` (7.5 GB) and `models/` (954 MB) are gitignored by
  design; they are not repository content and must not be "cleaned" without the owner.
- The untracked `DubCraft.old-0800.exe` (88 MB) is a deliberate rollback artifact, not litter; see
  [09_cleanup](../09_cleanup/CONTEXT.md).
