# DubForge refinement progress

Owner-facing log of the refinement pass that follows the audit handover and
Codex's native implementation. Each batch records what was done, how it was
verified, and what is still open. Nothing here claims visual verification that
was not actually performed.

## Batch 0 — recover and checkpoint Codex's work

State found on `studio` after `e240200`:

- 22 modified files and 9 untracked files, 728 insertions and 251 deletions.
- Codex had stopped mid-implementation with no commit, so the work existed only
  in the working tree.

Reviewed rather than trusted:

- `git diff` of all 31 files. No weight, media, cache or credential files were
  part of the change set; `target/` is ignored.
- `backend/forge/prepare_history.py` no longer prunes history. That is the
  owner's requested behaviour, not a regression: saved FilmCraft projects and
  recovery files can reference old versions.
- `backend/forge/project.py` and `backend/forge/fish_runtime.py` now share one
  Windows liveness probe that never signals the process it inspects.
- `backend/forge/tools/tts.py` refuses to overwrite approved audio during a
  batch; single-line regeneration still proceeds.
- `crates/ui-egui/src/dubforge/sequence.rs` replaced the `ffplay` child process
  per preview with in-app WAV playback, which removes the process-leak path.

Verification performed here:

- `python -m pytest backend/tests -q` → 39 passed.
- `cargo build --offline -p filmcraft` → success, `target/debug/filmcraft.exe`
  rebuilt.
- `cargo test --offline -p filmcraft-ui-egui --lib` → 358 passed, 1 ignored.

Repair made during the review:

- `crates/ui-egui/build.rs` read `CARGO_MANIFEST_DIR` with the `env!` macro, so
  a target directory shared with the removed `<baseline-worktree>` worktree baked
  that path into the binary and the About window showed no contributors. It is
  now read at run time. The build is warning-free for this crate.

Checkpoint: commit `295e5b5`, local ref
`refs/dubforge/checkpoints/codex-native-complete`.

## Batch 1 — no work outlives the window

The reported symptom was 93–100% CPU with no visible cause and workers that
kept running after the app was gone. Findings:

- One real orphan existed: backend pid 45704, started 20:13 by a
  `filmcraft.exe` that no longer existed, still serving on a loopback port and
  still holding the repository `data` folder. Writing its `stop` file ended it,
  which proves the parent-death watch was running but had been permanently
  disabled: `identity()` returned nothing during startup, so the check was
  skipped for the life of the process.
- CPU sampled over 5 s at idle right now: DeepCool 30.6%, Task Manager 10.9%,
  `llama-server` 0.6%, `audiocpp_server` 0.3%, every python process 0.3% or
  less. The 93–100% reading is therefore not reproducible at idle; it is
  consistent with a worker that outlived its window.
- No orphaned `ffplay`, `ffmpeg` or model worker was left. Codex's change from
  a spawned `ffplay` per preview to in-app WAV playback already removed the
  most likely per-click leak.

Repairs, all of them real rather than papered over:

1. `scripts/backend.py` retries the parent identity at startup and falls back to
   a pid-existence check, so the parent-death watch can no longer disable
   itself.
2. `job_control.join_service_job` puts every spawned worker in a Windows job
   object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so the kernel ends the
   worker with the service. Wired into `worker/spawn.run_worker` and the
   `model_runtime` daemon.
3. `forge/worker/guard.py` adds a portable parent guard, installed by the
   separation, ASR (MOSS and WhisperX), synthesis, model-daemon and voice-import
   entry points. It watches `DUBFORGE_SERVICE_PID` because a venv `python.exe`
   runs the real interpreter as its own child: watching `getppid()` would watch
   a launcher that lives exactly as long as the worker.
4. Shutdown now cooperatively cancels running jobs when the app is gone and has
   a 45 s hard-exit guard, so one stuck call cannot hold the port, the GPU lock
   and the data folder forever.

Verification:

- `python -m pytest backend/tests -q` → 40 passed.
- New test: a worker whose service crashes with no cleanup exits within about a
  second (guard polling). It failed before the `DUBFORGE_SERVICE_PID` fix, when
  the guard watched the venv launcher.
- Live: started the app against a disposable QA data root, hard-killed the app
  with `Stop-Process -Force`, backend gone within one second, empty backend log.
- The Codex orphan stopped through its own `stop` file before any kill.

Not verified: an app crash during a real separation, ASR or TTS run. That needs
GPU work on a real project and is left to the owner's own run.


## Batch 2 — shared header, mapping modes, idle unload

Casting and Script & Dub now use the Dialogue timeline header for its settings
icon; the body title row is gone on those two pages and remains on the audio
pages. The menu is an anchored popup with a frame stamp, so the click that opens
it no longer dismisses it. The speaker canvas percentage moved into the Speaker
Mapping header: the wheel over it scales the canvas, a click resets it, and the
old "Canvas scale - % +" row is gone.

