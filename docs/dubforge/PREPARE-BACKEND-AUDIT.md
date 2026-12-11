# Prepare refinement and backend verification

Verified 23 November 2026. Scope: Prepare, its artifact recovery bridge, and the minimum native command/history hooks required by that bridge. The existing Home and other workspace layouts were not changed in this task.

## Actual transcription pipeline

Paths below are relative to `<repo>`. The corresponding legacy implementations are in `<legacy-workspace>/src/forge/` with the same module names.

| Mode | Default and actual processing |
| --- | --- |
| Single Speaker | `backend/forge/tools/asr_engines.py::DEFAULTS`: `sensevoice`. `asr.transcribe` → `_transcribe_audio` → `backend/forge/worker/gpu_worker.py::transcribe`. Installed SenseVoiceSmall at `<models-root>/ASR/models/iic/SenseVoiceSmall`, FSMN VAD at `<models-root>/ASR/models/iic/speech_fsmn_vad_zh-cn-16k-common-pytorch`. VAD regions are subdivided to at most 25 seconds, speech is recognized with ITN, and token markup is cleaned. `asr._align_sensevoice` invokes the local `worker/whisperx_align.py::main` for forced alignment. This is not Whisper speech recognition. The installed Chinese alignment model is `jonatasgrosman/wav2vec2-large-xlsr-53-chinese-zh-cn`. |
| Multi Speaker | Default `moss`. `asr._transcribe_audio` launches local `backend/forge/worker/moss_runner.py::run_transcription`, using `<models-root>/MOSS-Transcribe-Diarize/model` and its installed Python environment. MOSS supplies both text and actual speaker labels, such as `S01`; no separate fabricated narrator/diarization pass is added. Current compatible Multi Speaker model is Chinese-only. Whole-audio invocation passes literal `--chunk-seconds 300`. |

Source selection in `asr.transcribe`: Auto uses existing separated vocals, otherwise `work/audio/source_16k.wav`; Original explicitly selects source audio. It does not run a quality competition between these sources. Defaults without project overrides: source language `zh`, processing `full`, outer chunk target 300 seconds, speech-gap search 120 seconds. Mode defaults are applied on project creation/mode selection; explicitly saved compatible ASR choices are respected.

Important inherited limitation: `_align_sensevoice` currently hardcodes alignment language `zh`. If alignment is unavailable, the legacy fallback retains VAD/segment timestamps, marks `aligned=false`, and uses segment granularity. Non-Chinese alignment quality was not verified or changed here. MOSS does not supply forced-aligned words. Confidence is not invented: aligned word scores are retained when supplied; a universal segment confidence field is not promised.

## Boundaries, splitting, merging and IDs

`backend/forge/tools/segment.py::transcribe_review` calls transcription, canonical validation, then `prepare_review`. Its `build(raw_review=True)` keeps the actual ASR units, their start/end times, words and speaker IDs. Review IDs are sequential `L000001…`, linked by `raw_unit_id` and, when applicable, `window_index/window_unit_id`. Evidence is preserved in `work/asr/raw_asr_units.json`; the editable Prepare document is `work/speakers/review/scene_001.json`. Corrections preserve IDs/timestamps and do not rewrite immutable ASR evidence.

This review segmentation is distinct from final dubbing lines. In `backend/forge/tools/dubbing_workflow.py`, `Options` defaults are target 7.5 seconds, maximum 12 seconds, `merge_gap_ms=500`, minimum pause 300 ms, `split_gap_s=2.0`, `mode=smart`. `_split` cuts at real aligned word/pause/punctuation evidence rather than interpolating timings. `build_lines` considers speaker continuity, overlap, gaps and duration when merging; ambiguous boundaries remain reviewable. `_allocate_ids` uses `work/segments/workflow-ids.json`, allocating final IDs from `L500001` and retaining identity mappings across unrelated rebuilds. Single mode builds final derivations automatically; Multi mode waits for validated speaker mapping. Prepare text corrections alone do not replace immutable evidence or guarantee an automatic final-production rebuild; that existing downstream review workflow is unchanged.

Canonical ASR: `work/asr/transcript.json`, schema `1.1`, `segments[].{id,start,end,text,speaker_id,words}`. Review output: schema `1.0`, `lines[].{line_id,scene_id,start,end,duration,speaker_ref,source_text,language,status,included,raw_unit_id,words,window_index,window_unit_id,window_boundary_review}`. Unknown Single Speaker identities remain null in the review; no synthetic S1 is assigned.

## Chunk behavior and supported controls

ASR outer windowing is the existing `asr._windowed` pipeline. `pause_boundaries` selects nearby detected silence of at least 0.32 seconds (`-38dB` threshold); without suitable silence it uses the nominal cut. Only nominal seams get two seconds of reading overlap. A final tail up to 1.25 times the target is retained rather than creating a tiny tail. These are processing targets, not promises that every resulting dialogue or processing window has exactly that length.

