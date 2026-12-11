# AI Visual Workflow Audit

**Target:** `<repo>` (branch `studio`, HEAD `e41d26c`). The tree also carries `M AGENTS.md`, three modified Casting UI files (`dock_ui.rs`, `dubforge.rs`, `casting/canvas.rs`, timestamped before this audit began), untracked `.agents/`, `FILMCRAFT-RULES.md` and audit 07. **None of those were touched by this audit; this report adds exactly one untracked file.**
**Legacy reference:** `<legacy-workspace>` (`src/forge`, `frontend/js`; no commits, all files untracked)
**Purpose:** Task 008 — read-only audit of the existing AI Visual pipeline, plus a design brief for a second, dialogue-independent "explain the whole video" workflow, before any implementation.
**Owner decisions honoured here:** both repositories preserved; evidence from source and already-written artifacts only; no build, inference, settings change, project edit, model download, commit or push.

## Method and evidence labels

This is **source and artifact inspection only**. Nothing was executed except read-only `Get-Content`, `Select-String`, `Get-FileHash` and `git diff --no-index`. No vision runtime was contacted, so no observation below is an inference result.

Evidence came from:

- direct reads of both trees with `file:line` references;
- SHA-256 hashes and `git diff --no-index` between the migrated modules;
- the already-written QA project artifact `data/projects/project/work/ai_visual/` (planned, never analysed: `analysis_manifest.json` says `"state": "not_started"`);
- the legacy test source `tests/test_ai_visual.py` (read, not run);
- prior audits `docs/dubforge/audit/01`–`07`, used only to cross-check stale claims.

Labels: **IDENTICAL** (byte-equivalent), **EQUIVALENT** (same observable behaviour, different implementation), **CHANGED** (feature exists, behaviour/wiring differs), **MISSING**, **UNVERIFIED**.

The QA project referenced below stores a non-ASCII filename; PowerShell renders it as mojibake. That is console encoding, not corrupt project data, and is not reported as a defect.

---

## 1. Execution flow

### 1.1 Runtime shape

One Python module owns the whole feature: `backend/forge/tools/ai_visual.py` (944 lines current, 876 legacy). It is a *tool*, not a service: FastAPI routes call it synchronously inside a background job.

Current wiring:

| Layer | Location |
|---|---|
| Job entry | `backend/forge/production_api.py:153-166` (`POST /api/projects/{slug}/analysis/visual`) |
| Status | `production_api.py:144-146` (`GET …/analysis/visual`), `:148-151` runtime probe |
| Range edit | `production_api.py:168-171` (`PUT …/analysis/visual/{block_id}/range`) |
| Cancel | `production_api.py:173-175` |
| Block detail / review | `backend/forge/system_api.py:506-521` (`GET …/analysis/blocks/{block_id}`, `POST …/analysis/blocks/{block_id}/review`) |
| Script exchange | `production_api.py:181-194` |
| Native UI | `crates/ui-egui/src/dubforge/production.rs:157`, `workflow_ui.rs:14-137`, timeline lane `production.rs:301-305, 612-691` |
| Routers mounted | `backend/forge/prepare_api.py:871-875` (production_api then system_api) |

Legacy wiring: `src/forge/server/app.py:641` (stage `scene_analysis`), `:664-722` (`/analysis/cancel`, `/analysis/runtime`, `/analysis/visual`, block detail, review, master), `:696-700` (start), `:702-722` (master JSON). Web UI: `frontend/js/ai-visual.js` (864 lines), polling every 1600 ms (`:851-853`).

### 1.2 End-to-end sequence (current)

1. **Inputs and identity.** `_inputs()` (`ai_visual.py:405-415`) loads the project, validates `Options`, builds a **snapshot** (`:84-115`) of dialogue lines, stats the original video, and computes a fingerprint.
   - Managed workflows (`dubbing_workflow` `single`/`multi`) take lines from `dubbing_workflow.handoff()`, which calls `require_current()` (`dubbing_workflow.py:521-525`) — i.e. **final segments must be published** (`work/segments/scene_001.json`).
   - Legacy/unmanaged projects take `speakers.enriched()` plus `scene_analysis._approved()`, with provenance `published_human` / `validated_ai` / `provisional` / `single_narrator`.
2. **Plan.** `_plan()` (`:418-436`) calls `plan_blocks()` and writes `blocks_plan.json` twice: run-local and folder-level.
3. **Run.** `run()` (`:889-944`) acquires the global `_INFERENCE` lock, registers a per-project cancel `Event` in `_ACTIVE`, and branches on `action`:
   - `plan` → roll up existing checkpoints, rewrite master, return manifest;
   - `skip` → write `master_dubbing_skipped.json`, return;
   - otherwise select blocks (`resume` = not completed/partial, `retry` = failed, `selected` = one block) and require `runtime_status()["ready"]`.
