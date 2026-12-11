# AI Visual: Dubbing and Explanation

Approved architecture record for Task 010. It documents the second AI Visual
workflow (Explanation) and the narration hand-off, and the guarantees that keep
the existing Dubbing analysis byte-compatible.

There is no `DUBFORGE-MASTER-GOAL.md` in this checkout (only `AGENTS.md` refers
to a Master Goal). This record therefore follows the owner's written
requirements for Task 010 and the binding constraints in
[audit 09](audit/09-AI-VISUAL-ARCHITECTURE-COMPATIBILITY.md).

## 1. Decision

AI Visual is one panel with two analyses:

| | **Dubbing** (existing) | **Explanation** (new) |
|---|---|---|
| Input | Final Segments + transcript + speaker mapping | source video + duration |
| Required upstream stages | media, ASR, segment build | media inspect only |
| Segment basis | dialogue turns and gaps | the whole source timeline, split by duration |
| Transcript | required | optional reference context, never rewritten |
| Model calls | per analysis window, same runtime | per block, same runtime |
| Artifacts | `work/ai_visual/` | `work/ai_explain/` |
| Output | observations per dialogue window | observations per time block, plus a narration contract |
| Downstream | Script & Dub | external LLM narration → import → Final Segments → TTS |

Prepare is untouched: Explanation does not add a third Prepare workflow and does
not require separation, Casting or ASR to plan and analyse a bare video.

The mode is stored on the project as `ai_visual_mode` (`dubbing` default,
`explanation`). It is **not** a field of Dubbing's `ai_visual.Options`, so no
Dubbing fingerprint, saved plan, review or checkpoint changes.

## 2. Flow

```mermaid
flowchart TD
  S[Source video + duration] --> P[Prepare: inspect / optional ASR, separation, casting]
  P --> V{AI Visual mode}
  V -->|dubbing| A1[ai_visual.py<br/>segment-following windows]
  A1 --> R1[master_dubbing.json<br/>review + resume<br/>Script &amp; Dub]
  V -->|explanation| B1[ai_explain.py<br/>duration plan]
  B1 --> B2[independent VLM call per block<br/>clip + own audio + optional timed text]
  B2 --> B3[master_explain.json<br/>honest per-block state]
  B3 --> B4[export narration contract]
  B4 --> L[external LLM writes narration JSON]
  L --> N1[narration.py<br/>validate only]
  N1 --> N2[allocate L###### Final IDs<br/>policy: narration]
  N2 --> F[work/segments/scene_001.json<br/>work/script/dubbed.json]
  F --> T[TTS: project narrator voice]
```

## 3. Persistence

Everything Explanation writes is inside the project and inside its own folder.

| Path | Meaning |
|---|---|
| `project.json` → `ai_visual_mode` | `dubbing` or `explanation` |
| `project.json` → `ai_explain_options` | Explanation settings (never Dubbing options) |
| `work/ai_explain/plan.json` | absolute block bounds + coverage + plan fingerprint |
| `work/ai_explain/blocks/B####/input.json` | exact prompt, context and schema sent for that attempt |
| `work/ai_explain/blocks/B####/attempt-NNNN-*.json` | every attempt, with runtime evidence |
| `work/ai_explain/blocks/B####/result.json` | current result and its `basis` fingerprint |
| `work/ai_explain/reviews/B####.json` | human review journal (basis-scoped) |
| `work/ai_explain/master_explain.json` | Explanation Master |
| `work/ai_explain/manifest.json` | status summary used by the panel |
| `work/ai_explain/exports/narration-*.json` | contract handed to the external writer |
| `work/ai_explain/narration_import.json` | last import record (fingerprints, IDs) |
| `work/segments/narration-ids.json` | external ID → internal `L######` ledger |
| `work/segments/archives/`, `work/script/archives/` | previous documents replaced by an import |

Dubbing keeps `work/ai_visual/` and `analysis_manifest.json` exactly as before.

## 4. Planner contract

- Default target is 30 s per block, configurable 10–35 s (`block_s`), with a
  minimum block duration (`min_block_s`, default 8 s).
- The whole source duration is divided into contiguous blocks from `0` to
  `duration`. Opening, silent and ending scenes are covered because division is
  by duration, not by detected scenes; no scene-detection model is used.
- The final remainder always becomes part of the last block; a short video still
  produces one block.
- `_coverage` audits: first block starts at 0, last ends at the source duration,
  no gap, no overlap, every range valid, covered seconds equal the duration.
  Nothing is saved or exported when this audit fails.
- Moving one boundary through `adjust_range` moves the neighbouring boundary by
  the same amount. The request carries the current plan fingerprint (compare and
  swap). A move that would leave a block below the minimum, cross the source
  bounds, or create a gap/overlap is refused and nothing is written.
- The plan fingerprint covers the source identity (path, size, mtime, duration)
  and every block bound. Each block's `basis` covers the plan, the block bounds,
  model, media mode, effective prompt, options and the optional transcript
  context, so only the blocks whose inputs changed become stale.

## 5. Per-block analysis

