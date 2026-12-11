# 05 — Open items and next steps

Ordered by what would change a decision fastest. Nothing here blocks the current
build.

## 1. Needs a real GPU run (cannot be faked)

- **Load and idle-unload a model end to end.** The panel and the preference file
  were verified, but no model was actually loaded, so the timer's effect on VRAM
  (the 0 / 1 / 5 / 10 / 30 min choices) is unproven in this pass. Run one
  short TTS batch, watch `Idle · unloads in m:ss` count down, and confirm the
  worker exits with `nvidia-smi`.
- **Crash during real work.** The leak fix was proven with an idle app. Kill the
  app during a separation or ASR job and confirm the worker and its CUDA context
  disappear.
- **Analysis and generation.** Run `Plan Blocks` → `Run Analysis` on one block,
  and a `Generate Audio` on a translated line, to confirm the take states and
  the `Send audio to Edit` handoff still behave after this pass.

## 2. Needs a pointer and eyes

- Drag a block edge (`studio.visual.B0001.start/end`) and confirm the numeric
  fallback agrees with the drawn range.
- Drag a voice wire from a speaker node to a library voice and back; the QA data
  root has an empty Voice Library, so import or point at the owner's library
  first.
- Confirm the header gear, the wheel-on-percentage and the Detected/Manual
  switch feel right at the owner's window size; the automation proves they work,
  not that they look right.

## 3. Known cosmetic items left alone

- `crates/ui-egui/src/dubforge.rs` and some sibling files are not
  rustfmt-clean (module order, one-line `if let`). Formatting the crate would
  touch Codex's lines broadly, so it was left for a dedicated formatting commit.
- The runtime rows are labelled with their name on Home and with
  `name    state` inside a project; the states are the same strings in both.
- The AI Visual settings block is tall when expanded (the prompt editor alone is
  156 px), which pushes `Plan Blocks` down. It is collapsed by default.

## 4. Explicitly out of scope for this pass

- Edit-milestone work: fit, smart stretch, lip-sync, mix, Premiere XML, a second
  renderer (D-01). The Edit page only verifies source start and natural duration.
- Publishing to GitHub.
- Model downloads, paid APIs, weight re-deployment. The shared model directory
  was not modified.

## 5. Never do these

- Do not kill services this app did not start. On this machine a ComfyUI / MCP
  `python` storm and a shared Fish server were owned elsewhere; they must be
  left alone, and the panel now says so instead of offering an Unload.
- Do not mutate `data/projects/project` (the owner's real project, stage
  `segmented` with one `SEPARATION_FAILED`); use a project copy.
- Do not edit project files by hand while a job is running.