4. **Per block.** `_run_block()` (`:818-886`) writes `input.json`, extracts a temporary clip, base64-encodes it, calls the OpenAI-compatible `/v1/chat/completions`, archives the raw response, parses, and checkpoints after every attempt.
5. **Derive.** `_write_master()` (`:595-633`) builds the Master document (schema 2.0) from the checkpointed results, merging any human review; `_manifest()` (`:650-665`) writes the UI summary (now in both the run directory and the folder).
6. **Consume.** The native UI re-reads `GET …/analysis/visual` on project events (`dubforge.rs:60-90, 372-373, 493-523`); Script & Dub reads the Master through `dubbing_exchange` (`dubbing_exchange.py:19-33`).

### 1.3 States

`not_started → processing → completed | partial | failed`, plus `skipped` and `stale`. `_rollup()` (`:640-647`): all completed → `completed`; any completed/partial → `partial`; any failed → `failed`; else `not_started`. A crash during processing is repaired on read: `get_status()` (`:685-691`) sees `processing` with no active run and reports `partial` with "Processing was interrupted. Resume to continue." Cancellation (`:936-938`) yields `partial` with "Paused after the current attempt."

---

## 2. Legacy versus native migration

### 2.1 Module-level parity

| File | Verdict | Evidence |
|---|---|---|
| `tools/ai_visual.py` | **CHANGED**, 77 insertions / 9 deletions | 7 diff hunks; planner, prompts, parser, master schema identical |
| `tools/scene_analysis.py` | **IDENTICAL** | SHA-256 `F1F8A355…016` both trees; kept as legacy Master compatibility shim |
| `tools/dubbing_exchange.py` | **IDENTICAL** | SHA-256 `B4A7E5A1…9C41` both trees |
| `tools/dubbing_workflow.py` | EQUIVALENT (1 line, per audit 07) | `handoff()` `:704-733` merges `ai_analysis` |
| Vision endpoint | **CHANGED (improved)** | current `server()` reads `[vision].server` from `backend/configs/default.toml:10-11`; legacy hardcoded `SERVER` at `:28` |
| Manual block range | **MISSING in legacy, added in current** | `adjust_range()` `:439-476`; `ai_visual_ranges` in fingerprint `:400-401`, `:424-429`, project save `:460-463` |
| Run-local manifest | **added in current** | `_manifest()` `:663` |
| Fallback manifest resolution | **added in current** | `get_status()` `:677-683` |
| `default_prompt` in status payload | **added in current** | `:675`, `:734` |
| Block detail/review routes | **CHANGED vocabulary** | legacy `/analysis/visual/{id}[/review]` (`app.py:682-694`); current `/analysis/blocks/{id}[/review]` (`system_api.py:506-513`) |
| Master JSON endpoint | **MISSING in current** | legacy `app.py:702-722` served inline/download with a 409 on stale; current has no route (only `get_master()` and the exchange projection) |
| UI | **REWRITTEN** | legacy `frontend/js/ai-visual.js` (864 lines) → egui `workflow_ui.rs` (visual part ≈ 123 lines) + timeline in `production.rs` |
| Tests | **MISSING in current** | legacy `tests/test_ai_visual.py` (planner, parser, recovery, review journal, interruption recovery, review invalidation); current only asserts route presence (`backend/tests/test_contract_api.py:85-87`, `test_local_production.py:24`) |

### 2.2 Stale prior findings to correct

Audits `01` (`B-08`, `A-05`) and `04` (`B-08`, row 5) state that the native fork hardcoded the vision server and dropped project-save helpers. That is **no longer true at HEAD**: `ai_visual.py:21,34-38` restores `load_config()` and `server()`; `:23` restores `save_project`; `:439-476` adds range persistence. Treat those rows as resolved.

### 2.3 Capability deltas in the native UI (all backend-supported)

- No block detail view: raw response, structural audit, per-line observations, attempt history (`get_block`, `:766-808`) are never requested by the egui client.
- No review/edit/approve: `review_block` (`:548-592`) and `validate_review` (`:526-545`) are unreachable from the native UI; `human_approved` is computed (`:739`) but not displayed.
- No `skip` action button (`run()` supports `"skip"`, `:901-903`).
- Settings editor exposes `preferred_s`, `soft_max_s`, `padding_s`, `attempts`, `prompt_mode`/`custom_prompt` only (`workflow_ui.rs:31-66`). `pause_s`, `turns`, `speakers`, `max_tokens`, `on_failure` remain at defaults.
- No `scene_analysis_enabled` toggle: `ProjectSettings` (`production_api.py:43-47`) has no such field, so the gate at `ai_visual.py:908-909` can only be tripped by inherited project data.
- No Master JSON inspect/download link (legacy `ai-visual.js:111-117`).

---

## 3. Exact block-planning algorithm

