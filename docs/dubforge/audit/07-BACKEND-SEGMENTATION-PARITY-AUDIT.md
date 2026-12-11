# Backend Migration and Dialogue Segmentation Parity Audit

**Target:** `<repo>` (branch `studio`, HEAD `e41d26c`, clean tree at audit start)
**Legacy reference:** `<legacy-workspace>` (`main`, no commits; all files untracked)
**Report:** Task 006 — read-only audit before Casting refinement
**Requirements referenced:** AR-01–06, WF-04, CA-08, SD-02 (supplied in the task; the identifiers do not appear in either repository, so they are mapped by topic below rather than quoted)

## Method and evidence labels

This is **source-code and artifact inspection only**. No build, test suite, model inference, GUI action, settings change, project edit, model download, commit or file deletion was performed. No production code was changed. Evidence came from:

- direct reads of both trees, with file:line references;
- read-only SHA-256 hashes and `git diff --no-index` on migrated modules;
- already-present QA artifacts under `target/qa/`, `qa/casting/` and legacy `docs/`/`reports/`;
- prior audits under `docs/dubforge/audit/01`–`06`.

Labels used for each important finding: **IDENTICAL** (byte-equivalent), **EQUIVALENT** (same observable behaviour through a different implementation path), **CHANGED** (same feature, different behaviour or wiring), **MISSING**, **STILL DEPENDENT**, **UNVERIFIED**.

Where a claim rests only on test *source* or a prior report's recorded pass count, it is explicitly not called executed.

---

## 1. Runtime independence findings

### 1.1 How the backend starts — INDEPENDENT

`crates/ui-egui/src/dubforge/service.rs:11-17` finds the repository by walking up from the executable to a directory containing `scripts/backend.py`. `service.rs:58-80` chooses the interpreter (`DUBFORGE_PYTHON`, else `<repo>/.venv/Scripts/python.exe`, else PATH), spawns that interpreter with `<repo>/scripts/backend.py <portfile> <data-dir> <pid>`, sets `DUBFORGE_STUDIO_DATA`, and reads the ephemeral port from the ready file. No `PYTHONPATH` is set by Rust and no legacy path is used.

`scripts/backend.py:40` does `sys.path.insert(0, str(root / "backend"))` and `:41` `os.chdir(root)` before `import forge` (`:43-44`), so the imported package is `backend\forge`. The data-root guard at `:26-31` confines writes to app data, a QA subfolder, or an explicitly named `DUBFORGE_STUDIO_DATA` directory.

**Finding R-1 — INDEPENDENT.** The default launch path has no dependency on `<legacy-workspace>`.

### 1.2 The one legacy code path is opt-in — STILL DEPENDENT only when explicitly enabled

`scripts/backend.py:47-70` defines `_mount_legacy()`: it returns immediately unless the environment variable `DUBFORGE_LEGACY_SOURCE` is set; when set, it requires `<legacy>/src/forge` to exist, appends it to `forge.__path__`, `tools.__path__` and `worker.__path__`, and mounts the legacy FastAPI app (`:76-79`). `backend/forge/paths.py:12` likewise selects the legacy `frontend/` only under that variable.

**Finding R-2 — CHANGED / conditional.** With the variable unset, the legacy repository may be completely inaccessible and the audited workflow still runs from the current tree. With it set to a missing tree, startup raises `ValueError` (`scripts/backend.py:59-60`) and the Rust side reports "Local Python backend did not start" (`service.rs:96`). This is a development convenience, not a default dependency.

### 1.3 No implicit legacy imports or mounts — INDEPENDENT

A scan of all `.rs` files under `crates/ui-egui/src/dubforge` and `apps/filmcraft/src`, all `backend/**/*.py`, all `scripts/*.ps1` and `data/prepare.toml` found **zero** occurrences of `DubForge-Agent-Workspace`, `DubForge-Projects`, `VoiceStudio`, `VideoLingo-main`, `dubbing_studio_v3` or `Premiere_XML_Generator`. Occurrences elsewhere are:

- documentation/handover prose (`docs/dubforge/audit/01:47`, `04:4`, `05:118`, `docs/dubforge/handover/CODEX-START-HERE.md:30,60-61,90`);
- historical provenance stored in QA JSON (e.g. `qa/acceptance/.../takes/L500001.json:5` records `<local>/Modal\VoxCPM\models\openbmb__VoxCPM2`).

No `.pth` files, junctions/symlinks or config keys pointing at legacy application source were found. All `except ImportError` fallbacks in workers (`gpu_worker.py:523`, `whisperx_align.py:38`, `moss_runner.py:382`, `separation_runner.py:826`, `guard.py:22-27`, etc.) resolve to the **current** `<repo>/backend`; none falls back to legacy code.

### 1.4 External runtimes are not legacy source — INDEPENDENT in principle, STILL DEPENDENT in provisioning

`worker/spawn.py:33-46` spawns `[python, "-m", module, "--job", ...]` with `PYTHONPATH = <repo>/backend + existing`. `model_runtime.py:304-309` spawns the VoxCPM2 daemon with the configured interpreter; `tools/asr.py:222,344` uses the configured VoxCPM interpreter for FunASR; `tools/asr.py:84-102` uses `whisperx_python` for `worker/whisperx_align.py`; `tools/asr.py:233-274` uses the MOSS interpreter with the now-bundled `worker/moss_runner.py`; `tools/separation.py` uses the configured UVR interpreter with `worker/separation_runner.py`.

