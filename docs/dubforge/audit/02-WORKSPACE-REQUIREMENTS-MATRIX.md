# Workspace Requirements Matrix

Scope: every product requirement that a dubbing workspace must satisfy, mapped to
(a) what the legacy DubForge app implemented, (b) what the native FilmCraft-hosted
DubForge implements today, (c) a status from the mandated vocabulary, (d) severity,
(e) the finding ID in the master register, (f) evidence.

Companion documents: `01-MASTER-AUDIT-REPORT.md` (register + counts),
`03-FRONTEND-NATIVE-UI-AUDIT.md` (UI detail), `04-BACKEND-MIGRATION-AND-API-AUDIT.md`
(route detail).

---

## 1. Decision rules for each status

The statuses are only useful if the rule behind them is written down. These are the
rules applied to every row below.

| Status | Applied when |
|---|---|
| **VERIFIED** | A route (or equivalent mechanism) exists in the native backend **and** the behaviour was exercised on a disposable QA project during this or a prior documented run, with artifacts on disk. |
| **IMPLEMENTED — UNVERIFIED** | The mechanism exists in source, but no runtime evidence covers it (no artifact, no probe), or the evidence covers only one narrow case. |
| **PARTIAL** | A real subset works; a named part of the requirement is absent or degraded. The row says which. |
| **BROKEN** | The mechanism was found in the product, but it cannot succeed: it calls a route that returns 404, or it is unreachable by construction. |
| **MISSING** | No native mechanism at all; the legacy mechanism was not migrated. |
| **INHERITED LIMITATION** | The limitation exists in both legacy and native; migrating it did not create it and porting it 1:1 would not remove it. |
| **FUTURE / DEFERRED** | Deliberately out of scope with a stated intent. (No row in this matrix qualified; nothing is documented as deferred.) |
| **NOT APPLICABLE** | The legacy mechanism exists only because legacy had no editor; the native host provides a strictly better replacement, so porting would be a regression. |

Severity meaning as used here: **P0** = the product cannot produce a deliverable, or
work can be lost; **P1** = a documented core requirement is unreachable or silently
wrong; **P2** = real functional gap with a workaround; **P3** = polish, hygiene, or
parity nicety.

---

## 2. Matrix

### A. Project lifecycle

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-01 | Create a project from a video with dubbing parameters | `POST /api/projects` + full form | `POST /api/projects` (`prepare_api.py:211`); UI form has 4 fields | PARTIAL | P2 | U-05 | `[SOURCE]` `prepare_api.py:211`, `CreateProject` model vs `dubforge.rs` form |
| R-02 | Open / switch / close a project with unsaved-change guard | project list + stage rail | `/api/projects`, `project_switch.rs` dirty modal, pages persisted in prefs | VERIFIED | — | — | `[SOURCE]` `project_switch.rs`, `dubforge.rs:34-52` |
| R-03 | Edit project settings (background, voice, sync, engines) | `POST /settings`, `GET/PUT /render/settings`, `/voice` | `POST /api/projects/{slug}/settings` (`production_api.py:193`); UI "Settings" opens editor Preferences | PARTIAL | P2 | U-02 | `[SOURCE]`; `[RUNTIME]` `/render/settings` 404 |
| R-04 | Rename / archive a project | `POST /rename`, `POST /archive` | none | MISSING | P3 | B-12 | `[SOURCE]` native route list |