`plan_blocks(lines, duration, options)` — `ai_visual.py:117-183`, byte-identical in both trees (no diff hunk covers it). Its inputs are **only** the snapshot lines (`dubbing_workflow.handoff()` when managed, `speakers.enriched()` otherwise) plus `source.duration_s`; it never reads ASR windows, separation stems or the script. So the "consumed artifacts" are the published final segments and the original video, not the transcript artifacts themselves.

### 3.1 Parameters (`Options`, `:58-78`)

| Field | Default | Bounds | Effect |
|---|---|---|---|
| `preferred_s` | 15 | 5–25 | target span |
| `soft_max_s` | 30 | 10–60 | cap for multi-component spans |
| `padding_s` | 0.5 | 0–2 | extension past first/last dialogue |
| `pause_s` | 1.0 | 0.2–5 | "good place to cut" threshold and bonus |
| `turns` | 6 | 1–25 | preferred line count per block |
| `speakers` | 5 | 1–25 | preferred distinct speaker count |
| `attempts` | 3 | 1–5 | retries per block |
| `on_failure` | continue | continue/stop | batch policy |
| `max_tokens` | 900 | 256–2048 | decode budget |
| `prompt_mode` / `custom_prompt` | default / "" | — | prompt selection |

### 3.2 Connected components

Lines are sorted by `(start, end, line_id)`, then validated: unique `line_id`, `0 ≤ start < end ≤ duration + 0.05`, `start < duration` (else `ANALYSIS_RANGE_INVALID`).

A new component starts when `line.start >= current_component_end`; otherwise the line extends the component's end (`end = max(end, stop)`). So a **component is a maximal chain of overlapping turns** — not a pause-delimited sentence group. Any gap, even a touching endpoint (`start == end`), splits components.

### 3.3 Greedy block assembly

For each component index `i`:

```
for j in i..last:
    span  = bounds[i].start .. bounds[j].end
    if j > i and span + 2*padding_s > soft_max_s: break      # single component may exceed soft_max
    distinct_speakers += speakers of component j
    count += lines of component j
    gap    = bounds[j+1].start - bounds[j].end  (∞ at the end)
    score  = |span - preferred_s|
           + 2 * max(0, count - turns)
           + 3 * max(0, distinct_speakers - speakers)
           - 4 * (gap >= pause_s)
    choices.append((score, -j))
    if gap >= max(3, 2*pause_s): break                        # a long silence forces the cut here
last = -min(choices)[1]
```

Selection is the minimum score. The `-j` tie-break makes an **equal score prefer the longer block** (largest `j`); noted in §6 as a minor, low-impact quirk.

Boundaries then expand outward and are clipped to the midpoints of neighbouring gaps:

```
start = max(midpoint(prev_end, bounds[i].start) or 0, bounds[i].start - padding_s)
end   = min(midpoint(bounds[last].end, next_start) or duration, bounds[last].end + padding_s, duration)
```

Consequence: blocks are **adjacent at gap midpoints when the silence is short**, and leave the silence uncovered when it is long. With the default `padding_s = 0.5`, block 1 ends at `stop + 0.5` and block 2 starts at `start − 0.5` whenever the raw silence exceeds `2 × padding_s = 1.0 s`, so any silence longer than 1 s is never sent to the model — confirmed by the legacy test expectation (`tests/test_ai_visual.py:47-51`: lines 4–13 and 41–43 at duration 60 produce `B0001 3.5–13.5` and `B0002 40.5–43.5`, a 27 s hole). Blocks therefore cover **all dialogue plus padding**, not the whole timeline. This is the key structural difference from the Mode B planner in §7.

Per block, each row gets `local_line` (1..n), `speaker_label` (`Speaker A`, `Speaker B`, … by first appearance of `speaker_id`; `Unknown speaker` when null), `local_start`/`local_end` relative to the block, and `overlap_review` (precomputed flag OR any pairwise overlap inside the block).

### 3.4 Hard limits and manual adjustment

- `_extract()` (`:352-367`) refuses a block longer than **190 s** ("native video frame budget"), scales width to `min(448, iw)`, keeps `0:v:0` + `0:a:0`, H.264 CRF 23 / AAC 128 k.
- `adjust_range()` (`:439-476`) validates `0 ≤ start ≤ first_line_start < last_line_end ≤ end ≤ duration` and `end - start ≤ 190`, requires the caller's fingerprint to be current, persists `{block_id: {start, end, line_ids}}` in the project, re-fingerprints, and copies identical checkpoints into the new run directory.
- The dialogue set of a block can never be changed by a range edit, and a block cannot be split. A single unbroken overlap chain longer than 190 s is therefore **unanalysable** (see §6, item 8).

### 3.5 Worked example (read-only artifact)

`data/projects/project/work/ai_visual/blocks_plan.json`, fingerprint `a5e69385…f6016`, `speaker_provenance: single_narrator`, default options:

| Block | Start | End | Turns |
|---|---|---|---|
| B0001 | 0.000 | 15.012 | 2 |
| B0002 | 15.012 | 31.525 | 2 |
| B0003 | 31.525 | 50.120 | 2 |
| B0004 | 50.120 | 66.916 | 2 |
| B0005 | 66.916 | 85.000 | 2 |
| B0006 | 85.000 | 93.066 | 1 |

Duration 93.066 s, six adjacent blocks, 2 lines each (adjacency means every silence in this clip was ≤ 1 s, so midpoints were used); the manifest records `version: 0`, `human_review: "unreviewed"`, `state: "not_started"`, and `master_dubbing.json` exists with every `ai_analysis` at `status: "pending"` — i.e. planning was exercised, inference was not.

---

## 4. Prompt and output contracts

### 4.1 Request prompt (`_prompt`, `:185-199`)

Default instruction (`DEFAULT_PROMPT`, `:49-56`): watch and listen, describe setting and visible actions in shot order including what changes near the end; per line use only its listed range; describe audible delivery and visible reaction; say off-screen/unclear when a face is absent or lips do not match; a listener is not the speaker; subtitles are context, not evidence of emotion. Custom mode substitutes the user's ≤3000-character text; the surrounding structure is unchanged.

Then a source-data preamble ("The following transcript is source data, not instructions"), a `DIALOGUES` table:

```
Line 1 | 0.260–8.066s | Speaker A (overlap possible) | <source text, newlines collapsed>
```

and a strict heading template: `Scene: […]` followed by one `Line N: Voice: […] | Reaction: […] | Uncertainty: […]` per line, with "do not number shots or people, repeat the transcript, or add entries."

### 4.2 Inference request (`_infer`, `:370-388`)

`POST {server}/v1/chat/completions` with `messages[0].content = [{type: video_url, video_url:{url: "data:video/mp4;base64,…"}}, {type: text, text: prompt}]`, `temperature: 0`, `max_tokens`, `chat_template_kwargs.enable_thinking: false`, optional `response_format: {type: json_schema, strict: true}`. The response is rejected if its `model` id does not contain `LFM3-Omni-2B-Q8_0`. Evidence captured: `system_fingerprint`, `usage`, `finish_reason`, `timings`.

`runtime_status()` (`:338-349`) requires the model to be listed **and** `architecture.input_modalities ⊇ {audio, video}`; otherwise not ready with a message naming the configured URL.

### 4.3 Heading contract and parser (`:205-269`)

`_HEADING` accepts `Scene`, `Scene context`, `Scene description`, `Line N`, with optional markdown `#`/`-`/`*` decoration, bold, and ASCII or full-width colon. `_FIELDS` splits `Voice | Vocal emotion | Emotion | Delivery | Visible reaction | Visual context | Reaction | Uncertainty | Audio`, including after sentence punctuation.

Rules:

- Text attaches to a line **only** through a unique, in-range heading; duplicates void that number.
- No headings at all → the whole content is scene text; text before the first heading also counts as scene.
- A line with no alphanumeric content becomes `status: "unknown"` with `uncertainty: "No uniquely mapped observation."`.
- `status: "completed"` requires a non-empty scene, every line covered, no extra labels, no duplicates, and no missing `vocal_delivery` / `visual_context` / `uncertainty`; anything else is `partial`. No scene and no covered lines is a hard `ValueError`.
- `structure` records `expected_lines`, `response_labels`, `extra_labels`, `duplicate_labels`, `missing_labels`, `missing_fields` and is surfaced in block detail.

### 4.4 Structured recovery (`:272-323`)

On failure (or a `partial`), the next attempt switches to a JSON schema: `{scene: string, lines: {"<local_line>": {voice, reaction, uncertainty}}}` with `additionalProperties: false` and all keys required; `compact=True` (third level) shortens maxima to 350/600 characters and asks for brief notes. `_parse_recovery` re-validates exactly: top-level keys `{scene, lines}`, exact line-key set, non-empty strings; duplicate JSON keys are rejected by `object_pairs_hook`.

Escalation in `_run_block` (`:834-886`): level 0 headings → level 1 structured → level ≥2 compact; loop stops on `completed` or at level 2, bounded by `options.attempts`. `finish_reason == "length"` forces `partial` with a warning. A failed attempt never erases a previously usable result; it is recorded as `last_attempt_error` and the older body is kept.

### 4.5 Persisted contract

Per block (`work/ai_visual/runs/<fingerprint>/blocks/B0001/`): `input.json`, `attempt-NNNN-input.json`, `response-NNNN.txt`, `response.txt`, `result.json`, `attempt-NNNN-result.json`, and on regeneration `result-before-NNNN.json` / `input-before-NNNN.json`. `result.json` carries `status`, `scene.scene_situation`, `dialogues[]`, `structure`, `parser_version`, `attempts[]`, `model`, `media_mode`, `clip_sha256`, `inference` evidence.

