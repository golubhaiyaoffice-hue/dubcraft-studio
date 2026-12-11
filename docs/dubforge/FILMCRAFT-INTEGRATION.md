# FilmCraft integration

The original local FilmCraft distribution was committed as baseline d739da5. Its included source license and notices are retained. DubForge naming is scoped to the new fork's shell. The project format and compatibility identifier still use FilmCraft's name.

The application reuses docking, Program Monitor, transport, media decoding, wave and thumbnail support in Edit, native edit commands, project serialization and recovery, the mixer, and the export pipeline. New production views live in crates/ui-egui/src/dubforge. The optional dubbing_sequences project reference associates the source-review and dubbed-edit sequences with a single backend slug. Existing FilmCraft projects open through the normal path.

Fresh dubbing sequences import the full source video and source audio. The review sequence can have vocals and background monitoring. The edit sequence imports available background and places existing generated dialogue at source-time starts. Overlapping audio can occupy different tracks. A native project with saved editing decisions opens directly.

A take's WAV is snapshotted under work/filmcraft-takes/<line-id>/<sha256>.wav. Replacing one take uses FilmCraft's media.replaceFootage on its existing media item. Clip identity, movement, gain and trim remain in the edit sequence. Duration changes raise a review message. Separate source and edit sequences allow the automated workflow to keep its source-time references.

FilmCraft exports the active edited sequence. Fitted WAV replacement is an explicit action. Python's proposed video retime plan is pending translation into native sequence edits. See [test results](TEST-RESULTS.md) for the exercised native H.264 export.
