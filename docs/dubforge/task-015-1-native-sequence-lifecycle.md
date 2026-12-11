# Task 015.1 — Native sequence lifecycle and live synchronization

The Windows executable is `target/debug/filmcraft.exe`. The work was done on `studio` at HEAD `9f3094e` with the existing dirty tree preserved. I reviewed the supplied Task 015.0 evidence. A local copy of the Master Goal did not turn up. No commit was created.

## Implementation

- **RC-1 — Sequence lifecycle.** Import uses FilmCraft’s New Sequence from Clip operation to bootstrap a source-named working Edit with unlinked picture and original audio. Direct Edit opens that sequence by ID. Continue to Edit creates an independently named sequence using the current source, stems, Final Segments and active takes, and applies the initial native source cuts. Previous sequences keep their native contents. Export opens on the Edit sequence when invoked from another workflow page.
- **RC-2 and RC-5 — Take placement and retirement.** New takes synchronize into the working Edit at the authoritative start and natural WAV duration. Overlapping takes use separate audio lanes. A replacement updates the native clip in place when safe and reuses the immutable take media. A manual deletion retains its placement record. Archiving a take releases its pristine automatic placement so later generation can place it again. Retimed, trimmed, fitted or conflicting placements stay available for review.
- **RC-3 — Source review.** Workspace navigation preserves native raw dialogue lanes. Prepare, Casting and AI Visual playback suppress those lanes without changing the saved mix. Successful Prepare jobs synchronize stems by native sequence and track ID.
- **RC-4 — Timing & Fit.** Mixing Plans are stored by Edit sequence ID. Legacy plans are accepted when their project and sequence IDs match. Cut and fit status checks the actual managed clips and fit markers. The panel detects when the current Final Segments differ from the saved plan. Creation and initial cuts use FilmCraft’s grouped history.
- **RC-6 — Shared workflow.** Dubbing and Explanation both use the active Final Segments and the existing take contract. Source and take media are reused between sequences.

## Native verification

| Check | Observed result |
| --- | --- |
| Prior build | The same Explanation fixture showed three Script & Dub takes and zero generated clips in direct Edit. |
| Initial sequence | Native inspection confirmed a source-named 540 × 960 sequence at 60 fps. V1 and A1 were unlinked, and A2/A3 were empty before separation. |
| Live Prepare | The installed separation model produced real WAV stems. Vocals and Background appeared in the identified working Edit while Source review remained active in Prepare. A2/A3 track IDs stayed the same and redundant original/vocal playback was muted. |
| Live Script & Dub | Real Libra regeneration of Dubbing `L500003` replaced the audio while Edit was open. Native clip 55 and its start stayed the same. A separate take restore preserved that clip after a manual 120% speed change. |
| Archive and regenerate | The native Archive Audio action detached the untouched working Edit clip for `L500005`. Real Libra generation put its replacement back on the working timeline automatically while other takes remained available. |
| Deletion and fresh handoff | Deliberate clip deletion survived workspace changes. Continue to Edit constructed a complete new sequence from an emptied timeline and again after the working sequence was deleted from the Project bin. Earlier sequences kept their own clips and cuts. |
| Plans and fit | Source cuts aligned across picture and available audio. Smart Fit ran on the fresh Explanation sequence. Timing & Fit rejected stale cut/fit status after the managed clips were emptied. On the final executable, both Apply Cuts and Continue to Edit also worked with valid Final Segments and neither stems nor takes. |
| Both workflows and persistence | Native inspection confirmed exact authorized starts, natural durations and distinct sequences in both Dubbing and Explanation. Save/Reopen preserved the working, older and emptied sequences. Native Undo/Redo removed and restored the fresh sequence and its cuts as a group. Export opened the working native sequence when launched from Script & Dub. |

The separation fixture was created through the local project API and opened in the native app. This exercised the native sequence bootstrap and the Prepare button. The Windows video file picker was outside this check. The audit’s 60-dialogue project was kept untouched. Short disposable fixtures were used for the real generation tests. Final rendering was outside this verification. Legacy receipt-only entries with no surviving clip are kept as deletion records because the old file cannot establish whether a clip was deliberately removed. Continue to Edit reconstructs those takes in a fresh sequence.

## Checks

- `cargo build --offline -p filmcraft` passed.
- `cargo test --offline -p filmcraft-ui-egui --lib 'dubforge::'` passed 21 tests. The separate live audio playback regression passed.
- `python -m pytest -q backend/tests/test_resource_take_controls.py backend/tests/test_ai_explain.py -k 'take_numbers or narration_publishes or script_reset'` passed 3 tests.
- `git -c core.whitespace=cr-at-eol diff --check` passed.
- One automated relaunch initially read the exiting QA backend’s port. Reconnecting to the fresh instance passed Save/Reopen.

## Changed files

- Native project receipts in `crates/project/src/{lib,dubbed_edit}.rs`.
- Workflow and sequence integration in `crates/ui-egui/src/dubforge.rs` and `crates/ui-egui/src/dubforge/{sequence,edit_foundation,prepare_history,workflow_ui,production,mixing_plan,smart_fit}.rs`.
- Existing playback routing in `crates/ui-egui/src/{audio,shuttle,source_playback,scrub}.rs` and `crates/ui-egui/src/app/playback.rs`.
- Take retirement data in `backend/forge/production_api.py`.
- This report and the native screenshots below.

## Screenshots

- Prior Script & Dub with three takes (local QA evidence)
- Prior direct Edit with no generated takes (local QA evidence)
- Updated direct Edit with generated audio (local QA evidence)
- Fresh Explanation sequence with native cuts (local QA evidence)
- Emptied sequence with stale fit blocked (local QA evidence)
- Fresh Dubbing sequence (local QA evidence)
- Edit after live regeneration and take review (local QA evidence)
- Edit after real separation (local QA evidence)