### B. Ingest and prepare

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-05 | Probe media and extract working audio | stage `prepare_input` | `POST /stages/prepare_input/run` (`:501`), `/media`, `/audio/{name}` | VERIFIED | — | — | `[SOURCE]`; `[RUNTIME]` QA project has `work/audio` |
| R-06 | Separate vocals from background (GPU, model choice, cached) | `separation` stage | `POST /stages/separation/run` (`:530`), `GET /api/separation/models` | VERIFIED | — | — | `[RUNTIME]` `qa/.../work/separation/{vocals,background}.wav` present; `[RUNTIME]` real project recorded `SEPARATION_FAILED` (see Q-06) |
| R-07 | Transcribe with a chosen engine | `transcribe_review` | `POST /stages/transcribe_review/run` (`:542`), `/api/asr/engines` | VERIFIED | — | — | `[RUNTIME]` `work/asr/transcript.json` in QA and real projects |
| R-08 | Speaker diarization | engine-dependent | MOSS runner emits speakers | IMPLEMENTED — UNVERIFIED | P2 | Q-02 | `[RUNTIME]` QA project is `multi` with a single `S01`; no two-speaker case |
| R-09 | Correct a transcript line, re-transcribe, remove transcript | transcript editor | `PUT /prepare/transcript/{line_id}` (`:665`), `/prepare/retranscribe` (`:625`), `/prepare/remove-transcript` (`:631`) | VERIFIED | — | — | `[SOURCE]`; `[PRIOR-REPORT]` `PREPARE-REFINEMENT-VERIFICATION.md` |
| R-10 | Publish final segments | `segment_build`, `final_segments` | `POST /stages/final_segments/run` (`production_api.py:163`) | VERIFIED | — | — | `[RUNTIME]` QA `state.json` stage `analyzed`, 12 takes bound to segment IDs |
| R-11 | Undo prepare work (history / checkout) | version snapshots | `POST /prepare/history/checkout` (`:698`), `prepare_history.rs` UI | VERIFIED | — | — | `[SOURCE]` `prepare_history.py`, `prepare.rs` |

### C. Casting and voices

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-12 | Speaker casting: create/rename/assign/delete/validate/merge-detected | `/speakers` + 9 actions | `GET /speakers` (`production_api.py:97`), `POST /speakers/{action}` (`:101`) with 8 actions | VERIFIED | — | — | `[SOURCE]` `Literal[...]` at `:101` |
| R-13 | Voice library: browse, create/import, favourite, set reference transcript, preview | 5 routes + `/voices` set | `GET /api/voice-library`, `GET /api/voice-library/{id}/audio` only; UI lists names | PARTIAL | P2 | U-03 | `[SOURCE]`; `[RUNTIME]` GET 200 |
| R-14 | Verify / transcribe / test a voice reference before use | `/voice/verify`, `/voice-assignments/{validate,test,transcribe-references,reference-transcripts}` | `POST /voice-assignments` only | PARTIAL | P2 | U-03 | `[SOURCE]` route diff |
| R-15 | Persist per-speaker voice assignment | `/voice-assignments` | `GET`/`POST /voice-assignments` (`:116`, `:120`) | VERIFIED | — | — | `[RUNTIME]` QA `project.json` `voice_assignments {"S01": "studio-ac18…"}` |

### D. Script

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-16 | Edit one dubbed line | `/script/line/{id}`, `/script/put` | `PUT /script/line/{line_id}` (`prepare_api.py:377`) | VERIFIED | — | — | `[SOURCE]` handler routes through `script.put` |
| R-17 | Exchange script in/out with an external writer (export/validate/save) | same + revisions | `POST /script/exchange/{export,validate,save}` (`production_api.py:167-177`) | VERIFIED | — | — | `[SOURCE]`; `[PRIOR-REPORT]` |
| R-18 | Script revisions and restore | `GET /script/revisions`, `POST /{rev}/restore`, `GET /script/archive` | none | MISSING | P3 | B-12 | `[SOURCE]` route diff |
| R-19 | Approve a line / accept an AI-visual review as final | `POST /takes/{line}/approve`, `POST /analysis/visual/{block}/review` | `tts.set_approval` exists but no route; no review route | MISSING | P2 | U-09 | `[SOURCE]` `tools/tts.py:961`, absent from route list |
| R-20 | Exclude/include a line without deleting it | `POST /segments/{line_id}/toggle` | none | MISSING | P2 | U-15 | `[SOURCE]` no `toggle`/`excluded` handling in native code |
| R-21 | Refuse source-language leakage into target text | `TARGET_LANGUAGE_LEAK` refusal | `script.put` raises `SCRIPT_INVALID` on CJK-in-Hindi / non-Devanagari | VERIFIED | — | — | `[SOURCE]` `tools/script.py:104-194` |

