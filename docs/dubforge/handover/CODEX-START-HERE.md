# Codex — start here

You are picking up **DubForge Studio**, the dubbing workspace inside the FilmCraft
repository (`<repo>`, branch `studio`). This folder is the
handover from the backend/architecture pass that followed the 41-finding audit in
`../audit/`.

Read in this order:

| # | Document | Why |
|---|---|---|
| 1 | `01-BACKEND-IMPLEMENTATION-REPORT.md` | what changed in the backend, file by file |
| 2 | `02-API-CONTRACTS-FOR-CODEX.md` | the HTTP contract you code the UI against |
| 3 | `03-MODEL-AND-HARDWARE-ARCHITECTURE.md` | how models, hardware and recommendations work |
| 4 | `04-NATIVE-UI-TASKS-FOR-CODEX.md` | **your backlog**, in priority order |
| 5 | `05-TEST-RESULTS-AND-REGRESSION-REPORT.md` | what is proven and what is not |
| 6 | `06-INSTALLATION-AND-RELEASE-READINESS.md` | how this installs, and what "release" means right now |
| 7 | `07-AUDIT-FINDINGS-RESOLUTION-MATRIX.md` | all 41 findings, one row each |

The audit itself stays in `../audit/`. Finding IDs (`A-01`, `B-03`, `U-09`,
`Q-01`) are stable and mean the same thing in both folders.

## The one-screen summary

- The native backend is now **complete for the Prepare/Casting/Script/TTS
  pipeline** and **honest about everything else**: 82 API paths, of which the
  edit-milestone ones answer `501` with `code: CAPABILITY_DEFERRED` instead of
  `404` or, worse, a fake success.
- `backend/` is under version control (commit `59e8f96`) — A-01 is closed.
- The legacy `<legacy-workspace>` runtime is no longer required; the
  backend starts from this repository alone. An opt-in legacy mount still exists
  for side-by-side comparisons and is off by default.
- There is a **test suite that runs without a GPU** (35 Python tests, real HTTP on
  a loopback socket) plus the existing Rust suites (903 engine, 357 UI).
- There is a **thin operator CLI**: `python -m forge ...` (see `02`, §7).

## What you (the UI owner) should do first

1. `U-04/B-04` — put real **cancel** on the Jobs overlay using
   `POST /api/projects/{slug}/jobs/control`. The backend now honours it for TTS,
   ASR and separation; nothing is pretended.
2. `U-12` — replace the 2-second unconditional polling of 14 endpoints with the
   SSE stream (`GET /api/projects/{slug}/events`). The endpoint exists; the
   client does not use it yet.
3. `U-03/U-09` — Voice Library create/favourite/usage and take **approve** are
   live routes with no widgets. `04` gives exact request bodies.
4. `B-03` — the Edit page renders "Recalculate fit" / "Create fitted audio"
   buttons whose routes answer `501` with a paragraph explaining that fit is the
   Edit milestone. Either disable them with that text, or keep them and surface
   the refusal inline (`U-06`).

## Rules that still hold

- **FilmCraft owns editing, retiming and rendering.** DubForge produces dialogue,
  voices and takes; it does not grow a second timeline, mixer or renderer
  (owner decision D-01).
- **Never fake a result.** If a stage is not implemented, return the deferred
  refusal. Do not invent `segments: []` fit data, empty "success" objects, or
  optimistic job states.
- **Do not touch** `<local>/VoiceStudio`, `<local>/VideoLingo-main`,
  `<local>/Modal\VoxCPM\dubbing_studio_v3`, `<local>/Premiere_XML_Generator`.
- **Do not commit** secrets, user projects (`data/projects`, `qa/`), source video,
  voice references, generated audio, model weights, `.venv`, or `target/`.
- The canonical executable stays `target\debug\filmcraft.exe`; no milestone
  builds.

## Useful commands

```powershell
# backend only
cd <repo>
python -m forge serve                       # http://127.0.0.1:7873
python -m forge doctor                      # health + setup readiness
python -m forge capabilities                # what exists / what is deferred
python -m forge models --task tts           # registry recommendation

# tests (no GPU)
python -m pytest backend\tests -q
cargo test -p filmcraft-engine
cargo test -p filmcraft-ui-egui --lib
# FilmCraft's own `--test it` suite is red on this machine (32-33 failures at
# baseline too) — see 05-TEST-RESULTS-AND-REGRESSION-REPORT.md §5 before running it.

# regenerate the route snapshot after an intentional API change
$env:DUBFORGE_UPDATE_OPENAPI=1; python -m pytest backend\tests -k openapi
```

`python` here means the interpreter that has `fastapi`, `uvicorn` and the rest of
`backend/requirements.txt` installed. In this workspace that is
`<legacy-workspace>\.venv\Scripts\python.exe`, but nothing in the
repository depends on that path any more.
