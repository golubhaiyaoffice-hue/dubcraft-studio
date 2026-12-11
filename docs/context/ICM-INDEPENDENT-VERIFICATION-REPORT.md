---
type: report
scope: icm audit
task: independent reconstruction audit
date: 2026-12-07
branch: studio
head: 9f3094eb03ad3ea508ec76720896f1663d892178
verdict: PARTIAL
---

# Independent ICM Reconstruction Audit — DubCraft Studio

Second, independent audit of the ICM context reconstruction in this repository. Performed without
trusting the previous reconstruction's own claims, link checks or Walk Test. Every statement below
was re-derived from the repository; where this report and an earlier report disagree, this one is the
newer evidence and names what it replaced.

## 1 — Scope, authority and method

**Authority order used:** owner task prompt → owner-supplied Master Goal v1.3 (2026-12-07) → running
code and tests → `docs/context/` (dated interpretation) → `docs/dubforge/*.md` task reports (history).

**In scope:** install the restored Master Goal; audit the reconstruction for accuracy, completeness,
harness independence and honesty of status; repair documentation defects; validate links, source
paths and claims; run a cold Walk Test; reconcile priorities with the Master Goal; re-audit cleanup
candidates; consolidate the DubCraft Studio identity.

**Out of scope, and not done:** any production source change, feature work (`AV-08` continuity, VSR
integration), refactor, build-config change, model download, project-data change, destructive
cleanup, `cargo clean`, any git commit/push/reset/checkout/stash, and building or launching the app.

**Method:** read the Master Goal and extracted its ID set mechanically; read the ICM skill's
invariants and System-map reference; inventoried the repository (crates, apps, backend, scripts,
workflow files, disk); then checked the reconstruction's load-bearing claims against source with
`grep`/`sed` on exact paths and line numbers. Nothing was accepted on the strength of an earlier
report, including earlier reports written by the same assistant.

## 2 — What was verified, and what could not be

| Question | Answer | Evidence |
| --- | --- | --- |
| Does the Master Goal exist, complete and canonical? | **Yes, now.** Installed verbatim today | 75 357 B, sha256 `da4f82c5…ce53`, source and copy hashes identical |
| Are the requirement IDs intact? | **Yes — 120 defined, 120 referenced, zero orphan or duplicate IDs** | mechanical extraction over the whole document |
| Did the audit modify production source? | **No.** 82 of 84 baseline source files byte-identical; the 2 differences are documentation | `_meta/baseline-2026-12-07.txt` re-hashed |
| Are all links valid? | **Yes** — `docs/context` 118 links, `map` 209 links, 0 broken | `_tools/links.py`, both trees |
| Was any native UI behavior observed? | **No.** No build, no launch, no control-channel call | none executed |
| Was any model inference run? | **No** | none executed |
| Is anything owner-accepted? | **Nothing after 2026-12-01.** The last acceptance record is the Master Goal `§18` column | `§18`, [02_status](02_status/CONTEXT.md) |

The line that must not blur: this audit verified **documents against code**. It did not verify
**code against reality**. Every runtime claim in the reconstruction stays exactly as unverified as it
was, and [02_status](02_status/CONTEXT.md) now says so in one table.

## 3 — Low-level inventory (what actually exists)

- **Rust workspace:** 47 crate directories plus `apps/` and `xtask/`; **475 297 lines** of `.rs`
  across them. Largest: `ui-egui` 80 590, `engine` 69 999, `render` 26 066, `project` 12 166,
  `edit` 5 164, `time` 1 102; `apps/filmcraft` 6 423. Edition 2024, rust-version 1.95, version
  0.20.1.
- **Studio UI:** `crates/ui-egui/src/dubforge/` — 23 modules. Sizes: `workflow_ui.rs` 73 584,
  `production.rs` 71 861, `voice_studio.rs` 66 111, `mixing_plan.rs` 56 570, `visual_ui.rs` 44 643,
  `sequence.rs` 43 110, `prepare.rs` 40 619, `casting.rs` 29 455, `cloud_ui.rs` 21 213,
  `utilities.rs` 20 059, `smart_fit.rs` 19 651, `edit_foundation.rs` 18 398, plus 10 smaller ones
  and two subfolders (`casting/`, `visual_ui/`).
