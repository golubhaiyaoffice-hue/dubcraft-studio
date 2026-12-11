# Architecture Compatibility Audit: Explanation Workflow alongside Dubbing and AI Visual

Date: 2026-12-01
Repository under audit: `<repo>` at `d1a23e6`
("Task 009.1: Add quick speakers and migrate legacy voice references")
Legacy reference tree: `<legacy-workspace>` (read-only comparison only)
Status: **read-only audit. No production source, settings, model or project data was modified. Nothing was built, installed, committed or pushed.**

---

## Executive verdict

**CONDITIONALLY COMPATIBLE.**

The Explanation workflow can be added without a second project manager, TTS engine,
timeline editor, character-memory system or narration-segmentation subsystem. It
converges on infrastructure that already exists. But it is not free: one property
of the current architecture must be made explicit and given a second, honest
producer before any Explanation code is written.

The property is this. `work/segments/scene_001.json` — the **Final Segments**
document (`dubbing_workflow.FINAL`, `:21`) — is the single authoritative timing
spine for everything downstream. Script storage, script import, TTS, takes, the
Edit handoff and the analysis export all resolve line identity and duration from
it, and all of them refuse to operate while it is stale
(`dubbing_workflow.require_current`, `:521-525`). Today that document has exactly
one producer, `dubbing_workflow.build()` (`:552-646`), and that producer refuses
to run without ASR review evidence (`_basis`, `:287-293`, raising
`ASR_REVIEW_REQUIRED`).

So the Explanation workflow's external-LLM narration segments cannot reach TTS by
any existing path unless they are published *as* Final Segments. This is not a
bug and not a blocker: it is the correct convergence point. It does mean the plan
must include a **narration provenance** for that document rather than pretending
narration came from ASR. Fabricating ASR artifacts to satisfy `_basis` would be
the one genuinely unacceptable design, and it is avoidable at low cost.

Three further findings shape the verdict:

1. **AI Visual cannot currently be used as the Explanation pre-step** without a
   second planner. `ai_visual._plan` raises `ANALYSIS_TRANSCRIPT_MISSING` when the
   snapshot has no lines (`:418-422`), `_snapshot` derives its lines from
   `workflow.handoff` and therefore from Final Segments (`:84-91`), and
   `plan_blocks` is a dialogue-anchored algorithm that only pads around dialogue
   (`:117-177`). Audit 08 already established that silences longer than
   `2 × padding_s` are never analysed. A 30–35 s duration-driven planner is a new
   function, not a parameter.
2. **Correction parity is asymmetric.** Speaker-identity corrections (Scenario B)
   are migrated and largely verified: `speakers.mutate` rewrites review documents,
   flags takes with `speaker_review_required`, and invalidates Final Segments by
   semantic fingerprint, after which TTS and AI Visual refuse until a rebuild.
   Voice-identity corrections (Scenario A) are **missing** at the take layer:
   `voice_assignments.save` (`:186-229`) updates the project and an audit history
   but never touches `takes/*.json`, so takes already generated with the wrong
   library voice stay valid, stay on the Edit timeline, and are skipped on
   regeneration (`tts.py:296-320`).
3. **The native UI exposes only two workflows.** The mode picker is a two-element
   radio group, "Single Speaker" and "Multi Speaker" (`prepare.rs:411-428`), and
   `workflow_ui.visual` (`:14-109`) has no Skip control, no block review surface
   and no analysis disable switch. UI work for Explanation is real work, not
   wiring.

Because of (1) and (2) the verdict is *conditionally* compatible rather than
plainly compatible, and because of (3) the UI milestone must not be assumed
cheap.

---

## Method and evidence labels

Sources read in full or in the cited ranges:

- `AGENTS.md`, `FILMCRAFT-RULES.md`, and the three project skills
  (`.agents/skills/karpathy-guidelines`, `systematic-debugging`,
  `verification-before-completion`).
- Prior audits `07-BACKEND-SEGMENTATION-PARITY-AUDIT.md` and
  `08-AI-VISUAL-WORKFLOW-AUDIT.md` in this directory.
- Backend: `project.py`, `capabilities.py`, `cli.py`, `prepare_api.py`,
  `production_api.py`, `system_api.py`, and `tools/{dubbing_workflow, script,
  segment, speakers, speaker_storage, tts, tts_config, voice_assignments,
  dubbing_exchange, source_pauses, ai_visual, asr, media}.py`.
- Native UI: `crates/ui-egui/src/dubforge/{prepare, workflow_ui, sequence,
  production, casting, project_switch}.rs`.
- Working tree and Git HEAD (`d1a23e6`); pre-existing modifications
  (`AGENTS.md`, `dock_ui.rs`, `dubforge.rs`, `casting/canvas.rs`) were left
  untouched.

Labels used below, consistently:

- **IMPLEMENTED** — present in the current source and reachable from a route.
- **IMPLEMENTED, UNVERIFIED AT RUNTIME** — present, but this audit did not execute
  it; correctness is inferred from code only.
- **PARTIAL** — the mechanism exists but one required axis is missing.
- **MISSING** — no code path exists.
- **CHANGED** — behaviour differs between legacy and native.
- **PROPOSED** — does not exist; recommendation only.

No inference was run. No model behaviour is claimed. Where a claim would require
executing a model or the UI, it is marked unverified.

---

## 1. Requirements as understood

The Explanation workflow, restated as testable statements:

1. Branch at the AI Visual step. Transcription and separation are optional; no
   published source segments may be required.
2. Analysis runs over the whole video in backend-chosen blocks of about 30–35 s.
3. Each clip is analysed independently: no VLM context accumulates across blocks.
4. A separate default prompt (and custom override) exists for this analysis.
5. Output is chronological visual/audio observation plus character descriptions.
6. No narration segmentation happens inside AI Visual.
7. The step exports the analysis *and* a script-writing prompt for an external
   LLM.
8. The external LLM returns JSON narration segments: unique id, start, end,
   narration text, one shared narrator identity. Target 7–12 s, initial maximum
   15 s.
9. That JSON is pasted into Script & Dub; validated and accepted segments become
   the authoritative generation timing.
10. TTS, take management and the native Edit handoff are reused unchanged.
11. The existing Dubbing pipeline keeps working exactly as it does now, including
    "skip AI Visual without blocking dubbing".

Statement 10 is where the architecture bites, and statement 11 is where a naive
implementation would do damage. Sections 2–5 address 10; section 6 addresses 11
and the two correction scenarios.

---

## 2. Authoritative contract trace

