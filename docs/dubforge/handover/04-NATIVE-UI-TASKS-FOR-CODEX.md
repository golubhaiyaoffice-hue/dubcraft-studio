# 04 — Native UI tasks for Codex

Your backlog. Every item below is a **UI** task that the backend already supports
(unless it says otherwise). Nothing here asks you to change backend behaviour,
add a second timeline, or port an Edit-milestone feature — owner decision D-01
says FilmCraft owns editing, retiming and rendering, and that decision is final.

Read `02-API-CONTRACTS-FOR-CODEX.md` before starting; it has the full route list,
the error vocabulary and the SSE format. Finding IDs are from
`../audit/01-MASTER-AUDIT-REPORT.md` and are stable.

## Ground rules for every task

1. **Never invent state.** If a route answers `501 CAPABILITY_DEFERRED`, render
   `reason` verbatim and disable the control. Do not draw an empty table as if it
   were data.
2. **Never retry a non-retryable refusal.** `{"retryable": false}` means stop and
   show `next_action`.
3. **Send `expected_revision`** on every mutating call you can (script line, project
   settings, voice reference, analysis review). On `409 REVISION_CONFLICT`, reload
   and let the user redo the edit; never drop the revision to force it through.
4. **Don't call a job "done" until the backend says so.** `POST /stages/…/run` only
   acknowledges that a job started (`job_id`). Completion comes from
   `GET …/state`, the event stream, or `GET /api/jobs`.
5. **Approval is human.** Never auto-approve a take after generation.

---

## Status after the refinement pass (2026-11-29)

Part of this backlog shipped with the native implementation and the refinement
pass that followed it. Checked in the code, not assumed:

| Task | State now | Where |
|---|---|---|
| U-03 — Voice Library writes | **delivered**: import a reference, favourite, edit reference text with `expected_revision`, delete | `crates/ui-egui/src/dubforge/voices.rs` |
| U-09 — Human approval | **partially delivered**: approve/withdraw a take, analysis review; no auto-approval | `production.rs` (`takes/{id}/approve`), `workflow_ui.rs` |
| U-12 — Event stream | **delivered**: project events drive refreshes; polling remains the fallback | `dubforge.rs::poll_project_events` |
| U-02 — Project Settings overlay | **still open**: Settings is local setup plus a link to FilmCraft Preferences | `utilities.rs::settings` |
| U-04 / B-04 — Jobs overlay control | **still open**: no `jobs/control` call; rows stay read-only | `dubforge.rs`, Jobs overlay |
| U-15 — Exclude/include a line | **still open**: no `exclude` call | — |
| U-05, U-07, U-08, U-10, U-11, U-13, U-14 | **unchanged** from the matrix; this pass did not assess them | — |

Everything else in this document still applies. The refinement pass is logged in
`../OPENCode-REFINEMENT-PROGRESS.md`, and its evidence and limits are in
`../refinement-handover/START-HERE.md`.

## P1 — do these first

### U-04 / B-04 — Make the Jobs overlay control jobs (cancel, pause, logs)

**Where:** `crates/ui-egui/src/dubforge.rs`, the `"Jobs"` overlay (~line 800).

**Today:** the overlay lists jobs read-only (`stage`, `status`, `message`). The
backend has had a real control channel since this pass, and TTS, ASR and
separation all poll it.

**Contract**

```http
POST /api/projects/{slug}/jobs/control
{"action": "cancel"}      # 200 {"ok":true,"requested":"cancel","stage":"separating","note":"…"}
                          # 400 JOB_NOT_RUNNING
                          # 400 JOB_CONTROL_UNSUPPORTED  (pause of a non-TTS stage)

GET /api/projects/{slug}/jobs       # live + history for this project
GET /api/jobs/history              # durable only: {jobs, total, path}
```

**Do**
- Show a **Cancel** button on any row whose `status == "running"`; show **Pause**
  only when `tool`/`stage` is TTS. Both are real; a pause request on separation
  must be refused by the backend and rendered as "Pause is not available for this
  stage", not grayed out silently (hiding it is fine too — pick one and be
  consistent).
- After `200`, do **not** set the row to `cancelled`. Wait for the state to change
  (`cancelled`), then refresh. The response says *requested*, not *done*.