The paths in `data/prepare.toml` (`<local>/Modal\VoxCPM`, `<local>/AI_Models`, system Python 3.11 with `whisperx`, FFmpeg) are **installed model weights and runtimes**, not legacy application source code. Packaging copies only `backend/forge`, `backend/configs`, `backend/requirements.txt` and `scripts/backend.py` (`scripts/package-dubforge-alpha.ps1:15-20`). MOSS remains externally provisioned: `moss_runner.py:41-58` resolves the model package via `AG_MOSS_REPO` or `<model-dir>/../repo`, and needs a GPU unless `--allow-cpu`.

**Finding R-3 — STILL DEPENDENT (external assets).** Inference requires those installed assets. Whether they are currently healthy is **UNVERIFIED**; no inference was run.

### 1.5 Can the audited workflow run without the legacy tree? — INDEPENDENT (code level)

Prepare → `transcribe_review` → WhisperX alignment → review units → `workflow.build` → Script exchange → TTS all resolve to modules in the current `backend/forge`. Rust export/render/interchange are native crates, not Python legacy modules. The supported entrypoints are the HTTP stage routes (`prepare_api.py:676-679`, `production_api.py:163-165`) or the thin HTTP CLI (`backend/forge/cli.py:41,142-152,196-204`), **not** the legacy `forge asr … / segment … / export …` command set.

**Finding R-4 — MISSING (CLI compatibility).** Legacy commands `export`, `timing`, `voice verify`, `qc report` and most CRUD subcommands do not exist in the current CLI; several capabilities are declared `501 CAPABILITY_DEFERRED` (`capabilities.py:16-23,46`; `system_api.py:201,348-350`). This is a feature-coverage gap, not a runtime dependency.

---

## 2. Legacy versus native module migration matrix

Hash comparison (first 8 SHA-256 characters), plus read-only `git diff --no-index`:

| Module | Legacy | Native | Class |
|---|---|---|---|
| `tools/smart_chunk.py` | `E7C44603` | `E7C44603` | **IDENTICAL** |
| `tools/segment.py` | `B9E3CA0E` | `B9E3CA0E` | **IDENTICAL** |
| `tools/source_pauses.py` | `EAF8C80D` | `EAF8C80D` | **IDENTICAL** |
| `tools/dubbing_exchange.py` | `B4A7E5A1` | `B4A7E5A1` | **IDENTICAL** |
| `tools/script.py` | `AC0C745B` | `AC0C745B` | **IDENTICAL** |
| `tools/voice_library.py` | `B3017A34` | `B3017A34` | **IDENTICAL** |
| `tools/tts_config.py` | `5C3FA005` | `5C3FA005` | **IDENTICAL** |
| `manifest.py` | `DC1E1691` | `DC1E1691` | **IDENTICAL** |
| `atomicio.py`, `hashing.py`, `tools/speaker_storage.py`, `tools/target_tags.py`, `tools/media.py` | — | — | **IDENTICAL** |
| `tools/dubbing_workflow.py` | `EBE3B663` | `BCB14E12` | **EQUIVALENT** — one line differs at `:101`: `asr_engines.compatible(..., asr_engines.source_language(project))` instead of `project.get("languages",{}).get("source")` |
| `tools/speakers.py` | — | +15 lines | **EQUIVALENT core / CHANGED surface** — adds `use_detected` and `delete` at `:274-288`; validation/publication otherwise identical |
| `tools/asr.py` | `E469ABB4` | `07FAF3DA` | **CHANGED** (+105/−53): config-driven interpreters and models, bundled MOSS runner, always-on compatibility check, cancellation, language detection, zh-only alignment gate, `run_watched` guard |
| `tools/asr_engines.py` | `8FD9AB65` | `F62F45DD` | **CHANGED** (+11/−4): `source_language()`, `auto` allowed for MOSS, bundled runner path |
| `tools/tts_engines.py` | `99E27F64` | `8F8A5A1F` | **CHANGED** (+7/−9): no hard-coded legacy model paths; package-root-derived defaults |
| `paths.py` | — | +36/−7 | **CHANGED**: defaults now `data/projects`, `data/voices`; legacy `<projects-root>` defaults removed |
| `job_control.py`, `model_runtime.py`, `tools/common.py`, `worker/spawn.py`, `worker/gpu_worker.py`, `worker/whisperx_align.py`, `worker/kitten_tts_worker.py`, `worker/maya2_worker.py`, `tools/separation.py` | — | — | **CHANGED**: ownership/guards/cancellation/config paths; none reintroduces legacy source |
| `server/{app,studio_routes,voice_routes}.py`; `tools/{edit_sequence,export,filmcraft,mix,premiere_xml,qc,render_preflight,studio_reference,studio_transcript,studio_voice,timing,video_encoding,voice,voice_reference_transcribe}.py`; `worker/reference_whisper.py` | present | absent | **MISSING** (19 modules); not imported by any current runtime module |
| `capabilities.py`, `errors.py`, `events.py`, `hardware.py`, `job_history.py`, `model_registry.py`, `prepare_api.py`, `prepare_history.py`, `production_api.py`, `system_api.py`, `voice_studio.py`, `voice_studio_api.py`, `worker/guard.py`, `worker/moss_runner.py`, `worker/separation_runner.py` | absent | present | **NEW** in current repo |