Each row is a contract that other code depends on, with the exact location that
enforces it. This is the ground truth the Explanation design must fit.

### C1 — Canonical ASR transcript

| Property | Value | Evidence |
|---|---|---|
| Path | `work/asr/transcript.json` | `segment.py:28`, `asr.py:165` |
| Schema | 1.1 (`CANONICAL_SCHEMA`) | `segment.py:35,55` |
| Shape | `{engine, language, granularity, timestamps{aligned,method}, speakers, window_plan, segments[]}` | `segment.py:102-110`, `asr.py:565-580` |
| Segment fields | `id, start, end, text, speaker_id, words, window_index, window_unit_id, window_boundary_review` | `segment.py:66-74` |
| Validation | `validate_canonical(..., allow_overlap=managed)` | `segment.py:55-59` |

Legacy schema-less transcripts are normalised in memory and the original file is
retained (`segment.py:33-53`). The transcript is immutable evidence: rebuilding
refuses to reuse existing review IDs (`segment.py:25-27`, `:115-116`).

### C2 — Raw review units

| Property | Value | Evidence |
|---|---|---|
| Path (managed) | `work/speakers/review/scene_001.json` | `dubbing_workflow.REVIEW`, `:20`; `speakers._review_root`, `:28-29` |
| Path (immutable copy) | `work/asr/raw_asr_units.json` | `segment.py:114` |
| ID scheme | `L{i:06d}` from ASR **segment index** | `segment.py:66-68` |
| Extra fields | `raw_unit_id`, `words`, `window_index`, `window_unit_id`, `window_boundary_review` | `segment.py:71-73` |

The ID scheme matters for Scenario B: raw review IDs are positional
(`L000001`, `L000002`, … by ASR segment order), so a re-transcription renumbers
them. Final IDs are *not* positional (section C4), which is why rebuild survives
re-transcription but raw review identity does not.

### C3 — Published speaker mapping

Three distinct stores, deliberately separate:

| Store | Path | Purpose | Evidence |
|---|---|---|---|
| AI registry | `work/speakers/registry.json` | detected/mapped speakers, aliases, scene maps, undo/redo | `speakers._path`, `:20` |
| Human registry | `work/speakers/human-mapping.json` | manual mapping plus the **published** snapshot | `speakers._human_path`, `:21-22`; publication at `:339-345` |
| Approval gate | `work/speakers/workflow-approval.json` | `{mode}` consumed by `_basis` | `dubbing_workflow.py:23,297-299`; written at `speakers.py:334-335` |

Publication is `validate` with an empty issue list: it stamps
`validated_revision`, writes the approval file, snapshots assignments and
identities, and flags takes whose resolved identity changed
(`speakers.py:330-357`). Structural validation states its own limit: it does not
verify character identity by listening (`speakers.py:175`).

### C4 — Final Segments (the timing spine)

| Property | Value | Evidence |
|---|---|---|
| Path | `work/segments/scene_001.json` | `dubbing_workflow.FINAL`, `:21` |
| Producer | `dubbing_workflow.build()` **only** | `:552-646` |
| Legal modes | `project.dubbing_workflow in ("single","multi")` | `managed`, `:55-56` |
| Prerequisite | review lines + (multi) validated mapping | `_basis`, `:287-303` |
| Identity | `work/segments/workflow-ids.json` ledger, content-addressed | `_allocate_ids`, `:335-367` |
| Currency | `meta.semantic_signature` over `PRODUCTION_FIELDS` only | `:33-37`, `:311`, `_doc_matches`, `:319-332` |
| Line fields | `line_id, start, end, duration, source_text, speaker_ref, speaker_mapping, speaker_resolution, included, language, source_line_ids` | `:572-577`, `segment.py:89-101` |
| `meta` | `engine, aligned, granularity, window_plan, workflow_mode, semantic_signature, mapping_mode, mapping_revision, options, source_to_final, non_spoken_source` | `:584-588` |
| Gate | `require_current()` raises `FINAL_SEGMENTS_STALE` | `:521-525`, `status`, `:488-513` |

Two properties of this document are load-bearing for Explanation:

- **Stable IDs are content-derived, not positional.** `_allocate_ids` adopts a
  prior Final ID when the line's *parts* hash matches
  (`:335-367`). Unrelated lines are never renumbered, which is exactly what an
  externally authored narration set needs when one segment is edited.
- **`included` exists but nothing writes it.** `build()` preserves
  `prior.get(lid,{}).get("included", True)` (`:576`) and `voice_assignments.cast`
  filters on it (`:27,32`), but no route or tool sets it:
  `capabilities.DEFERRED["dialogue.exclude"]` declares exclusion a deferred Edit
  capability (`capabilities.py:105-110`). The `AGENTS.md` workflow in the legacy
  workspace (`forge segments exclude`) has **no native equivalent**.

### C5 — Master Dubbing JSON

| Property | Value | Evidence |
|---|---|---|
| Producer | `dubbing_workflow.handoff()` | `:704-733` |
| Shape | Final Segments + `schema_version: "2.0"`, `project_id`, `workflow_mode`, `source_media`, `asr{…}`, `mapping_mode`, `mapping_revision`, `validation`, `source_to_final`, `non_spoken_source`, `analysis_windows`, `analysis_state`, `lines[]` | `:715-732` |
| Per-line projection | `segment_id = line_id`, `original_text = source_text`, `speaker_id = speaker_ref`, `target_voice`, `target_text` from Script, `ai_analysis` | `:729-732` |
| Availability | readable even when analysis is skipped | docstring `:705` |

`target_voice` is the only voice-resolution surface in the Master: narrator for
single, `human:<speaker>` binding for multi (`:693-701`).

### C6 — Script exchange (translation round-trip)

| Stage | Contract | Evidence |
|---|---|---|
| Export | `{input{version,target,ai_advisory,pause_basis,blocks[]}, context{line_ids,basis,revision}, line_count}` | `dubbing_exchange.export`, `:40-86` |
| Context binding | `basis = digest([slug, source_identity, data, line_ids])` plus script revision | `:83-86` |
| Validate | strict JSON, unique keys, `version 1.0`, exact target language, IDs must be in the exported batch | `:107-162` |
| Save | requires the validation token; writes a temp file then calls `script.put(allow_partial=True, expected_revision=context.revision)` | `:165-186` |
| Concurrency | `REVISION_CONFLICT` when the live export differs from the pasted context | `_current`, `:98-104` |

The advice fields are advisory and additive: `ai_emotion`, `ai_reaction`,
`ai_uncertainty`, plus `related_ai_context` for overlapping windows
(`:63-79`).