`_absolute_window` restores source offsets for segments and words, bounds them to actual reads, and scopes model labels to their window (`W0001:S01`, `W0002:S01`). `reconcile_windows` removes clear repeated text with at least 60% overlap of the shorter turn, prefers stronger/owned evidence, and flags ambiguous seams. Cross-window speaker identity is not inferred: the same voice can have different window-scoped labels. Chunking can change recognition/segmentation and attribution scope.

The legacy public settings API clamps outer ASR durations to 60–900 seconds. The native API validates that same range and the native numeric control supports seconds or minutes without rounding fractional seconds into another duration. 30/35 seconds are intentionally not exposed as supported values. Real 60-second window processing was compared below; 120/300-second settings were saved through the Windows UI. The installed MOSS config contains `chunk_min_s`, `chunk_max_s`, `chunk_overlap_s`, but the invoked runner does not consume those fields; they must not be described as active overlap settings.

Separation is `backend/forge/tools/separation.py::run` → local `backend/forge/worker/separation_runner.py`, reusing installed UVR models and their internal overlap/reconstruction. Its legacy adapter exposes no outer timed-chunk argument. Therefore Separation Settings shows Whole Audio and explains that limitation instead of presenting nonfunctional minute controls. Compatible model selection and CPU fallback remain available. The installed two-stage model pair is Kim_Vocal_2 + MDX23C. UVR computes both stems internally; only the requested final output is replaced. Deleting a stem selects that role for regeneration, preserves the other role, and never deletes source audio.

## Actual legacy/native comparison

One disposable 80-second media file was used in both modes, with whole audio and 60-second outer windows, for both source trees. Eight real model invocations were run. Full outputs, imported module paths and results are in `target/qa/prepare-audit/`; `comparison.json` compares actual JSON after excluding installation-specific metadata paths.

| Mode | Processing | Review units | Native versus legacy review JSON |
| --- | --- | ---: | --- |
| Single | Whole audio | 15 | Identical compared semantic fields |
| Single | 60-second target, 2 windows | 15 | Identical compared semantic fields |
| Multi | Whole audio | 15 | Identical compared semantic fields |
| Multi | 60-second target, 2 windows | 15 | Identical compared semantic fields |

Compared fields: dialogue ID, start/end, source text, speaker reference, words, window index and window unit ID. All tested timestamps were within the 80-second source. Examples from the actual native review:

```json
{"line_id":"L000001","start":4.582,"end":6.72,"source_text":"我是生物专业，研究过昆虫系。","speaker_ref":null}
{"line_id":"L000001","start":4.54,"end":6.74,"source_text":"我是生物专业，研究过昆虫学","speaker_ref":"S01"}
{"line_id":"L000001","start":4.54,"end":6.82,"speaker_ref":"W0001:S01","window_index":1,"window_unit_id":1}
```

Matching on this fixture establishes migration parity for these tested cases, not universal ASR accuracy, performance parity, or cross-window identity equivalence. Cold/warm timings differed and are not controlled benchmarks. The legacy-only QA config pointed to its existing original MOSS runner because its availability probe otherwise resolved a relative local runner path incorrectly; no legacy source was changed.

## Native history and persistence

FilmCraft remains the owner of undo ordering, editing sequences and project save/load. `Session::edit_group`, `Session::undo/redo`, normal `file.save/file.open`, recovery and the original keyboard command dispatcher are reused. No second undo stack, project database or project manager was added.

`crates/project/src/lib.rs` adds one optional `prepare_version` reference to the existing native project. `crates/engine/src/lib.rs::restore_resources` invokes a host resource bridge before history is popped; a failed restore keeps the current project and undo step intact. The same bridge is checked before project open/recovery. `crates/ui-egui/src/dubforge/prepare_history.rs` coordinates local API checkout, versioned sequence/media updates and stale-response rejection. Prepare now permits native Ctrl+Z/Ctrl+Shift+Z through its existing review shortcut filter.

The backend `prepare_history.py` is an immutable artifact store, not a history engine: whitelisted files/settings are preserved under each backend project's `work/prepare-history/versions/<id>`. Canonical files are checked out from those versions. Changed files are copied; unchanged immutable copies can share links with other immutable copies. Active files never share writable links with preserved versions. A pending-checkout journal rolls an interrupted restore back, checksums detect missing/damaged artifacts, and conflicts refuse to overwrite external changes. Existing deletion archives are also retained. Source audio is excluded from deletion and restoration lists. Garbage collection was not added, so older generations consume disk space.

The existing native save format and backend `project.json/state.json` continue to have their existing owners. The saved native version pointer synchronizes recoverable Prepare artifacts on reopen; source media and sequence state stay in FilmCraft. Native history stacks retain FilmCraft's existing session lifetime. Restoring old Prepare versions is blocked while actual jobs or dependent Casting/delivery data make restoration unsafe. Normal editing/export semantics for projects without a Prepare version are unchanged; comprehensive Edit/export regression testing is outside this Prepare verification.

## Verification evidence

Native Windows test evidence and screenshots: `target/qa/prepare-history/`. Backend comparison evidence: `target/qa/prepare-audit/`. Unit coverage includes unchanged-source/stem safety, artifact recovery, external-change refusal, and failed native resource-restore history preservation. See the completion report for the final rendered-app test results and remaining limitations.