- **Shared editor UI (reused FilmCraft):** `panels/` (timeline 65 KB, monitor 70 KB, export_mode,
  ~30 files), `dock.rs` 46 KB, `dock_ui.rs` 39 KB, `control.rs` 47 KB (the automation channel),
  `scrub.rs`, `shuttle.rs`, `play_ahead.rs`, `source_playback.rs`, `app.rs`, `state.rs`, `header.rs`.
- **Python service:** `backend/forge/` — 24 modules, 2.9 MB, **30 tools**; 11 test files plus the
  OpenAPI snapshot gate. Largest: `prepare_api.py` 44 527, `production_api.py` 37 012, `voice_studio.py`
  29 042, `system_api.py` 26 213, `model_runtime.py` 25 633, `model_registry.py` 24 657.
- **Infrastructure:** 8 GitHub workflow files (`ci.yml`, `release.yml`, `packaging-lint.yml`, …),
  `xtask/` (4 modules), `packaging/` (windows, linux, macos, freebsd, web), `scripts/`.
- **Docs:** 27 files in `docs/dubforge/`; reconstruction adds 11 `CONTEXT.md` sections, 1 report,
  1 baseline, and `map/` with 16 cards + 3 process cards.
- **Gitignored data on disk:** `data/` 19 667 MB, `qa/` 2 693 MB, `runtimes/` 7 520 MB, `models/`
  954 MB, `target/` 22 175 MB, `docs/dubforge/screenshots` 428 MB.

## 4 — What the previous reconstruction got right

Recorded deliberately, because "independent audit" is not "assume everything is wrong".

- The **folder architecture** is a correct ICM System map: `map/AGENTS.md` (L0 catalog) → cluster
  `CONTEXT.md` → cards, with `_meta/schema.md`, `_templates/`, `_tools/`, plus `processes/` and
  `effects/`. Nothing was placed inside `src/`, and the map never became a second specification.
- The **walk-test shape** was right: `docs/context/CONTEXT.md` defines a walk, a status vocabulary
  and format rules, and `docs/context/AGENTS.md` is a routing catalog, not a content dump.
- **Most citations were exact.** Spot checks of `PAGES` at `dubforge.rs:29`, `switch` :612,
  `switch_to` :654, `studio.utility.{label}` :1064, `workflow_ui.rs` handoff :1027,
  `production.rs` `studio.edit.cut.apply` :1142 and `:1205`, `mixing_plan.rs` `compute` :466 /
  `allocate` :357 / `apply` :779, `smart_fit.rs` `calculate` :117, `sequence.rs` tombstone skip :522,
  `edit_foundation.rs` `init` :24 — all landed on the named symbol.
- Two claims that a less careful audit would have "corrected" are in fact **right**: the nav strip
  really does call `switch(app, page)` (`dubforge.rs:992`), and `sync_raw_review` moved into the
  event poller with real rows (`dubforge.rs:852`).
- **Honesty held** where it mattered most: no fabricated test result, no invented owner acceptance.

## 5 — Requirement traceability

New this audit: [10_requirements](10_requirements/CONTEXT.md) is the single home for the status
vocabulary and for the requirement→code map. It groups the 120 IDs by Master Goal section, names the
owning map card and the primary citation for each group, and lists the five places where an approved
requirement and the code disagree. It does **not** copy requirement text.

| Section | IDs | Owner | Status as audited |
| --- | --- | --- | --- |
| PV | 6 | product definition | REQUIRED |
| UX | 9 | studio-shell, editor-infra | REQUIRED; per-screen conformity UNVERIFIED |
| AR | 8 | 03_architecture | REQUIRED; `AR-05`/`AR-08` hold by construction |
| HG | 7 | home-utilities **(new card)** | IMPLEMENTED, no acceptance |
| WF | 7 | pipeline | IMPLEMENTED; `WF-05` gating UNVERIFIED |
| TL | 6 | editor-infra **(new card)** | **PARTIAL — B6** |
| PR | 11 | prepare | IMPLEMENTED, AGENT-REPORTED TESTED |
| CA | 10 | casting | IMPLEMENTED, AGENT-REPORTED TESTED |
| AV | 13 | ai-visual | IMPLEMENTED; inference UNVERIFIED since Task 010 |
| SD | 9 | script-dub | IMPLEMENTED, AGENT-REPORTED TESTED |
| ED | 5 | mixing-plan, smart-fit, export-render | IMPLEMENTED; **no owner acceptance** |
| ML | 6 | home-utilities + backend | IMPLEMENTED; lifecycle UNVERIFIED |
| VS | 5 | script-dub (Voice Studio) | IMPLEMENTED MVP; no acceptance |
| TS | 3 | — none, no code | **DEFERRED / ghost** |
| ID | 4 | 09_cleanup, packaging | PLANNED; release BLOCKED |
| QA | 11 | 07_testing, 06_tasks | in force |