### C7 — Script storage (CAS, revisions)

| Property | Value | Evidence |
|---|---|---|
| Path | `work/script/dubbed.json` | `script.dubbed_path`, `:25-26` |
| Gate | `load_dubbed` calls `require_current` first | `:75-85` |
| Import validation | every imported `line_id` must exist in the **current** Final Segments | `:144-153` |
| Timing source | `show()` joins `start/end/duration` from Final Segments | `:95-101` |
| CAS | `expected_revision` check, revision file per save, `based_on` pointer | `:137-141`, `:200-205` |
| Healing | missing rows are created as pending empties; orphan rows are preserved, never dropped | `_reconcile_document`, `:39-58` |
| Text checks | CJK leak is an error; missing Devanagari and >2× budget are warnings | `:104-124` |
| Tags | `[emotion…]`, `[delivery…]`, `[pause…]` parsed into annotations | `:163-172`, `target_tags.py` |

`script.put` is the single write path for script text, and it is also the path
`dubbing_exchange.save` uses. That is why the Explanation import can reuse it
rather than duplicating validation.

### C8 — TTS inputs and takes

| Property | Value | Evidence |
|---|---|---|
| Line source | Final Segments for `duration`, `dubbed.json` for text | `tts._load_lines`, `:80-118` |
| Speaker resolution | `speakers.enriched(slug)` → `final_lines` → `require_current` | `speakers.py:110-115`; `tts.py:88-89` |
| Hard refusals | unresolved split text (`SPEAKER_TEXT_REVIEW`), unmapped human speaker (`SPEAKER_MAPPING_REQUIRED`) | `:95-104` |
| Voice key | narrator for single workflow, otherwise `human:<ref>` or the raw ref | `:113-115` |
| Take record | `takes/<line_id>.json` with `status`, `text_sha256`, `wav_sha256`, `natural_duration_s`, `fingerprint{generation,fit}`, `execution.applied_parameters` | `:555-576` |
| Skip rules | never regenerate an approved take unless forced; skip generated/fitted/placed | `:296-320` |
| Fingerprint | text + reference hash + reference text + params + engine detail + recipe | `_fingerprint`, `:27-60` |

### C9 — Edit handoff (native, FilmCraft-owned)

| Property | Value | Evidence |
|---|---|---|
| Audio cache | `work/filmcraft-takes/<line>/<sha256>.wav`, content addressed | `sequence.rs:14-46` |
| Guard | replaces refuse when the live WAV hash differs from the take's `wav_sha256` | `:35-40` |
| Clip→line identity | derived **from the path only** (`line_for`) | `:195-199` |
| Auto-place | skips takes with `translation_stale`, `audio_missing`, non-generated status, or an existing clip for that line | `add_generated`, `:206-228` |
| Placement | needs `take.start` and a positive `natural_duration_s` | `:263-266` |
| Availability surface | `production_api.take_rows` lists only takes whose `line_id` is in Final Segments | `production_api.py:76-98` |

Consequence to keep in mind: an Edit clip is bound to a *line ID via a file path*,
not to a revision. Deleting or renumbering a Final line does not remove or retime
an existing clip; the clip keeps playing the old audio (section 6.4).

### C10 — AI Visual plan, fingerprint, review journal

| Property | Value | Evidence |
|---|---|---|
| Folder | `work/ai_visual/` (`runs/<fingerprint>/`, `reviews/`) | `_folder`, `:80-81` |
| Snapshot | managed: `workflow.handoff` lines; legacy: `speakers.enriched` + `scene_analysis._approved` | `_snapshot`, `:84-114` |
| Planner | dialogue-anchored, `padding_s` only | `plan_blocks`, `:117-177` |
| Fingerprint | snapshot, source stat, duration, model, media mode, effective default prompt, options minus `attempts`/`on_failure`, plus `ai_visual_ranges` | `:391-402` |
| Plan gate | empty snapshot → `ANALYSIS_TRANSCRIPT_MISSING` | `:418-422` |
| Master | `master_dubbing.json` / `master_dubbing_skipped.json`, then `workflow.handoff` when managed | `_write_master`, `:595-637` |
| Review | atomic journal `reviews/<block>.json` with `input_signature`/`analysis_signature`; Master and manifest are derived and repairable | `:505-523`, `:548-592` |
| Staleness | recomputed fingerprint vs manifest → `state: "stale"` | `get_status`, `:692-702` |
| Skip | `action="skip"` writes the skipped Master and manifest | `:901-903` |

Note that `_write_master` calls `workflow.handoff` when the project is managed
(`:631-632`), so AI Visual's Master is itself a Master Dubbing document. An
Explanation analysis has no Final Segments at that point and cannot use this
writer unchanged.

### C11 — Route surface (what a client can actually call)

| Concern | Route | Evidence |
|---|---|---|
| Workflow modes | `POST /api/projects` (`dubbing_workflow`), `POST .../prepare/settings` | `prepare_api.py:305,329`; `prepare.rs:411-428` |
| Publish Final Segments | `POST /api/projects/{slug}/stages/final_segments/run` | `production_api.py:177-179` |
| Script read/write | `GET .../script`, `PUT .../script/line/{line_id}` | `prepare_api.py:453,485` |
| Exchange | `POST .../script/exchange/{export,validate,save}` | `production_api.py:181-194` |
| Speaker edits | `GET .../speakers`, `POST .../speakers/{action}`, `GET .../workflow/impact` | `production_api.py:101-119` |
| Voice assignment | `GET/POST .../voice-assignments` | `:121-137` |
| AI Visual | `GET/POST .../analysis/visual`, `PUT .../analysis/visual/{block}/range`, `POST .../analysis/cancel` | `:144-175` |
| AI Visual block review | `GET .../analysis/blocks/{block}`, `POST .../analysis/blocks/{block}/review` | `system_api.py:506-521` |
| TTS | `POST .../tts/{generate,regenerate}`, `GET .../takes`, history, restore | `production_api.py:230-309` |
| Settings | `POST .../settings` (`ai_visual_options`) | `:207-228` |

The native UI calls the block routes from neither file (see 08 §2.3), so block
review is backend-only today.

---

## 3. Hidden assumptions: "every TTS segment comes from ASR"

The owner's suspicion is correct, and it is worth stating precisely where it is
enforced, because each site is a place the Explanation workflow must satisfy or
bypass — and bypassing by fabricating ASR data is unacceptable.