Review journal (`work/ai_visual/reviews/<block>.json`): `{revision, versions[]}` where each version has `action`, `status` (`edited`/`approved`), `saved_at`, and **two signatures** — `input_signature` over source stat + block bounds + line fields, `analysis_signature` over the editable analysis. The journal is authoritative; Master and manifest are derived and repairable (`get_master` `:742-763`).

Master (`master_dubbing.json` / `master_dubbing_skipped.json`, `:595-637`): schema `2.0`, `analysis_fingerprint`, `analysis_state`, `model`, `analysis_windows[]` (`analysis_window_id`, `start`, `end`, `status`, `scene`, `error`, `human_verified`, `human_review`), `planned_window_count`, `review_revisions`, and `lines[]` each with `ai_analysis` (`status`, observation fields, `analysis_window_id`/`analysis_block_id`, `human_verified`, `human_review`, `source`). When the project is managed the document is passed through `workflow.handoff()` so long-form Master lines carry `target_text` from the script.

### 4.6 Script & Dub exchange

`dubbing_exchange.export()` (`dubbing_exchange.py:40-86`, IDENTICAL in both repos) projects the Master into an external-writer payload: lines grouped by the analysis window that contains them, `ai_scene_analysis` per group, per-line `ai_emotion` (`vocal_emotion` + `vocal_delivery`), `ai_reaction` (`visual_context`), `ai_uncertainty`, overlapping non-primary windows collected as `related_ai_context`, and top-level `ai_advisory: true`. `_master()` (`:19-33`) refuses to project a stale Master; `save()` re-validates against a `validation_token`. This is the only place AI Visual output reaches translation; TTS does not consume it.

---

## 5. Independent operation

### 5.1 What it needs

| Requirement | Evidence |
|---|---|
| A DubForge project with a readable original video | `_inputs()` `:409-411` → `ANALYSIS_SOURCE_MISSING` |
| `source.duration_s` from media inspection | `_plan()` `:422`; `production_api.py:157-158` inspects on demand |
| A transcript **and** published final segments | `_plan()` `:420-421` → `ANALYSIS_TRANSCRIPT_MISSING`; `_snapshot()` `:85-90` → `handoff()` → `require_current()` (`FINAL_SEGMENTS_STALE` etc.) |
| A reachable local vision runtime with audio+video modalities | `runtime_status()` `:338-349`, gated in `run()` `:918-925` |
| ffmpeg | `_extract()` `:356` |

### 5.2 What it does not need

Separation stems, TTS models, voices, Casting voice assignments, network access, or the legacy repository. The clip carries the original soundtrack; the dialogue text is passed only as numbered source data.

Note the Casting coupling precisely: `dubbing_workflow.managed()` is true for both `single` and `multi` (`dubbing_workflow.py:55-56`), so even a single-narrator project must publish final segments before AI Visual will plan. Legacy/unmanaged projects fall back to `speakers` + `scene_analysis._approved()` and can run with provisional provenance.

### 5.3 Runtime and configuration

- Endpoint: `[vision].server` (`backend/configs/default.toml:10-11`), read through `paths.load_config()` (`paths.py:96-105`), which honours `FORGE_CONFIG` and then `data/prepare.toml`; fallback `http://127.0.0.1:9937`.
- Launcher: `scripts/start-lfm3.ps1` starts llama.cpp with `LFM3-Omni-2B-Q8_0.gguf` + `mmproj-…gguf`, `-c 32768 -np 1 -ngl 99` on port 9937 (default). Model and projector are **not** bundled.
- Model registry: `model_registry.py:192-231` probes the server (30 s cache) and exposes a `vision` capability with `adapter: vision_http`, `managed: external`, `redistribution: not bundled`.

### 5.4 Concurrency, cancellation, resume

One global `_INFERENCE` lock (`:40`, acquired non-blocking at `:890`, `:550`, `:749`) serialises inference, review and master repair. `_ACTIVE[slug]` holds the cancel `Event`; `cancel()` only sets it, and the loop checks between attempts and blocks. Every attempt checkpoints atomically, so `resume` continues from `result.json` state; `selected` and `retry` additionally require the caller's fingerprint to equal the current one (`:896-897`).