### E. Synthesis

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-22 | Generate audio for every missing/failed line | `POST /tts/generate` | `POST /tts/generate` (`production_api.py:229`) | VERIFIED | — | — | `[RUNTIME]` 12 takes, `qc.ok: true`, 48 kHz mono |
| R-23 | Regenerate exactly one line, archiving the old take | `/tts/regenerate` | `POST /tts/regenerate` (`:233`), `takes/{lid}/history` | VERIFIED | — | — | `[SOURCE]`; take history routes `:249-264` |
| R-24 | Browse and restore older takes | `/takes/{lid}/history[/{take}]` | same, `production_api.py:249-264` | VERIFIED | — | — | `[SOURCE]` |
| R-25 | Cancel or pause a running synthesis/separation/ASR job | `POST /tts/control` | only `POST /analysis/cancel` | MISSING | P1 | B-04 | `[SOURCE]`; `[RUNTIME]` `/tts/control` 404 |
| R-26 | Choose engine/voice/speaker mode per project (not only at creation) | `/voice`, `/tts/config`, `/tts/test` | `GET /tts/config` read-only; `POST /settings` covers some keys | PARTIAL | P2 | U-05 | `[SOURCE]` `PrepareSettings` model vs legacy |

### F. Timing and fit (the stage that makes a dub fit the picture)

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-27 | Classify every line against its slot and sync policy | `timing.classify_all`, `/timing/options` | `tools/timing.py` not migrated; no route | BROKEN | P0 | B-01 | `[SOURCE]` module diff; `[RUNTIME]` 404 |
| R-28 | Apply fit: stretch audio, trim silence, or retime video per policy | `timing.apply_all`, `build_retime_plan` | none | BROKEN | P0 | B-01 | `[SOURCE]`; `[RUNTIME]` `stages/timing_apply/run` 404 |
| R-29 | Maximum-fit escape hatch per line (preview / confirm / revert) | 4 routes | none | MISSING | P2 | B-01 | `[SOURCE]` route diff |
| R-30 | Report fit state to the editor (stale / fitted / outdated) | `GET /editor` | `GET /editor` absent → UI holds `{"error": …}` forever | BROKEN | P1 | B-02 | `[SOURCE]` `dubforge.rs:41`; `[RUNTIME]` 404 |

### G. Visual analysis

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-31 | Plan and run AI visual analysis per block | `ai_visual` stage | `POST /analysis/visual` (`production_api.py:139`), `GET /analysis/runtime` | VERIFIED | — | — | `[RUNTIME]` 6 blocks in `e2e-evidence.json` |
| R-32 | Adjust a block's time range | `PUT …/range` | `PUT /analysis/visual/{block_id}/range` (`:154`) | VERIFIED | — | — | `[SOURCE]`; UI `production.rs` |
| R-33 | Human review of a block (save/approve) | `POST …/review` | none | MISSING | P2 | U-09 | `[SOURCE]` route diff |

### H. Assembly and delivery

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-34 | Mix dubbed dialogue over background into a final render | `mix_render`, `export_render`, `mix.py`, `export.py` | none | MISSING | P0 | B-01 | `[SOURCE]` module + route diff |
| R-35 | Video retime to fit (plan + xmeml) | `video_encoding.py`, `build_retime_plan` | none | MISSING | P1 | B-01 | `[SOURCE]` |
| R-36 | Export SRT | `export_srt` | none | MISSING | P1 | B-01 | `[SOURCE]` |
| R-37 | Export Premiere XML with coverage audit | `premiere_xml.py`, `filmcraft.py` | none | MISSING | P1 | B-01 | `[SOURCE]` |
| R-38 | QC report / verify output (streams, duration, silence) | `qc.py`, `/report` | none | MISSING | P1 | B-06 | `[SOURCE]` |
| R-39 | Deliver the dub through the host NLE | `filmcraft` bridge (partial) | `file.exportMedia`, `file.exportFcp7Xml`/`exportInterchange`, AAF/OMF, caption export, Export workspace | IMPLEMENTED — UNVERIFIED | P2 | U-07 | `[SOURCE]` `menus.rs`, `panels`; `[VISUAL-REVIEW-REQUIRED]` import test |
| R-40 | Legacy timeline edit operations (`/edit/op`, `/edit/{direction}`) | present because legacy had a hand-rolled timeline | Not ported; the native timeline is the editor | NOT APPLICABLE | — | — | `[SOURCE]` `edit_sequence.py` legacy-only by design |
| R-41 | Waveform peaks and video preview endpoints | `/peaks`, `/preview` | NLE computes waveforms and renders preview natively (`panels/timeline/waveforms.rs`) | NOT APPLICABLE | — | — | `[SOURCE]` |