| # | Assumption site | What it asserts | Evidence |
|---|---|---|---|
| A1 | `dubbing_workflow._basis` | review lines must exist before any Final Segments can be built | `:291-293` |
| A2 | `segment.build` (managed) | `prepare_review()` then `workflow.build()`; ASR is the only input | `:17-24` |
| A3 | `_basis` | multi requires a validated mapping; single silently uses `raw_asr_units.json` | `:296-308` |
| A4 | `workflow.handoff` | `meta.engine/aligned/granularity/window_plan` come from Final Segments, which copied them from the transcript | `:718-721`; `segment.py:102-110` |
| A5 | `script.put` | imported ID must be in the current Final Segments | `:144-153` |
| A6 | `script.show` | timing is read from Final Segments, never from the script document | `:95-101` |
| A7 | `tts._load_lines` | duration from Final Segments; unresolved split text raises | `:87,95-96` |
| A8 | `speakers.enriched` (effective) | resolves to `final_lines()` → `require_current` | `:110-115` |
| A9 | `take_rows` | takes are filtered against Final Segments | `production_api.py:78-84` |
| A10 | `dubbing_exchange.export` | the exchange is projected from the Master, i.e. from Final Segments | `:40-57` |
| A11 | `voice_assignments.cast` | counts speakers and lines from Final Segments | `:14-35` |
| A12 | `ai_visual._snapshot`/`_write_master` | analysis is anchored on Final Segments lines | `:84-91`, `:631-632` |
| A13 | `sequence.rs.replace_or_place` | placement uses `take.start`, which came from the Final line | `:263-267` |
| A14 | route layer | `require_current` before synthesis | `production_api.py:239` |

Twelve of these fourteen are satisfied *for free* if the Explanation workflow
publishes its accepted narration segments into `work/segments/scene_001.json`
with `dubbing_workflow == "single"`. That is the whole argument for reusing the
existing spine rather than inventing a parallel one.

### 3.1 The smallest honest change

Two facts make a narration producer cheap:

- `build()` writes `meta.policy: "final_dubbing"` (`:584`). A narration document
  can write `meta.policy: "narration"` and `meta.provenance: "external_llm"`
  without touching any consumer, because no consumer reads `policy`
  (`handoff` copies `meta` through `:718-721` and readers ignore unknown keys).
- Final IDs are allocated from a content-addressed ledger (`:335-367`), so
  narration segments keep identity across re-imports as long as their text and
  bounds hash the same.

The minimal shape, therefore:

**PROPOSED P1 — `workflow.publish_narration(slug, segments)`.**

- Input: validated narration segments `{narration_id, start, end, text}` plus the
  single narrator identity.
- Writes Final Segments with the same line-field shape as `build()`
  (`:572-577`), `speaker_ref: "NARRATOR"`, `speaker_mapping: "human"`-equivalent
  narrator resolution, `included: true`.
- `meta.engine/aligned/granularity/window_plan = None` and
  `meta.source_to_final: {}` — honest nulls, never fabricated ASR metadata.
- Reuses the existing ledger for L-ID allocation, archives the previous document
  under `work/segments/workflows/<sig>.json`, bumps the script revision, and
  writes a rebuild report. This is `build()` minus `_basis`.
- Guard: refuses to overwrite a document whose `meta.policy == "final_dubbing"`
  unless explicitly forced, so a project cannot silently lose a dubbing timeline.

Explicitly **not** proposed: writing a synthetic `transcript.json`, fake review
lines, or a `mapping_mode` that implies validation that never happened. Each
would satisfy a gate while lying in the artifact, and the Master would carry the
lie into the exchange file.

### 3.2 Rejected alternative: a second timing document

Writing narration to `work/segments/narration.json` instead would require changes
at `script.py:20` (`_segments`), `tts.py:82`, `dubbing_workflow.py:21`,
`production_api.take_rows` (`:78`), plus a resolver in `handoff` and in the
exchange. That is five hardcoded paths replaced by a parameter threaded through
the same five modules — more surface for the same result, and it breaks the
"one spine" invariant that makes `require_current` meaningful. Reject unless the
owner wants two workflows to coexist *in one project* with two live timing
documents, which nothing in the requirements asks for.

---

## 4. Where the Explanation workflow branches, and where both converge

Branch point: the AI Visual step. Convergence point: Final Segments.

```mermaid
flowchart TD
    S[Source video] --> P[Prepare: media, optional separation]
    P --> B{Workflow branch<br/>UI: third option}
    B -->|Dubbing single/multi| ASR[Transcribe review<br/>ASR evidence]
    ASR --> CAST[Casting<br/>optional for single]
    CAST --> DUBFIN[[Final Segments<br/>policy: final_dubbing<br/>AUTHORITATIVE]]
    DUBFIN --> DUBVIS[AI Visual Mode A<br/>dialogue-anchored blocks<br/>optional, skippable]
    DUBFIN --> DUBSCR[Script and Dub<br/>exchange round-trip]
    DUBVIS --> DUBSCR
    DUBSCR --> TTS[[TTS takes<br/>keyed by Final line ID]]
    TTS --> EDIT[[FilmCraft Edit<br/>takes/audio content-addressed]]
    B -->|Explanation| EXPL[AI Visual Mode B<br/>duration-driven blocks<br/>PROPOSED]
    EXPL --> EXPORT[Export analysis<br/>+ script-writing prompt<br/>PROPOSED]
    EXPORT --> LLM[External LLM<br/>returns narration JSON]
    LLM --> NIMP[Import and validate<br/>narration segments<br/>PROPOSED]
    NIMP --> NARFIN[[Final Segments<br/>policy: narration<br/>AUTHORITATIVE]]
    NARFIN --> NSCR[Script and Dub<br/>narration text]
    NSCR --> TTS
    style DUBFIN fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style NARFIN fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style TTS fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style EDIT fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style EXPL fill:#31291f,stroke:#c9a227,color:#f6efdc
    style EXPORT fill:#31291f,stroke:#c9a227,color:#f6efdc
    style NIMP fill:#31291f,stroke:#c9a227,color:#f6efdc
    style LLM fill:#2b2b2b,stroke:#888,color:#ddd
    style B fill:#2b2b2b,stroke:#888,color:#ddd
```

Legend: double-bordered dark nodes are **authoritative and implemented**; gold
nodes are **proposed**; grey diamonds are decisions or external actors.

### 4.1 Single-speaker dubbing (implemented)