**Finding M-1 — IDENTICAL / EQUIVALENT.** Every module that implements ASR canonicalization, review units, dialogue segmentation, pause verification, script editing and the exchange is present in the current repo and is byte-identical or differs by one line. **Finding M-2 — MISSING.** The post-generation modules and their tests were not migrated; those features are deferred to native Rust/FilmCraft or unavailable.

**Finding M-3 — STILL DEPENDENT (for parity proof).** The legacy segmentation test suites (`tests/test_smart_chunk.py`, `test_segmentation_rules.py`, `test_source_pauses.py`, `test_dual_workflow.py`, `test_workflow_recovery.py`, `test_human_speakers.py`, `test_speaker_management.py`) have no native counterpart. `docs/dubforge/audit/05-END-TO-END-AND-REGRESSION-TEST-PLAN.md:113-118` explicitly says to build the equivalence harness now, "while `<legacy-workspace>` still exists, because it is the only oracle".

---

## 3. Single Speaker execution flow

### 3.1 Chain and entrypoints

**Legacy:** `src/forge/cli.py:105-116,293-303` and `server/app.py:626-640,652-662` → `tools/asr.py:115` `transcribe()` → `worker/gpu_worker.py:60-210` (SenseVoice + FunASR VAD) → optional `worker/whisperx_align.py:61-105` → `smart_chunk.py:79-132` `canonical_from_raw()` → `tools/segment.py:130` `prepare_review()` → `tools/dubbing_workflow.py:552` `build()` → `tools/dubbing_exchange.py:40` `export()`.

**Native:** `backend/forge/prepare_api.py:676-679` (`POST /stages/transcribe_review/run`) or `python -m forge stage SLUG transcribe_review` (`cli.py:41,142-152`) → the same byte-identical `tools/asr.py`, `smart_chunk.py`, `segment.py`, `dubbing_workflow.py`. Rust "Transcribe" click at `crates/ui-egui/src/dubforge/prepare.rs:474-480`.

### 3.2 Source audio and ASR

`tools/asr.py` uses `work/audio/source_16k.wav`, or `work/separation/vocals.wav` for `asr_audio_source="vocals"` or `"auto"` with vocals present. Selection is cached in `work/asr/input.json`. SenseVoice uses `SenseVoiceSmall`, VAD `speech_fsmn_vad_zh-cn-16k-common-pytorch`, `use_itn=True`, CUDA. The worker sub-chunks each VAD segment at `MAX_CHUNK_MS = 25000` with no overlap, drops chunks <0.1 s, strips `<|…|>` tags and emits `speaker_id: ""`. VRAM guard: ≥2500 MiB free.

Whole-audio versus chunked: SenseVoice is whole-audio with internal 25 s VAD sub-chunks; "windows" mode (`asr_processing="windows"`) plans 300 s targets with a 120 s search zone and silence boundaries from `silencedetect=noise=-38dB:d=0.32` requiring ≥0.32 s overlap, with ±2 s read padding on nominal fallback; windows are SHA-256-cached with per-window checkpoints and seam reconciliation (same alnum text with ≥60% overlap of the shorter unit). MOSS uses contiguous 300 s chunks.

**CHANGED in native:** `asr.py:364` aligns only when raw language is `zh` (legacy aligned whenever `align=True`); `asr_engines.py:12-13` adds `source_language()` and records `requested_language`/`detected_language`; window activity source changed from `vocals.wav` (legacy `:470-471`) to the selected audio (`asr.py:514`); the `legacy_cache` shortcut was removed; `run_watched` and cancellation were added.

**Finding S-1 — EQUIVALENT.** Audio selection, VAD chunking, window planning, ASR quality gate (`speech_span ≥ 30 s` and `< 0.5 chars/s` → `ASR_DEGENERATE_OUTPUT`) and canonical schema are unchanged. **Finding S-2 — CHANGED.** Language handling, alignment gating, interpreter configuration and cancellation are native-only improvements; a non-Chinese source in the current app never reaches WhisperX and stays VAD-only segment granularity.

### 3.3 Alignment and timed units — IDENTICAL

`worker/whisperx_align.py` uses `whisperx.load_audio(sr=16000)`, `load_align_model`, `align(return_char_alignments=False)` and writes `transcript.aligned.json` schema `1.1`, `granularity:"word"`, `timestamps:{aligned:true,method:"whisperx-wav2vec2-zh"}`. Any alignment failure silently downgrades to segment-level `sensevoice-vad-only`, `aligned:false`.

`smart_chunk.py:79-132` `canonical_from_raw()` emits `{id, start, end, text, speaker_id, words}` units plus `granularity`, `timestamps`, `language`, `full_text`, `speakers`, `provenance`. `validate_canonical()` (`:135-158`) rejects empty segments, non-finite/inverted times, >0.05 s overlap (unless managed) and empty text. Stored at `work/asr/transcript.json`, `work/asr/raw_asr_units.json`, `work/asr/input.json`, `work/asr/validation.json`. Gaps are implicit in adjacent `start`/`end`; punctuation stays in `text`.

### 3.4 The two dialogue segmentation engines — IDENTICAL

This distinction is essential and was previously mis-stated in older audits.

**(A) Un-managed CLI/stage path: `smart_chunk.chunk()`** (`:176-283`), policy from `DEFAULTS` at `:42-53` plus `configs/default.toml [chunking.default]`:

```text
profile=single_narrator, preferred_min=6 s, preferred_max=10 s,
soft_max=10 s, hard_max=12 s, long_pause=2 s, merge_gap=1.5 s,
min_line=1 s, punctuation_preference=true, require_same_speaker=true
```

Mandatory flush on speaker change; flush at `gap ≥ 2 s`, at `duration ≥ 12 s`, or at `duration ≥ 10 s` with terminal punctuation (`。？！!?；;，,`). Phase 2 splits >12 s at the last punctuation, else the largest inter-unit gap >0.15 s. Phase 3 merges only lines <1 s, same speaker, gap <2 s, combined ≤10 s. `line_id = L%06d`, `speaker_ref = speaker_id or SPK_01`. `preferred_min`, `merge_gap_s` and `punctuation_preference` are declared but not used in `chunk()`. No gap borrowing.

**(B) Managed path (the one feeding Script & Dub): `dubbing_workflow.build_lines()`** (`:210-284`), `Options` at `:40-46`:

```text
target_s=7.5 (4–20), max_s=12 (7–60), merge_gap_ms=500 (0–1500),
min_pause_ms=300 (300–3000), split_gap_s=2.0 (0–30), mode=smart|speaker_boundaries
```

`_split()` (`:147-207`) splits only turns longer than `max_s`, using real aligned word tokens; candidate boundaries skip token length <2 or gap to next <0.7 s; penalties `aligned_pause=0` (gap ≥0.18 s), `sentence_punctuation=0.5`, `phrase_boundary=1`, chosen by `abs(length - target_s) + penalty`. Merge condition at `:234-248` requires same corrected speaker, no overlap review, no timestamp overlap, gap ≤ `split_gap_s * 1000`, previous boundary `source_turn_end`, and duration/continuity heuristics. Gaps are recorded explicitly as `{after_line_id, before_line_id, start, end, duration_ms, type:"source_gap", basis:"source_turn_timestamps"}` (`:252-256`). A pause marker is emitted only when acoustic evidence confirms silence: `source_pauses.py` uses `silencedetect=noise=-38dB:d=0.3`, `MIN_PAUSE_MS=300`, and requires quiet ≥ `min_pause_ms` and ≥80% of the gap (`:16,20-33,66-101`). There is no timing borrowing; pauses are instruction tokens in the source text.

`_allocate_ids()` (`:335-367`) seeds the ledger at 500000 (`work/segments/workflow-ids.json`), so the first final ID is `L500001`; unchanged content adopts prior IDs by hashed `_identity`; cap 999999. Raw review IDs remain `L000001…` (`segment.py:64-75`).

**Finding S-3 — IDENTICAL.** Both engines and all thresholds are byte-identical across repos. **Finding S-4 — EQUIVALENT.** The one-line `dubbing_workflow.py` difference changes only how the language is read for the multi compatibility check.

### 3.5 When final segments are created — IDENTICAL

In both repos `segment.transcribe_review()` calls `workflow.build(slug)` **immediately** for `dubbing_workflow == "single"` (`segment.py:138-152`, native `:151`). The CLI `segment build` path uses `smart_chunk.chunk()` instead and is the un-managed alternative. Script input is the final segment document projected by `dubbing_workflow.handoff()` (`:704-733`), with `segment_id = line_id`, `speaker_id = speaker_ref`, `original_text = source_text` and per-line `target_voice`/`target_text`.

Single-speaker identity: managed SenseVoice lines carry `speaker_ref = null`; the UI/voice layer substitutes `NARRATOR` (`voice_assignments.py:22,27,32`; `production.rs:178,915,1072`) and `target_voice = {kind:"narrator", key:"narrator"}` (`dubbing_workflow.py:695-696`). The un-managed chunker uses `SPK_01`.

**Finding S-5 — IDENTICAL** (single-speaker finalization timing, ID scheme, speaker identity).

---

## 4. Multi Speaker execution flow

### 4.1 Detected speaker IDs — EQUIVALENT scheme, still external assets

Both repos default multi to MOSS (`asr_engines.py:8`). Labels `S01..Snn` come from the diarizer (`moss_runner.py:15-19,325-332`), are sorted unique, preserved verbatim by `smart_chunk.canonical_from_raw` (`:93,112,119`), and namespaced `W%04d:Sxx` in windowed mode. SenseVoice never invents speakers (`speaker_id: null`).

Legacy loads its runner from `<local>/AudioGenerate\backend\ubr\moss_runner.py` (`asr.py:192-204`); native uses `backend/forge/worker/moss_runner.py` (`asr_engines.py:19-23`, `asr.py:236-241`). **Finding MS-1 — EQUIVALENT** label scheme; **CHANGED** runner location. Cross-run stability is **UNVERIFIED by design**: labels are per-generation clusters, stable only while the cached transcript/review artifacts exist; no identity persistence exists in either repo.

### 4.2 Raw review units vs final script segments — IDENTICAL

Raw units: `line_id L000001…`, `start`, `end`, `source_text`, `speaker_ref` (detected), `raw_unit_id`, `words`, window fields; stored in `work/speakers/review/scene_001.json` with an immutable copy in `work/asr/raw_asr_units.json`.

Final segments: `line_id L500001…`, `source_line_ids`, `parts`, `gaps`, `pauses`, corrected `speaker_ref`, `raw_speaker_ref`, `speaker_mapping`, `speaker_resolution`, `boundary_to_next`, timing and text; stored in `work/segments/scene_001.json` by `dubbing_workflow.py:610-645`. Script skeleton in `work/script/dubbed.json` (`script.py:60-72`).

