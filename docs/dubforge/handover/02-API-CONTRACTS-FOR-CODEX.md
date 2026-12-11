# 02 — API contracts for the native UI

Base URL: `http://127.0.0.1:<port>` (default `7873`). All bodies are JSON, all
responses are JSON except the audio routes (`audio/wav` with range support) and
the event stream (`text/event-stream`).

The route inventory below is the one this build actually serves; it is pinned by
`backend/tests/openapi_snapshot.json`, and a route change fails the test suite
until the snapshot is regenerated on purpose.

Conventions:

- **Revision/CAS.** Every mutating project call takes `expected_revision`
  (project or script revision, depending on the route). A mismatch is
  `409 REVISION_CONFLICT`. Never retry by dropping the revision.
- **Idle guard.** Mutating routes call `idle(slug)` first: if a job is running on
  that project you get `400 PROJECT_BUSY` with a next action.
- **Nothing is optimistic.** `POST /stages/…/run` returns a `job_id` immediately;
  the state becomes `running`, then `done`/`failed`/`cancelled`/`paused`. Read
  `GET /api/projects/{slug}/state` or the SSE stream.
- **Errors are structured.** See §8.

---

## 1. Route inventory (82 paths)

### System, jobs, events

| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | readiness; used by the desktop client |
| GET | `/api/capabilities` | implemented + deferred manifest |
| GET | `/api/system/hardware` | `{hardware, profiles}` |
| GET | `/api/system/profiles` | `{profiles}` |
| GET | `/api/system/setup` | readiness checks, blocking list |
| POST | `/api/system/setup/preview` | recommendations for a profile |
| GET | `/api/jobs` | live + durable history (newest last) |
| GET | `/api/jobs/history` | durable only, `{jobs, total, path}` |
| GET | `/api/projects/{slug}/jobs` | that project's jobs |
| POST | `/api/projects/{slug}/jobs/control` | `{action: pause\|cancel}` |
| POST | `/api/projects/{slug}/tts/control` | alias of the same handler |
| GET | `/api/projects/{slug}/events` | SSE, `Last-Event-ID` supported |

### Models

| Method | Path |
|---|---|
| GET | `/api/models` (`?category=`, `?capability=`) |
| GET | `/api/models/{model_id}` |
| GET | `/api/models/runtime` |
| POST | `/api/models/runtime/{engine}/{action}` |
| POST | `/api/models/recommend` |
| POST | `/api/models/validate` |

### Projects and prepare

| Method | Path |
|---|---|
| GET, POST | `/api/projects` |
| GET | `/api/projects/{slug}` |
| GET | `/api/projects/{slug}/state` |
| GET | `/api/projects/{slug}/media` |
| GET | `/api/projects/{slug}/audio/{name}` |
| POST | `/api/projects/{slug}/settings` |
| POST | `/api/projects/{slug}/prepare/settings` |
| POST | `/api/projects/{slug}/prepare/history/checkout` |
| POST | `/api/projects/{slug}/prepare/remove-stem/{role}` |
| POST | `/api/projects/{slug}/prepare/remove-transcript` |
| POST | `/api/projects/{slug}/prepare/retranscribe` |
| PUT | `/api/projects/{slug}/prepare/transcript/{line_id}` |
| POST | `/api/projects/{slug}/stages/prepare_input/run` |
| POST | `/api/projects/{slug}/stages/separation/run` |
| POST | `/api/projects/{slug}/stages/transcribe_review/run` |
| POST | `/api/projects/{slug}/stages/final_segments/run` |
| POST | `/api/projects/{slug}/stages/timing_validate/run` | **501 deferred** |
| POST | `/api/projects/{slug}/stages/timing_apply/run` | **501 deferred** |
| GET | `/api/separation/models` |

### Casting, analysis, script

| Method | Path |
|---|---|
| GET | `/api/projects/{slug}/speakers` (`?mode=ai\|human`) |
| POST | `/api/projects/{slug}/speakers/{action}` |
| GET, POST | `/api/projects/{slug}/voice-assignments` |
| GET, POST | `/api/projects/{slug}/analysis/visual` |
| PUT | `/api/projects/{slug}/analysis/visual/{block_id}/range` |
| GET | `/api/projects/{slug}/analysis/runtime` |
| POST | `/api/projects/{slug}/analysis/cancel` |
| GET | `/api/projects/{slug}/analysis/blocks/{block_id}` |
| POST | `/api/projects/{slug}/analysis/blocks/{block_id}/review` |
| GET | `/api/projects/{slug}/script` |
| PUT | `/api/projects/{slug}/script/line/{line_id}` |
| GET | `/api/projects/{slug}/script/revisions` |
| POST | `/api/projects/{slug}/script/revisions/{revision}/restore` |
| GET | `/api/projects/{slug}/script/export` | **501 deferred** (`script.export_clipboard` → see §6) |
| POST | `/api/projects/{slug}/script/exchange/export` |
| POST | `/api/projects/{slug}/script/exchange/validate` |
| POST | `/api/projects/{slug}/script/exchange/save` |
| GET | `/api/projects/{slug}/segments` |
| GET | `/api/projects/{slug}/workflow/impact` |