```mermaid
flowchart LR
    V[Source] --> M[media.inspect] --> X[separation<br/>optional] --> A[asr.transcribe]
    A --> R[segment.build<br/>raw review<br/>mode: single]
    R --> F[dubbing_workflow.build<br/>policy final_dubbing]
    F --> AV[ai_visual<br/>optional, skippable]
    F --> E[dubbing_exchange.export]
    AV --> E
    E --> O[External LLM translation]
    O --> V2[validate + save<br/>script.put]
    V2 --> T[tts.generate<br/>narrator voice]
    T --> ED[Edit: place / replace]
```

`single` never needs the Casting registry: `_basis` takes `raw_asr_units.json`
and `target_voice` returns the narrator key (`dubbing_workflow.py:304-308`,
`:693-696`). Casting exists in the UI for single projects but is not a
prerequisite (`casting.rs:11,66`).

### 4.2 Multi-speaker dubbing (implemented)

```mermaid
flowchart LR
    V[Source] --> A[asr.transcribe<br/>diarizing engine] --> R[segment.build<br/>raw review]
    R --> C[Casting<br/>map / merge / split]
    C --> V1[validate<br/>publish mapping]
    V1 --> AP[workflow-approval.json]
    AP --> F[dubbing_workflow.build<br/>policy final_dubbing]
    F --> AV[ai_visual per speaker label]
    F --> E[exchange with per-speaker voice]
    E --> O[External LLM] --> V2[validate + save]
    V2 --> T[tts per speaker binding]
    T --> ED[Edit]
```

Publication is the gate: `build` refuses until `speakers.state(...).validated`
and `validation.ok` (`_basis`, `:299-301`). `speakers.py:334-335` writes the
approval file only on a clean validate.

### 4.3 Proposed Explanation workflow

```mermaid
flowchart TD
    V[Source video] --> M[media.inspect<br/>duration, fps]
    M --> SEP[separation<br/>OPTIONAL - not consumed]
    M --> XB[ai_explain: duration planner<br/>30-35 s blocks<br/>backend-defined bounds]
    XB --> CLIP[Independent clip analysis<br/>no accumulated context]
    CLIP --> RES[Per-block result<br/>chronological visual/audio observation<br/>character descriptions]
    RES --> MAS[analysis master<br/>work/ai_explain/runs/fingerprint]
    MAS --> EX[Export bundle<br/>analysis document + script-writing prompt]
    EX --> LLM[External LLM]
    LLM --> J[JSON narration segments<br/>id, start, end, text, one narrator]
    J --> VAL[Validate: schema, ordering,<br/>overlap, 7-12 s target / 15 s max]
    VAL --> PUB[workflow.publish_narration<br/>policy: narration]
    PUB --> SPINE[[Final Segments]]
    SPINE --> SCRIPT[Script and Dub<br/>narration text per segment]
    SCRIPT --> TTS[[Existing TTS]]
    TTS --> ED[[Existing Edit handoff]]
    style SPINE fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style TTS fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style ED fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style XB fill:#31291f,stroke:#c9a227,color:#f6efdc
    style CLIP fill:#31291f,stroke:#c9a227,color:#f6efdc
    style RES fill:#31291f,stroke:#c9a227,color:#f6efdc
    style MAS fill:#31291f,stroke:#c9a227,color:#f6efdc
    style EX fill:#31291f,stroke:#c9a227,color:#f6efdc
    style VAL fill:#31291f,stroke:#c9a227,color:#f6efdc
    style PUB fill:#31291f,stroke:#c9a227,color:#f6efdc
    style J fill:#2b2b2b,stroke:#888,color:#ddd
    style LLM fill:#2b2b2b,stroke:#888,color:#ddd
```

The important structural claim: **nothing new appears after `PUB`.** The
Explanation workflow contributes a producer and an export; it consumes the same
TTS, takes and Edit as dubbing.

### 4.4 Why AI Visual Mode A cannot be reused as-is

| Requirement | Mode A behaviour | Verdict |
|---|---|---|
| ~30–35 s blocks over the whole video | blocks are built from dialogue components, padded by `padding_s` only; a silence above `2 × padding_s` stops assembly | incompatible (`:139-163`) |
| No transcript needed | `_plan` raises `ANALYSIS_TRANSCRIPT_MISSING` on an empty snapshot | incompatible (`:418-422`) |
| Independent clips, no accumulated context | already independent: one request per block, no conversation state | compatible, reuse |
| Separate default/custom prompt | one `DEFAULT_PROMPT` plus `custom_prompt` | needs a second prompt pair |
| Chronological observation + character description | `scene` fields + per-dialogue notes exist | reuse shape, different content |
| No narration segmentation | Mode A has none | compatible |
| Export analysis + writing prompt | only the exchange projection exists | needs a new export |

Audit 08's recommendation stands: a sibling tool with its own namespace is
cheaper and safer than a mode field, because `_fingerprint` includes every
`Options` field except `attempts`/`on_failure` (`:391-402`) and a new field would
invalidate every existing run's fingerprint.

---

## 5. Correction and regeneration parity

Two scenarios were specified. They fail in different layers, which is why they
must be audited separately.

### 5.1 Scenario A — wrong library voice, discovered after translation, generation, or editing

| Capability | Status | Evidence |
|---|---|---|
| Change the bound voice for a speaker | **IMPLEMENTED** | `voice_assignments.save`, `:186-229`; route `production_api.py:121-137` |
| Revision guard on the project | **IMPLEMENTED** | `:191-192`, `save_project(expected_revision)` |
| Audit trail of assignments | **IMPLEMENTED** | `work/voices/history/<revision>-<ns>.json`, `:226-227` |
| Mark takes as needing regeneration | **MISSING** | `save` never touches `takes/`; compare `speakers._flag_takes`, `:210-219` |
| Surface "this take used a different voice" to the client | **MISSING** | `take_rows` reports only `translation_stale`, `audio_missing` (`production_api.py:92-97`) |
| Automatic regeneration on voice change | **MISSING by design** | `tts.generate` skips approved/generated takes unless `force` (`:296-320`) |
| Edit clip retiming/flagging after voice change | **MISSING** | `sequence.rs` compares WAV hashes only (`:35-40`); the clip still plays the old audio |
| Undo the voice change | **PARTIAL** | the project revision history exists; no undo command, no take restoration |
| Notify the user | **PARTIAL** | SSE event emitted for `take.approved` (`system_api.py:485-486`), none for voice assignment |

Concrete consequence: after `POST /voice-assignments` with a different profile,
the UI shows a new voice, Script & Dub shows new text and new assignments, and
every existing clip in Edit still plays the old voice. Nothing reports the
disagreement. This is the most user-visible correctness gap found in this audit.

