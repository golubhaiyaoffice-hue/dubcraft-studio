# Task 010 report — AI Visual Explanation and narration import

Local commit only; nothing was pushed. Working branch `studio`, baseline
`d1a23e6` ("Task 009.1: Add quick speakers and migrate legacy voice references").

## 1. Baseline and working tree

The tree already contained another agent's Voice Studio work when this task
started:

| Path | State | Owner |
|---|---|---|
| `AGENTS.md`, `crates/ui-egui/src/{dock_ui,dubforge}.rs`, `crates/ui-egui/src/dubforge/casting/canvas.rs` | modified before Task 010 | not this task |
| `.agents/`, `FILMCRAFT-RULES.md`, `docs/dubforge/audit/07-*`, `08-*` | untracked before Task 010 | not this task |
| `docs/dubforge/audit/09-AI-VISUAL-ARCHITECTURE-COMPATIBILITY.md` | written for this task (design constraint) | this task |

`DUBFORGE-MASTER-GOAL.md` is not present in this checkout; only `AGENTS.md`
mentions a Master Goal. The owner's written Task 010 requirements were used as
the specification.

Baseline test run before any change: 2 failures, both pre-existing and caused by
the other agent's new `/api/voice-studio/*` routes not yet being in
`backend/tests/openapi_snapshot.json` and one UI route literal
(`/api/voice-studio/jobs?limit=30`).

## 2. Architecture

```mermaid
flowchart TD
  S[Source video + duration] --> P[Prepare: inspect / optional ASR, separation, casting]
  P --> V{AI Visual mode}
  V -->|dubbing| A1[ai_visual.py<br/>segment-following windows]
  A1 --> R1[master_dubbing.json<br/>review/resume<br/>Script &amp; Dub]
  V -->|explanation| B1[ai_explain.py<br/>duration plan]
  B1 --> B2[one VLM call per block<br/>clip + own audio + optional timed text]
  B2 --> B3[master_explain.json<br/>honest per-block state]
  B3 --> B4[export narration contract]
  B4 --> L[external LLM writes narration JSON]
  L --> N1[narration.py<br/>validate only, no retiming]
  N1 --> N2[allocate L###### Final IDs<br/>policy: narration]
  N2 --> F[work/segments/scene_001.json<br/>work/script/dubbed.json]
  F --> T[TTS: project narrator voice]
```

The full contract is in
[AI-VISUAL-APPROVED-ARCHITECTURE.md](AI-VISUAL-APPROVED-ARCHITECTURE.md).

## 3. Changed modules

| File | Change |
|---|---|
| `backend/forge/tools/ai_explain.py` | new: mode persistence, duration planner, coverage audit, neighbour resize, per-block prompt/parser/run, Master/manifest/status, review journal, export contract |
| `backend/forge/tools/narration.py` | new: validation matrix, publish guard, ID ledger, Final Segments + Script publication through `WriteBatch`, import status |
| `backend/forge/production_api.py` | 11 new routes, `ai_explain_options` in project settings |
| `backend/forge/capabilities.py` | `analysis.explain`, `analysis.narration_import` implemented |
| `backend/tests/test_ai_explain.py` | new, 18 tests |
| `backend/tests/test_contract_api.py` | one route smoke test |
| `backend/tests/openapi_snapshot.json` | only the 8 new paths |
| `docs/dubforge/AI-VISUAL-APPROVED-ARCHITECTURE.md` | approved architecture record |
| `docs/dubforge/audit/09-AI-VISUAL-ARCHITECTURE-COMPATIBILITY.md` | compatibility audit (design constraint) |

## 4. Reused components

`ai_visual._extract`, `ai_visual._infer`, `ai_visual._INFERENCE` (single inference
lock), `ai_visual.MODEL`/`MEDIA_MODE`, `ai_visual.runtime_status`,
`scene_analysis._signature` (fingerprints), `project.load_project`/`save_project`
(CAS), `atomicio`, `manifest.iso_now`, `speakers._lock`, `speaker_storage.WriteBatch`
+ `recover`, `segment.build` output as optional transcript, `script.show`,
`tts._load_lines`, `run_job`/`edit`/`idle` route helpers and the existing
`AnalysisRange` model.

No second model server, no second TTS path, no new framework.

## 5. Sample Dubbing JSON (unchanged shape)

From `data/projects/project/work/ai_visual/runs/a5e69385…/master_dubbing.json`
(trimmed):

```json
{
  "schema_version": "2.0",
  "mapping_mode": "source",
  "speaker_provenance": "single_narrator",
  "analysis_fingerprint": "a5e69385bee294fe9b9b2a2ee7b74d0ccb210bdaa0c09a37192da5d2b9ff6016",
  "analysis_state": "not_started",
  "source_language": "zh",
  "target_language": "hi",
  "model": "LFM3-Omni-2B-Q8_0",
  "workflow_mode": "single",
  "planned_window_count": 6,
  "analysis_windows": [
    {"analysis_window_id": "B0001", "start": 0, "end": 15.012,
     "status": "pending", "human_verified": false,
     "human_review": {"status": "unreviewed"}}
  ]
}
```

`ai_visual.get_status("project")` still returns the same fingerprint, 6 windows
and `not_started`; its Options, prompt, parser, Master and checkpoints were not
touched.

## 6. Sample Explanation JSON (real run)

Plan (62.967 s source, 30 s target):

