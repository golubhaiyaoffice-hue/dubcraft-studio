---
type: process
scope: studio
title: Dubbing pipeline
updated: 2026-12-07
summary: Prepare → Casting → AI Visual → Script & Dub → Edit → Export.
---

# Dubbing pipeline

## Is

The product's spine, in the order the page switcher presents it
([dubforge.rs:29](../../crates/ui-egui/src/dubforge.rs#L29)). Each step has a check; a step
that cannot pass its check must not be papered over by the next screen.

1. **Prepare** — import, separate, transcribe → Final Segments exist. Check: `lines[]` non-empty,
   ids stable. Card: [prepare](../objects/studio/prepare.md).
2. **Casting** — speakers mapped to voices. Check: every speaker with dialogue has an assignment.
   Card: [casting](../objects/studio/casting.md).
3. **AI Visual** — Dubbing or Explanation analysis. Check: blocks/narration produced for the whole
   timeline (currently Unverified end-to-end). Card: [ai-visual](../objects/studio/ai-visual.md).
4. **Script & Dub** — script per line, takes generated. Explanation can import external narration
   directly with zero or partial analysis. Validate source-relative timing, then use its published
   Final Segment IDs for takes. Dubbing still uses the source-locked exchange. Check: take per
   non-empty line; history recorded. Card: [script-dub](../objects/studio/script-dub.md).
5. **Edit** — handoff builds a fresh sequence; [mixing-plan](../objects/studio/mixing-plan.md) cuts;
   [smart-fit](../objects/studio/smart-fit.md) fits. Check: plan `status: "Applied"`, clips placed.
   Process: [continue-to-edit](continue-to-edit.md).
6. **Export** — FilmCraft native export. Check: output renders, offline media reported.

## Failure paths

| Step | Typical failure | Go to |
| --- | --- | --- |
| 1→2 | no speakers / no segments | [prepare](../objects/studio/prepare.md) |
| 3 | mode mismatch blocks readiness (`dubforge.rs` :849) | [ai-visual](../objects/studio/ai-visual.md) |
| 5 | `invalid or out-of-range interval` | [05_bugs B1](../../docs/context/05_bugs/CONTEXT.md) |

## Related objects

[studio-shell](../objects/studio/studio-shell.md), [edit-sequence](../objects/studio/edit-sequence.md)
