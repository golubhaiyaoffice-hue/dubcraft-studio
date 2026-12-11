# Prioritized Implementation Handoff

This is the repair order. It assumes the audit's conclusions and nothing else: the
migration is unreferenced by any branch (A-01), the pipeline stops after generation
(B-01), and nothing tests the seam (Q-01). Everything else waits behind those three.

Nothing here was implemented. Sizes are **S** (≤ half a day), **M** (1–2 days),
**L** (3–5 days), **XL** (a week or more, needs a decision first). Sizes are order-of-
magnitude, not commitments; they exist so the sequence can be batched.

---

## 1. Ordering logic

The sequence is not by severity alone. It is by **what unblocks what**:

1. **Protect the work** (A-01). One commit. Until it happens, every other change is
   sitting on an untracked tree.
2. **Make the product able to finish a job** (B-01 family). Without fit and a deliverable,
   no amount of polish matters.
3. **Stop the product lying** (B-02, B-03, U-01, U-02, U-06/U-08). Controls that exist
   but cannot succeed are worse than absent controls, because they consume trust.
4. **Give operators control** (B-04, U-04, B-05, U-12). Long GPU jobs you cannot cancel
   or watch are the reason people stop using a tool.
5. **Restore parity** (U-03, U-09, U-15, B-12). Features legacy had that users will
   notice are gone.
6. **Consolidate the architecture** (A-03/A-04/A-08/A-07, A-02). Do this *after* the
   product works, or the refactor will absorb all the effort.
7. **Platform polish** (U-13, U-14, B-10).

---

## 2. Work items

### Batch 0 — protect the work (do first, today)

| ID | Item | Findings | Files | Size | Acceptance |
|---|---|---|---|---|---|
| W-01 | Commit `backend/` and `backend/configs/` to `studio` | A-01 | `backend/**`, `.gitignore` review | S | `git ls-files backend \| wc -l` > 0; `git status --porcelain` no longer lists `backend/`; `git log` on `studio` contains it; the checkpoint ref `3dd79b4` remains intact as history |
| W-02 | Commit the working-tree changes that the pipeline depends on (`scripts/backend.py`, `smoke-native.py`, `crates/ui-egui/src/dubforge/*`) | A-01 | 44 modified entries | S | The exact tree that produced the 2026-11-24 verification is recoverable from `studio` alone |

> Do not "tidy up" while committing. Commit what is there. A separate cleanup commit can
> follow once the tree is recoverable.

### Batch 1 — stop the lying, add the harness (1–2 days)

| ID | Item | Findings | Files | Size | Acceptance |
|---|---|---|---|---|---|
| W-03 | Contract test: every route literal in the UI resolves to a backend route; OpenAPI snapshot; error-code vocabulary check; "backend is tracked" check | Q-01, B-11, A-02 (vocabulary), CT-01..05 | `backend/tests/test_contract.py`, `docs/dubforge/audit/openapi.snapshot.json` | M | Fails today on exactly 3 items (editor, timing_validate, timing_apply); passes after W-05/W-06 |
| W-04 | Serve `GET /api/projects/{slug}/editor`; stop the UI caching a 404 | B-02, R-30 | `production_api.py`, `dubforge.rs:34-52` | S | Route returns `{fit, fit_stale, segments}`; `fit_stale` is true iff any take lacks a current fitted WAV; a 4xx on any refresh is not stored as data (UI keeps the previous value and shows a message) |
| W-05 | Surface errors on the Edit page | U-06, U-08 | `dubforge.rs:604`, `:646` | S | A failing action on Edit shows a dismissible notice that does not overlap the editor header; `app.ui.status` remains as a secondary mirror, not the only channel |
| W-06 | Home: remove or re-point the two dead cards | U-01 | `dubforge.rs:1302-1409` | S | No UI path can construct a URL to `/` in default mode; the cards either open a native surface or are gone. (Decide: see D-06.) |
| W-07 | "Settings" opens DubForge project settings, not editor Preferences | U-02, R-03 | `dubforge.rs:589`, new panel in `prepare.rs`/`production.rs` | M | A panel edits `background`, `voice`, `sync_mode`, `tts_engine`, `asr_engine` via `POST /settings` with `expected_revision`; editor Preferences stays reachable from the editor menu |
| W-08 | Widen the data-root guard to match `AGENTS.md` §10 | A-06 | `scripts/backend.py:11-14` | S | `DUBFORGE_STUDIO_DATA=<projects-root>` is accepted; the legacy workspace's `data/` is still refused |
| W-09 | Read the vision server from config; delete the dead `uvr_runner` key | B-08, A-05 | `tools/ai_visual.py:27`, `data/prepare.toml` | S | `[vision].server` honoured with the current value as default; `uvr_runner` removed or documented as unused |
| W-10 | Write `tool`, `pid`, `started_at`, `heartbeat_at` into `state.job` at `begin()` | B-09 | `job_control.py:113` | S | A reader of `state.json` sees what is running without opening `active-run.json` |

