# 04 — Verification evidence

Every check below was run on 2026-11-28/29 on this machine (Windows, RTX 5080
16 GB, Ryzen 9 9950X) against `target\debug\filmcraft.exe` and a disposable copy
of the QA project:

- data root `target\qa\refinement\casting-data`
- preferences `target\qa\refinement\prefs`
- project `native-transcript-1795198061107` (3 speakers, 3 lines, 1 visual block,
  workflow already published)

The app was driven through the native control channel (`--control 9876
--control-input-only`), so all pointer evidence is ids and rects, not pixels. No
screenshot was interpreted, and none is claimed.

## Static checks

| Check | Result |
|---|---|
| `cargo build --offline -p filmcraft` | success; `target\debug\filmcraft.exe` rebuilt |
| `cargo test --offline -p filmcraft-ui-egui --lib` | 358 passed, 0 failed, 1 ignored |
| `python -m pytest backend/tests -q` | 40 passed |
| `python -m pytest backend/tests -q` with `DUBFORGE_UPDATE_OPENAPI=1` | 40 passed, `openapi_snapshot.json` regenerated for the retention route |

## Process lifecycle

| Check | Result |
|---|---|
| `app.quit` on a running session | app and its backend both gone; no `python.exe` child left |
| Hard kill (`Stop-Process -Force`) of the app | backend gone within about a second, empty backend log |
| Stale backend left by an earlier session (pid 45704) | stopped through its own `stop` file, not signalled |
| `test_worker_stops_when_the_service_that_started_it_dies` | failed before `DUBFORGE_SERVICE_PID`, passes now |

## Runtime panel

| Check | Result |
|---|---|
| Open Models on a 420 px floating window | `studio.runtime.retention` at y=154, three runtime rows and two action buttons visible (before the reorder they were below the fold) |
| Retention options | `studio.runtime.retention.{1,60,300,600,1800,0}` → Immediately / 1, 5, 10, 30 min / Keep loaded |
| Choose "Immediately after a job" | `projects/.runtime/model-preferences.json` → `{"retention_seconds": 1}`; combo text widened to match |
| Restart the app | `GET /api/models/runtime` → `retention_seconds: 1` (the old code discarded this value) |
| Choose "After 5 min" | file and panel back to `300` |
| Fish row (state `shared`) | `studio.models.action.fish_drama3.unload` present but `enabled: false`; no external process touched |
| VoxCPM2 row (state `unloaded`) | `studio.models.action.voxcpm2.load` enabled; not clicked, models left unloaded |

## Shared workspaces

| Check | Result |
|---|---|
| Header gear on Casting (`studio.review.settings`, 18×18 at x=1553) | popup appeared with `studio.review.fit` and `studio.review.visibility.{Background, Dialogue Mapping, Original audio, Vocals}` |
| Wheel `dy 120` over `studio.canvas.scale` | S01 node 164.0 → 170.4 wide; S02/S03 shifted right |
| Click `studio.canvas.scale` | S01 back to exactly 164.0 |
| Detected mapping | `S01 · 1`, `S02 · 1`, `S03 · 1` |
| Manual mapping | `QA Narrator · 0`, `QA speaker one · 2`, `QA speaker two · 1` |
| Publish in Manual with the workflow published | absent; "Dialogue and voices ready" shown instead |
| Voice list in the QA data root | empty, so only "The Voice Library has no saved references." applies |

## AI Visual

| Check | Result |
|---|---|
| Plan present | `Plan Blocks`, `Run Analysis`, block handles `studio.visual.B0001.start/end` |
| Collapsed settings header clicked | prompt editor `studio.visual.prompt` (280×156) appeared |
| Save `ai_visual_options.preferred_s = 16.0` | backend `stale: true`; panel showed `studio.visual.stale` and the range handles vanished |
| Save the defaults back | `stale: false`; notice gone, range handles back |

## Script & Dub

| Check | Result |
|---|---|
| Row caption | `L500004 · 4.54s · S02 · Missing` (real take state) |
| Select a row | translation editor `studio.script.line.edit` (385×49.6) appeared |
| Model Settings | `studio.tts.model` → `voxcpm2` |
| Generate / Retry / Send to Edit | absent because no line is translated and no take exists — correct gating |
| Exchange | enabled; the workflow is published |

## Prepare

| Check | Result |
|---|---|
| Separation tab | `Separation target`, `Separation Settings`, `Re-run separation`, stem delete buttons — all enabled and wired; no placeholder control |
| Transcript tab | `Audio source`, `Re-transcribe`, `Delete transcript`, speaker mode, `Transcription Settings` — all enabled |
| Track controls | mute, solo, gain and drag resize present on every lane |

## Limits of this evidence

- No pixel inspection: layout, spacing and colour were not judged.
- No GPU work: no model was loaded, no separation/ASR/TTS/analysis job ran.
- Voice assignment, block-edge dragging and voice-wire dragging were not
  exercised with the pointer.
- The QA project's `ai_visual_options` now hold the explicit default values from
  the stale test; its fingerprint is unchanged, so behaviour is identical.