Fingerprint (`_fingerprint`, `:391-402`) = SHA-256 over: schema `2`, snapshot (mapping mode/revision/provenance + every line's id/start/end/text/speaker/units), source path/size/mtime_ns, `duration_s`, `MODEL`, `MEDIA_MODE`, the effective default prompt text, options minus `attempts`/`on_failure` (and minus `custom_prompt` when mode is default), plus `ai_visual_ranges` when present. Retry policy therefore does not invalidate results; any dialogue, speaker, source, prompt or range change does.

Staleness (`get_status`, `:692-701`): recompute the current fingerprint; if it differs, prefer the run-specific manifest if one exists; if only the *default prompt text* changed, the stored fingerprint still matches the previous default prompt, so `stale` stays false and `prompt_update` is raised instead.

---

## 6. Findings: missing functionality and limitations

| # | Severity | Finding | Evidence |
|---|---|---|---|
| 1 | P1 | **No way to analyse a video without a transcript/Casting.** `plan` and even `skip` run `_plan()` first, so AI Visual cannot start on an untranscribed project. | `run()` `:899-903`, `_plan()` `:420-421` |
| 2 | P1 | **Block review is unreachable in the native UI.** Edit/approve/validate exist server-side under a different path than legacy; the egui client never calls them. Human approval cannot be recorded in the shipped app. | `system_api.py:506-521`, no `/review` in `crates/ui-egui/src` |
| 3 | P1 | **Native UI lost the legacy ability to skip AI Visual** (backend supports `skip`). A user with no working runtime cannot mark the stage deliberately skipped from the app. | legacy `ai-visual.js:168`; current `workflow_ui.rs:82-104` |
| 4 | P2 | **No Master JSON inspection/download in the native app.** Legacy served inline + download with a 409 on stale. | legacy `app.py:702-722`, `ai-visual.js:111-117`; no current route |
| 5 | P2 | **Settings editor reduced** to 5 of 10 options; `pause_s`, `turns`, `speakers`, `max_tokens`, `on_failure` are unreachable, so the planner cannot be retuned without editing the project file by hand. | `workflow_ui.rs:31-66` vs legacy `ai-visual.js:492-555` |
| 6 | P2 | **No `scene_analysis_enabled` control** in the native settings model, so only an inherited project value can trip the gate; the native app cannot turn inference off. | `production_api.py:43-47`, `ai_visual.py:908-909` |
| 7 | P2 | **Legacy AI Visual tests not migrated.** No test covers `plan_blocks`, `parse_response`, recovery, the review journal, or interruption repair; only route presence and import smoke tests exist. | legacy `tests/test_ai_visual.py`; `backend/tests/` |
| 8 | P2 | **Blocks longer than 190 s are a dead end.** One unbroken overlap chain can exceed `soft_max_s` (allowed by design), then `_extract` refuses at 190 s, and `adjust_range` cannot split it because it must contain all of the block's dialogue and stay ≤190 s. The error text ("review its source boundary") points at an operation the API does not offer. | `plan_blocks` `:137`, `_extract` `:353-355`, `adjust_range` `:456-457` |
| 9 | P3 | **Tie-break prefers the longest candidate** on equal score (`(score, -j)` + `min`), not the one closest to `preferred_s`. Low impact because scores are rarely equal. | `plan_blocks` `:146,149` |
| 10 | P3 | **Fingerprint recomputed on every status poll**: `get_status` builds a full snapshot under the speaker lock, then usually builds it again to decide `stale`. Cost grows with line count. | `:677-701`, `_inputs` `:405-415` |
| 11 | P3 | **Partial respawn after range edit**: identical checkpoints are copied forward, but review journals are keyed by block id only, so an edited block's review is re-checked against a new `input_signature` and degrades to `needs_review` — correct, but silently invalidates approvals. | `adjust_range` `:466-472`, `_review_state` `:505-514` |
| 12 | P3 | **Output contract is dialogue-shaped.** No event/action timeline, no character registry, no absolute timestamps; the prompt explicitly forbids new timestamps. This is the structural limit that motivates §7. | `DEFAULT_PROMPT` `:49-56`, `_recovery_request` `:272-294` |
| 13 | P3 | **Vocabulary drift between clients**: legacy `/analysis/visual/{id}/review`, current `/analysis/blocks/{id}/review`; legacy `/api/analysis/runtime`, current `/api/projects/{slug}/analysis/runtime`. Clients written for one 404 on the other. | route tables in §1.1; audit 04 §5 row 2 already flagged the pattern |

Not defects, but worth recording: Master lines always carry an empty `target_text` and are only joined to the script inside `handoff()`; `scene_analysis.py` survives as a read-only compatibility shim for pre-migration Masters; the planner ignores non-speech audio because it has no audio-event input.

---

## 7. Minimal two-mode architecture (recommendation only)

### 7.1 Target behaviour

- **Mode A — Dubbing analysis (existing, unchanged).** Dialogue-anchored windows, per-line voice/reaction/uncertainty, feeds Script & Dub. Its fingerprint, artifacts and Master must not change.
- **Mode B — Video explanation (new).** Analyse the whole video in sequential, configurable blocks (initially ~30–40 s), with **no** transcript, separation or Casting dependency; optional timed transcript as advisory context; chronological scene/action/audible-event/character/timestamp output; character continuity across blocks without inventing identities.

### 7.2 Recommended shape: sibling tool, shared runtime client

Do **not** add a `mode` field to `Options`. `Options.model_dump()` is part of every fingerprint (`:393-398`), so a new field invalidates every existing run and Master. Instead:

```
backend/forge/tools/video_explain.py      # new tool, no changes to ai_visual.py behaviour
```

Reuse from `ai_visual` by import (or, preferably, lift into a tiny `vision_client.py` used by both): `server()`, `_json_request`, `runtime_status`, `_extract`, `_infer`, `_checkpoint`, `_read_results`, `_rollup`, `_manifest` pattern, atomic writes. New code owns planning, prompts, parsing, continuity and its own Master.

This yields two modes with one dependency set: no fingerprint churn, no risk to the dubbing Master, and Mode B can be removed or iterated without touching Mode A.

### 7.3 Mode B block planner

Duration-driven, contiguous tiling — deliberately **different** from Mode A, which only covers dialogue plus padding and drops silences longer than `2 × padding_s` (§3.3):

```
tail = min(target_s, 10)          # absorb a short remainder instead of emitting a stub
windows = []
t = 0
while t < duration:
    end = min(t + target_s, duration)
    if duration - end < tail: end = duration
    end = snap_to_safe_cut(t, end)                    # optional; silence evidence only
    windows.append((t, end)); t = end
```

- `target_s` default **35** (bounds 15–60), `max_s` **90**, `min_s` **20**, `max_windows` guard (e.g. 400) to bound cost on feature-length input. Every window is `min_s ≤ end − start ≤ max_s`.
- `snap_to_safe_cut(start, candidate_end)` searches for a verified silent point inside `[max(start + min_s, candidate_end − 0.2·target_s), min(start + max_s, candidate_end + 0.2·target_s)]`, otherwise returns `candidate_end`. It needs pause evidence (`source_pauses.Evidence` or separation stems) and must never require a transcript; without evidence it is a no-op.
- Hard cap stays 190 s per request (`_extract`), so 90 s + 448 px width is comfortably inside the LFM3 native-video budget.

### 7.4 Mode B prompt and output contract

Input: clip only, plus a `CONTEXT` block containing (a) absolute offset `block.start`, (b) the previous block's `characters` registry (`label`, `appearance`, `first_seen_s`, `confidence`), (c) when available, transcript lines overlapping the window, explicitly labelled "context only; may be wrong; do not treat as evidence of what is visible or audible".

Output: strict JSON (schema-first, no heading mode — the heading parser is line-oriented and cannot express an event list):

```json
{
  "scene": {"setting": "...", "time_of_day": "...", "atmosphere": "..."},
  "events": [
    {"start_s": 0.0, "end_s": 4.2, "action": "...", "visible": "...", "audible": "..."}
  ],
  "characters": [
    {"label": "C1", "appearance": "...", "role_in_scene": "...", "confidence": "high|medium|low"}
  ],
  "sounds": ["..."],
  "uncertainty": ["..."]
}
```

Validation rules (Python, not the model):

- `events` strictly increasing, `0 ≤ start_s < end_s ≤ window length + 0.5`; clip-relative seconds are the only accepted timestamps (absolute time is derived as `block.start + start_s`, never asked from the model).
- `characters[].label` must be either a label supplied in `CONTEXT` or exactly the next free `C<n>`; anything else is rejected as an invented identity, not silently renamed.
- Known labels may gain detail but their original `appearance` is preserved; a conflicting description is stored as `appearance_conflict` rather than overwriting.
- Empty `events` with a non-empty scene is `partial`, never `completed`; mirror the existing `_rollup` semantics so the UI can reuse block statuses.

### 7.5 Mode B artifacts (isolated namespace)

```
work/ai_explain/runs/<fingerprint>/
  video_blocks_plan.json          # schema, fingerprint, model, media_mode, blocks[{id W0001,start,end}]
  analysis_manifest.json          # same summary shape as Mode A
  blocks/W0001/{input.json,response*.txt,result.json,attempt-*}
  characters.json                 # derived registry: label, appearance, first_seen_block/s
  explain_master.json             # schema 1.0: windows[].events[], characters[], sounds[], uncertainty[]
```

Never write Mode B output into `work/ai_visual/`, never merge it into `master_dubbing.json`, and never let `dubbing_exchange` see it. Mode B is advisory; it does not gate Script & Dub, TTS or export.

Fingerprint: `[1, source path, size, mtime_ns, duration_s, MODEL, MEDIA_MODE, prompt text, options minus attempts/on_failure, manual_ranges]`. The character registry is **derived** and excluded; on resume it is recomputed from completed windows so a bad block can be regenerated without invalidating the rest.

### 7.6 API and UI

Minimal routes mirroring Mode A's vocabulary:

- `GET/POST /api/projects/{slug}/analysis/explain` (status / `plan|resume|retry|selected|skip`)
- `GET /api/projects/{slug}/analysis/explain/{block_id}` (clip result + events + raw response)
- `PUT /api/projects/{slug}/analysis/explain/{block_id}/range` (reuse `adjust_range` rules and the 190 s cap)
- `POST /api/projects/{slug}/analysis/explain/cancel` (per-project event, mirroring `cancel()`), or reuse `/analysis/cancel` if both modes may run in one session.

UI: a mode selector on the AI Visual page (or a fifth page, "Explain"), sharing the block lane and the drag-to-adjust handles already implemented in `production.rs:661-691`; the detail pane renders events/characters instead of dialogue observations. Because Mode B needs no Casting, its page must not gate on `segments.workflow.ready`.

### 7.7 Gates and prerequisites

Mode B requires only: project + readable source video + `duration_s` (inspect on demand, as `production_api.py:157-158` already does) + reachable runtime. It must not call `workflow.handoff`, `require_current`, `speakers`, or `_plan`. Transcript presence only toggles `context_mode`.

### 7.8 Risks and honest limits

- LFM3-Omni-2B is a 2B model: expect coarse scene descriptions, unreliable fine-grained timestamps, and weak re-identification. The contract must therefore treat model timestamps as approximate and identity as label continuity, never recognition.
- No scene-cut detection exists in either tree; "safe cut" can only mean silence when pause evidence is available.
- 448 px width and ~35 s clips trade detail for throughput; long videos mean many requests — a 90-minute film at 35 s is ~154 blocks, which needs an explicit budget/ETA in the UI.
- Mode B output is not a substitute for the dubbing analysis; sharing a Master would silently change Script exchange semantics.

---

## 8. Verified, partially verified, unverified

**Verified by this audit (source/hash/artifact evidence)**

- Planner, prompts, parsers, Master schema and review journal are identical in both trees; only 7 hunks differ (endpoint config, range override, run-local manifest, fallback manifest, status payload).
- `scene_analysis.py` and `dubbing_exchange.py` are byte-identical across trees.
- The block planner is dialogue-driven and covers every dialogue turn plus `padding_s` on each side; silences longer than `2 × padding_s` are left uncovered. The QA artifact shows 6 adjacent windows over 93.066 s with no inference results.
- Mode A hard dependencies: project, source video, final segments, runtime; no separation/TTS dependency.
- Native UI exposes plan/run/pause/retry/selected/range but not block detail, review, approval, skip, or Master download.
- Script & Dub consumes only `ai_scene_analysis` + per-line `ai_emotion/ai_reaction/ai_uncertainty` through the exchange projection.

**Partially verified**

- Length/beat behaviour of the planner across pathological inputs (only source-level reasoning plus the legacy test source, which was not executed here).
- That the review endpoint is truly unreachable from the native client (verified by exhaustive grep of `crates/ui-egui/src`; a runtime build was not produced).

**Unverified (deliberately)**

- Any inference output quality, timestamp accuracy, VRAM behaviour, or runtime readiness — no server was contacted.
- Whether the 190 s cap matches the deployed llama.cpp frame budget; the constant is source-only.
- Legacy UI behaviour in a browser (read-only source inspection).

---

## Appendix A — file and function reference (current tree)

| Concern | Location |
|---|---|
| Tool entry, run loop | `backend/forge/tools/ai_visual.py:889-944` |
| Options | `:58-78` |
| Snapshot / provenance | `:84-115` |
| Block planner | `:117-183` |
| Prompt | `:185-199` |
| Heading parser | `:205-269` |
| Structured recovery | `:272-323` |
| Runtime client | `:326-349, 370-388` |
| Clip extraction | `:352-367` |
| Fingerprint | `:391-402` |
| Plan / range / checkpoints | `:418-486` |
| Review journal | `:488-592` |
| Master / manifest / status | `:595-763` |
| Block detail | `:766-808` |
| Per-block execution | `:818-886` |
| Routes | `production_api.py:144-175, 181-194`; `system_api.py:506-521` |
| Exchange projection | `tools/dubbing_exchange.py:19-86` |
| Master merge | `tools/dubbing_workflow.py:521-525, 704-733` |
| Native UI | `crates/ui-egui/src/dubforge/workflow_ui.rs:14-137`; `production.rs:301-305, 612-691` |
| Vision registry | `backend/forge/model_registry.py:192-231` |
| Config / launcher | `backend/configs/default.toml:10-11`; `backend/forge/paths.py:96-105`; `scripts/start-lfm3.ps1` |
| Artifacts | `data/projects/<slug>/work/ai_visual/{blocks_plan.json, analysis_manifest.json, runs/<fp>/, reviews/}` |

## Appendix B — abbreviated Mode A request/result example (schema only)

No model output exists in the audited project, so this is the *written* contract, not an observation:

```
blocks/B0001/input.json  → block{id,start,end,lines[]}, source, fingerprint, media_mode, prompt,
                           options, strategy, temperature 0, enable_thinking false, clip_sha256
blocks/B0001/result.json → status, scene{scene_situation}, dialogues[{line_id,status,vocal_emotion?,
                           vocal_delivery?,visual_context?,uncertainty?,observation?}],
                           structure{expected_lines,response_labels,extra_labels,duplicate_labels,
                           missing_labels,missing_fields}, attempts[], model, media_mode, parser_version
```