**Batch 1 exit criteria:** contract test green for every route that exists; no control
in the UI calls a route that 404s; a failing action on any page is visible.

### Batch 2 — make a job finishable (the decision, then the work)

| ID | Item | Findings | Files | Size | Acceptance |
|---|---|---|---|---|---|
| W-11 | Port the fit engine: `tools/timing.py` + `stages/timing_validate/run` + `stages/timing_apply/run` + per-line diagnostics | B-01, R-27, R-28 | new `backend/forge/tools/timing.py`, `production_api.py` | L | On the QA project: classify returns an action per line; apply writes `takes/audio/fitted/{lid}.wav`; `validation.timing` becomes `fitted`/`waived`; overruns in `e2e-evidence.json` (1.594 s worst) are either resolved or explicitly waived with a reason |
| W-12 | Decide and implement the delivery path (D-01) | B-01, B-06, R-34..R-38 | — | M decision | A written ADR in `docs/dubforge/adr/` choosing **Option A** (port `mix.py`, `export.py`, `qc.py`, `premiere_xml.py`) or **Option B** (native mix + QC on the NLE export) |
| W-13 | Implement the chosen delivery path | B-01, B-06 | per decision | XL | A 1-command run produces a playable deliverable **and** a QC verdict: streams present, duration ±1 frame, audio non-silent, no source-language text, every line fitted-or-waived |
| W-14 | Expose the Export/QC stage in the shell | U-07 | `dock.rs` workspaces, `dubforge.rs` PAGES | M | A user can reach "produce and verify the deliverable" without knowing which menu item to hunt for |

**Recommended for D-01 (Option B, reasoning in §4):** implement `mix` natively
(dialogue + bed under a documented policy), then *verify* the NLE's exported media with
a native QC pass. Do not port `premiere_xml.py`/`video_encoding.py` unless Premiere XML
is a stated deliverable: the native host already writes FCP7 XML and interchange files,
and maintaining a second XML writer for a project whose editor is FilmCraft is pure
duplication.

### Batch 3 — operator control (2–3 days, parallel with Batch 2)

| ID | Item | Findings | Files | Size | Acceptance |
|---|---|---|---|---|---|
| W-15 | `POST /api/projects/{slug}/tts/control` → `job_control.request()` | B-04, R-25 | `production_api.py`, `prepare_api.py` | S | Pause and cancel work on a running TTS batch; `state.status` becomes `paused`/`cancelled`; `progress.label` says "Resume available"; the route is listed in OpenAPI |
| W-16 | Jobs overlay: cancel/pause, log path, retry failed | U-04, R-42 | `dubforge.rs` jobs overlay, `workflow_ui.rs:280` | M | Buttons appear only for controllable states; each job links to its durable error record; retry re-invokes the same stage |
| W-17 | Persist job history to `work/jobs/history.jsonl`; merge into `GET /api/jobs` | B-05, R-43 | `prepare_api.py`, `job_control.py` | M | Restart keeps the last N jobs with terminal states; no phantom "running" |
| W-18 | SSE `GET /api/projects/{slug}/events` from the existing `_subscribers`; UI subscribes with a 10 s fallback poll | U-12, R-51 | `prepare_api.py:76-87`, `dubforge.rs:273` | M | Job completion reaches the UI in < 1 s; idle request rate drops from ~420/min to < 60/min (PF-03) |

### Batch 4 — parity (1 week)