**PROPOSED P4 — voice-identity invalidation at the take layer.** Add a
`voice_identity` field to the take record (profile id + reference hash, both
already computed in `tts._fingerprint`, `:34-42`) and reuse the existing
`_flag_takes` pattern: on assignment change, set `voice_review_required` with
`before`/`after`; expose it in `take_rows` next to `translation_stale`; have
`add_generated` skip those takes exactly as it skips stale translations
(`sequence.rs:210-212`). No new module, no new store, and the same undo pattern
(`speakers._flag_takes` restore, `:384-391`) applies.

### 5.2 Scenario B — wrong speaker assignment, discovered during generation or editing

| Capability | Status | Evidence |
|---|---|---|
| Reassign a set of lines | **IMPLEMENTED** | `mutate("assign")`, `:300` |
| Merge two speakers, with scope guard | **IMPLEMENTED** | `:305-314`; `expected_affected_count` |
| Split a line at the playhead | **IMPLEMENTED, constrained** | `split_edit`, `:441-465`; refuses when a translation or take exists (`SPLIT_REQUIRES_UNGENERATED`, `:446-447`) |
| Redistribute text after a split | **IMPLEMENTED** | `redistribute`, `:466-476` |
| Guards against stale edits | **IMPLEMENTED** | `expected_revision`, `expected_script_revision`, `operation_id` replay (`:240-246`) |
| Take flagged on identity change | **IMPLEMENTED** | `_flag_takes` writes `speaker_review_required`, `speaker_identity_before/after` (`:210-219`) |
| TTS refuses while text redistribution is pending | **IMPLEMENTED** | `SPEAKER_TEXT_REVIEW` (`tts.py:95-96`) |
| TTS refuses unmapped human speaker | **IMPLEMENTED** | `SPEAKER_MAPPING_REQUIRED` (`:100-104`) |
| Final Segments invalidated by identity change | **IMPLEMENTED** | `speaker_ref` is in `PRODUCTION_FIELDS` (`dubbing_workflow.py:33-37`) → new semantic signature → `FINAL_SEGMENTS_STALE` |
| Unaffected lines keep IDs and translations | **IMPLEMENTED** | `_allocate_ids`, `:335-367`; `_reconcile` preserves and archives (`:370-485`) |
| AI Visual becomes stale after a speaker change | **IMPLEMENTED** | `_snapshot` includes `speaker_ref` (`:90-91`) → fingerprint mismatch → `state: "stale"` (`:692-702`) |
| AI Visual *hard-refuses* to plan while Final Segments are stale | **IMPLEMENTED** | `_plan` → `_inputs` → `_snapshot` → `handoff` → `require_current` (`:86`, `dubbing_workflow.py:709`) |
| Block review invalidated when inputs change | **IMPLEMENTED** | `_review_basis` vs live lines, `ANALYSIS_PLAN_CHANGED` (`:562-565`) |
| Edit clips updated after a rebuild | **MISSING** | clips bind by path only (`sequence.rs:195-199`); retired lines orphan their clips |
| Undo/redo of a speaker edit | **IMPLEMENTED** | stacks with registry patches, line fields, take flags, split snapshots (`:358-394`) |

#### Is re-transcription required after a Scenario B correction?

**No — not for an assignment change, and not for a split.** Assignment changes
edit the mapping registry and `work/speakers/review/assignments.json`; the ASR
transcript and raw review text are untouched. A split writes new child lines into
the review documents with `parent_line_id` and `split_provenance`
(`:452-454`) and snapshots the originals under
`work/speakers/original_segments/` (`:458-461`).

**Yes — for a merge of two ASR segments into one new ASR segment**, and for any
correction that must change *word boundaries inside* a segment, because raw
review IDs are positional (`segment.py:66-68`) and `segment.build` refuses to
reuse an existing review (`:115-116`). The current design deliberately does not
support that; the supported equivalent is split-then-redistribute, which
preserves the parent and its evidence.

#### The invalidation chain, end to end

```mermaid
flowchart TD
    E[Speaker edit: assign / merge / split / delete] --> M[speakers.mutate]
    M --> R1[registry revision + 1<br/>undo entry]
    M --> R2[line fields on review docs<br/>or split children + snapshot]
    M --> R3[_flag_takes<br/>speaker_review_required<br/>identity before/after]
    R1 --> S[Semantic signature changes<br/>speaker_ref in PRODUCTION_FIELDS]
    R2 --> S
    S --> F[Final Segments STALE<br/>FINAL_SEGMENTS_STALE]
    F --> G1[script.load_dubbed refuses]
    F --> G2[speakers.enriched effective refuses]
    F --> G3[tts.generate refuses via enriched]
    F --> G4[voice_assignments.cast refuses]
    F --> G5[ai_visual plan refuses via handoff]
    F --> G6[exchange export refuses via master]
    F -.-> G7[Edit clips NOT invalidated<br/>MISSING]
    G1 --> B[dubbing_workflow.impact<br/>dry-run delta]
    B --> B2[dubbing_workflow.build<br/>stable IDs, archive translations,<br/>orphan takes flagged]
    B2 --> OK[Final Segments current]
    OK --> H1[Script text preserved per line ID]
    OK --> H2[Takes kept, flagged for review]
    OK --> H3[AI Visual must be re-planned and re-run]
    style G7 fill:#3a2323,stroke:#c96a6a,color:#f6e0e0
    style H1 fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
    style H2 fill:#20303a,stroke:#6fb1d8,color:#e8f2f8
```

`impact` is the important affordance for the UI: it projects the same delta
without writing (`:649-682`), including `review_required`, `new`, `retired`,
archived translations and orphaned takes.

### 5.3 Classification summary

| Area | Class |
|---|---|
| Speaker reassignment, merge, overlap, portrait, rename | migrated and verified (code, routes, guards) |
| Line split + redistribution | migrated and verified, with a deliberate constraint |
| Take flagging on identity change | migrated and verified |
| Semantic-signature invalidation | migrated and verified |
| Rebuild with stable IDs, translation preservation, take orphaning | migrated and verified |
| AI Visual staleness after a correction | migrated, verified by code path |
| AI Visual re-plan after correction | migrated; requires re-running inference — **unverified at runtime** |
| Voice-identity invalidation of takes | **missing** |
| Edit clip invalidation after rebuild | **missing** |
| Line exclusion / `included` control | **missing** (`capabilities.py:105-110`) |
| Legacy `forge segments exclude`, `forge timing validate`, `forge export render` | **changed**: not in the native CLI (`cli.py:41`, `:107-219`) |
| Cross-scene multi-segment work | **unverified**: `FINAL` and `_segments` hardcode `scene_001` (`dubbing_workflow.py:21`, `script.py:19-23`) |

