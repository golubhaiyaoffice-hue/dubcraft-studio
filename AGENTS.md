# DubCraft Studio

Windows-native AI dubbing, video-explanation and voice-production studio built on an isolated
FilmCraft 0.20.1 fork (branch `studio`). This is the single entry point for every agent (Codex,
Claude Code, DeepSeek Harness, OpenCode, Cursor, Gemini CLI). `CLAUDE.md` points here. Never create
a second copy of this memory.

## Read the Master Goal before product decisions

[DUBFORGE-MASTER-GOAL.md](docs/dubforge/DUBFORGE-MASTER-GOAL.md) — v1.5, 2026-12-09, 120 requirement IDs
(`PV, UX, AR, HG, WF, TL, PR, CA, AV, SD, ED, ML, VS, TS, ID, QA`). The legacy file name and path
are retained on purpose; the product is **DubCraft Studio**. Load only the sections the task cites.

## Before you change anything

| Step | Read | Stop when |
| --- | --- | --- |
| 1. Orient | [product](docs/context/01_product/CONTEXT.md) then [status](docs/context/02_status/CONTEXT.md) | you know what ships and which claims are verified |
| 2. Scope | [requirements](docs/context/10_requirements/CONTEXT.md) first (it indexes all 120 IDs by area), then **only** the Master Goal section it names — never the whole 75 KB file | your requirement IDs, status and gaps are named |
| 3. Find the code | [map](map/AGENTS.md) then the object card | the card's Hits / does-not-hit covers your change |
| 4. Check breakage | [bugs](docs/context/05_bugs/CONTEXT.md) | your symptom is not an already-confirmed bug |
| 5. Verify | [testing](docs/context/07_testing/CONTEXT.md) | you have the exact command for your surface |
| 6. Hand off | [tasks](docs/context/06_tasks/CONTEXT.md#handoff) | your entry is appended with real results |

Load only what the step needs. Do not read all of `docs/` or all cards.

## Rules that outrank your plan (owner-approved)

- The Master Goal is authoritative. Reports never override it; the latest owner decision
  supersedes older text. Requirements are **REQUIRED / DEFERRED / OPEN / GUIDANCE**; a feature is
  only done when it is implemented, verified and **owner-accepted** — three separate facts.
- Work on the requested task and workspace only. Preserve the approved native Rust/egui UI, the
  FilmCraft project and undo architecture, existing backend integrations and completed behavior.
  No redesigns, speculative abstractions, unrelated cleanup or later-milestone work.
- Read [FILMCRAFT-RULES.md](FILMCRAFT-RULES.md) (safety, licensing, clean-room, layering,
  exact-time, command conventions) and use the matching skills in [.agents/skills](.agents/skills/SOURCES.md).
- Never rename, move or delete working source, crates, executables or runtime ids to improve
  documentation. Branding lives in docs only.
- Run fresh, focused verification proportional to the change; visual claims need the running native
  UI inspected. Report what ran, what failed and what stayed unverified. Never mark Edit complete
  from TTS alone, and never claim owner acceptance you did not receive.

## Layout

| Path | What |
| --- | --- |
| `crates/` | Rust workspace: `ui-egui` (studio screens + reused editor UI), `engine`, `project`, `edit`, `render`, `export`, codec crates |
| `apps/` | `filmcraft` (GUI, published as `target/debug/DubCraft.exe`), `filmcraft-cli`, `filmcraft-web` |
| `backend/forge/` | Python service: prepare, casting, script & dub, AI visual, voices, models |
| `scripts/` `xtask/` `packaging/` | service launcher, CI tasks, alpha packaging |
| `docs/dubforge/` | Master Goal + per-task reports (history, not current truth) |
| `docs/context/` | ICM memory: status, requirements, decisions, bugs, tasks, verification, history |
| `map/` | ICM System Map: object cards, process cards, change-impact index |
| `data/ qa/ models/ runtimes/ target/` | gitignored: owner projects, QA artifacts, weights, runtimes, builds |

## The one rule

Nothing is done until a check named in [testing](docs/context/07_testing/CONTEXT.md) has actually
run, and its real result is written into the task card and the status record.