Native QA proof: `qa/casting/projects/native-transcript-1795198061107/work/segments/scene_001.json` has `meta.workflow_mode = "multi"`, `mapping_mode = "human"`, `mapping_revision = 11`; final `L500004` (4.54–6.82 s) has `source_line_ids ["L000001"]`, `raw_speaker_ref S01`, corrected `speaker_ref S02`, `speaker_mapping human`, `speaker_resolution validated`, `boundary_to_next speaker_change`; `L500007` corrects S02→S03 and `L500006` corrects S03→S02. **Finding MS-2 — IDENTICAL** shapes/persistence; **VERIFIED** that corrections reach final segments.

### 4.3 Detected vs manual mapping — EQUIVALENT core, CHANGED surface

Two registries in both repos: `work/speakers/registry.json` (detected) and `work/speakers/human-mapping.json` (manual draft). Resolution precedence in `speakers.py:53-62`: explicit `speaker_override` → human-mode `unmapped` if no override → legacy script `speaker_ref` → scene mapping → raw detected `speaker_ref`. Corrections are per-line `speaker_ref`/`speaker_override` with `speaker_origin="manual"` (`:253-262`) or scene-wide `scene_mappings[scene][raw] = sid` (`:277-280`).

Native additions: `use_detected` copies detected cards into the human draft and `delete` refuses in-use speakers/voices (`speakers.py:274-288`; UI `production.rs:226-233,255-259`). The current route uses `mode="human"` by default and an action allowlist `create, create_assign, rename, assign, delete, validate, overlap, use_detected` (`production_api.py:97-110`), whereas legacy `app.py:1130-1138` accepted a generic action string. **Finding MS-3 — CHANGED/MISSING:** `merge`, `scene_map`, `split`, `redistribute`, `undo`, `redo` and `portrait` remain implemented in `speakers.py` but are unreachable through the current API/UI.

### 4.4 Casting publication — EQUIVALENT core, CHANGED wrapper

Publication is `speakers.mutate(..., action="validate")` (`speakers.py:321-346` native, `:306-332` legacy): it sets `validated_revision`, writes `work/speakers/workflow-approval.json = {"mode": mode}` for multi, snapshots the published human mapping, and flags affected takes with `speaker_review_required`/`speaker_identity_before/after`. In both repos, successful validation of a **multi** project immediately calls `workflow.build(slug)`: legacy `server/app.py:1135-1136`, native `production_api.py:107-108`. Native also wraps the edit in `prepare_history.capture()` snapshots (`production_api.py:62-68`) and drops legacy's SSE `speakers.updated` event. Rust "Publish mapping" appears only in Manual mode when validation is OK and final segments are not ready (`production.rs:310-316`).

**Finding MS-4 — EQUIVALENT** publication contract and stage timing; **CHANGED** wrapper, defaults and eventing; **MISSING** impact-preview UI (the API `GET /workflow/impact` at `production_api.py:112-114` has no Rust caller).

### 4.5 Does final segmentation consume speaker corrections? — IDENTICAL / VERIFIED

Code path in both repos: validate → `workflow.build()` → `_basis()` (native `dubbing_workflow.py:287-316`) reads `workflow-approval.json`, refuses unless validated (`:299-301`), obtains corrected rows via `speakers.enriched(slug, mapping, review=True)` → `_split()` carries `provisional_speaker_id` and corrected `speaker_ref` (`:196-205`) → `build_lines()` groups on corrected `speaker_ref` (`:237`) and writes `speaker_ref=first["speaker_ref"]`, `raw_speaker_ref=first["provisional_speaker_id"]` (`:258-262`) → FINAL/Script/ledger/rebuild report written (`:610-645`).

Adjacent same-speaker units are grouped subject to the merge predicate in §3.4; speaker changes, overlap reviews, `split_gap_s` breaches, sentence punctuation and duration continuity create `boundary_to_next` reasons (`:272-283`). Gaps are recorded but a timestamp hole alone is not a verified pause (§3.4).

Artifact evidence for the *negative* half of the requirement: `qa/completion-baseline/projects/native-multi-full/` contains `work/asr/transcript.json` with detected `S01,S02,S03` and review units, but **no** `work/segments/scene_001.json` and **no** `work/speakers/workflow-approval.json` — transcription alone did not publish final segments.

**Finding MS-5 — IDENTICAL / VERIFIED** that Multi Speaker finalization waits for Casting publication and uses the corrected speaker mapping.

### 4.6 After assignments change post-publication — IDENTICAL implementation, MISSING tests

Editing assignments removes `validated_revision` (`speakers.py:384-389` legacy / `:399-404` native) and flags takes. `workflow.status()` (`:488-513`) then reports `SPEAKER_VALIDATION_REQUIRED` / `FINAL_SEGMENTS_STALE`; script reads remain available as a read-only projection (`prepare_api.py:453-482`) and writes are gated by `require_current`. On revalidation the rebuild writes a **new** FINAL document rather than mutating old lines in place; `_reconcile()` (`:370-485`) preserves unchanged IDs/translations/takes and gives changed spans new IDs, `supersedes`, `needs_translation_review`, archived translations and orphaned-take annotations. Legacy tests `tests/test_workflow_recovery.py:61-149` demonstrate this; no equivalent native test exists.

