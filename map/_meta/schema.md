---
type: meta
updated: 2026-12-07
---

# Card schema — closed node types

Two node types. Nothing else belongs in `objects/` or `processes/`. A card is one file, one noun or
one movement, with this frontmatter and these sections in this order.

## Frontmatter

```yaml
---
type: object | process          # required
scope: studio | platform | backend
title: Home and global utilities
universe: live | leftover | ghost   # required — see below
status: verified | stale | stub     # verified only with a date and a branch
status_date: 2026-12-07
cites: [crates/ui-egui/src/dubforge.rs]   # at least one real path
updated: 2026-12-07
summary: one line, no full stop needed
---
```

`universe` is not decoration: **live** = in force, implement against it; **leftover** = present but no
longer the main path; **ghost** = named or filed, not wired (planned screens, dead types). A ghost
card exists so the next agent stops looking for code that was never written.

## Object card sections (all seven, in order)

1. `## Is` — one or two sentences: product name and code name if they differ.
2. `## Why this shape` — the load-bearing reason. Not a field tour.
3. `## Shape` — keys, constraints or owning files, each with `path:line` citations.
4. `## Connected to` — owns / owned-by / joins / **looks-like-but-is-not**. The last one is the
   most useful: name the thing a newcomer will confuse it with.
5. `## If you change this` — **Hits** and **Does not hit**, first-order only. "Does not hit" must
   name the obvious next noun that is the *wrong* one.
6. `## Surfaces` — who reads and writes this (apps, agents, people, files, nobody).
7. `## See` — the source file; at most one as-built page; the requirement IDs it serves.

## Process card sections

1. `## Is` — the movement in one sentence.
2. `## Trigger` — what starts it, and what the user sees.
3. `## Steps` — numbered, each with its citation.
4. `## Consumes` / `## Produces` — links to object cards, not file copies.
5. `## If you change this` — Hits / Does not hit.
6. `## See`.

## Rules

- Cite `path` or `path:line`. A claim with no citation is a `status: stub` claim.
- The code wins over a comment, a report or a card. If they disagree, fix the card and say so.
- One home per fact: link, never copy, and never paste an audit report into a card.
- `status: verified` requires a date plus citations; `stale` is honest, confident-and-wrong is not.
- Regenerate `_index.md` after a batch: `python -I _tools/index.py <cluster folders>`.