### Speech and takes

| Method | Path |
|---|---|
| GET | `/api/tts/engines` |
| GET | `/api/asr/engines` |
| GET | `/api/projects/{slug}/tts/config` |
| POST | `/api/projects/{slug}/tts/generate` |
| POST | `/api/projects/{slug}/tts/regenerate` |
| GET | `/api/projects/{slug}/takes` |
| GET | `/api/projects/{slug}/takes/{lid}` |
| GET | `/api/projects/{slug}/takes/{lid}/audio` |
| POST | `/api/projects/{slug}/takes/{lid}/approve` |
| PUT | `/api/projects/{slug}/takes/{lid}/metadata` |
| GET | `/api/projects/{slug}/takes/{lid}/history` |
| GET | `/api/projects/{slug}/takes/{lid}/history/{take_id}` |
| POST | `/api/projects/{slug}/takes/{lid}/history/{take_id}/restore` |

### Voices

| Method | Path |
|---|---|
| GET | `/api/voice-library` |
| GET | `/api/voice-library/{profile_id}` |
| GET | `/api/voice-library/{profile_id}/audio` |
| GET | `/api/voice-library/{profile_id}/usage` |
| POST | `/api/voice-library/reference` |
| PUT | `/api/voice-library/{profile_id}/reference` |
| POST | `/api/voice-library/{profile_id}/favorite` |
| DELETE | `/api/voice-library/{profile_id}` |

### Editor, QC, delivery

| Method | Path | Notes |
|---|---|---|
| GET | `/api/projects/{slug}/editor` | honest projection; `fit` is deferred |
| GET | `/api/projects/{slug}/qc` | stored-artifact verification |
| POST | `/api/projects/{slug}/qc/verify` | same, writes `exports/qc.json` |
| GET | `/api/projects/{slug}/integrity` | QC with source hashing, `scope: stored-artifacts` |
| GET, POST | `/api/projects/{slug}/render/settings` | **501 deferred** (`mix.render`) |
| GET | `/api/projects/{slug}/export/settings` | **501 deferred** (`export.srt`) |

---

## 2. Deferred capability refusal (501)

```json
{
  "ok": false,
  "code": "CAPABILITY_DEFERRED",
  "reason": "Timing & Fit analysis needs the Edit milestone: it computes per-line fit against the picture, which FilmCraft owns.",
  "next_action": "Use FilmCraft's Edit workspace for this step, or wait for the Edit milestone.",
  "retryable": false,
  "capability": "fit.validate",
  "milestone": "Edit",
  "label": "Timing & Fit analysis",
  "deferred": true
}
```

Client rule: `code == "CAPABILITY_DEFERRED"` → show `reason` verbatim and do not
retry. `retryable` is always `false` here.

`GET /api/projects/{slug}/editor` never refuses — it returns the projection and
declares the gap in `fit`:

```json
{
  "available": false,
  "owner": "FilmCraft",
  "reason": "Timeline, playback, retiming and render belong to FilmCraft's Edit workspace. DubForge exposes dialogue, voices and takes.",
  "state": {"stage": "tts", "status": "idle"},
  "sequence": {"present": true, "project_path": "D:\\…\\studio.fcproj"},
  "dialogues": {"total": 128, "translated": 128},
  "takes": {"total": 128, "ready": 121, "approved": 40},
  "fit_stale": false,
  "fit": {"available": false, "deferred": true, "capability": "fit.validate",
          "reason": "…", "segments": []},
  "project_revision": 14
}
```

`fit.segments` is empty because **no fit plan exists**, not because every line
fits. Render `fit_deferred` copy, not an empty table.

---

## 3. Events (SSE)

`GET /api/projects/{slug}/events`

```
retry: 2000

id: 41
data: {"type":"job.progress","slug":"my-film","job_id":"tts-1795863780","label":"Line 7 of 12","done":6,"total":12,"at":"2026-11-28T16:33:00","id":41}

: heartbeat
```

- Send `Last-Event-ID: <last id>` on reconnect; the server replays the buffered
  tail for that project (bounded at 256 events).