**Finding MS-6 — IDENTICAL** semantics in code; **MISSING** migrated regression tests; **UNVERIFIED** runtime behaviour in the native app. Legacy's render gate on `speaker_review_required` (`app.py:609-610`) has no native backend equivalent because render is deferred to FilmCraft (`system_api.py:409-417`); no Rust reference to that flag was found — **MISSING**.

### 4.7 Intended-behavior check

> Single Speaker may form final dialogue segments immediately after transcription; Multi Speaker must form final script segments only after Casting mapping/publication.

**Legacy: MATCHES** (`segment.py:151`; `app.py:1135-1136`; `docs/dual-workflow-v1.md:9-12`; `tests/test_dual_workflow.py:100-106`).
**Native: MATCHES at code level** (`segment.py:151`; `production_api.py:107-108,163-165`; `production.rs:310-316`). Runtime correctness for a two-speaker clip and the late-correction path is **UNVERIFIED** in this repo.

---

## 5. Exact segmentation algorithms and default parameters (consolidated)

| Concern | Managed path (`dubbing_workflow`) | Un-managed path (`smart_chunk.chunk`) |
|---|---|---|
| Preferred duration | `target_s = 7.5 s` (4–20) | `preferred_min = 6 s` (declared, unused) |
| Maximum | `max_s = 12 s` (7–60) | `soft_max = 10 s` (at punctuation), `hard_max = 12 s` |
| Merge gap | `merge_gap_ms = 500` (declared), `split_gap_s = 2.0 s` (operative) | `merge_gap = 1.5 s` (declared, unused), `long_pause = 2.0 s` |
| Minimum pause | `min_pause_ms = 300`, −38 dB, ≥80% quiet coverage | none |
| Minimum line | continuity/short heuristic (`<1 s`) | `min_line = 1.0 s` |
| Speaker changes | mandatory boundary (corrected `speaker_ref`) | mandatory boundary (`require_same_speaker`) |
| Punctuation | split candidates weighted by terminal/phrase/connector lists | terminal punctuation preferred at soft max |
| Overlap | flagged, never auto-merged | rejected by `validate_canonical` |
| IDs | ledger seed 500000 → `L500001…`, content-stable | `L000001…` per build |
| Gap borrowing | none — pause tokens only | none |
| Where applied | `segment.transcribe_review` for `single`; `speakers validate` / `final_segments/run` for `multi` | `forge segment build` / `segment_build` stage |

`configs/default.toml` in each repo supplies runtime paths and `[chunking.default]`; the native copy lives at `backend/configs/default.toml` and `data/prepare.toml` holds installed asset paths. The `configs/profiles/movie_recap.toml` cited in `AGENTS.md:75` does **not exist** in either repo — **UNVERIFIED / docs-only**; actual policy is the `[chunking.default]` table.

---

## 6. Actual input/output comparison with file and function references

### 6.1 Representative single-speaker example (executed QA artifact, read only)

`target\qa\native-pipeline\raw_asr_units.json:9-76` — raw units:

| Raw ID | Start | End | Speaker | Text (truncated) |
|---|---|---|---|---|
| `L000001` | 0.21 | 2.48 | `S01` | 这就是鸡蛋最初形成的鬼样子 |
| `L000002` | 2.55 | 4.48 | `S01` | 你以为鸡蛋一开始就有蛋壳吗 |
| `L000003` | 4.75 | 6.08 | `S01` | 其实它的形成过程 |
| `L000004` | 6.15 | 7.88 | `S01` | 要比你想象中复杂的多 |

`target/qa/native-pipeline/source-dialogue.json:1-16` — final segment `L500001`, 0.21–7.88 s (7.67 s), `source_line_ids = [L000001, L000002, L000003, L000004]`, `speaker_ref/raw_speaker_ref = S01`, `source_pause_policy = meaningful_min_300ms`, `status = confirmed`, `segmentation_reason = continuous_turn_merge`, `boundary_to_next = duration_or_continuity`. Its `parts[].boundary_after` values are `source_turn_end`; `gaps` are 70 ms, 270 ms, 70 ms — all under the 300 ms verified-pause floor, so no pause token was emitted (`pauses: []`). Other finals include `L500003` (16.11–25.01 s, `short_turn_merge`), `L500010`, `L500012`.

Exchange input `target/qa/native-pipeline/script-exchange-input.json:1-19` has `version 1.0`, `target hi`, `ai_advisory true`, `pause_basis "verified_meaningful_source_pauses_min_300ms"`, block `B0001` with line `L500001` / `S01` / 0.21–7.88 s and advisory `ai_emotion`, `ai_reaction`, `ai_uncertainty`. Final translated line `target/qa/native-pipeline/translated-hi.json:5-9` keeps `id L500001` and `speaker S01` with Hindi text. **Finding Q-1 — IDENTICAL** lineage shape to the legacy examples in `docs/dual-workflow-v1.md:22-28`.

### 6.2 Multi-speaker example (executed QA artifact, read only)

`qa/casting/projects/native-transcript-1795198061107/work/speakers/review/scene_001.json:10-26` — raw `L000001`, `speaker_ref S01`.
`.../work/segments/scene_001.json:10-57` — final `L500004`, 4.54–6.82 s, `source_line_ids [L000001]`, `raw_speaker_ref S01` → corrected `speaker_ref S02`, `speaker_mapping human`, `speaker_resolution validated`, `boundary_to_next speaker_change`. Neighbours: `L500007` S02→S03, `L500006` S03→S02. This demonstrates that speaker corrections *change* final segments and boundaries, not just labels.