Casting now has an explicit Detected / Manual mapping switch. Both registries
are read on every refresh, so switching changes nothing on disk: Detected shows
the diarization registry, Manual shows the hand-reviewed copy (seeded from
detection with "Start from detected speakers"). Transcripts and timestamps live
in the script and are shared by both; the detected mapping stays recoverable.
Edits post to the registry the switch names; publishing is offered in Manual,
with a pointer to it from Detected. Manual speaker cards show name, colour,
count and voice; ids stay internal.

Idle unload is now a real setting: the Models panel writes
`PUT /api/models/runtime/retention` (Immediate, 1/5/10/30 min, or keep loaded)
and shows Unloaded / Loading / Processing / Idle (with the time left) /
Unloading / Failed for each runtime. The saved interval was previously read into
a discarded local in `service()`, so it never applied after a restart; it is
loaded now, and 1 s and 30 min were added to the accepted values for both the
VoxCPM2 worker and the Fish server. The timer restarts at the end of every job.

AI Visual says when planned blocks are stale and offers re-planning instead of
letting an old range be adjusted against new inputs.

Verification: `cargo build --offline -p filmcraft` succeeded,
`cargo test --offline -p filmcraft-ui-egui --lib` 358 passed (1 ignored),
`python -m pytest backend/tests -q` 40 passed with the OpenAPI snapshot
regenerated for the new route.

Not verified: pointer interaction on the header icons, wheel-on-percentage and
the mode switch in a real window; that needs the native control interface or the
owner's own inspection.


## Batch 3 — runtime panel, stale analysis, pointer evidence

The Models utility now opens with the runtime controls, not the registry. Its
catalog was eight collapsing rows tall, so on a 420 px floating window the
retention selector and every Load/Unload button sat below the fold and could not
be reached. The registry moved under a "Model registry" heading at the end.

Runtime states are written in the panel's own words instead of the adapter's:
Unloaded, Loading, Unloading, Failed, Processing (a job is running), Ready stays
loaded (Keep), Idle unloads after this job (Immediate), Idle unloads in m:ss,
Ready shared server, Started per job not kept, Started per job not measured,
External runtime not measured, Ready owned by another server, Stopped previous
session ended.

A shared server cannot be stopped from this app, so its Unload button is now
disabled and explains why on hover, rather than offering an action the backend
must refuse with MODEL_OWNED_ELSEWHERE. The retention selector, the Load/Unload
buttons and every runtime row are registered with the control channel, so their
state can be read without a screenshot.

Idle unload was exercised end to end on the disposable QA root:

- selected "Immediately after a job" in the panel, then
  projects/.runtime/model-preferences.json read {"retention_seconds": 1};
- quit and restarted the app: GET /api/models/runtime answered
  retention_seconds 1, which is the value the old code discarded in service();
- selected "After 5 min", and the file and the panel both returned to 300;
- the Fish server is shared on this machine, so its Unload stayed disabled and
  no external process was touched.

AI Visual's stale notice was made observable (studio.visual.stale) and then
proven with real input changes rather than a mutation of internal files: saving
ai_visual_options preferred_s 16.0 through POST settings made the backend report
stale true, the panel showed "Blocks planned from different inputs" and the
block range handles disappeared; saving the defaults back cleared both. The
earlier attempt that rewrote blocks_plan.json's fingerprint proved nothing,
because get_status reads analysis_manifest.json and resolves the real run
directory — worth knowing before anyone tries that shortcut again.

Pointer evidence from the native control channel (ids and rects, not pixels):

- Dialogue timeline gear (studio.review.settings, 18x18 in the panel header on
  Casting) opened a popup containing Fit Timeline and the four lane checkboxes
  (Background, Dialogue Mapping, Original audio, Vocals).
- Wheel over studio.canvas.scale (dy 120) widened the speaker node from 164.0 to
  170.4 and shifted S02/S03; a click on the same control returned it to 164.0.
- Detected and Manual mapping are separate registries, read live: Detected showed
  S01/S02/S03 with 1 line each and no names; Manual showed QA Narrator 0,
  QA speaker one 2, QA speaker two 1. Publish mapping was absent because the
  workflow is already published, and the panel said so instead.
- Selecting a Script & Dub row exposed the translation editor; AI Visual's
  settings, block handles and Plan/Run controls were present; Prepare's
  Separation and Transcript tabs had no disabled or placeholder controls.

Verification: cargo build --offline -p filmcraft succeeded,
cargo test --offline -p filmcraft-ui-egui --lib 358 passed (1 ignored),
python -m pytest backend/tests -q 40 passed.

Not verified: pixel-level appearance (the screenshots were not interpreted), a
real Load of a model or a job run, Casting's voice list (the disposable QA data
root has an empty Voice Library, so only its empty-state message could appear),
and dragging a block edge or a voice wire.