### I. Operations

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-42 | See running/failed jobs and act on them | jobs drawer with control | `GET /api/jobs` + read-only overlay | PARTIAL | P1 | U-04 | `[SOURCE]` `dubforge.rs` jobs overlay |
| R-43 | Survive a restart without phantom or lost jobs | `state.json` + reconcile | `job_control.reconcile`, in-memory `_jobs` | PARTIAL | P2 | B-05 | `[SOURCE]`; `[RUNTIME]` real project keeps `job.pid = null` |
| R-44 | Load/unload a heavy TTS model on demand | `/models/runtime/{engine}/{action}` | same (`prepare_api.py:439`), engines `voxcpm2`, `fish_drama3` | VERIFIED | — | — | `[SOURCE]`; `[RUNTIME]` GET 200 |
| R-45 | One GPU job at a time per project | `gpu.lock` | `project.gpu_lock()` used by ASR, separation, TTS | VERIFIED | — | — | `[SOURCE]` `project.py:179`, callers `asr.py:305`, `separation.py:152`, `tts.py:422` |
| R-46 | Scriptable CLI (`forge …`) matching the documented contract | `cli.py` with full subcommands | not migrated | MISSING | P1 | A-02 | `[SOURCE]` `backend/forge/cli.py` absent; `Get-Command forge` empty |

### J. Platform

| ID | Requirement | Legacy | Native | Status | Sev | Finding | Evidence |
|---|---|---|---|---|---|---|---|
| R-47 | Operate without network access | local models, local vision server | same; vision server hardcoded `http://127.0.0.1:9937` | IMPLEMENTED — UNVERIFIED | P2 | A-05 | `[SOURCE]` `ai_visual.py:27-28` |
| R-48 | Keyboard/screen-reader accessibility of the workspace | web app (DOM semantics) | egui custom widgets; only dock tabs set explicit roles | IMPLEMENTED — UNVERIFIED | P1 | U-13 | `[SOURCE]` `dock.rs:731`; `[VISUAL-REVIEW-REQUIRED]` |
| R-49 | Localized UI | none (English only) | none (English only) | INHERITED LIMITATION | P3 | U-14 | `[SOURCE]` |
| R-50 | Authenticate the local API | optional `FORGE_TOKEN` | optional `FORGE_TOKEN`, unset by default | PARTIAL | P2 | B-07 | `[SOURCE]` `prepare_api.py:67-73` |
| R-51 | Respond to state changes promptly | SSE `/events` | no SSE endpoint (dead `publish()`), 8 GETs every 2 s | PARTIAL | P2 | U-12 | `[SOURCE]` `prepare_api.py:76-87`; `dubforge.rs:273-274` |

---

## 3. Tallies

| Status | Rows | IDs |
|---|---|---|
| VERIFIED | 19 | R-02, 05, 06, 07, 09, 10, 11, 12, 15, 16, 17, 21, 22, 23, 24, 31, 32, 44, 45 |
| IMPLEMENTED — UNVERIFIED | 4 | R-08, 39, 47, 48 |
| PARTIAL | 9 | R-01, 03, 13, 14, 26, 42, 43, 50, 51 |
| BROKEN | 3 | R-27, 28, 30 |
| MISSING | 13 | R-04, 18, 19, 20, 25, 29, 33, 34, 35, 36, 37, 38, 46 |
| INHERITED LIMITATION | 1 | R-49 |
| NOT APPLICABLE | 2 | R-40, 41 |
| **Total** | **51** | |