Consequence: an agent can now answer "which requirement does this code serve, and is it done?"
without reading a 75 KB document, and without the answer depending on which harness it runs in.

## 6 — Reconstruction quality: `docs/context/`

**Correct and kept:** the section split (product, status, architecture, decisions, bugs, tasks,
testing, history, cleanup), the "one home per fact" discipline, `path:line` citations, and the
`_tools/links.py` gate before finishing.

**Defects found and repaired:**

1. **`01_product` did not state the product's real identity or point at an existing goal.** It now
   states DubCraft Studio (formerly DubForge Studio), the canonical-goal path, the goal's version and
   ID count, the authority order, the two workflows and the acceptance rule.
2. **`02_status` was too generous.** It did not distinguish "implemented" from "owner-accepted", and
   did not record that no acceptance exists after 2026-12-01. It now does, per workspace, with a
   verification ledger that lists what actually ran and what did not.
3. **`05_bugs` still carried "Master Goal missing" as an open bug** and lacked the two structural
   findings of this audit. Rewritten: B2 closed (B8), identity drift closed (B7), **B6 (TL reuse
   not implemented)**, **B9 (upstream `docs/AGENTS.md` injects into `docs/`)** added; B1, B3, B4, B5
   kept with their evidence; Q1 and Q2 kept and sharpened.
4. **The status vocabulary had two homes.** `docs/context/CONTEXT.md` defined one set, the task
   defines another. Now one home (`10_requirements`) with a short anti-trap table in `CONTEXT.md`.
5. **`06_tasks` claimed the Master Goal was a stub** — true when written, false after today. The
   entry is struck through and marked superseded rather than deleted, and a new handoff entry
   records this audit.
6. **Six broken relative links** introduced by the new sections (`01_product` → `02_status`,
   `04_decisions`; `02_status` → `05_bugs`) were caught by `links.py` and fixed. Both trees are now
   0 broken.

## 7 — Reconstruction quality: `map/`

**The structural problem was not style — it was coverage.** The map described the studio's five
pipeline screens plus utilities, and stopped. It had no card for whole requirement families, and
three cluster contracts had an **empty `## Cards` section**, so the catalog routed to clusters that
did not list their own members.

**Cards added (all seven required sections, universe marked, citations on every claim):**

| Card | Universe | Owns | Why it was missing and matters |
| --- | --- | --- | --- |
| [home-utilities](../../map/objects/studio/home-utilities.md) | live | Home, Projects, Models, Voice Library, Settings, Jobs (`HG-01…07`, `ML-01…05`) | The overlay layer is where model install and job control live; an agent editing it had no card at all |
| [editor-infra](../../map/objects/platform/editor-infra.md) | live | timeline, monitor, docks, scrubbing, header, control channel (`TL-01…06`, `UX-05`) | The largest code surface the map ignored — and where the `TL-01` gap hides |
| [export-render](../../map/objects/platform/export-render.md) | live | render, encoders, export queue, determinism (`ED-05`, `AR-08`) | Without it, "export" looked like a DubCraft feature; it is FilmCraft's pipeline |
| [backend/api-and-runtime](../../map/objects/backend/api-and-runtime.md) | live | HTTP routes, jobs, model registry/runtime, capability gating (`AR-03`, `AR-04`, `ML-*`) | The backend cluster had a contract but no card |