- One request per block: the extracted clip (video + its own original audio), the
  instruction, that block's timed transcript lines (only when available and only
  the lines intersecting the block) and the annotated schema. No earlier block's
  conversation is carried over.
- It reuses `ai_visual._extract`, `ai_visual._infer` and
  `ai_visual._INFERENCE`, so there is one inference lock, one GPU lifecycle and
  no second model server.
- The response must contain exactly `setting`, `actions`, `sounds`,
  `characters`, `uncertainty`. A narration-shaped, incomplete or oversized answer
  is rejected and counted as a failed attempt. Unknown/duplicate JSON keys are
  rejected.
- The default prompt forbids narration, dialogue, subtitles and timestamps and
  requires anonymous descriptions. A custom prompt replaces the default but the
  return schema and the parser stay the same.
- Retries are bounded (`attempts`, default 3). A failed attempt keeps the last
  usable observations and records `last_attempt_error`; it is never reported as
  `completed`.

## 6. Master honesty

`master_explain.json` records per block: real block ID and bounds, status, usable
flag, observations, characters, uncertainty, model, media mode, attempt count and
last attempt error, review status and the transcript context IDs used. It also
records the source identity, the effective prompt, the options, the transcript
provenance and the coverage audit.

`counts` and `analysis_state` are derived from the block results, never from the
job intent: a planned block is `pending`, a block whose result was produced for
different bounds is `stale`, and an incomplete run is `partial` or `failed`.

## 7. Export contract for the external writer

`POST /analysis/explain/export` writes an ordered document: revision and
fingerprints, source and language, ordered blocks with absolute start/end and
`HH:MM:SS.mmm` timecodes, observations, characters, the transcript lines that
intersect each block, the narration-writing prompt and the limits. It refuses
when the Master is older than the current plan, so two plans are never mixed.

- Preferred segment length 7–12 s and about three segments per 30 s block are
  writer guidance, not import requirements.
- The import accepts any unambiguous timing inside the source; block containment
  and unique external IDs are optional provenance.
- The document states `complete` and per-block `usable` so an incomplete analysis
  cannot be presented as finished.

## 8. Narration import and publication

`narration.validate_narration` never re-segments. Only `start`, `end` and
non-empty text are required:

| Check | Refusal code |
|---|---|
| `based_on.analysis_fingerprint` copied from the export | `BASED_ON_MISSING`, `REVISION_MISMATCH` |
| 1..500 segments, each an object | `SEGMENTS_MISSING`, `SEGMENT_INVALID` |
| `0 <= start < end <= duration` | `RANGE_INVALID` |
| at least 0.2 s per segment | `DURATION_INVALID` |
| non-empty text, at most 2000 characters | `TEXT_MISSING` |
| no source-language characters for a zh/ja/ko source | `SOURCE_LANGUAGE_LEAK` |
| small overlaps are trimmed; large/contained overlaps need review | `OVERLAP_CONFLICT` |

Accepted without error and recorded when normalized:

- plain seconds, numeric strings, `MM:SS.mmm` and `HH:MM:SS.mmm`;
- missing or arbitrary `speaker` values (`Narrator`, `S1`, `Speaker 2`, null):
  every line becomes the one internal narrator;
- missing external IDs and block IDs (internal keys `N0001…` are allocated);
- unknown block IDs and extra fields (ignored, reported as warnings);
- a duration above 15 s or a line crossing a block boundary. The source duration
  is the only hard limit.

Small overlaps (`≤ 0.5 s`) are resolved deterministically by trimming the earlier
segment's `end` to the later segment's `start`. Each change is returned as
`{external_id, field, from, to, reason}` and stored in the import record; the
imported range stays in `line.narration.imported`. An overlap larger than 0.5 s,
a contained segment, or a trim that would leave less than 0.2 s is
`OVERLAP_CONFLICT`: nothing is published and the writer decides.

`publish_narration`:

1. refuses unless the project mode is `explanation` and a Master exists;
2. refuses (`ANALYSIS_PLAN_CHANGED`) when the current plan or the source key no
   longer matches the Master, using the existing export fingerprints — no new
   revision system;
3. refuses (`NARRATION_PUBLISH_BLOCKED`, HTTP 409) only when the project has
   generated takes, or filled Script target text that is not a previous narration.
   Source Segments (`policy: final_dubbing`), ASR and Casting are reference
   evidence and never block Explanation. A completed delivery is protected;
4. allocates internal `L######` Final Segment IDs above every narration, Dubbing
   (`work/segments/workflow-ids.json`) and currently published Final ID, keyed by
   external key in `work/segments/narration-ids.json`, so an identical re-import
   keeps the same IDs and never aliases a Dubbing line;
5. writes the Final Segments (`policy: "narration"`, `producer: "narration"`,
   `source: "ai_explain"`, analysis and plan fingerprints, per-line
   `speaker_resolution: "narration"`, empty `source_text`, no speaker mapping), the
   Script document with the imported target text and a new revision, the revision
   archive and the ledger through `speaker_storage.WriteBatch` with `recover()`
   first, so a crash leaves either the old or the new state;
6. archives the replaced Final Segments and Script before committing and records
   the replaced policy, line IDs and archive paths in `meta.replaced`.