```json
{"source_key": "…", "revision": 1,
 "blocks": [{"id": "B0001", "start": 0.0, "end": 31.483334},
            {"id": "B0002", "start": 31.483334, "end": 62.966667}],
 "coverage": {"ok": true, "gaps": [], "overlaps": [], "covered_s": 62.966667},
 "plan_fingerprint": "ca393e59…"}
```

Block result (real LFM3 output, trimmed):

```json
{"block_id": "B0001", "start": 0.0, "end": 31.483334, "status": "completed",
 "model": "LFM3-Omni-2B-Q8_0",
 "observations": {
   "setting": "A railway station in Assam, India, with tracks, overhead electric lines, a station platform with a canopy …",
   "actions": "A white-and-orange locomotive approaches the camera … an aerial view shows the locomotive derailed … a map displays the route from Chitpur …",
   "sounds": "A male narrator speaking in Hindi; the train approaching, derailing …",
   "characters": ["a man in a black t-shirt"],
   "uncertainty": "none"},
 "attempts": [{"attempt": 1, "status": "completed", "elapsed_s": 4.094,
               "inference": {"usage": {"prompt_tokens": 12099, "completion_tokens": 261},
                             "finish_reason": "stop"}}]}
```

Exported contract block (trimmed):

```json
{"block_id": "B0001", "start": 0.0, "end": 31.483334,
 "timecode": {"start": "00:00:00.000", "end": "00:00:31.483"},
 "status": "completed", "usable": true,
 "observations": {"setting": "…", "characters": ["a man in a black t-shirt"]},
 "transcript_context": []}
```

Published Final Segment (all internal IDs `L######`; external ID kept as
provenance):

```json
{"line_id": "L500001", "scene_id": "scene_001", "start": 1.0, "end": 10.0,
 "duration": 9.0, "source_text": "", "speaker_ref": null,
 "speaker_mapping": null, "speaker_resolution": "narration", "included": true,
 "source_line_ids": [],
 "narration": {"external_id": "N0001", "block_id": "B0001",
               "analysis_fingerprint": "eea05e69…", "text_sha256": "3b5a2c0e…"}}
```

## 7. Inference evidence

Real local inference, not synthetic: `LFM3-Omni-2B-Q8_0` on llama.cpp
(`b12121`, `llama-server` on 127.0.0.1:9937), RTX 5080 16 GB. Source:
`assam_train_accident_explainer.mp4`, 62.967 s, 720×1280, 30 fps, AAC audio.

| Block | Seconds | Prompt tokens | Completion tokens | Attempt wall | Finish |
|---|---|---|---|---|---|
| B0001 | 0–31.483 | 12 099 | 261 | 4.094 s | stop |
| B0002 | 31.483–62.967 | 11 739 | 322 | 4.093 s | stop |

Whole `plan` + `analyze` call: 8.21 s. Both blocks `completed` on attempt 1,
observations parsed, coverage `ok`. No transcript existed in this project, so
both blocks ran with "No timed transcript is available for this block" — the
bare-video path. Synthetic inference was used only in unit tests (no model
process).

## 8. Narration and TTS status

- Validation of the real export payload: accepted after one deliberately invalid
  probe was rejected (`DURATION_EXCEEDED`, `EXTERNAL_ID_DUPLICATE`); the writer's
  exact timing was preserved.
- Publish: 4 external segments → `L500001`–`L500004`, `policy: "narration"`,
  `speaker_resolution: "narration"`, empty `source_text`, no speaker mapping,
  Script revision 1. A second identical import reused the same Final IDs
  (idempotent), archived the previous documents, and raised the Script revision.
- TTS compatibility: `tts._load_lines` returns all 4 lines with the imported
  text and durations 9.0 s / 9.0 s / 9.0 s / 9.0 s.
- Real TTS: one line (`L500001`) synthesized with VoxCPM2 and the `Story`
  narrator reference — status `generated`, 48 kHz, 62 s wall, generated audio
  5.76 s against a 9.0 s planned slot (recorded separately, nothing trimmed),
  QC `ok` with peak −3.95 dBFS. No second narration-segment builder was used.
- Managed or already-delivered projects are refused with
  `NARRATION_PUBLISH_BLOCKED` (HTTP 409) before anything is written.

## 9. Tests

```
cd backend
python -m pytest -q tests/test_ai_explain.py
# 18 passed

python -m pytest -q "tests/test_contract_api.py::test_explanation_mode_and_contract_routes"
# 1 passed

python -m pytest -q
# 64 passed, 2 failed, 3 subtests passed
```

The two failures are the pre-existing Voice Studio route drift described in
section 1 (`/api/voice-studio/*` still absent from `openapi_snapshot.json`, and
the UI literal `/api/voice-studio/jobs?limit=30`). This task did not add them to
the snapshot because they belong to the other agent's commit; adding only the 8
Task 010 paths keeps the snapshot honest for this change.

## 10. UI

No Rust/egui change and no screenshot: the mode switch and the Explanation panel
are reachable through the new HTTP routes (and were exercised over real HTTP by
the route test). The full Setup → Planned → Running → Done panel is the
following Codex task, as agreed.

## 11. Blockers and deferred

- Managed dubbing projects cannot switch to Explanation; publication refuses
  instead of overwriting a delivery. A migration task is required.
- Multi-scene projects remain single-scene (`scene_001`).
- SRT/Premiere XML export and Edit references for narration are not part of this
  change; the Final Segments spine makes them possible without a second builder.
- The Voice Studio route drift above must be fixed by its owner.
- No push, no model download, no engine change.