- Render `interrupted` as its own status with the `INTERRUPTED` error and a
  "Run again" action. That is the honest state of a job whose process died.
- Per-job log: `GET /api/projects/{slug}/jobs` rows carry `error` (structured).
  There is no per-job log route; use the existing tool log path only if the row
  exposes one. Do not fabricate a log viewer for data you do not have.

**Accept**

- Cancelling a running TTS job ends `cancelled`, keeps completed takes, and posts
  no new project error.
- Cancelling during separation stops the child process (its partial stems are
  removed by the backend) and the row becomes `cancelled`.
- Pause appears only for TTS.

---

### U-02 — Project Settings, not application Preferences

**Where:** `dubforge.rs` ~line 612 — `if label == "Settings" { app.dialog =
Some(crate::Dialog::Preferences); }`.

**Today:** the Settings button opens FilmCraft's global Preferences. The backend
has per-project settings; the user cannot reach them from the shell.

**Contract**

```http
POST /api/projects/{slug}/settings
{"expected_revision": 14, "sync_mode": "smart_hybrid", "background": "keep",
 "asr_engine": "sensevoice", "tts_engine": "voxcpm2", "voice": "YT"}
→ 200 {"ok": true, "revision": 15, …}
```

Accepted keys are the ones `CreateProject` takes (`prepare_api.py`): `source_lang`,
`target_lang`, `speaker_mode`, `content_profile`, `sync_mode`, `asr_engine`,
`dubbing_workflow`, `tts_engine`, `background`, `voice`. Any other key is a
refusal — render it.

**Do**
- New overlay "Project Settings" (keep `Dialog::Preferences` reachable elsewhere,
  e.g. the app menu — do not delete it).
- Group it: *Languages*, *Pipeline* (speaker mode, ASR engine, TTS engine),
  *Delivery* (sync mode, background).
- Values come from `GET /api/projects/{slug}` and
  `GET /api/projects/{slug}/tts/config`; engines from `GET /api/tts/engines` /
  `GET /api/asr/engines`, filtered to `available`.
- Disable editing while a job runs (`state.status == "running"`); the backend
  refuses with `PROJECT_BUSY` anyway, but don't make the user discover that.

**Accept:** changing sync mode or background persists, bumps the revision, and a
stale `expected_revision` produces the `409` path you render.

---

## P2

### U-03 — Voice Library write operations

**Where:** `dubforge.rs` overlay `"Voice Library"` (~line 800) and
`production.rs` voice list (~line 276).

**Today:** list + audition only. All five mutations exist server-side.

```http
POST   /api/voice-library/reference            {name, language, source_path, transcript}
PUT    /api/voice-library/{id}/reference       {text, expected_revision}
POST   /api/voice-library/{id}/favorite        {enabled}
GET    /api/voice-library/{id}/usage           → {profile_id, projects:[…]}
DELETE /api/voice-library/{id}                 → 200 {moved_to} | 400 VOICE_IN_USE
GET    /api/voice-library/{id}/audio           (audio/wav)
```

- **Create/import** is a *path* contract: the WAV must already be inside
  `<data>/imports` (`GET /api/system/setup` reports `data_root`). Add a "Choose
  WAV" action that copies the user's file into `imports` yourself, then POSTs the
  in-imports path. Do **not** send an arbitrary path — it is refused with
  `REFERENCE_PATH_INVALID` by design.
- **Delete** must show `VOICE_IN_USE` with the project list and offer "remove the
  assignment first" — never force it. Deletion moves to `_trash`.
- **Usage** is the honest answer to "can I delete this?" — call it before showing
  the delete button, or render the refusal.
- **Verify/transcribe reference** (`voices.verify`) is deferred: show it disabled
  with the 501 reason. Do not fake a confidence score.

**Accept:** create → appears in the list and in Casting; favourite survives a
reload; delete of a used voice is refused with its project names.

---

### U-05 — New-project form: expose the pipeline choices

**Where:** `production.rs::import()` (source + dub language only) and
`project_switch.rs` (~line 205) which builds the POST body.

**Today:** the form sends `name`, `video_path`, `source_lang`, `target_lang`, and
sets `dubbing_workflow` to `"multi"` when `source_lang == "zh"` else `"single"`.
That guess is the audit's U-05.

