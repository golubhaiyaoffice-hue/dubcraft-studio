# 01 — Runtime and worker lifecycle

## The leak that was fixed

Closing or crashing the app could leave the Python backend and its GPU workers
running, holding VRAM and the model ports. Two mechanisms were added; both are
needed because they cover different failure shapes.

**Windows job object.** `job_control.join_service_job(pid)` creates a job with
`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and assigns the child, so the worker dies
when the last handle closes. On this machine the assignment is refused with
`ERROR_ACCESS_DENIED` for the worker's python launcher, so the job object alone
is not sufficient here.

**Parent-death guard (the mechanism that actually works).** `forge/worker/guard.py`
is imported at the start of every worker entry point — separation, ASR (MOSS and
WhisperX), TTS, the GPU daemon and voice import. It polls the service pid it was
given in `DUBFORGE_SERVICE_PID` and exits the process when that pid is gone. It
uses the same non-signalling Windows liveness probe as the rest of the backend,
so it never touches a process it does not own.

`scripts/backend.py` sets `DUBFORGE_SERVICE_PID` for the backend it starts. The
app also asks the service to stop its children on exit
(`prepare_api.cancel_all()`), and a 45 s forced-exit guard keeps a stuck child
from blocking the app's own shutdown.

Backend liveness identity is retried and falls back to the recorded pid, so a
process whose start time cannot be read is not mistaken for dead.

## Idle unload

The interval is stored once per data root in
`<data_root>/projects/.runtime/model-preferences.json` as
`{"retention_seconds": N}`. Accepted values are `0` (keep loaded), `1`
(immediately after a job), `60`, `180`, `300`, `600` and `1800`.

| Route | Meaning |
|---|---|
| `GET /api/models/runtime` | rows plus `retention_seconds` |
| `PUT /api/models/runtime/retention` | `{"seconds": N}`, validated against the list above |
| `POST /api/models/runtime/{engine}/{load\|unload}` | refused while a job is queued or running |

`model_runtime.service()` used to read the saved value into a local that was
thrown away, so every restart fell back to 300 s. It now calls
`load_retention()` at start and on every snapshot, and the sweeper reads the live
global, so a change in the panel applies without a restart.

The Fish server reads the same file (`fish_runtime.retention_setting()`), accepts
the same values, and only ever terminates a server this process started. A
shared or foreign server is reported, never stopped.

## What the panel must say

The panel writes the policy and the state, and never implies an action it cannot
perform:

- Unload, Loading, Unloading, Failed, Processing, Idle with the time left.
- "Ready · shared server" for a server another process owns; its Unload is
  disabled and explains why on hover instead of being sent and refused.
- "Started per job", "External runtime" and "Stopped · previous session ended"
  for runtimes this app does not keep resident.

## Verification

- `pytest backend/tests` → 40 passed, including
  `test_worker_stops_when_the_service_that_started_it_dies`, which failed before
  `DUBFORGE_SERVICE_PID` and passes now.
- A stale backend from an earlier session (pid 45704) was stopped through its own
  `stop` file, not killed.
- The app was launched against a disposable data root and hard-killed with
  `Stop-Process -Force`; the backend was gone within about a second.
- Selected "Immediately after a job" in the panel → the preference file read
  `{"retention_seconds": 1}`; quit and restarted → `GET /api/models/runtime`
  answered `1`; set "After 5 min" → file and panel returned to `300`.

Not verified: an app crash during a real separation, ASR or TTS run, and a real
Load/Unload of VoxCPM2 or Fish (that needs a GPU job, and models were left
unloaded at handover).
