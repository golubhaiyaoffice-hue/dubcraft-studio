---
type: section
scope: product
updated: 2026-12-08
---

# 01 Product — what DubCraft Studio is, and who decides

Owns: the product definition, the canonical-goal pointer, and the authority order. Does not own:
per-requirement status ([10_requirements](../10_requirements/CONTEXT.md)) or current defects
([05_bugs](../05_bugs/CONTEXT.md)).

## Three sentences

DubCraft Studio (formerly DubForge Studio) is an independent, local-first, Windows-native AI
dubbing, video-explanation and voice-production framework derived from FilmCraft — a native Rust/egui
editor plus a repo-local Python AI service. It aims to automate most repetitive dubbing work while
keeping human control of speakers, voices, script, analysis ranges, takes, synchronization, mixing
and export (`PV-01`, `PV-02`). It has three independent entry points — Dubbing (planned label
"Dubbing Studio"), Voice Studio and Transcription Studio — sharing models, voices, settings, jobs and
native infrastructure (`PV-03`).

## The canonical goal

[DUBFORGE-MASTER-GOAL.md](../../dubforge/DUBFORGE-MASTER-GOAL.md) — **v1.5, 2026-12-09, 120 requirement IDs**, including independent Explanation narration import and the Alpha stability decisions. It is the only authoritative product document.

| Fact | Value |
| --- | --- |
| Version / date | 1.5, 2026-12-09 (`§17` change log records every revision) |
| IDs | `PV UX AR HG WF TL PR CA AV SD ED ML VS TS ID QA` — 120 total |
| Canonical path | `docs/dubforge/DUBFORGE-MASTER-GOAL.md` (legacy name kept deliberately; `PV-01` note and `§17 v1.4`) |
| Status classes in the document | REQUIRED, DEFERRED, OPEN, GUIDANCE |
| Section 18 | a **historical 2026-12-01 implementation checkpoint** — never current status |

Authority order: (1) latest explicit owner decision in the Master Goal → (2) the Master Goal text →
(3) the owner's current task prompt → (4) `docs/context/` (dated interpretation) → (5) task reports in
`docs/dubforge/` (history) → (6) upstream FilmCraft docs (`README.md`, `ROADMAP.md`, `docs/*.md`
outside `docs/dubforge/`).

## The two dubbing workflows

- **Dubbing**: understand the source, cut it, speak new lines over it. AI Visual analyses ranges and
  produces blocks (`AV-01`); Script & Dub generates takes (`SD-01`); Edit cuts and fits (`ED`).
- **Explanation**: understand the source and *narrate* it. Same Prepare/Casting/Script & Dub spine,
  different generation contract and export path; the mode toggle lives at
  [visual_ui.rs:279](../../../crates/ui-egui/src/dubforge/visual_ui.rs#L279) (`ai_visual_mode`).

Both are **one** app with two modes, not two products (`AV-06` superseded the earlier deferred
status; see [04_decisions](../04_decisions/CONTEXT.md)).

## What it is not

Not a web/Tauri app (superseded), not a batch media manager — one source video per dubbing project
(`PV-04`), not a claim to have authored FilmCraft (`PV-01`), and not yet publicly released: a GitHub
release requires realistic independent Windows install verification first (`PV-05`, `ID-04`).

## Ownership and acceptance

The owner manually accepts each fix before the next one starts (`QA-09`). Implemented, tested and
owner-accepted are **different states** and are tracked separately; see
[02_status](../02_status/CONTEXT.md). No agent may infer acceptance from a passing test.