The last row is worth flagging to the owner: `scene_001` appears as a literal in
`dubbing_workflow.FINAL`, `script._segments`, `tts._load_lines` and
`segment.build`'s default. Every workflow in this build is single-scene. An
Explanation export that spans a whole film therefore fits the model (one scene,
many blocks) but not a multi-scene dubbing model.

---

## 6. Risk register

Severity: **H** = data loss or silent wrong output, **M** = rework or user-visible
confusion, **L** = cosmetic or contained.

| # | Risk | Sev | Evidence | Mitigation |
|---|---|---|---|---|
| R1 | Fabricated ASR provenance: narration published by faking `transcript.json`/review rows would make the Master and exchange claim evidence that never existed | **H** | `_basis` `:291-293`; `handoff` `:718-721` | Honest `meta.provenance`/`policy`; null ASR fields; explicit refusal to backfill invented segments |
| R2 | Restarting transcription destroys raw review identity (positional IDs) while Final IDs survive | **H** | `segment.py:66-68`, `:115-116`; `_allocate_ids` `:335-367` | Document that a re-transcribe is a new project for review purposes; rely on Final ID ledger; never silently renumber |
| R3 | Voice change leaves wrong-voice takes valid, in Edit, and skipped on regeneration | **H** | `voice_assignments.save` `:186-229`; `tts.py:296-320`; `sequence.rs:35-40` | Proposed P4 take-level voice identity + `take_rows` surface + `add_generated` skip |
| R4 | A rebuild retires a line; the Edit clip survives and keeps playing audio that no longer belongs to any live segment | **H** | `sequence.rs:195-199`; `take_rows` filter `production_api.py:78-84` | Report orphaned clips from `reconcile.orphaned_takes` (`:466-468`); propose an Edit-side "orphaned clip" list, not automatic deletion |
| R5 | Explanation writes Final Segments over a dubbing timeline (or vice versa) and loses it | **H** | `build()` archives to `work/segments/workflows/<sig>.json` `:612`; no provenance guard | `policy`/`provenance` guard plus explicit force flag in P1 |
| R6 | Adding a field to `ai_visual.Options` invalidates every existing fingerprint | **M** | `_fingerprint` `:391-402` | Sibling tool with its own namespace (audit 08 §7.2) |
| R7 | Narration blocks accepted by the importer but with overlapping or out-of-order bounds create a Final Segments document no consumer can use | **M** | `plan_blocks` rejects invalid ranges `:126-128`; `script.put` does not validate timing | Validate monotonic, non-overlapping, within duration, before publish |
| R8 | Narration segment IDs supplied by the LLM do not satisfy the `L\d{6}` invariant used by takes | **M** | `production_api.py:58,83,259`; glob `L*.json` `:81` | Accept the LLM id as `narration_id`; allocate Final `L` IDs from the existing ledger; keep a mapping in `meta` |
| R9 | Exchange/save CAS mismatch after an Explanation import | **L** | `dubbing_exchange._current` `:98-104` | Reuse the token flow; import is a second, separate context |
| R10 | Concurrent GPU jobs (analysis + TTS) | **M** | `ai_visual._INFERENCE` `:40`; `project.gpu_lock` `:172` | Keep the existing single-inference lock; Explanation analysis must use it |
| R11 | Block review journal and Master diverge after an interrupted run | **L** | `_write_master`/`_manifest` derive from the journal `:748-760` | Reuse the derive-on-read pattern; do not write Master directly |
| R12 | "Skip" semantics diverge: dubbing skip writes a skipped Master; an Explanation skip has no Master yet | **M** | `:901-903`; `_write_master` `:603-606` | Define Skip for Explanation as "no narration analysis, publish narration from the LLM prompt alone" |
| R13 | UI shows Explanation controls that the backend refuses (stale Final Segments, runtime unavailable) | **M** | `workflow_ui.rs:74-81,96-105` | UI must read `reason`/`code` and disable, following the existing `stale` pattern |
| R14 | Resource: 2B VLM per 30–35 s clip over a feature-length video is many requests | **M** | `MODEL = "LFM3-Omni-2B-Q8_0"` `:27`; machine snapshot 17.0 GB VRAM | Estimate block count and total runtime before promising a duration; resumable checkpoints already exist |
| R15 | Prompt drift: `prompt_update` exists for Mode A's default prompt only | **L** | `get_status` `:697-699` | Mirror the `_PREVIOUS_DEFAULT_PROMPT` mechanism for the Explanation default |

---

## 7. Phased minimal plan

Nothing below is approved. Each phase is independently revertible and does not
start until the owner answers section 8.

### P0 — Decisions (owner)
Answer Q1–Q6. No code.

### P1 — Narration timing spine (backend, OpenCode)
`workflow.publish_narration` as specified in 3.1, plus a `provenance` guard and a
rebuild report. Unit-level tests: ID stability across a re-import with one edited
segment; refusal to overwrite a `final_dubbing` document; empty-ASR-meta honesty.
No UI. No change to `build()`, `_basis`, `script.put`, `tts`, `take_rows`,
`sequence.rs`.

### P2 — Explanation analysis (backend, OpenCode)
New sibling module in `work/ai_explain/` with: a duration-driven planner
(30–35 s, backend-chosen boundaries, last block clamped), its own prompt pair and
`_PREVIOUS_DEFAULT_PROMPT` equivalent, independent per-block inference reusing
`runtime_status`/`_infer`, its own master writer (no `workflow.handoff`), its own
manifest and checkpoint layout, and an export that returns both the analysis
document and the script-writing prompt. Reuse `_rollup`, `_checkpoint`,
`_read_results` and the `_INFERENCE` lock. Do **not** touch `ai_visual.py`'s
fingerprint or `Options`.

### P3 — Narration import (backend, OpenCode)
`POST .../narration/validate` and `.../import` in the Explanation namespace:
strict JSON (reuse the `object_pairs_hook` duplicate-key pattern from
`dubbing_exchange.validate`), duration/ordering/overlap checks, then
`publish_narration`, then `script.put` for the narration text. Emits the existing
`script.put` record so history and revisions work.

### P4 — Correction parity gap (backend, OpenCode)
Take-level voice identity as in 5.1: field on the take, flag on assignment
change, surface in `take_rows`, skip in `add_generated`. This is a bug fix that
benefits dubbing *and* Explanation, so it should not wait for the UI.