Negative case: `qa/completion-baseline/projects/native-multi-full/` has detected `S01,S02,S03` and raw review units but no final segment doc and no publication approval. **Finding Q-2 — VERIFIED** stage timing in artifacts.

### 6.3 Source inspection versus executed tests

Everything in §6.1–6.2 is **read from existing files**; no test or inference was run in this audit. Legacy test *source* (`tests/test_smart_chunk.py` 15 tests, `test_segmentation_rules.py` 10, `test_source_pauses.py` 5, `test_dual_workflow.py` 8, `test_workflow_recovery.py`, `test_human_speakers.py`, `test_dubbing_exchange.py` 12) asserts min/max duration, gap thresholds, punctuation fallback, speaker grouping, overlap rejection, no content loss, stable IDs, determinism, publication timing and late-correction recovery. Native `backend/tests/test_contract_api.py` asserts route registration and OpenAPI snapshots plus one script revision/restore flow (`:322-348`); it contains **no** segmentation algorithm test. **Finding Q-3 — MISSING** native algorithm coverage; all parity claims about thresholds rest on byte-identical code, not on a native test run.

---

## 7. Missing logic, regressions and incorrect dependencies

| ID | Class | Finding |
|---|---|---|
| G-1 | **MISSING** | Native segmentation test suites; no equivalence harness. Legacy repo is currently the only oracle (`05-…:113-118`). |
| G-2 | **MISSING** | 19 legacy modules (edit/mix/export/XML/QC/timing/voice/reference tooling) absent; several capabilities return `501 CAPABILITY_DEFERRED`. |
| G-3 | **MISSING** | Speaker actions `merge`, `scene_map`, `split`, `redistribute`, `undo`, `redo`, `portrait` unreachable through the current API even though implemented in `speakers.py`. |
| G-4 | **MISSING** | Casting impact-preview UI (API exists), render gate on `speaker_review_required`, SSE `speakers.updated`. |
| G-5 | **CHANGED** | Native ASR: zh-only alignment gate, language registry/`detected_language`, window activity source, mandatory compatibility check, cancellation. Non-Chinese sources no longer reach WhisperX. |
| G-6 | **CHANGED** | CLI surface: legacy `forge asr/segment/script/...` replaced by thin HTTP `stage` client; legacy workflow documents are not applicable verbatim. |
| G-7 | **CHANGED** | Casting default mode `human` and restricted action allowlist; prepare-history snapshots added on publication. |
| G-8 | **STILL DEPENDENT** | External installed assets (VoxCPM venv/weights, SenseVoice + FSMN VAD, WhisperX zh model, UVR venv, MOSS package/model, FFmpeg). Not legacy application source. |
| G-9 | **STILL DEPENDENT** | Human speaker review/publication is *required* for Multi Speaker finalization — by design, not a defect. |
| G-10 | **UNVERIFIED** | Cross-run stability of MOSS speaker IDs; two-speaker end-to-end native run; post-publication late-correction runtime behaviour; `configs/profiles/movie_recap.toml` referenced only in docs. |
| G-11 | **CHANGED** | Documentation conflict: legacy `reports/pipeline-dataflow-segmentation-audit.md:17-22,164-182` claims final segmentation is advisory-only on the production path; current code and the QA artifacts in §6 show FINAL segments are written at transcription (`single`) and publication (`multi`). The report predates dual-workflow V1; there is still **no second segment rebuild after ordinary ASR validation** in either repo. Reconcile the documents before deciding fixes. |

No finding showed legacy application source being *required* at runtime. The only wrong dependency is the opt-in `DUBFORGE_LEGACY_SOURCE` mount (R-2), which is off by default.

---

## 8. Final script exchange contract comparison

**Legacy contract:** `docs/script-dubbing-exchange-v1.md:17-68`. Input `{version:"1.0", target, ai_advisory, pause_basis, blocks[{id, lines[{id, approved speaker, start, end, text, ai_emotion?, ai_reaction?, ai_uncertainty?}]}]}`; output `{target, lines[{id, speaker, text}]}`; optional output `version` must be `"1.0"`; tag grammar `[emotion:…]`, `[delivery:…]`, `[pause:Nms]`; validation checks exact ID coverage, speaker equality, source-language leakage, tag syntax and nonempty speech; budget checks are warnings only. Routes `POST /script/exchange/{export,validate,save}`.

**Native implementation:** `backend/forge/tools/dubbing_exchange.py` is byte-identical (`B4A7E5A1`) to legacy: `export()` `:40-86`, `validate()` `:107-162`, `save()` `:165-186`; `script.py` is byte-identical (`AC0C745B`) with `validate_scripts()` `:104-122` and revisioned `script.put`. The native Rust UI calls these routes in `crates/ui-egui/src/dubforge/workflow_ui.rs:180-268`, shows "Keep each id and speaker, and put the translation in text" (`:216`), and applies with `{context, output, validation_token}` (`:264-268`). It is gated on `segments["workflow"]["ready"]`, showing "Publish dialogue in Casting first." otherwise (`:139-153`). `production.rs:17-26` confirms Script & Dub rows come from **final** `segments["lines"]`, while Prepare/Casting use `review_lines`.