| ID | Item | Findings | Files | Size | Acceptance |
|---|---|---|---|---|---|
| W-19 | Voice library + reference lifecycle: create/import, favourite, reference transcript, verify, transcribe-references, test | U-03, R-13, R-14 | port `tools/voice.py`, `studio_voice.py`, `voice_reference_transcribe.py` routes | L | A bad reference is detectable **before** synthesis; a reference can be corrected in-app |
| W-20 | Approvals: `POST /takes/{lid}/approve`, `POST /analysis/visual/{block}/review`, UI buttons | U-09, R-19, R-33 | `production_api.py`, `tools/tts.py:961` | M | An approved take is never regenerated by `tts/generate`; approved state survives restart; UI shows it |
| W-21 | Exclude/include a line | U-15, R-20 | `production_api.py`, `segments` tool, UI | S | An excluded line is skipped by TTS and by placement; it stays in the script with its timing slot |
| W-22 | Script revisions + restore (+ archive) — or an explicit decision to drop | B-12, R-18 | port `script.revisions` routes, UI history menu | M | A bulk exchange save can be undone; a restore is revision-guarded |
| W-23 | New-project form: speaker mode, ASR/TTS engine, sync mode, content profile, background | U-05, R-01, R-26 | `production.rs:73-82`, `project_switch.rs:198` | M | No parameter is guessed from `source_lang`; the form shows the same defaults the backend uses |
| W-24 | Prepare-history retention (keep N + current, prune stems) | B-10 | `prepare_history.py` | S/M | A 10-edit session on a 40-min project does not multiply stems by 10; oldest non-current versions are removable |

### Batch 5 — architecture consolidation (after the product works)

| ID | Item | Findings | Files | Size | Acceptance |
|---|---|---|---|---|---|
| W-25 | Decide the legacy tree's role (D-02). If "reference only": delete the mount and the `__path__` injection; keep the tree for golden fixtures | A-03, A-04 | `scripts/backend.py:27-44`, `prepare_api.py:72` | M | One code path per feature; no route can resolve to legacy code accidentally |
| W-26 | Single source for shared modules: a `dubforge-core` package both trees import, or a written rule that legacy is frozen | A-03 | packaging | L | A diff between native and shared modules is either empty or reviewed |
| W-27 | Cross-document integrity: `pipeline_hash` + `schema_version` in `studio.fcproj`, checked at open | A-08, A-07 | `crates/project`, `prepare_history.rs` | M | A mismatched fcproj/project.json pair is detected and reported, not silently half-loaded |
| W-28 | Rebuild `forge` CLI against native routes (or rewrite `AGENTS.md` to the native HTTP/UI workflow) | A-02, R-46 | new `backend/forge/cli.py` | L | The documented lifecycle in `AGENTS.md` runs end-to-end, or the doc matches reality |
| W-29 | Accessibility pass: accesskit roles/labels for the painted DubForge panels; screen-reader run | U-13, R-48 | `dubforge.rs`, `prepare.rs`, `production.rs` | M | Prepare → Casting → Script & Dub navigable and readable with Narrator |
| W-30 | Fixtures: two-speaker clip, 40-min clip; rebuild script for the QA project | Q-02, Q-05 | `qa/`, `scripts/` | M | IT-09/E2E-02 and PF-01 can run |

### Deferred (record the decision, do not schedule)

| Item | Why deferred |
|---|---|
| i18n of DubForge strings (U-14) | parity with legacy; no user has asked; the host's i18n can absorb it later |
| Speaker portraits (B-12) | cosmetic; casting works without them |
| Project rename/archive (B-12) | low value until project management is a real surface |
| Legacy timeline endpoints (R-40, R-41) | correctly superseded; never port |

---

## 3. First five commits

If only five commits can be made, these are the five, in order:

1. `chore(dubforge): track backend/ and the pipeline launcher` — W-01 (A-01)
2. `test(dubforge): contract test for every UI route` — W-03 (Q-01, CT-01..05)
3. `fix(dubforge): serve /editor and stop storing request errors as data` — W-04 (B-02)
4. `feat(dubforge): pause/cancel for synthesis` — W-15 (B-04)
5. `fix(dubforge): show failures on the Edit page` — W-05 (U-06, U-08)

Those five turn an unrecoverable, self-misreporting codebase into one where the next
mistake is visible. They do not produce a deliverable — that is Batch 2 — but they make
Batch 2 safe to attempt.