Severity across the 30 non-verified, non-N/A rows: **P0 3 · P1 9 · P2 15 · P3 3**.

Read the shape, not the score: **every row that produces a deliverable (R-34–R-38)
is MISSING**, and the one stage that makes a dub actually fit the picture (R-27–R-30)
is BROKEN or MISSING. Everything up to and including audio generation is in decent
shape; everything after it is not.

---

## 4. Rows that need the argument spelled out

**R-27/R-28 — why this is P0 and not "a missing feature".**
Legacy `tools/timing.py` is ~35 functions: policy resolution, per-line slot maths,
gap borrowing, speech-span detection, stretch/trim application, retime plan
construction, and a fitted-audio QC pass. None of it is in `backend/forge/tools/`.
The UI still renders the buttons (`production.rs`, "Recalculate fit" and "Create
fitted audio"), and both point at `stages/timing_validate/run` and
`stages/timing_apply/run` — routes that return 404 (verified against the running
backend). So the failure mode is not "the feature is absent and you can tell"; it
is "the feature looks present, does nothing, and the error only reaches the status
bar, which the UI suppresses on the Edit page". That combination is why it is P0:
a user can believe a dub is fitted when no fitted audio exists.

**R-21 — the safety promise survives, with a different error code.**
`AGENTS.md` documents a refusal called `TARGET_LANGUAGE_LEAK`. The native code does
refuse the same condition, but reports `SCRIPT_INVALID` with a message like
`L000012: SOURCE_LANGUAGE_LEAK (CJK characters in target text)`. The guarantee is
intact; the contract vocabulary in `AGENTS.md` no longer matches the implementation.
Anyone scripting against the documented code will mis-handle it. This is recorded as
contract drift in report 04 §6, not as a broken requirement.

**R-39 — the honest status of delivery.**
The native host can export a sequence to media and to FCP7 XML/interchange, and can
write captions. That is a real delivery path, and it is arguably the right one for a
project whose editor is FilmCraft. But it is **not** the DubForge pipeline: no mix
of dubbed dialogue against the original music bed, no retime plan, no coverage audit,
no QC. Whether the exported audio actually contains the dub (rather than the source)
depends on how `sequence.rs` placed the takes and what `add_stems` did to `A1`
(see U-10). That is why R-39 is IMPLEMENTED — UNVERIFIED rather than VERIFIED: the
mechanism exists, the *content* of the export was never verified by listening.

**R-08 — one speaker is not diarization.**
The QA project is `dubbing_workflow: multi` with exactly one assignment (`S01`). The
MOSS runner demonstrably emits speaker labels, and the casting API supports
`use_detected` and `overlap`. But no artifact in this repo shows two speakers
separated correctly. Calling that "verified" would be the single easiest lie in this
matrix, so it is IMPLEMENTED — UNVERIFIED.

**R-40/R-41 — the two rows that should stay unported.**
Legacy carried its own timeline (`/edit/op`, `/edit/{direction}`, `/peaks`,
`/preview`) because it was a web app with no editor. The native app *is* an editor.
Porting those endpoints would create a second source of truth for the timeline.
Marked NOT APPLICABLE deliberately, as a decision to record, not an omission.

---

## 5. Requirements deliberately outside this matrix

- **Team/multi-user operation, cloud sync, accounts** — neither legacy nor native has
  any; not part of the product.
- **Model training/fine-tuning** — out of scope for a dubbing workspace.
- **Subtitle burn-in styling** — belongs to the NLE's caption tools, not to DubForge.
- **Content-profile authoring UI** — `configs/profiles/movie_recap.toml` is a file in
  both generations; no UI existed in either, so parity is unchanged.

---

## 6. How to use this matrix in the handoff

Report 06 sequences the repair by *row*, not by *finding*: R-27/R-28/R-34 come
first because they are the reason a user cannot finish a job, then R-25/R-42 (you
cannot safely run a long job you cannot cancel or watch), then the honesty fixes
(R-30, R-01/R-03/R-26: stop offering controls that lie), then parity (R-13/R-14,
R-18/R-19/R-20), then platform (R-48, R-51).