**Finding X-1 — IDENTICAL.** Exchange JSON shape, revision guard, ID/speaker checks, clean-vs-tagged text split and native UI consumption.
**Finding X-2 — CHANGED.** Refusal naming: native `SOURCE_LANGUAGE_LEAK` (`script.py:113`) versus legacy `TARGET_LANGUAGE_LEAK`; `OVER_SLOT` is not a native token — overruns are recorded but ungated because the Fit stage is deferred (prior audit `01-MASTER-AUDIT-REPORT.md:312-314`).
**Finding X-3 — MISSING.** No native copy of `script-dubbing-exchange-v1.md`; current docs list routes only (`docs/dubforge/BACKEND-ADAPTER.md:18`, `handover/02-API-CONTRACTS-FOR-CODEX.md:97-99`).

---

## 9. Prioritized recommendations for small subsequent fixes

No implementation was performed. Ordered by risk/benefit, each scoped to one small change:

1. **P0 — Port the segmentation equivalence harness (RG-01).** Same timed transcript + same speaker assignments through both repos; assert identical final IDs and start/end within 1 ms and identical SRT order. Use the existing fixture in §6.1. This is the only way to turn "byte-identical code" into a verified parity claim while the legacy oracle still exists (G-1, R-3).
2. **P0 — Add native unit tests mirroring `test_smart_chunk.py`, `test_segmentation_rules.py`, `test_source_pauses.py`** for min/max duration, 300 ms verified pause, 2 s split gap, speaker-change boundary and ID stability. Small because the algorithms are already byte-identical.
3. **P1 — Multi-speaker late-correction regression** mirroring `test_workflow_recovery.py`: publish, change an assignment, verify `SPEAKER_VALIDATION_REQUIRED`, revalidate, verify unchanged IDs preserved and changed spans get `needs_translation_review` (G-1, MS-6).
4. **P1 — Reconcile the contradictory segmentation documentation** (G-11): mark `reports/pipeline-dataflow-segmentation-audit.md` as pre-V1 or amend it, and write the current V1 stage contract into the native docs. Documentation-only.
5. **P1 — Copy `docs/script-dubbing-exchange-v1.md` into the native docs** and align refusal tokens (`SOURCE_LANGUAGE_LEAK` vs `TARGET_LANGUAGE_LEAK`) in user-facing messages (X-2, X-3). Do not change validation semantics without a test.
6. **P2 — Decide explicitly** whether to expose the missing speaker actions (`undo`, `redo`, `merge`, `split`, `scene_map`, `redistribute`, `portrait`) and the Casting impact dialog, or record them as intentionally dropped (G-3, G-4).
7. **P2 — Decide explicitly** whether the zh-only alignment gate should stay (G-5). If non-Chinese alignment is wanted, make it configurable rather than restoring the legacy unconditional attempt.
8. **P3 — Remove or document** the opt-in `DUBFORGE_LEGACY_SOURCE` mount once parity is recorded (R-2), so there is no remaining code path into a repository that will eventually be unavailable.

Fit/mix/export/QC, UI redesign and model downloads are out of scope for this sequence.

---

## 10. Verified, partially verified and unverified findings

### Verified by this audit (source/hash/artifact evidence)
- R-1/R-3: default backend launch and worker paths use only the current repository plus external installed assets; no implicit legacy import or mount.
- M-1: seven core modules are byte-identical; `dubbing_workflow.py` differs by one line.
- S-3/S-4/MS-2/MS-5: segmentation algorithms, ID allocation, pause verification and consumption of speaker corrections are identical in code.
- S-5/MS-4: final segments are created immediately after `single` transcription and, for `multi`, on Casting validation/publication — in both repos.
- Q-1/Q-2: real raw units → final segments → exchange input exist and match the documented shapes; a multi project without publication has no final segments.
- X-1: exchange implementation and native UI consume the same final-segment IDs and contract.

### Partially verified
- EQUIVALENT rather than IDENTICAL: ASR orchestration, MOSS runner packaging, alignment worker, speakers.py action surface, route ownership, publication wrapper. Code paths were read; runtime equivalence was not exercised.
- Stage timing: code and artifacts agree; no two-speaker end-to-end run was performed.
- Runtime independence: static scans are conclusive for code paths; external asset health was not tested.

### Unverified
- Any inference result, WhisperX alignment success, diarization accuracy, cross-run stability of `S01..Snn` labels, export/Premiere import, GUI publication click in a two-speaker project, and post-publication late-correction behaviour in the native app.
- Historical pass counts quoted in legacy docs and earlier audits (not reproduced here).
- Existence/content of `configs/profiles/movie_recap.toml` and the external legacy fixture directory mentioned in prior reports.
- Interpretation of AR-01–06/WF-04/CA-08/SD-02 beyond the topic mapping implied by this task; their definitions are not present in either repository.

---

## Git state

- **Before audit:** current app `studio` at `e41d26c`, clean working tree; legacy workspace `main` with no commits and all files untracked. Nothing was changed during the audit except the creation of this report.
- **After audit:** re-checked — current app still `studio` at `e41d26c`; the only working-tree change is this untracked report (`?? docs/dubforge/audit/07-BACKEND-SEGMENTATION-PARITY-AUDIT.md`); legacy workspace still `main` with no commits and the same untracked files. No implementation files, settings, model directories or projects were touched in either repository. No commit was made.
