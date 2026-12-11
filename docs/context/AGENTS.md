---
type: catalog
scope: project memory
---

# Project memory — where to go

Answers "where do I read about X" for the DubCraft Studio knowledge base. It routes; it holds no
content. Every claim lives in exactly one section and is cited to a repository path.

| Section | Answers | Load when |
| --- | --- | --- |
| [01_product](01_product/CONTEXT.md) | what the product is, who approved what, where the Master Goal lives | new to the project, judging scope |
| [02_status](02_status/CONTEXT.md) | what is implemented, tested, owner-approved, planned or unverified | before promising or assuming behavior |
| [03_architecture](03_architecture/CONTEXT.md) | the layers, the dependency direction, the module responsibilities | choosing where a change belongs |
| [04_decisions](04_decisions/CONTEXT.md) | the choices that must not be silently reversed, and why | a change looks like it wants a redesign |
| [05_bugs](05_bugs/CONTEXT.md) | confirmed defects, limitations, and their evidence | a symptom, or a "known issue" claim |
| [06_tasks](06_tasks/CONTEXT.md) | the active task, the queue, the handoff log | starting, resuming, or ending work |
| [07_testing](07_testing/CONTEXT.md) | the exact verification command per surface, and what has actually run | before claiming anything works |
| [08_history](08_history/CONTEXT.md) | what each task delivered, with its report and its verification | tracing when something appeared |
| [09_cleanup](09_cleanup/CONTEXT.md) | cleanup candidates with sizes and actions (nothing deleted) | before any delete/archive/cleanup |
| [10_requirements](10_requirements/CONTEXT.md) | the status vocabulary, the 120-ID requirement map, and the gaps between approved requirements and code | scoping any feature or fix work |
| [11_storage](11_storage/CONTEXT.md) | where every artifact lives, who owns it, AutoSave/recovery and portability gaps | creating files, moving a project folder, changing save/autosave or export destinations |

## Where the code lives

[map/AGENTS.md](../../map/AGENTS.md) is the System Map (nouns, verbs, change impact). This folder
is the *why and now*; `map/` is the *where and what breaks*.

## Sources of truth, in order

1. The running code and its tests (what exists).
2. The owner's task prompt (what is wanted now).
3. This folder (what is known, dated).
4. `docs/dubforge/*.md` task reports (history: true when written, not a claim about today).
5. `README.md`, `ROADMAP.md`, `docs/*.md` other than `docs/dubforge/` — **upstream FilmCraft**
   documentation, not DubCraft product truth.

## Keeping it true

Update only the section your work changed, in the same commit as the code. A section that says
"verified" must cite a command that ran and its result. Freshness date sits in each section's
frontmatter; a section older than the code it cites is a lead, not a fact.
