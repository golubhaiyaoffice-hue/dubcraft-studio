---
type: contract
scope: project memory
updated: 2026-12-07
---

# Project memory — how to walk it

One job: keep the project's durable knowledge in one place, so any agent or person can orient,
act, and report status without chat history. Ten sections, each an `L2` answer of one or two
screens, each citing the repository paths and tests behind it. Load only the ones your step needs.

## The walk

1. `01_product` → what DubCraft Studio is, who decides, where the Master Goal lives. 2 minutes.
2. `10_requirements` → the status vocabulary and the 120-ID map from requirement to code. Load the
   IDs your task names, not the whole Master Goal.
3. `02_status` → what is implemented, tested, accepted, planned or unverified *today*.
4. `03_architecture` → the layer map, then `map/objects/<cluster>/CONTEXT.md` for the card.
5. `05_bugs` → before debugging, check whether it is already understood or already closed.
6. `06_tasks` → the task card you are working, its check, and the handoff log tail.
7. `07_testing` → the exact command you will run for your surface.
8. `08_history` → only when you need the origin of a behavior.
9. `04_decisions` → when your change conflicts with an existing choice.
10. `11_storage` → before writing a new artifact, moving a project folder, or touching save/autosave.
11. `09_cleanup` → before deleting, archiving or "tidying" anything.

## Status vocabulary

One home: [10_requirements](10_requirements/CONTEXT.md#status-vocabulary-used-everywhere-in-this-memory).
The short form, and the trap it prevents:

| Word | Prevents |
| --- | --- |
| IMPLEMENTED | reading a file and believing it runs |
| AGENT-REPORTED TESTED | trusting an old report instead of re-running |
| NATIVE UI VERIFIED | a claim about the app with no screenshot or run |
| OWNER ACCEPTED | closing a workspace the owner never signed off |

Never promote a state without evidence of that exact kind.

## Format rules

- Frontmatter on every file: `type`, `scope`, `updated` (YYYY-MM-DD).
- Citations use `path:line` and must resolve. From this folder run
  `python -I _tools/links.py .` before you finish; broken is broken, not a warning.
- One home per fact. Link to the section that owns it; never paste it twice. The Master Goal is
  never copied — cite the ID.
- Generated files (`_index.md`) are rebuilt, never hand-edited:
  `python -I _tools/index.py 01_product 02_status … 11_storage`.
- No secrets, no owner project paths, no generated media, no model weights in this tree.

## Trap: instructions that are not ours

`docs/AGENTS.md` is **upstream FilmCraft's** guide and is injected by harnesses whenever anything
under `docs/` is read. It describes FilmCraft's MCP server, CLI and Definition-of-Done — not
DubCraft's. Rules for this product live in the root `AGENTS.md`, this folder and the Master Goal.
