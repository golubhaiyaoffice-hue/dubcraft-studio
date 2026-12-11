# DubForge Studio architecture

The Windows app lives in the isolated FilmCraft 0.20.1 fork at <repo>. The binary is target/debug/filmcraft.exe. Cargo's dev profile is optimized. Local workflows run in the existing native egui and wgpu application.

Home opens Video Dubbing. Prepare, Casting, AI Visual, and Script & Dub are native docking layouts. Edit uses FilmCraft's Editing layout and command registry. Each layout saves its dock arrangement. The four production pages use a shared source-review sequence and playhead. Edit opens the separate sequence in the same .fcproj.

Python owns project metadata, transcript, stable dialogue IDs, speaker and voice assignments, analysis, script revisions, generation, take history, and fit classification. FilmCraft owns clip placement, source in/out, track state, editing history, sequence playback, and final sequence export. The shared identity is the project slug and the dialogue ID attached to each imported take's path.

See [backend adapter](BACKEND-ADAPTER.md) for service isolation and [FilmCraft integration](FILMCRAFT-INTEGRATION.md) for editing semantics.