- A subscriber that stops reading is dropped rather than buffered forever.
- Delivery is best-effort: the artifact on disk and `state.json` stay
  authoritative. Keep a slow fallback refresh (30 s is fine); do not build
  correctness on the stream alone.

Event types currently published: `job.started`, `job.progress`, `job.done`,
`job.failed`, `job.control`, `take.approved`, `analysis.reviewed`,
`voice.created`.

---

## 4. Jobs and control

### `GET /api/jobs`

```json
{"jobs": [{
  "job_id": "stage-separation-1795863780935",
  "slug": "my-film", "tool": "stage.separation",
  "status": "running",                       // running | done | failed | cancelled | paused | interrupted
  "started_at": "2026-11-28T16:33:00",
  "finished_at": null,
  "line_id": null,
  "error": null,                             // structured on failure
  "elapsed_seconds": 42,
  "recorded_at": "2026-11-28T16:33:42"
}]}
```

A row that was `running` when the service stopped is reloaded as `interrupted`
with `error.code == "INTERRUPTED"`. It is never reported as finished.

### `POST /api/projects/{slug}/jobs/control`

```json
{"action": "cancel"}
```

| Situation | Result |
|---|---|
| running TTS, ASR or separation, `cancel` | `200 {"ok":true,"requested":"cancel","stage":"separating","note":"The running process is stopped and partial output is removed."}` |
| running TTS, `pause` | `200`, takes effect after the current line |
| running non-TTS stage, `pause` | `400 JOB_CONTROL_UNSUPPORTED` — pause is not real there |
| nothing running | `400 JOB_NOT_RUNNING` |
| bad action | `422` (schema) |

After a cancel the project state becomes `cancelled` and **no** unresolved error
record is written. Completed artifacts are kept; partial ones are removed.

---

## 5. Models and system

### `GET /api/models`

```json
{
  "models": [{
    "id": "voxcpm2", "display": "VoxCPM2", "category": "tts",
    "capabilities": ["tts", "voice_clone"], "languages": ["zh", "hi", "en"],
    "runtime": {"adapter": "tts_engines", "device": "cuda", "kind": "worker"},
    "installation": {"installed": false, "managed": "external",
                     "source": "Configured installation (data/prepare.toml)",
                     "license": "See upstream model licence",
                     "redistribution": "not bundled; user-supplied"},
    "hardware": {"vram_required_mb": 8000, "vram_required_verified": false,
                 "device_types": ["cuda"], "free_vram_mb": 13212, "total_vram_mb": 16303},
    "parameters": {"seed": {"label": "Seed", "default": 123, "min": 0,
                            "max": 2147483647, "step": 1, "type": "integer"}},
    "state": {"available": false, "selectable": false, "resident": false,
              "status": "missing-config", "reason": "…"},
    "evaluation": {"ok": false, "blockers": [...], "unknowns": [...]}
  }],
  "count": 10,
  "categories": ["asr", "tts", "separation", "vision"]
}
```

`state.available == false` means **do not offer it**. `evaluation.blockers` is
what actually prevents use; `unknowns` is what the scan could not establish.

### `POST /api/models/recommend`

```json
{"task": "transcription_multi", "profile": "balanced", "language": "hi"}
```

`task` ∈ `transcription_single`, `transcription_multi`, `tts`, `tts_clone`,
`separation`, `vision`. Response: `{task, profile, language, requires,
recommended, candidates[], error?}`. An unknown task returns `200` with an
`error` object rather than a guess.

### `POST /api/models/validate`

```json
{"model_id": "voxcpm2", "values": {"seed": 5}}
```

`200 {"ok": true, "values": {...}}` or `200 {"ok": false, "code":
"MODEL_PARAMETER_UNKNOWN", "unknown": ["bogus"], "reason": "…"}`.

### `GET /api/system/setup`

```json
{"ready": false,
 "blocking": ["ffmpeg"],
 "checks": {"ffmpeg": false, "ffprobe": true,
            "python_packages": true, "data_root_writable": true},
 "hardware": {...}, "profiles": [...],
 "data_root": "D:\\…\\data", "voice_library": "D:\\…\\data\\voices",
 "models": {"count": 10, "categories": [...]}}
```

`ready` is a conjunction of the checks only. It is **not** a claim that models are
installed — `models.installed` is reported per descriptor.

---

## 6. Script, takes, voices

### `GET /api/projects/{slug}/script/revisions`

`{current, revisions: [{revision, at, label?, lines?}...]}` — exact shape is the
existing tool's; the UI only needs `current` and the list.