---

## 4. Why Option B for delivery (D-01)

The facts that drive the recommendation:

- The native host already exports media, FCP7 XML/interchange, AAF/OMF and captions
  (`menus.rs`, `panels`), and the dub is placed on a real sequence (`sequence.rs`).
- Legacy's export stack (`mix.py`, `export.py`, `premiere_xml.py`, `video_encoding.py`,
  `render_preflight.py`, `qc.py`) is built around a *web* product with no editor: it
  re-encodes, retimes, and writes XML for an external NLE. In the native product that
  duplicates the editor.
- What the native product genuinely lacks is not encoding but **policy**: how dialogue
  and bed are combined, and whether the result is acceptable.

So: implement the mix (short, testable, policy-driven) and a QC pass that can verify
*any* rendered file, including one exported by the NLE. Keep `timing.py` (fit), because
fit is a dubbing decision, not an editing one. Do not port the XML/encode stack unless
Premiere XML is a required deliverable — and if it is, port `premiere_xml.py` alone and
reuse the host's encoder.

This is a judgement call, so it is listed as an owner decision rather than a finding.

---

## 5. Owner decisions required

| # | Decision | Options | Consequence if deferred |
|---|---|---|---|
| D-01 | Delivery path | A: port the legacy export stack. B: native mix + QC, deliver via NLE. | B-01 stays open, E2E-01 cannot pass, nothing is shippable |
| D-02 | Legacy tree role | A: reference-only (remove mount + path injection). B: dual-mode (needs a format-compatibility layer + version pin). | A-04 keeps a second, unchecked code path alive |
| D-03 | `forge` CLI | A: rebuild against native routes. B: rewrite `AGENTS.md` to the native workflow. | Every documented operating instruction stays unrunnable (A-02) |
| D-04 | Script revisions | A: port. B: explicitly drop and say so in the UI. | Bulk edits remain un-undoable (B-12) |
| D-05 | Test media | Provide a 2-speaker clip and a ≥20-min clip. | Diarization and long-form performance stay unverified forever (Q-02) |
| D-06 | Home cards | A: remove Voice/Transcription cards. B: build native Voice Studio/Transcription pages. | Two of three front-door actions stay dead (U-01) |

---

## 6. Guardrails for whoever implements this

**Do not:**

- Redesign the shell, the theme, the navigation, or the Home layout. Nothing in this
  audit requires it; the visual work is out of scope and untested.
- Rewrite the validation logic (`script.put`, `dubbing_workflow`, `audio_qc`). It is the
  best-tested, most-correct part of the system, and `AGENTS.md` depends on it.
- Add a generic `POST /stages/{stage}/run` dispatcher on its own. Legacy had one, and it
  is exactly what made missing stages look present. Add the dispatcher *only* after each
  stage route exists, and route it to real handlers.
- Port the legacy timeline endpoints.
- Delete the checkpoint refs. They are the only history of the verified state.
- Run mutation tests against `data/projects`. Use `qa/` and copies.
- "Fix" the two-project-model problem by making the Rust side read `project.json`
  directly. The bridge exists for a reason; fix it with a version check (W-27).

**Do:**

- Keep every change narrow and add the test that fails without it (CT-01 for routes,
  IT-* for stages, FR-* for recovery).
- When a route is added, add it to the OpenAPI snapshot in the same commit.
- When a UI control is added, make it call a route in the same commit — and add it to
  CT-01's literal scan.
- Prefer deleting a control over leaving one that returns 404.

---

## 7. What "done" looks like

The audit's definition of done, restated as a release gate:

1. `backend/` is tracked; a fresh clone of `studio` builds and runs.
2. Every control in the UI calls a route that exists (CT-01 green in CI).
3. One command takes a video to a verified deliverable + SRT + report, with every line
   fitted or explicitly waived (E2E-01).
4. A running long job can be paused and cancelled from the UI, and it survives a
   backend restart (FR-01, W-15..W-17).
5. Nothing in the UI can silently swallow a failure (U-06/U-08 fixed).
6. Diarization, Premiere import, listening quality, accessibility and long-form
   performance have each been verified by a human at least once, with the result
   recorded — because none of them can be verified from source.
