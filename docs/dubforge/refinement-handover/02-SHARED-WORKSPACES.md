# 02 — Shared workspaces

Casting and Script & Dub are one workspace with two emphases: who speaks, and
what they say. This pass made their shared chrome behave the same way and gave
the mapping an explicit mode.

## Dialogue timeline header

The timeline settings icon (`studio.review.settings`) lives in the
`Dialogue timeline` panel header on Casting and Script & Dub; the body title row
is gone on those pages and remains on the audio pages, where the strip is an
audio review rather than a dialogue timeline.

The menu is an anchored popup with a frame stamp, so the click that opens it does
not immediately dismiss it. It contains lane checkboxes (`Background`,
`Dialogue Mapping`, `Original audio`, `Vocals`, plus any generated-take lane) and
`Fit Timeline`. Per-track drag resizing and per-lane visibility are unchanged.

## Speaker Mapping header

The canvas percentage (`studio.canvas.scale`) moved into the `Speaker Mapping`
header. The wheel over it scales the canvas; a click resets it to 100%. The old
`Canvas scale − % +` body row is gone. Speaker nodes keep their drag positions
and their own drag-to-move behaviour.

## Speaker cards

Cards show the name, a colour dot, the line count and the assigned voice. The
internal id stays in the automation id (`studio.node.S02`) and in the mapping
data; it is not printed on the card. Detected speakers without a name show their
id, which is the truth of that registry rather than a placeholder.

The left list keeps a compact `name · count` caption so the panel stays usable
at narrow widths; the full card is the canvas node.

## Detected vs Manual mapping

There are two registries on disk and they are never merged:

| Mode | File | Written by |
|---|---|---|
| Detected (`?mode=ai`) | `work/speakers/registry.json` | speaker detection |
| Manual (`?mode=human`) | `work/speakers/human-mapping.json` | edits in Casting |

The switch (`studio.mapping.detected` / `studio.mapping.manual`) only chooses
which registry the panel shows and edits. Both are fetched on every refresh, so
switching costs no request, triggers no re-transcription, and cannot lose the
other mapping. Seeding Manual from detection is explicit ("Start from detected
speakers" when empty, "Add missing detected speakers" otherwise). Publishing is
offered in Manual; Detected points at it.

Which mode opens by default:

1. the last mode chosen for that project (persisted in the app's egui store), else
2. `human` when a manual registry is already in use (`revision > 0`, a published
   revision, or speakers present), else
3. `ai`.

A fresh project therefore opens on Detected, and a project that was reviewed
opens on Manual.

## Verification

With the QA project loaded:

- Detected showed `S01 · 1`, `S02 · 1`, `S03 · 1` (no names, that registry has
  none); Manual showed `QA Narrator · 0`, `QA speaker one · 2`,
  `QA speaker two · 1`. The counts come from the two registries and differ, which
  is the point of keeping them apart.
- `Publish mapping` was absent because the workflow is already published: in
  Manual the panel said "Dialogue and voices ready", and in Detected it pointed
  at Manual instead. `Add speaker` was disabled while the name field was empty,
  and `Assign selection` while no line was selected — both are real
  preconditions, not decorations.
- The header gear opened the popup with `Fit Timeline` and the four lane
  checkboxes.
- Wheel `dy 120` over the percentage widened node S01 from 164.0 to 170.4 and
  moved S02/S03; a click returned it to 164.0.

Not verified: dragging a block edge or a voice wire with the pointer, and the
voice list itself — the disposable QA data root has an empty Voice Library, so
only its empty-state message could appear.