### `POST /api/projects/{slug}/script/revisions/{revision}/restore`

```json
{"expected_revision": 12}
```

`200 {"ok": true, "revision": 13, …}`. Captures Prepare history before and after,
so a restore is undoable through the existing history route.

### `GET /api/projects/{slug}/script/export`

Currently returns the script document the clipboard exchange uses
(`{lines: [...], revision, …}`); the *delivery* SRT is `export.srt`, deferred.
If you need "copy this line" behaviour, use the line data from
`GET /api/projects/{slug}/script`.

### `POST /api/projects/{slug}/takes/{lid}/approve`

```json
{"approved": true}
```

`200 {"ok": true, "line_id": "L000123", "status": "approved", …}`. Publishes
`take.approved`. Approval is a human act: never call it automatically after
generation.

### `PUT /api/projects/{slug}/takes/{lid}/metadata`

```json
{"note": "breath too long"}
```

Stored on the take as `note` + `note_updated_at`. Empty string clears it.

### `GET /api/projects/{slug}/takes/{lid}`

`{take: {…, note, audio_missing: bool}}`. `audio_missing` is computed, not stored.

### Voice library

```http
POST /api/voice-library/reference
{"name": "Aarav", "language": "hi",
 "source_path": "D:\\…\\data\\imports\\aarav.wav",
 "transcript": "नमस्ते दोस्तों"}
```

`source_path` **must** resolve inside `<data>/imports`; anything else is
`REFERENCE_PATH_INVALID`. Only `.wav`. Returns `{ok, profile}`.

```http
PUT  /api/voice-library/{id}/reference   {"text": "नमस्ते", "expected_revision": "<rev>"}
POST /api/voice-library/{id}/favorite    {"enabled": true}
GET  /api/voice-library/{id}/usage       → {profile_id, projects: ["slug", …]}
DELETE /api/voice-library/{id}           → 200 {moved_to} or 400 VOICE_IN_USE
```

Delete moves the folder to `<library>/_trash`; nothing is erased. A voice assigned
to any project is refused with the project list.

### Analysis review

```http
POST /api/projects/{slug}/analysis/blocks/{block_id}/review
{"action": "validate" | "save" | "approve", "token": "<block token>", "analysis": {...}}
```

The token comes from the block payload (`GET /api/projects/{slug}/analysis/visual`
or the block route). It prevents reviewing a stale analysis plan.

---

## 7. Operator CLI

`python -m forge …` mirrors the API. Every command prints JSON; a refusal prints
the structured error on stderr and exits `1`.

```
serve [--host --port --log-level]   doctor            capabilities
hardware                            models [--category] [--task]
projects                            project SLUG      state SLUG
script SLUG                         takes SLUG        qc SLUG [--verify]
jobs [SLUG]                         cancel SLUG       pause SLUG
stage SLUG NAME                     tts SLUG [--line L000123] [--force]
events SLUG
```

`stage NAME` ∈ `prepare_input`, `separation`, `transcribe_review`,
`final_segments`, `tts`. Base URL resolution: `--url`, then `FORGE_URL`, then
`http://127.0.0.1:<FORGE_PORT or 7873>`.

---

## 8. Error vocabulary

Single shape for every refusal:

```json
{"ok": false, "code": "PROJECT_BUSY", "reason": "…",
 "next_action": "…", "retryable": false}
```

| HTTP | Meaning | Codes you will see |
|---|---|---|
| 400 | the request cannot be satisfied as asked | `PROJECT_BUSY`, `JOB_NOT_RUNNING`, `JOB_CONTROL_UNSUPPORTED`, `JOB_CONTROL_INVALID`, `PROJECT_SLUG_INVALID`, `REFERENCE_PATH_INVALID`, `REFERENCE_FORMAT_INVALID`, `REFERENCE_MISSING`, `VOICE_IN_USE`, `VOICE_DELETE_REFUSED`, `TAKE_ID_INVALID`(422) |
| 404 | the thing is not there | `PROJECT_NOT_FOUND`, `TAKE_MISSING`, `VOICE_PROFILE_MISSING`, `MODEL_UNKNOWN` |
| 409 | someone else moved first | `REVISION_CONFLICT` |
| 422 | schema/path validation | FastAPI body errors, `TAKE_ID_INVALID` |
| 501 | this build does not do that | `CAPABILITY_DEFERRED` (with `capability`, `milestone`, `deferred`) |
| 500 | a real bug | no code — report it |

Rules for the UI: show `reason` as the message, `next_action` as the remedy, and
never retry when `retryable` is `false`. A `401` means `FORGE_TOKEN` is set and
the client is not sending it.