**Do**
- Add: **speaker mode** (`single`/`multi` — explicit, no guessing; default to the
  old heuristic but show it as a choice), **content profile**
  (`movie_recap` in this build), **sync mode** (`audio_fit`/`video_stretch`/
  `smart_hybrid`), **ASR engine** (from `/api/asr/engines`, default the
  recommended one), optional **voice** (`GET /api/voice-library`).
- Keep the form short: two rows of three controls plus an "Advanced" disclosure.
- `dubbing_workflow` follows `speaker_mode` unless the user overrides it.

**Accept:** creating a project with `speaker_mode: "multi"` from a non-Chinese
source produces a multi-speaker workflow; the old `zh` heuristic is gone.

---

### U-06 / B-03 — Surface the deferred Edit features honestly

**Where:** Edit page fit/timing panel (the "Recalculate fit" / "Create fitted
audio" buttons) and the project state banner.

**Today:** those buttons call routes that answer `501`; the failure only reaches
the status bar, and on the Edit page the banner is suppressed (see U-08).

**Do**
- Read `GET /api/projects/{slug}/editor` once per project load. It returns
  `fit: {available: false, deferred: true, capability: "fit.validate", reason,
  segments: []}`.
- When `fit.available == false`: disable both buttons and render `reason` inline,
  exactly once, in the panel. Do not render an empty fit table; do not compute a
  client-side approximation.
- When the route returns `501 CAPABILITY_DEFERRED` (belt and braces), render
  `reason` + `next_action` in the panel, and keep it until dismissed.
- Also show `fit_stale` when the backend sets it: that flag means "the script
  changed after the last fit", not "fit is broken".

**Accept:** a user pressing the button sees the Edit-milestone explanation in the
panel and cannot mistake the empty state for "all lines fit".

---

### U-07 — Export / QC surface in the shell

**Where:** the five-page rail (`Prepare`, `Casting`, `AI Visual`, `Script & Dub`,
`Edit`).

**Today:** no Export or QC page. The legacy app had both.

**Do** — a *thin* page, not a renderer:
- **QC**: call `GET /api/projects/{slug}/qc` and render `checks[]`
  (`id`, `status` pass/warn/fail, `detail`); a "Write report" button calls
  `POST …/qc/verify` and shows the new `exports/qc.json` path.
- **Integrity**: `GET …/integrity` (same data plus source hashing, `scope:
  stored-artifacts`) behind a "Deep check" button.
- **Delivery**: SRT/Premiere/mix are deferred. Show one line: "Delivery export is
  part of the Edit milestone; use FilmCraft to export the sequence." with the 501
  reason. No fake export button.

**Accept:** QC page reports what the backend reports, including `warn` for a
project whose state has an unresolved error; nothing is green unless the check is.

---

### U-09 — Human approval and analysis review

**Where:** Casting / Script panels.

**Today:** there is no approve action anywhere in the UI, and no analysis block
review. Both routes exist.

```http
GET  /api/projects/{slug}/takes                     # per line: status, approved
POST /api/projects/{slug}/takes/{lid}/approve       {"approved": true}
PUT  /api/projects/{slug}/takes/{lid}/metadata      {"note": "…"}
POST /api/projects/{slug}/analysis/blocks/{block_id}/review
     {"action": "validate"|"save"|"approve", "token": "<block token>", "analysis": {…}}
```

- Take approval is a per-line toggle with a visible state (`approved` chip), plus
  the note field. Show `audio_missing` when the take row says so — do not render a
  play button for a missing file.
- Analysis review needs the **token from the block payload**; pass it through
  unchanged. A stale token is refused by the backend; render the refusal and
  reload the blocks.
- Approving publishes `take.approved` on the event stream — do not also poll.

**Accept:** approving a line persists across reload; approved lines are visibly
distinct from merely generated ones.

---

### U-12 — Replace polling with the event stream

**Where:** `dubforge.rs::refresh()` — 14 unconditional GETs every 2 s.

**Contract**

```http
GET /api/projects/{slug}/events
Accept: text/event-stream
Last-Event-ID: 41          # optional, on reconnect
```

Frames are `id: <n>` + `data: {json}`; `: heartbeat` lines keep the socket alive.
Replay is bounded (256 events per project). Delivery is best-effort — `state.json`
stays authoritative.

**Do**
- Keep the *fetch* code; drive it from events instead of a 2 s timer:
  `job.started|progress|done|failed` → refresh state + jobs;
  `take.approved` → refresh takes; `analysis.reviewed` → refresh the block;
  `voice.created` → refresh the library.
- Keep a slow fallback (30 s) and an immediate refresh on user action. If the
  stream drops, reconnect with the last id you saw and back off (2 s → 30 s).
- Do not build correctness on the stream: an event is a hint to re-read.

**Accept:** CPU-idle app makes no periodic 14-request burst; a finished job
updates the UI within one event; killing the backend and restarting it reconnects
without duplicating rows.

---

### U-15 — Exclude/include a line

**Status:** **deferred by owner** (the `dialogue.exclude` capability is in
`DEFERRED`, milestone Edit). The API answers `501` with a reason.

**Do now:** add the toggle in the dialogue inspector, disabled, with the 501 text
in a tooltip. When the Edit milestone lands, it becomes a `POST` to
`…/segments/{line_id}/toggle` (not implemented yet — do not call it).

---

## P3 — correctness and polish

### U-08 — Never suppress the error banner

`dubforge.rs` ~line 628: `if !message.is_empty() && !(page == "Edit" && !home)`.
The banner is hidden precisely on the page where fit failures happen. Show it on
every page; if Edit needs the space, render it as a dismissible inline strip at
the top of the panel instead of dropping it.

### U-10 — Stem muting must match the track and be recorded

`sequence.rs::add_stems()`. Non-review imports mute hardcoded `"A1"`; review
imports mute the track they landed on. Fix:
- mute `format!("A{}", idx + 1)` in both branches (`idx` is already computed);
- record on the placed item (e.g. `stem_role`, `muted_by_dubforge: true`,
  `muted_before: <bool>`) so a later "unmute the source" does not unmute a stem
  the user muted, and so the app can explain why a track is silent.

### U-11 — Audition without a PATH dependency

`sequence.rs` ~line 294 shells out to `ffplay` by name; no seek, no volume, no
error surface. `GET /api/system/hardware` reports `binaries.ffmpeg` and
`binaries.ffprobe` (not `ffplay` today — add it to `hardware.py` if you need it).
Better: play through the existing FilmCraft audio engine — the clip is already
imported. If you keep `ffplay`, resolve it from the configured install and show a
real error when it is missing, instead of a silent no-op.

### U-13 — Accessibility of custom widgets

All hovering/painting widgets (`home_button_surface`, the studio cards, voice
rows) are drawn with `ui.painter()` and carry no role, label or focus ring. Add
`egui::Response::widget_info` with an accessible name, keyboard focus
(`Sense::click` + `ui.memory` focus), and a visible focus ring. Then add a UI test
that asserts the automation ids still exist. This finding stays
`IMPLEMENTED — UNVERIFIED` until a screen reader is actually run — do not claim
otherwise in the changelog.

### U-14 — Strings

No i18n, same as the legacy app (parity, not a regression). If you touch a string,
keep it in the existing style; do not start a translation framework inside this
pass.

---

## Cross-cutting implementation notes

### Error rendering (one helper, everywhere)

```rust
fn refusal(body: &Value) -> String {
    let reason = body["reason"].as_str().unwrap_or("Request refused.");
    let next = body["next_action"].as_str().unwrap_or("");
    if next.is_empty() { reason.into() } else { format!("{reason}  {next}") }
}
```

`code == "CAPABILITY_DEFERRED"` → render, disable, stop. `retryable == false` →
no retry button.

### State machine you must respect

`idle → running → (done | failed | cancelled | paused | interrupted)`

- `paused` only exists for TTS.
- `interrupted` means the process died; it is not success.
- `cancelled` keeps completed artifacts and writes no project error.

### What NOT to build

- No client-side fit/timing maths, no "estimated fit" bars, no auto-retime.
- No second mixer, timeline or render. FilmCraft owns them (D-01).
- No retry loop on `501`, `409`, `PROJECT_BUSY` or `JOB_NOT_RUNNING`.
- No optimistic job rows: use the backend's status vocabulary.
- No new HTTP client path — use `dubforge/service.rs` so `FORGE_TOKEN` and the
  loopback port keep working.