External keys survive as provenance (`line.narration.external_id`, optional block
ID, analysis and plan fingerprints, imported range). No ASR line, speaker mapping
or take is invented.

### Active timing authority

`dubbing_workflow.narration_current` accepts a narration spine only when the
document records its producer, source, analysis fingerprint, plan fingerprint,
segment count and exact line-ID list, and every line has a narration identity and
a finite range. This is not an unconditional ready flag. When it holds,
`workflow.status` returns `ready: true, narration: true` before consulting the
Dubbing `_basis`, so the existing Script, TTS, handoff and Casting readers use the
narration timing directly. Dubbing validation (`_doc_matches`, `final_lines`,
`require_current`) is unchanged for every other document.

TTS compatibility: `tts._load_lines` reads the same Final Segments and Script, so
a published narration line is synthesized with the project's narrator voice. This
is verified on production-shaped Single and Multi Speaker copies of a real
project, including a real VoxCPM2 generation (Task 010.1 report).

Restoration stays with `workflow.build`: it rebuilds the Dubbing spine from the
untouched ASR/Casting evidence, adopts the original Final IDs from
`workflow-ids.json`, and archives the narration document and script first. No
narration text is mapped onto source lines because the ID ranges are disjoint.

## 9. Dubbing compatibility guarantees

Unchanged: `ai_visual.Options` fields and fingerprint, prompt, parser, clip
preparation, media mode, Master schema, plan/fingerprint, saved results,
checkpoints, review/resume, exchange and validation, partial batches, and the
optional/skippable AI Visual step. Explanation has its own options key and its
own folder, and only shares the inference lock, clip extraction and HTTP client.

## 10. API surface

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/projects/{slug}/analysis/visual/mode` | current mode |
| POST | `/api/projects/{slug}/analysis/visual/mode` | persist mode (revision checked) |
| GET | `/api/projects/{slug}/analysis/explain` | status, blocks, stale state |
| POST | `/api/projects/{slug}/analysis/explain` | `plan` / `analyze` / `resume` / `selected` / `retry` / `reanalyze` |
| POST | `/api/projects/{slug}/analysis/explain/cancel` | request a pause |
| GET | `/api/projects/{slug}/analysis/explain/blocks/{block_id}` | block detail, prompt, attempts |
| PUT | `/api/projects/{slug}/analysis/explain/blocks/{block_id}/range` | move a boundary |
| POST | `/api/projects/{slug}/analysis/explain/blocks/{block_id}/review` | validate / save / approve |
| POST | `/api/projects/{slug}/analysis/{mode}/blocks/{block_id}/reset` | archive the result/review and keep the plan (`visual` or `explain`) |
| POST | `/api/projects/{slug}/analysis/{mode}/reset` | archive all results for one mode and keep its planned block ranges |
| POST | `/api/projects/{slug}/analysis/explain/export` | narration contract |
| GET | `/api/projects/{slug}/analysis/narration` | import/TTS readiness |
| POST | `/api/projects/{slug}/analysis/narration` | validate and publish |

## 11. Native integration

The existing three FilmCraft docks host Setup, Planned, Running and Done for
both modes. The same review timeline selects blocks and seeks the Program Monitor.
An edge drag previews the boundary locally and sends one fingerprint-checked range
edit on release. Explanation owns its contiguous time coverage. Dubbing owns its
dialogue-driven windows. Planning-input changes require an explicit new plan.

The built-in LFM3 adapter probes for a ready runtime advertising audio and video.
On a vacant configured loopback port it starts the installed model and projector
under the existing GPU lock and owns that process for the batch. A compatible
externally managed runtime can be reused. Cancellation takes effect at the next
safe checkpoint, and cleanup releases only a process started for the job.

See the [native verification report](task-010-native-ai-visual-report.md) for
screenshots, real inference evidence and remaining verification limits.

## 11.1 Native UI refinement and prompt presets

Setup collapses into a model and duration summary. Planned blocks and results
share the same expandable cards and timeline selection. The leading track reset
and individual card resets both archive results through the analysis routes.

The native preset library lives in FilmCraft preferences. Applying a preset
saves its identifier and a copy of the effective prompt in the corresponding
project mode. Renaming, editing or deleting a library entry preserves prior
project snapshots and analysis observations. Applying different text explicitly
uses the existing fingerprint and staleness checks.

See the [Task 010.2 Windows evidence](task-010-2-ai-visual-refinement.md).

## 12. Downstream status and deferred work

- Script & Dub V1 uses the existing Explanation export and narration import
  contracts, with native Script, TTS and generated-audio review. See the
  [Task 011 implementation and verification report](task-011-script-and-dub.md).
- Converting narration to SRT/Premiere XML and Edit references is not part of
  this change; Final Segments make it possible without a second builder.
- Completed Dubbing deliveries are protected, not migrated: a project with takes
  or translated Script text refuses narration publication. Source Segments, ASR
  and Casting alone are reference context and do not block Explanation. Switching
  a project that already has a Dubbing delivery to Explanation needs an explicit
  migration task.
- Multi-scene projects (`scene_002`, …) remain unsupported by the single-scene
  spine.
