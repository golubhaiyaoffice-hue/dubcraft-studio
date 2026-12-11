# Task 011 — Script & Dub Native V1

Started from `73a5da6` on `studio`. The local Master Goal was unavailable. The task brief and approved AI Visual architecture guided the implementation. The canonical Windows build is `target/debug/filmcraft.exe`, SHA-256 `4ACAE40273EC745D90C061D78C8EE1D32BF189AE41367A597C4CB326604AED00`.

## Implementation

- The Script dock inherits the saved AI Visual workflow. The shared exchange uses `script/exchange/export`, `validate` and `save` for Dubbing, and `analysis/explain/export` and `analysis/narration` for Explanation. Dubbing retains its exact source IDs, speakers and timing. Explanation accepts external narration IDs and timings under the existing provenance and delivery checks. Writing presets reuse FilmCraft preferences and have their own scope, independent of analysis presets.
- Script cards use the native strip, playhead and revision-aware `script/line/{id}` endpoint. A dirty text draft stays open during playback. Take validity comes from the script, voice reference, provider and saved audio. Previous WAVs are archived on successful replacement or explicit removal. Candidate audio passes the existing checks before it replaces the current take.
- TTS & Generation uses the shared model catalog, Voice Library and `voice-assignments`, `tts/generate`, `tts/regenerate` and `tts/control` routes. Explanation saves a narrator reference independently of the source speakers' Dubbing assignments. Next N submits exact current dialogue IDs to the existing batch engine.
- The FilmCraft review sequence projects individual, current WAVs onto first-free V1, V2 and later overlap lanes. It uses the existing waveform, playback, track controls and selection infrastructure. Source timestamps and measured WAV durations govern placement. Continue to Edit skips already placed dialogue IDs and uses the existing grouped edit operation.
- The existing source-segment reconciliation remains responsible for Casting corrections. When an accepted Explanation narration is active, source Casting publication leaves that narration in place.

## Native Windows verification

| Check | Observed result |
| --- | --- |
| Copy Data and Copy Data + Prompt | Both workflows copied live backend exports. The combined copy used the matching output contract. Created and selected a named writing preset. |
| Dubbing import | A response with no dialogue lines was refused with the prior revision intact. A matching response saved 11 lines and collapsed the exchange. An in-place Hindi text correction survived Save and reopening. |
| Explanation import | Imported three narration segments with new IDs and independent timing on a disposable multi-speaker source project. Selected a shared reference voice as narrator and selected the installed VoxCPM2 model. |
| Real audio generation | Single generated one WAV. Next N generated one further WAV. All Remaining skipped two valid takes and processed one remaining take. The cancellation request reached the backend as that last take finished. Final state was cancelled, with all completed audio retained. |
| Timeline and playback | The first take started at 0.00 s and ran for 2.56 s on V1. The second started at 1.75 s and ran for 1.28 s on V2. The third started at 4.30 s and ran for 1.28 s on V1. Click-to-select and native playback ran. The generated clip context menu regenerated only L500003. All three waveforms returned after reopening. |
| Handoff and workspaces | Continue to Edit opened the existing Editing sequence. The saved sequence was identical after repeating the handoff. Prepare, Casting and AI Visual opened and Script & Dub remained available. |

API-assisted checks on separate disposable copies used the real Casting publication and reconciliation routes. Changing the speaker of the middle raw dialogue split the affected Dubbing segment into three replacement IDs with empty translations. A separate, unaffected segment retained its translation and the exact SHA-256 of its seeded real WAV. Publishing the source speaker correction on an Explanation copy left the accepted narration file byte-for-byte identical.

## Evidence

Captured from the canonical native application on disposable QA projects. The captures remain local because the source footage's distribution rights were unverified.

- Dubbing exchange (local QA evidence) and mismatch refusal (local QA evidence)
- Explanation exchange (local QA evidence) and writing preset (local QA evidence)
- Dubbing cards (local QA evidence) and inline editing (local QA evidence)
- TTS configuration (local QA evidence), generation running (local QA evidence) and clip regeneration (local QA evidence)
- Overlapping raw clips after Save/Reopen (local QA evidence) and Edit handoff (local QA evidence)

## Automated checks and limits

- `cargo build --offline -p filmcraft` succeeded and the resulting executable was launched on Windows.
- `cargo test --offline -p filmcraft-ui-egui --lib review` passed all 4 selected tests.
- The focused Explanation backend suite passed 28 tests. The full backend suite reported 74 passes and 3 passing subtests, with 2 existing Voice Studio route-contract failures in `test_every_ui_route_literal_is_registered` and `test_openapi_route_snapshot`.
- `cargo xtask ci` stopped at the workspace formatting check, which reports existing formatting differences in untouched files, including `crates/engine/src/lib.rs` and `crates/engine/src/resource_history_tests.rs`. Its later checks did not run.
- Live inference covered VoxCPM2 and a shared narrator. Per-speaker Fish Speech generation and cancellation before an active inference returned were not exercised. Follow Playback was toggled during native review, and Generate stayed disabled in an empty timeline region. Generated-audio archive confirmation was not separately exercised.
