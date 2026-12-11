---
type: section
scope: decisions
updated: 2026-12-08
---

# 04 Decisions — what must not be silently reversed

Owns: the load-bearing choices and their rationale, so a later agent does not "clean up" a
deliberate constraint. Does not own: implementation detail (cards) or plans (06_tasks).
Add a decision by appending a row and a short paragraph; never delete one — supersede it.

| # | Decision | Rationale (why the obvious alternative was rejected) |
| --- | --- | --- |
| D1 | Fork FilmCraft instead of writing an editor | The NLE (timeline, undo, project format, export, codecs) is years of work; the studio only needed to add a dubbing layer on top. Reuse is why Edit *is* a real editor. |
| D2 | Python service stays outside the Rust binary, over loopback HTTP | Model runtimes, workers and pip dependencies are hostile to static linking; the boundary also lets the service crash without taking the editor down. |
| D3 | Source and Edit are **separate sequences** in one `.fcproj` | Source-time references (segment starts) stay stable while the edit is cut, retimed and fitted; the review sequence keeps the untrimmed picture. |
| D4 | The backend owns text/metadata/takes; FilmCraft owns clips and history | Two writers on one fact would fight. Identity is the slug + dialogue id, not shared memory. |
| D5 | Final Segments (`work/segments/scene_001.json`) are authoritative over the script mirror | The script is a view a human edits; the segment list is what cutting, fitting and export consume. Reconciling in the other direction loses timing. |
| D6 | A take's WAV is snapshotted as `work/filmcraft-takes/<line>/<sha256>.wav` | Content-addressed media keeps history and Fit reproducible: replacing a take never mutates a file the timeline already references. |
| D7 | Mixing Plan owns **source cutting and gap allocation only** — never fitting | Cutting must not depend on generated audio length; a too-long take is Smart Fit's problem. Mixing the two made cutting fail whenever a take ran long (Task 016.2). |
| D8 | Every handoff creates a **fresh Edit sequence** (`Edit NN`) and archives the old one | Predictable starting point, undoable, and never destroys a previous edit a human may still want. |
| D9 | Gap allocation defaults to 500 ms and is snapped to ticks | Room to breathe between lines without drifting off the frame grid; the threshold is a user setting bounded by `GAP_MAX_MS`. |
| D10 | All native time is integer ticks (254 016 000 000/s) | Floating seconds accumulate error across razor/fit/export; ticks divide every frame rate exactly. |
| D11 | UI claims require a screenshot of the running native window | The egui layout cannot be inferred from code; past reports were wrong about what the user sees. |
| D12 | The root `AGENTS.md` is the only agent entry file; other tool names point to it | One memory, many harnesses. A second copy always drifts. |
| D13 | `docs/dubforge/` reports are dated history, never current truth | They were written at HEAD of their task; promoting them silently is how a "done" claim outlives the code. |

| D14 | Explanation imports external narration into a source-only project. Script & Dub selects Explanation directly and probes duration when import metadata lacks it. Analysis provenance is optional. | AI Visual supplies writing evidence. Publication and TTS use the accepted script and its stable Final Segment IDs. See Master Goal WF-07 and SD-08. |

| D15 | Evidence ZIP frame sampling follows the source timeline. Analysis and transcription enrich the package when available. | Plans and dialogue ranges can omit silent source time. See AV-14. |
| D16 | Explanation narration can be replaced after generation. Archive retired take media, protect manual Edit clips and give changed content a fresh internal identity. | External IDs can repeat across separate scripts. See SD-10 and the Alpha handoff. |
| D17 | Standalone Transcription Studio reuses the existing ASR worker. Live typing publishes completed speech chunks and keeps its capture and artifacts outside Dubbing. | Native capture continues while local ASR handles earlier phrases. See TS-03. |

## D7 in full (the one that recently caused an outage)

Symptom: `Final Segment L500078 has an invalid or out-of-range interval.` blocked **both**
"Continue to Edit" and "Apply Cuts". Cause: the plan validated every segment end against the native
source duration, and the container tail made the last ASR segment end 44 ms past it. The fix keeps
the segment and its WAV, clamps the *effective cutting range* to the source end, and leaves the
duration difference to Smart Fit ([05_bugs](../05_bugs/CONTEXT.md) B1).

## How to add a decision

Append `D<n>` with a one-line "what" and a "why the alternative was rejected". If it reverses an
older decision, mark the older row `superseded by D<n>` rather than deleting it, so the history of
argument survives.