### P5 — UI (later, Codex)
Third workflow option in `prepare.rs:411-428` (engine gating must not claim an
ASR requirement that Explanation does not have); an Explanation panel modelled on
`workflow_ui::visual` with plan/run/pause/retry/export-copy; block list with
review; skip; and stale/refusal states. Defer Script & Dub changes: the existing
exchange dialog already handles paste-validate-save and the narration import
should look like it, not replace it. Defer Edit changes: clips already work; the
only Edit ask is a read-only "orphaned clip" report (R4), which is optional.

### P6 — Verification (OpenCode, then owner)
Verify with artifacts, not assertions: publish narration → `require_current`
ready → `tts` on one line → `take_rows` shows it → Edit place → edit one
narration segment → re-import → same L-ID for unchanged segments, stale flags for
the changed one → rebuild → translation preserved. Record what was *not* verified
(no model inference, no UI run).

Sequencing note: P1 and P4 are independent of P2/P3 and can land first; P3 needs
P1; P2 needs nothing but the runtime, so it can proceed in parallel.

---

## 8. Open owner questions

1. **Project mode or project type?** Should Explanation be a third
   `dubbing_workflow` value on the same project, or a separate project that can
   never hold an ASR-derived Final Segments document? The guard in R5 is simpler
   if a project is one or the other for life.
2. **Is 7–12 s preferred / 15 s max a hard validation rule or advice?** Hard
   rules must be enforced in the importer (P3), which means rejecting an LLM
   answer rather than trimming it. Rejecting is the honest option but costs a
   round-trip.
3. **Who owns segment identity — the LLM or the backend?** This audit recommends
   the backend (ledger-allocated `L` IDs, LLM id kept as `narration_id`). Confirm,
   because it changes what the prompt must ask the external model to emit.
4. **May the Explanation export include the source-language transcript** if ASR
   happened to run? It would improve the external LLM's script quality but makes
   transcription quasi-required in practice, contradicting "optional".
5. **Skip semantics.** Does "skip AI Visual" in Explanation mean "produce the
   script-writing prompt from the video metadata alone, with no visual
   observations"? If not, what is the fallback?
6. **Voice-change invalidation strictness (R3).** Should a voice change flag
   takes for review (recommended), or hard-block TTS and Edit until they are
   regenerated? Blocking is safer but can strand a finished edit.
7. **Multi-scene.** Is single-scene (`scene_001`) a permanent constraint for this
   milestone? If a film must be analysed as one scene, the plan above is sound; if
   not, the spine needs a scene-aware refactor first, and that is a much larger
   change.

---

## 9. Verified, partially verified, unverified

**Verified by source reading in this audit:** every contract in section 2; the
gate chain in 5.2; the missing voice-take invalidation in 5.1; the absence of a
native line-exclusion control; the two-option mode picker; the absence of Mode B
planner and export; `_plan`'s transcript requirement; the fingerprint composition.

**Partially verified:** correction undo/redo (code paths read, not exercised);
split/redistribute (code read, `original_segments` snapshot paths confirmed, not
run); Edit handoff hash guard (code read, not run); AI Visual review journal
repair-on-read (code read, not run).

**Unverified — requires execution, explicitly out of scope:** whether the 2B VLM
produces usable whole-frame observations at 30–35 s; realistic total analysis time
for a feature-length source; UI behaviour of any new control; Premiere/FilmCraft
import of a sequence containing narration clips; whether an external LLM reliably
emits in-range narration segments.

**Not claimed:** any change to model behaviour, any performance figure, any
statement that the pipeline "works" end to end on a real film. Those require a
runtime run and an owner decision.

---

## Appendix A — Evidence index (primary references)

| Topic | File | Lines |
|---|---|---|
| Workflow modes, managed gate | `backend/forge/tools/dubbing_workflow.py` | 20-28, 40-56 |
| Basis / ASR requirement | same | 287-316 |
| Semantic signature and match | same | 33-37, 311, 319-332 |
| Stable ID allocation | same | 335-367 |
| Rebuild reconcile, archives, take orphaning | same | 370-485 |
| Status and staleness gate | same | 488-525 |
| Build | same | 552-646 |
| Impact (dry run) | same | 649-682 |
| Master handoff | same | 693-733 |
| Script storage, import validation, CAS | `backend/forge/tools/script.py` | 15-23, 39-58, 75-102, 126-212 |
| Speaker resolution, publication, take flags, mutate, split | `backend/forge/tools/speakers.py` | 25-62, 110-137, 139-202, 210-219, 233-439, 441-476 |
| TTS inputs, skip rules, take record, fingerprint | `backend/forge/tools/tts.py` | 27-60, 80-118, 296-320, 555-576 |
| Voice assignment save, cast, capabilities | `backend/forge/tools/voice_assignments.py` | 12-56, 59-94, 186-229 |
| Exchange export/validate/save | `backend/forge/tools/dubbing_exchange.py` | 40-186 |
| AI Visual options, snapshot, planner, fingerprint, plan | `backend/forge/tools/ai_visual.py` | 58-114, 117-177, 391-436 |
| AI Visual review, master, status, run | same | 488-592, 595-637, 668-739, 889-944 |
| Raw review and scene document | `backend/forge/tools/segment.py` | 17-128 |
| Capability declarations | `backend/forge/capabilities.py` | 46-129, 139-155 |
| Project defaults | `backend/forge/project.py` | 18-38, 40-75 |
| Production routes | `backend/forge/production_api.py` | 63-98, 101-194, 200-275 |
| Analysis block routes, editor, script export | `backend/forge/system_api.py` | 324-354, 462-465, 506-521 |
| CLI surface | `backend/forge/cli.py` | 41, 107-219 |
| Edit handoff and clip identity | `crates/ui-egui/src/dubforge/sequence.rs` | 14-46, 195-286 |
| Workflow mode picker | `crates/ui-egui/src/dubforge/prepare.rs` | 374-386, 388-484 |
| AI Visual panel | `crates/ui-egui/src/dubforge/workflow_ui.rs` | 14-109 |

## Appendix B — Terminology used in this report

- **Final Segments** — `work/segments/scene_001.json`, the authoritative timing
  spine; not the same thing as the ASR transcript or the raw review units.
- **Master Dubbing JSON** — the `handoff()` projection of Final Segments plus
  Script text and analysis annotations.
- **Review units** — `work/speakers/review/scene_001.json`, the immutable-ish
  evidence the speaker mapping operates on.
- **Take** — `takes/<line_id>.json` plus `takes/audio/<line_id>.wav`.
- **Mode A / Mode B** — existing dialogue-anchored AI Visual / proposed
  duration-driven Explanation analysis (audit 08 naming).
