---
type: contract
scope: studio system map
updated: 2026-12-07
---

# System map — how to walk it

One job: make every change to this codebase a *surgical* one. A card names the code that owns a
concept, the things it talks to, and what breaks when it moves. The map does not restate behavior;
that is `docs/context/`.

## The walk, for a named change

1. Open `AGENTS.md` here, find the cluster.
2. Read the card: `If you are changing…` and `If you change this…` are the routing tables.
3. Jump file:line. Edit, then run the check named on the card.
4. If the card changed shape, update the card in the same commit.

## Reading a card

| Section | Meaning |
| --- | --- |
| Is | the one-line job, plus module size so you can judge blast radius |
| If you are changing… | symptom → start file (`path:line`) |
| If you change this… | the functions and every caller that must move with it |
| Persisted shape | what lands on disk; this is the contract other code reads back |
| Notes | traps, conventions, known-bug pointers |

## Scope

In: Rust + Python source that an agent would edit. Out: build output (`target/`), owner projects
(`data/`), QA artifacts (`qa/`, `target/qa/`), model weights and runtimes, upstream FilmCraft
documentation. If something in scope has no card, it is not understood yet — add a card rather than
a paragraph somewhere else.

## Do not

- Do not duplicate a card's facts into `docs/context/`; link the card.
- Do not edit a generated `_index.md`; rerun `index.py`.
- Do not link to a path with spaces without angle brackets; the link checker treats the first space
  as the end of the target.
