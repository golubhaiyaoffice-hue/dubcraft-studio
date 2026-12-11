# 03 — AI Visual and Script & Dub

## AI Visual

The page has two jobs: decide which parts of the video to analyse, and analyse
them. Both were reviewed against a real QA plan (one block, `B0001`, 4.04–12.52 s,
model LFM3-Omni).

Settings (`AI Visual Settings`, collapsed by default) hold the block sizing
(`Preferred block`, `Soft maximum`, `Padding`), `Attempts`, a custom-prompt
switch with the prompt editor, and `Save settings`. Unsaved drafts are keyed by
project and dropped when the saved values change, so the editor never shows a
stale draft over new settings.

Block boundaries are draggable at the edges (`studio.visual.B0001.start/end`) and
each range is also editable with a numeric `DragValue` fallback, so a pointer is
not the only way in.

### Stale plans

A plan is stale when the current inputs (source, options, transcript-derived
snapshot, prompt) no longer match the fingerprint the plan was made with. In that
state the panel:

- shows "Blocks planned from different inputs. Existing results are kept; plan
  blocks again before a fresh analysis." (`studio.visual.stale`), and
- hides the range handles, so an old range cannot be nudged against new inputs.

A changed default prompt is the narrower case and says so
(`studio.visual.prompt-update`). Nothing is deleted: the previous results stay
readable, and `Plan Blocks` regenerates the plan.

`Run Analysis`, `Pause Analysis` and `Retry Failed Blocks` appear only when they
apply (blocks exist / analysis is processing / blocks failed).

## Script & Dub

- `Script Exchange` opens the JSON exchange for the translated script; it is
  disabled until the dialogue workflow is published, with the reason shown.
- `Model Settings` opens the TTS engine selector (`studio.tts.model`, e.g.
  `voxcpm2`) and the engine's own schema fields, driven by the model registry
  rather than a hardcoded list.
- Each row shows `id · start · speaker · take status` and the source text.
  Selecting a row opens the translation editor (`studio.script.line.edit`).
- `Generate Audio` appears only when at least one line has a translation;
  `Retry Failed Audio` only when a take failed; `Send audio to Edit` only when a
  playable take exists. With every line untranslated in the QA project, only
  Exchange and Model Settings were offered — which is correct, not a missing
  button.

## Verification

- AI Visual: `Plan Blocks` and `Run Analysis` were present and enabled on a
  project with a plan. Clicking the collapsed `AI Visual Settings` header
  expanded it and exposed the prompt editor (`studio.visual.prompt`, a multiline
  field at 280×156), so the settings block is not a dead header.
- Stale: saving `ai_visual_options.preferred_s = 16.0` through
  `POST /api/projects/{slug}/settings` made the backend report `stale: true`; the
  panel then showed `studio.visual.stale` and the range handles disappeared.
  Saving the defaults back cleared both. A cheaper-looking shortcut — editing the
  fingerprint in `work/ai_visual/blocks_plan.json` — proves nothing, because
  `get_status` reads `analysis_manifest.json` and resolves the real run directory.
- Script & Dub: row selection exposed the translation editor; Model Settings
  exposed `studio.tts.model = voxcpm2`; the row captions read
  `L500004 · 4.54s · S02 · Missing`, i.e. the take state is real.

Not verified: a real analysis run, dragging a block edge, and a generation run
with translated lines (no GPU job was started; models were left unloaded).
