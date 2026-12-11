# Task 011.2 — Script & Dub native refinement

Started from `5cd64b0` on `studio`. The local Master Goal was unavailable. The supplied task brief, native workspace conventions and approved mockups guided the work. The canonical Windows executable is `target/debug/filmcraft.exe`, SHA-256 `C6333902A05ECB8D22D28C2FBC15B08A3887E8D7A5F1E2E4C17791FB3DDE347F`.

## Changes

- The Script dock uses one exchange and a compact imported state. Both Delete Script controls share the same confirmation and backend operation. A Casting correction can intentionally open that exchange for one missing translation. Each mode remembers the applied writing prompt in FilmCraft preferences. Library edits and deletion preserve the applied text until the user explicitly makes another selection.
- Dubbing deletion clears translations and preserves the Final Source Segments. Explanation deletion archives its publication and preserves the analysis and narration ID ledger. Both archive dependent takes and remove them from active review. Native history restores the prior publication and take visibility. Existing takes can be archived and restored without undoing model inference. The app checks live Edit references and the backend checks the saved composition before allowing a full script reset.
- The Script list follows the clock during playback and scrubbing and reveals an explicitly selected clip. That scroll targets the visible bounds of the actual card. Timeline clips render real script text at readable zoom using the native text layout. Script-level Undo and Redo use FilmCraft history, and text fields retain their own shortcut handling.
- TTS & Generation keeps settings, properties and progress in the existing dock. All Remaining and Next N use the current batch API. Context menus submit the clicked clip's dialogue ID. Batch and project progress display separately. The native review WAV lanes are a projection of saved takes, so refreshing them creates no duplicate history entry.
- Continue to Edit appears when all current dialogue audio is valid. First native open creates the source and Edit sequences without automatically placing takes. Continue to Edit uses the existing grouped placement and preserves existing clip placements on repetition.

## Native verification

| Check | Observed result |
| --- | --- |
| Dubbing script lifecycle | Track and panel trash both reached the same confirmation. Delete, Undo/Redo, re-import of 11 lines and native generation from a pending Script clip passed. Invalid input remained in the form and kept the previous revision. Source-segment bytes were identical after re-import. |
| Explanation script lifecycle | Delete, Undo/Redo, re-import, Next N and All Remaining passed. VoxCPM2 generated three WAVs. The Explanation Master retained its original checksum. |
| Context actions and recovery | Delete Audio, Ctrl+Z, Ctrl+Shift+Z and toolbar Undo changed active waveform visibility as expected. Cancelled clip regeneration retained the three previous takes. A subsequent real regeneration replaced only the chosen take. An injected missing voice reference produced `VOICE_PROFILE_MISSING` in the native app and left the previous WAV checksum unchanged. |
| Inline edit and history | A dirty editor stayed attached to its dialogue during a seek. Saving changed only its text and marked its take stale. Keyboard Undo and toolbar Redo restored both states. Native narrator replacement passed toolbar Undo/Redo. |
| Prompt library and reopening | Created, selected, renamed, edited and deleted a custom preset. Reopening restored the applied writing text. Editing or deleting the library preset left the applied snapshot intact. The built-in default remained selectable. |
| Timeline and follow | Five alternating native seeks on an 11-dialogue project revealed the corresponding off-screen cards. Disabling Follow Playback preserved the list scroll during playback. Script text rendered at Fit and at higher zoom. Verified 1100 × 760 and 1600 × 900 windows. |
| Raw audio and Edit | Real V1/V2 waveforms played through the native transport. V1 mute/unmute and V2 solo and gain updated actual track state. Repeating handoff left the saved Edit tracks identical. Both script trash controls disabled once generated audio was present in Edit. |
| Casting compatibility | An API-assisted source correction split an affected dialogue while retaining the unaffected translation and its real WAV checksum. Native targeted exchange then changed exactly one affected script row. |

## Windows screenshots

The captures show the actual canonical executable and disposable QA projects. They remain local because distribution rights for the fixture footage were unverified.

- Before (local QA evidence), After (local QA evidence) and side-by-side (local QA evidence)
- Delete Script confirmation (local QA evidence), before re-import (local QA evidence) and validation with retained input (local QA evidence)
- Off-screen dialogue revealed (local QA evidence), timeline zoom (local QA evidence) and narrow docks (local QA evidence)
- Generation running (local QA evidence), cancelled with existing takes (local QA evidence) and missing voice failure (local QA evidence)
- Multiple audio lanes (local QA evidence) and owner review after Edit handoff (local QA evidence)

## Checks and limits

- `cargo build --offline -p filmcraft` succeeded. The executable was launched and left in Script & Dub for review.
- `cargo test --offline -p filmcraft-ui-egui --lib review` passed all four targeted tests. The Explanation backend suite passed 30 tests. The full backend suite passed 76 tests and three subtests, with two existing Voice Studio route-contract failures.
- `cargo xtask ci` stopped on existing repository formatting differences, including untouched engine files. Its later stages did not run.
- Live synthesis exercised VoxCPM2. Per-speaker Fish Speech synthesis was outside this smoke test. FilmCraft history restores script and take visibility, while completed replacement audio is recoverable through the existing take archive.
