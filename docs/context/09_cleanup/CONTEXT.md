---
type: section
scope: cleanup audit
updated: 2026-12-08
---

# 09 Cleanup audit — one archive done, nothing deleted

Owns: the per-candidate table for disk and git cleanup, what was archived and what is still only
proposed. **Nothing in this tree is ever deleted by an agent:** the 2026-12-08 pass moved files out of
the repository, byte for byte, and recorded every one. Does not own: the decisions themselves
([06_tasks handoff](../06_tasks/CONTEXT.md#handoff)).

Measured 2026-12-08 (`du -sm`, `git status --porcelain`, `git ls-files`, one reference scan over all
227 markdown files plus every `.py/.ps1/.rs/.toml/.json/.yaml` file). Supersedes the 2026-12-07 table:
the repository changed under it (working tree had grown to 65 modified, and `data/projects/` no longer
exists — see the reconciliation below).

## Archive — completed 2026-12-08

Destination: `D:/DubCraft-Archive-2026-12-08/` — outside the repository, with
`MANIFEST.csv` (one row per file: path, kind, bytes, sha256, reason), `MANIFEST.md` and `RESTORE.md`.

| Item | Files | Logical | State |
| --- | --- | --- | --- |
| Uncited per-task screenshot frames (`docs/dubforge/screenshots/task-*/`) | 55 | 251.5 MB | **ARCHIVED** — every frame any report cites stayed; only frames named nowhere moved |
| Whole capture folders named by nothing (`task-012-2/3/4`, `task-013-1`, `task-013-3-1`) | 13 | 47.1 MB | **ARCHIVED** |
| Unreferenced disposable QA project copies (`qa/`, 45 of 56 folders) | 7 197 | 2 331.4 MB | **ARCHIVED** |
| `target/debug/DubCraft.old-0800.exe` (2026-12-04 build) | 1 | 84.5 MB | **ARCHIVED** |
| `baseline-build.log` | 1 | 16 KB | **ARCHIVED** |
| `.pytest_cache/`, `backend/.pytest_cache/` | 10 | 2 KB | **ARCHIVED** |
| **total** | **7 277** | **2 714.6 MB** | |

Restore from the archive's own `RESTORE.md` (copy commands, no overwrite of newer files); the
`MANIFEST.csv` sha256 is the check. Nothing here is a repository link, by design: the archive lives
outside the tree. Selection rule: untracked or gitignored **and** named by no `.md`, code
or config file **and** in an allow-listed kind. Paths under `data/`, `models/`, `runtimes/`,
`crates/`, `apps/`, `scripts/`, `xtask/`, `packaging/`, `.git/`, `docs/context/`, `map/` were refused
by the mover.

Repository effect: `du -sm` **34 555 MB → 32 851 MB** (1 704 MB released; logical bytes exceed the
disk figure because the QA copies held sparse files). `qa/` 2 693 → 1 381 MB, screenshots 428 → 130 MB.

## Kept on purpose

| Item | Size | Why |
| --- | --- | --- |
| `qa/` — 11 folders kept (`acceptance`, `fit`, `native-pipeline`, `completion-baseline`, `prepare-audit`, `casting`, `ai-visual-task010-{real,2-real}`, `regeneration`, `voice-studio`, `script-dub-task011-real`) | 1 381 MB | archived **45** of 56 folders; these 11 stayed. The first eight are named by reports or by `scripts/` and `target/qa` harnesses (`qa/fit` is copied from in code). `regeneration`, `voice-studio` and `script-dub-task011-real` were held back only by the substring guard — the words appear in prose — so they are **proposed**, not obsolete-confirmed |
| `target/debug/DubCraft.pre-{narration-tail,libra-pace,fresh-import}.exe` | 259 MB | **today's** rollback points (12:39–12:55) around the Explanation import fixes; not obsolete |
| `target/debug/DubCraft.exe`, `filmcraft.exe`, `filmcraft-cli.exe`, `xtask.exe` | ~278 MB | current build and tools |
| `target/` build output | 22 857 MB | `cargo clean` is an owner decision and out of scope here |
| `data/` (19 MB), `models/` (954 MB), `runtimes/` (7 520 MB) | 8 493 MB | live user state and installed assets — never touched |
| `docs/` remainder, `map/`, `docs/context/` | 179 MB | ICM memory, reports, curated screenshots |
| `docs/dubforge/handover/`, `refinement-handover/`, `audit/01–10` | ~470 KB | historical evidence; [08_history](../08_history/CONTEXT.md) already marks them historical |

## Still only proposed (needs the owner)

1. `cargo clean` — frees up to ~22.9 GB, costs one debug rebuild. Not run, not requested.
2. The three `pre-*.exe` rollback points — safe to archive once the owner confirms the Explanation
   import fixes are settled.
3. `qa/{regeneration,voice-studio,script-dub-task011-real}` (408 MB) — referenced by no file, kept by
   the substring guard; archive if the owner agrees they are spent.
4. `docs/dubforge/handover/`, `refinement-handover/` — consolidate or mark historical; ~0 MB saved.

## Git hygiene

| Item | State 2026-12-08 | Action |
| --- | --- | --- |
| `.gitignore` | **corrected this pass**: `/docs/dubforge/screenshots/task-*/` added, with the licence reason in a comment; [screenshots/README.md](../../dubforge/screenshots/README.md) explains it to readers | committed as its own row |
| Tracked screenshots with unverified-licence footage | none — the 16 curated PNGs are openly licensed; the per-task folders are now ignored | none |
| `FILMCRAFT-RULES.md`, `.agents/skills/**` | **untracked** while root `AGENTS.md` mandates them | track (a fresh clone cannot read the rules) |
| `docs/context/`, `map/`, `docs/dubforge/DUBFORGE-MASTER-GOAL.md` | untracked | track — they are the memory and the canonical goal |
| 65 modified files under `crates/`, `backend/`, `apps/`, `scripts/` | uncommitted implementation work (incl. the Explanation import fixes) | commit in reviewable slices, never one lump |
| Docs holding absolute owner paths | 15 tracked + 4 untracked markdown files named the owner's drive; no secrets, no credentials | **RESOLVED 2026-12-08 (second pass)**: machine prefixes replaced with `<repo>`, `<legacy-workspace>`, `<models-root>`, `<upstream-0.20.1>`, `<baseline-worktree>`, `<local>/<name>`; only the archive location stays absolute on purpose |
| Tracked binaries/caches | none: largest tracked file is 1.5 MB (`docs/images/filmcraft-color.png`); no `*.exe`, `*.wav`, `*.mp4`, weights or caches are tracked | none |

## Totals

Released: **1.70 GB** (2.71 GB logical) with zero deletions. Remaining large wins are all owner
decisions: `target/` 22.9 GB, `qa/` remainder 1.4 GB, `runtimes/` 7.5 GB, `models/` 1.0 GB. The
GitHub release itself is unaffected by those — they are already ignored.

## Follow-up reconciliation — 2026-12-08 (second pass)

### `data/projects` — what is established

| Fact | Evidence |
| --- | --- |
| It held the owner's project `<qa-project>`, 19 648 MB, until the morning of 2026-12-08 | read-only listing recorded in [11_storage](../11_storage/CONTEXT.md) |
| **It does not exist today** — absent, not empty; the first pass's wording is corrected here | `ls data/projects` → no such file; `data/` holds only `backend.lock`, `backend.log`, `cloud-tts/`, `jobs.jsonl`, `prepare.toml`, `voice-studio/`, `voices/`; `du -sm data` = 19 MB |
| It disappeared **before** the cleanup pass (21:44–22:13) | `data/` directory mtime 2026-12-08 16:27, while every file inside keeps an earlier mtime (13:50, 12:34, Nov 24) |
| The cleanup did not touch it | manifest rows under `data/`, `models/`, `runtimes/`: **0**; no row contains `<qa-project>` |
| No configured relocation | `backend/forge/paths.py:31`: `projects_root()` = `FORGE_PROJECTS_ROOT` else `<repo>/data/projects`; the variable is unset here and `preferences.json`, `data/prepare.toml`, `data/jobs.jsonl` hold no projects root |
| Nothing on disk matches it | no `studio.fcproj` and no `<qa-project>` on `D:` or `E:` (depth ≤ 5/6, excluding this repo and the archive); `D:/DubForge-Projects` holds only an empty `.studio/` (62 MB); the volume's `$RECYCLE.BIN` holds August media, not this project |
| **The owner deleted them personally** | owner statement, 2026-12-09: the completed projects were deleted from `data/projects` by the owner, not by this repo, its cleanup or any agent action |

**Closed 2026-12-09 — by owner statement, not by further investigation.** With the row above, every
fact in the table is accounted for: the folder was removed deliberately, outside the app, before the
cleanup pass, and nothing here restored, moved or deleted it. The absence is **expected state**, not an
incident; `<qa-project>` is gone by the owner's own action and its 19 648 MB are not recoverable from this
repo — the archive never held them (0 manifest rows under `data/`). No cleanup-caused loss, no
relocation to find, nothing to restore. The discrepancy investigation that opened this section is
therefore finished.

The default root is in use again: a new project (`data/projects/<qa-project>`,
created 2026-12-09 10:04) appears in [11_storage](../11_storage/CONTEXT.md), so `projects_root()` at
`paths.py:31` points at a live folder today — it was simply unused on 2026-12-08.

### `qa/regeneration` — corrected

`qa/regeneration` was **retained**. `MANIFEST.csv` contains no `qa/regeneration/` row — the only
"regeneration" string in it is the screenshot
`docs/dubforge/screenshots/task-011-3-native/libra-regeneration-progress.png`. The first pass's
archived and retained lists described the same folder twice; this is the correction.

### Archive integrity

Full verification, not a sample: all **7 277** manifest rows re-read from the archive and re-hashed —
**7 277 match their recorded bytes and sha256, 0 mismatches, 0 missing.**

### Portable paths

Every markdown file naming the owner's drive was rewritten mechanically (prefix → placeholder,
remainder and technical claims unchanged): the five flagged documents, plus
`OPENCode-REFINEMENT-PROGRESS.md`, `UPSTREAM-SERVICE-ISOLATION.md`, `audit/01,04,05,06,09`,
`handover/05,06,CODEX-START-HERE`, `refinement-handover/START-HERE` (tracked) and
`task-0161-launch-fixes.md`, `audit/07,08,10`, `DUBFORGE-MASTER-GOAL.md` (untracked). The remaining
`D:\…\` forms are the authors' own ellipsis examples and name nobody.

### Licensing gap found in this pass

`NOTICE` covered the bundled fonts and the egui icon-font subset but not the four vendored agent
skills under `.agents/skills/` (all MIT, pinned in `.agents/skills/SOURCES.md`). A NOTICE entry was
added this pass; `karpathy-guidelines` ships no standalone upstream licence text, so the entry says
where its MIT terms are stated.
