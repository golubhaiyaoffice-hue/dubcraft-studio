# Task 013.3 — Native Timing & Fit

Built and tested the canonical Windows executable on \`studio\` at baseline \`9f3094e\`, with the existing worktree changes preserved. The local Master Goal document was absent. Testing used disposable projects with existing real media and WAV takes.

## Implementation

- Corrected Background placement in Dubbed edit. The old migration treated the existence of \`background.wav\` as proof of a prior Edit placement. The repair uses source ownership and the review-only asset to identify that case. It preserves deletion receipts, synchronizes late stems to existing source cuts, and keeps generated take lanes separate from reserved stem lanes.
- Timing & Fit shows Cutting Settings and Smart Fit. The old dialogue inspector remains in the code. The gap field defaults to 500 ms and uses native preferences. Reapplication uses the native join-through-edit and targeted razor operations in one Undo transaction. The cut receipt and clip identities guard against intervening edits, and a refused apply preserves the previous Mixing Plan.
- Smart Fit uses the legacy Smart Hybrid preference for modest audio acceleration at normal video speed, then uses available video speed before exceeding the audio limits. An underrun prefers accelerating video before slowing the voice. Calculation uses original cut ranges and natural WAV durations. Application uses the native sequence edit transaction and validates the resulting track layout without rippling imported media. Unresolved clips retain their content and get native timeline markers after application.
- FilmCraft's Maintain Audio Pitch time-stretch already preserves pitch. When varispeed changes pitch, Smart Fit and the Tools action use the existing Pitch Shifter with inverse semitones and cents. Managed correction instances have explicit ownership and can be updated without replacing manual effects.

## Verification

- \`cargo build --offline -p filmcraft\` passed. The executable is \`target/debug/filmcraft.exe\`.
- Focused tests passed. Mixing Plan had 14 tests, Smart Fit had one test covering audio-only, video-only, combined and out-of-limit cases, and the native through-edit module had seven tests.
- Native UI automation ran the shipped egui widgets in the canonical executable. On the Dubbing fixture it verified source layers with and without stems, the 500 ms default, 0 ms reapplication, aligned cuts and late stems, Undo/Redo, protection of external V1 media, and preservation of deliberately deleted Background clips.
- On the Explanation fixture it verified calculation leaving the timeline unchanged, a partial fit with a review item, review seeking, synchronized source speeds, Undo/Redo, repeated fit without compounding, and preservation of the applied plan when a recut was refused. A clean close and relaunch verified fit persistence and recalculation.
- Native clip inspection verified that the Tools action corrected a 120% audio clip by −3.156 semitones, left the selected video unchanged, respected Maintain Audio Pitch, and avoided duplicate corrections. The QA controls used synthetic pointer and keyboard events on the running native executable and native sequence inspection for exact assertions.

## Evidence and limits

- Before (local QA evidence)
- Smart Fit applied (local QA evidence)
- Reopened in Edit (local QA evidence)

Old compositions whose automatic cuts cannot be identified safely require manual review. A stem arriving after source retiming waits for the source layout to be restored. Fit refuses changes that would overlap unmanaged media or alter protected clips. The manual pitch action respects the existing DSP range of ±12 semitones. Audio-only and video-only were verified with deterministic planner tests. The native UI run exercised combined fitting. Audio was verified through native effect parameters and generated WAV metadata. An audible A/B comparison and final render were outside this check. A rapid QA relaunch temporarily hit the existing Windows backend lock. Reopening after the prior QA process released it succeeded.

## Changed files

- Edit and ownership — \`crates/edit/src/lib.rs\`, \`crates/project/src/dubbed_edit.rs\`, \`crates/project/src/lib.rs\`.
- Timing, handoff and source synchronization — \`crates/engine/src/settings/prefs.rs\`, \`crates/ui-egui/src/dubforge.rs\`, \`crates/ui-egui/src/dubforge/edit_foundation.rs\`, \`mixing_plan.rs\`, \`production.rs\`, \`sequence.rs\`, \`smart_fit.rs\` and \`workflow_ui.rs\` under the same DubForge UI directory.
- Toolbar and effect ownership — \`crates/ui-egui/src/panels/tools.rs\`, \`crates/project/src/effect.rs\`, \`crates/project/src/graphic.rs\`, \`crates/engine/src/presets.rs\`, \`crates/interchange/src/common.rs\`, \`crates/render/src/lumetri_presets.rs\` and \`crates/render/src/remix.rs\`. The supporting effect constructors initialize the ownership field.

Task changes remain local in the working tree. No new commit was created.