**Repairs to existing material:** the three empty `## Cards` sections are filled with their members;
`_meta/schema.md` now states the skill's actual card schema (`Is / Why this shape / Shape /
Connected to / If you change this (Hits, Does not hit) / Surfaces / See`) and the `universe` rule;
all nine pre-existing studio cards gained the **Surfaces**, **See** and **does not hit** sections
they lacked — the "does not hit" line being the one that stops an agent from "fixing" fitting logic
inside the cutting module; `effects/CONTEXT.md` gained three first-order rows (overlay ids,
`panels/`+`control.rs`, the sequence handed to export); `map/AGENTS.md` was rebuilt as a
requirement-indexed "start here" table plus an explicit name-collision table.

## 8 — Accuracy audit: claims checked against code

| Claim in the previous reconstruction | Verdict | Evidence |
| --- | --- | --- |
| Studio screens are `PAGES = ["Prepare","Casting","AI Visual","Script & Dub","Edit"]` | **Correct** | [dubforge.rs:29](../../crates/ui-egui/src/dubforge.rs#L29) |
| Nanopage switching goes through `switch()` | **Correct** | [dubforge.rs:612](../../crates/ui-egui/src/dubforge.rs#L612), called at :992 |
| `sync_raw_review` is fed from the event poller, real rows when ready | **Correct** | [dubforge.rs:852](../../crates/ui-egui/src/dubforge.rs#L852) |
| Edit placement skips lines recorded as placed | **Correct** | [sequence.rs:522](../../crates/ui-egui/src/dubforge/sequence.rs#L522) |
| `edit_foundation::init` rebuilds placement from clips actually present, so the 78 receipts may be right | **Correct, and it weakens the earlier bug claim** | [edit_foundation.rs:24](../../crates/ui-egui/src/dubforge/edit_foundation.rs#L24); kept as Q1, not as a bug |
| Mixing Plan cuts only, never fits (decision D7) | **Correct** | `allocate()` at [mixing_plan.rs:357](../../crates/ui-egui/src/dubforge/mixing_plan.rs#L357) |
| B1 has a real root cause and a real fix | **Correct** | `compute()` :466, `.min(length)` clamp; 15/15 unit tests |
| "The studio reuses the FilmCraft monitor and review timeline" (`TL-01`) | **WRONG — partial at best** | shared *header* only ([dubforge.rs:1089](../../crates/ui-egui/src/dubforge.rs#L1089)); monitor is `production::empty_monitor` ([production.rs:108](../../crates/ui-egui/src/dubforge/production.rs#L108)); `dubforge.rs` calls `panels::` once, for the file dialog (:2327) → **B6** |
| The studio has its own review/edit timeline | **Correct, and stated as expected reuse** | drawing lives in `dubforge/{sequence,production}.rs` |
| Transcription Studio exists or is “later refinement” | **Does not exist anywhere** | `grep -rli "transcription studio"` → 0 hits; Home card reads "In development" ([dubforge.rs:1878](../../crates/ui-egui/src/dubforge.rs#L1878)); `§14` DEFERS it → ghost |
| Edit is implemented | **Correct, and stronger than the goal's `§18` says** | `mixing_plan.rs`, `smart_fit.rs`, `edit_foundation.rs`, `sequence.rs`, all in the working tree |
| Edit is finished | **WRONG — no owner acceptance exists** | `§18`: "DEFERRED … Not accepted"; nothing supersedes it |
| Every requirement in the Master Goal is traceable | **Was not; is now** | [10_requirements](10_requirements/CONTEXT.md) |

Two of my own earlier readings were corrected during this audit and are recorded so the next agent
does not re-derive them: the ID set is **complete** (I had briefly suspected `AR-07`/`UX-08`/`HG-07`
were referenced but undefined — they are defined; the earlier extraction was truncated, not the
document), and Q1's "78 receipts" is **not** evidence of a bug.

## 9 — Missing coverage closed, and one gap left open on purpose

Closed today: the `HG`/`ML` overlay layer, the `TL` editor infrastructure, the export/render
pipeline, the backend route/job/runtime surface, and a requirement-indexed catalog. Also now
explicit: **TS has no code**, so `TS-01…03` is a ghost, not a hidden module.

Left open deliberately — **`TL-01` monitor/timeline reuse is not implemented.** This audit records
it (B6) and does not fix it: it is UI work, it is not documentation, and the owner has not
authorized feature work in this task. The requirement was not renegotiated to match the code; the
code was recorded as not meeting the requirement.

## 10 — Harness compatibility

The delivered system depends on **no harness and no vendor skill**:

- Root `AGENTS.md` is the only entry point (~70 lines). `CLAUDE.md` is an 11-byte `@AGENTS.md`
  pointer, so Claude Code gets the same file, not a copy. Codex, OpenCode, DeepSeek Harness, Cursor
  and Gemini CLI read `AGENTS.md` natively.
- Everything the system requires is plain Markdown + YAML frontmatter, relative links, and stdlib
  Python (`links.py`, `index.py`). No MCP server, no plugin, no model call, no network.
- The ICM skill is vendored under `.agents/skills/icm-architect/` with its MIT licence, so the method
  is reproducible without fetching it — but nothing in the build or the memory depends on the skill.
- Two harness hazards are now written down instead of discovered: `docs/AGENTS.md` is **upstream
  FilmCraft's** guide and is injected as scoped instructions whenever an agent reads under `docs/`
  (B9), and `CLAUDE.md` must stay a pointer or the two memories will drift.

## 11 — Fresh-context Walk Test

Run by a separate agent (`walk-test`/`agent-1`) with **no access to this conversation**, starting
only from the root `AGENTS.md`, and forbidden to modify anything. Ten questions covering identity,
acceptance status, change impact, ownership boundaries, a requirement gap, an absent feature, the
verification command, cleanup protocol, the upstream-docs trap and the handoff contract.

**Result: PASSED — 10 of 10 questions answered, 2–3 hops each, 23 files touched, 0 broken links
followed.** It was not a formality: the walk found five real inconsistencies the audit had missed,
all of which are now fixed and re-verified.

| # | Walk question | Outcome |
| --- | --- | --- |
| 1 | Product name, authoritative document, ID count | Correct: DubCraft Studio, v1.3, **120 IDs, recounted independently by the tester** |
| 2 | Is Edit finished | Correct and appropriately harsh: IMPLEMENTED, unit-tested only, **not owner-accepted**; named the N1 scenario as the missing evidence |
| 3 | What breaks if `Final Segments` changes | Correct, including the seconds→ticks boundary as a second break |
| 4 | Where cutting lives, and what must not hold fitting logic | Correct: `mixing_plan.rs`; D7 forbids fitting there, `smart_fit.rs` owns it |
| 5 | Same monitor as the editor? | Correct: **No** — placeholder `empty_monitor`, one `panels::` reference, B6 |
| 6 | Transcription Studio? | Correct: ghost, 0 code hits, `PV-03` still promises it |
| 7 | Verification command and its last result | Correct: `cargo test -p filmcraft-ui-egui mixing_plan` → 15 passed, and it refused to treat `cargo xtask ci` as evidence |
| 8 | Before deleting; who approves | Correct: candidates only, explicit owner approval, no `cargo clean` |
| 9 | Is `docs/AGENTS.md` ours? | Correct: upstream FilmCraft's, injected under `docs/` |
| 10 | Where work is recorded and what it must contain | Correct: `06_tasks` handoff, what changed / what ran / unverified / do not repeat |

**What the walk found that this audit had missed** — all five repaired afterwards, and the repairs
re-validated:

1. `09_cleanup` still listed the Master Goal as "1 stub … KEEP stub until restored (B2)" while
   `05_bugs` B8 and the disk said otherwise → row rewritten to the restored file.
2. The queue's N4 said "99 modified + 38 untracked"; `B3` and `09_cleanup` said "61 + 41". Arbitrated
   with a read-only `git status --porcelain`: **61 modified, 41 untracked** → N4 corrected.
3. `mixing-plan.md` attributed `read_inputs` callers to `production.rs`/`sequence.rs`. In code
   `read_inputs` is called by `apply` (`:798`) and `smart_fit.rs:124`, while `apply` is called by
   `production.rs:1144` and `sequence.rs:439` → card corrected with exact lines.
4. `editor-infra.md` declared `status: verified` in frontmatter while its body said `TL-01` is
   unmet → summary now states the infra is verified and the **reuse is not**.
5. `PV-03` names three entry points including Transcription Studio while `§14` defers `TS-*` →
   the disagreement is now recorded in `10_requirements` instead of implied.

The walker also made one structural criticism worth acting on: the entry file's first link was the
largest file in the repository. `AGENTS.md` now routes through the requirement index first and says
"never the whole 75 KB file"; only the cited section is loaded.

**Not proven by this walk:** that every link in the graph is intact (it followed only the links its
questions needed) and that the files load in another harness. Both are covered by §10 and by
`links.py` (138 + 210 links, 0 broken).

## 12 — Identity and naming consolidation

- Product name is **DubCraft Studio** everywhere an agent or owner reads today: root `AGENTS.md`,
  `docs/context/**`, `map/**`, this report.
- Deliberately unchanged: `docs/dubforge/` and `DUBFORGE-MASTER-GOAL.md` (the Master Goal's own
  canonical path, `§17 v1.3`), crate and package names (`filmcraft-ui-egui`), module folders
  (`dubforge/`), the published binary name `DubCraft.exe`, environment variables, control-protocol
  methods, and every historical report. **No source, path, executable or runtime identifier was
  renamed** — the Master Goal forbids it, and a documentation task has no business doing it.
- Historical names remain where they are evidence: `docs/dubforge/task-*.md` and
  `08_history` rows keep their original spelling.

## 13 — Cleanup re-verification

Nothing was deleted, archived, moved or renamed. The candidates in
[09_cleanup](09_cleanup/CONTEXT.md) were re-measured and re-classified rather than acted on:

| Candidate | Measurement | Reclassification |
| --- | --- | --- |
| `target/` 22 175 MB (debug builds) | unchanged | safe to reclaim **only** with owner approval; rebuilding costs ~1 min per crate and a full build much more |
| `docs/dubforge/screenshots/` 428 MB | 16 tracked PNGs = 6.1 MB; `task-011-3-native` 261 MB, `task-014-2-native` 48 MB, `task-013-3-native` 30 MB untracked | **evidence, not litter** — these are the only native-UI witnesses that exist; keep |
| `data/` 19 667 MB, `qa/` 2 693 MB, `models/` 954 MB, `runtimes/` 7 520 MB | unchanged | owner project data and re-downloadable weights; **never** touched by an agent |
| `target/debug/DubCraft.old-0800.exe` 88 MB | still present | deliberate rollback artifact; delete only after the owner's session stops holding `DubCraft.exe` |
| `baseline-build.log` 16 145 B | unchanged | keep as build evidence |
| `docs/dubforge/ARCHITECTURE.md`, `IMPLEMENTATION-STATUS.md` | superseded but unique | **keep** — B4: they are history; rewriting them would destroy evidence |

New cleanup candidates are documented, not executed. Destructive cleanup remains blocked on explicit
owner approval (`QA-11`).

## 14 — Corrections applied by this audit (complete list)

1. Installed the owner's Master Goal v1.3 verbatim → `docs/dubforge/DUBFORGE-MASTER-GOAL.md`
   (verified byte-identical, 120 IDs).
2. Rewrote root `AGENTS.md`: DubCraft identity, Master Goal now present with its ID families, a
   6-step routing table that ends at a check, the owner rules, layout, and the "nothing is done until
   a check ran" rule.
3. Rewrote `01_product` (identity, goal, authority order, workflows, acceptance).
4. Rewrote `02_status` (per-workspace status, verification ledger, deliberately-unverified list).
5. Rewrote `05_bugs` (B2/B7/B8 closed, B6/B9 added, Q1/Q2 sharpened).
6. New `10_requirements` (vocabulary + 120-ID traceability + five requirement↔code gaps).
7. Rewrote `docs/context/CONTEXT.md` (ten-section walk, one vocabulary home, the `docs/AGENTS.md`
   trap) and added the requirements row to `docs/context/AGENTS.md`.
8. Rebuilt `map/AGENTS.md` as a requirement-indexed catalog with a name-collision table.
9. Rewrote `map/_meta/schema.md` to the skill's real card schema + `universe`.
10. Added 4 cards; filled 3 empty `## Cards` sections; added `Surfaces`/`See`/`does not hit` to 9
    existing cards; added 3 rows to `effects/CONTEXT.md`.
11. Fixed 6 broken links; regenerated every `_index.md` in both trees.
12. Corrected the stale "Master Goal is a stub" handoff entry (struck through, not deleted) and
    appended this task's handoff + an `08_history` row.

13. **After** the walk test: rewrote the stale `09_cleanup` Master-Goal row; corrected the queue's
    working-tree counts (61/41, arbitrated with a read-only `git status`); fixed `mixing-plan.md`'s
    `read_inputs`/`apply` caller attribution; made `editor-infra.md` admit `TL-01` is unmet in its
    own summary; recorded the `PV-03` vs `§14` disagreement about Transcription Studio; and routed
    the entry file through the requirement index instead of the 75 KB goal.
14. Re-validated everything after those repairs: `docs/context` **138 links / 0 broken**, `map`
    **210 links / 0 broken**, all `_index.md` regenerated.

Not corrected, on purpose: `TL-01` (code work), `AV-08` (design OPEN), `TS` (DEFERRED), the
untracked-but-linked `FILMCRAFT-RULES.md` (B3 — a git decision, not a documentation one), and
`FILMCRAFT-RULES.md` carrying no deletion rule while `AGENTS.md` calls it "the rules" (a source-doc
question for the owner, now visible in [09_cleanup](09_cleanup/CONTEXT.md)).

## 15 — Priorities and the verdict

**Recommended order for the owner, derived from the Master Goal rather than from this audit:**

1. **N1** — TASK 016.2 native acceptance run on a disposable copy under `target/qa/` (unblocks
   Edit's first real evidence; still not acceptance).
2. **B3** — decide what to commit: 61 modified + 41 untracked paths include whole features, and
   `FILMCRAFT-RULES.md` is untracked while `AGENTS.md` requires it.
3. **`TL-01`** — a scoped UI task if the owner wants the shared monitor/timeline; the requirement
   stands as written until the owner changes it.
4. **`AV-08`** — the one approved-direction item whose design is still OPEN; needs an owner decision
   before any code.
5. **`ID-04`/`PV-05`** — public release stays BLOCKED until an independent Windows install is
   verified; nothing in this audit moves it.

**Verdict: PARTIAL.**

- The **documentation task is complete**: authoritative goal restored and verified, an independent
  walk test passed 10/10 from cold start (and its five findings were then fixed), identity
  consolidated, requirement traceability built, coverage gaps filled, links and citations validated,
  status claims made honest, no production source touched (82/84 baseline files byte-identical, the
  other two are documentation), and no unverified thing promoted to "done".
- It is **not PASS** for three concrete reasons, none of which documentation can fix: `TL-01`'s
  monitor/timeline reuse is not implemented (B6); no workspace has owner acceptance after
  2026-12-01; and this audit ran **no** native UI scenario and **no** model inference, so every
  runtime claim in the project remains UNVERIFIED. A PASS verdict would require observed behavior,
  not a better map of it.
- It is **not FAIL**: the reconstruction was neither fabricated nor useless — its structure,
  citations and honesty held up under independent checking, and the defects found were coverage and
  calibration errors, all repaired here within documentation scope.

## 16. Addendum, 2026-12-08 — one finding withdrawn, one area added

This report is a dated record and is not rewritten; corrections are appended.

**B6 is withdrawn.** §8's claim that the studio's monitor is a placeholder and that `TL-01` reuse is
absent was a false positive. Panels render by kind, not by module call from `dubforge.rs`:
`panels.rs:145` (`PanelKind::Program → monitor::show`) and `:147` (`PanelKind::Timeline →
timeline::show`) put the shared monitor and timeline in every workspace; `production::draw` intercepts
only `DialogueStrip`, `SpeakerMap`, `Production` and `DubDialogue`; and `production::empty_monitor`
has zero callers (dead code). The studio's own panel is `PanelKind::DialogueStrip`, "Review Timeline",
which reuses the shared panel and draws only its lanes. Recorded in
[05_bugs](05_bugs/CONTEXT.md) and [editor-infra](../../map/objects/platform/editor-infra.md).

**The verdict does not change.** `TL-01` was one of three stated non-PASS reasons; the other two
stand (no owner acceptance after 2026-12-01, no native UI run or inference), so the reconstruction is
still **PARTIAL**. What changes is the *shape* of the gap: less missing implementation, more
unverified behavior.

**New area covered.** [11_storage](11_storage/CONTEXT.md) now records the project folder's artifact
inventory, ownership classes, AutoSave/recovery contract and portability gaps, with
[project-storage](../../map/objects/studio/project-storage.md) as its map card. Two low-severity
defects are filed there: B10 (`work/preview/source.mp4` read but never written) and B11 (per-sequence
Mixing Plan snapshots never pruned). Custom project folders, project rename/delete and relocatable
projects are recorded as **missing features under `AR-08`**, not as bugs.
