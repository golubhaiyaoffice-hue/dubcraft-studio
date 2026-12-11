---
type: object
scope: studio
title: Edit sequence and take placement
cites: [crates/ui-egui/src/dubforge/sequence.rs, crates/ui-egui/src/dubforge/edit_foundation.rs, crates/project/src/dubbed_edit.rs]
updated: 2026-12-07
summary: Fresh Edit sequence per handoff, source layers, stems, take placement, review lanes.
status_verified: 2026-12-07
---

# Edit sequence and take placement

## Is

How generated takes become a real timeline. `sequence.rs` (43 KB) builds/switches sequences and
places takes; `edit_foundation.rs` (18 KB) initializes the dubbed-edit state and syncs source
layers/razors; `crates/project/src/dubbed_edit.rs` is the persisted [DubbedEdit] state. Decision
D3: source review and dubbed Edit are **separate sequences** in one `.fcproj`.

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| Handoff creates wrong sequence, old sequence not archived | `fresh_edit` [sequence.rs:401](../../../crates/ui-egui/src/dubforge/sequence.rs#L401); `detach_retired` :445 |
| Takes missing from Edit after handoff | `sync_edit_takes` :496; tombstone skip at :522 — see Q1 in [05_bugs](../../../docs/context/05_bugs/CONTEXT.md) |
| Source picture/audio layers wrong in Edit | `edit_foundation::init` [edit_foundation.rs:24](../../../crates/ui-egui/src/dubforge/edit_foundation.rs#L24), `sync_sources` :181 |
| Razors / cut boundaries not applied | `edit_foundation::razors` :334; boundaries come from [mixing-plan](mixing-plan.md) |
| Review sequence lanes appearing/disappearing | `sync_raw_review` [sequence.rs:314](../../../crates/ui-egui/src/dubforge/sequence.rs#L314), called from event poller `dubforge.rs:852` — Q2 |
| Take WAV snapshot / replace footage | `take_item` :286, `replace_or_place` :633; snapshot path `work/filmcraft-takes/<line>/<sha>.wav` |
| Fitted vs raw take (`cached_audio(..., fitted)`) | :15 |

## If you change this…

| You touch | Also move |
| --- | --- |
| `DubbedEdit` fields (`placed_dialogue`, `cuts`, `cut_clips`) | `crates/project/src/dubbed_edit.rs` serde, `edit_foundation::snapshot` (:122), plan persistence |
| `sync_edit_takes` matching (line → clip) | `matches_take` :275 / `take_matches` :280, `stamp_take` :249, take numbering :260 |
| Sequence naming (`Edit NN`) | `fresh_edit` counting, [mixing-plan](mixing-plan.md) plan file name (`mixing-plan-<edit>.json`) |
| Stem roles (`Stem::for_item`) | `sync_stems` :144, `remove_review_stem` :172, `edit_foundation::source_mix` :156 |

## Persisted shape

- One `.fcproj` holds source-review + dubbed-edit sequences plus the optional
  `dubbing_sequences` reference; `DubbedEdit` records sequence id, placed dialogue, cuts and
  fitted state.
- Take media is content-addressed: replacing a take re-points the item
  (`media.replaceFootage`) without touching clip identity, gain or trims (decision D6).

## Notes

- **Q1 is unresolved:** line 522 skips re-placing a take whose line is in `placed_dialogue`, but
  `init` rebuilds that set from clips actually present, so a fresh sequence starts empty. Whether a
  real placement miss exists needs one native run — do not "fix" by deleting the guard.
- **Q2 is unresolved:** the poller passes `&[]` to `sync_raw_review` when the workflow is not ready.
  Settle with a partially-generated project before changing it.

## Surfaces

Native editor + `.fcproj` through `crates/project` (`dubbed_edit.rs`). Owns the Edit sequence and the placement records.

## See

[sequence.rs](../../../crates/ui-egui/src/dubforge/sequence.rs), [edit_foundation.rs](../../../crates/ui-egui/src/dubforge/edit_foundation.rs), `crates/project/src/dubbed_edit.rs`. Requirement IDs: `ED-01`, `SD-06`.

## If you change this — does not hit

Prepare or Casting (the sequence consumes their output only), or `export` (it renders whatever the sequence says).
