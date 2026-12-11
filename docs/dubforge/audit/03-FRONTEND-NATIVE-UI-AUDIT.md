# Frontend / Native UI Audit

Target: the egui DubForge surface inside FilmCraft — `crates/ui-egui/src/dubforge.rs`
and `crates/ui-egui/src/dubforge/{prepare,production,workflow_ui,sequence,project_switch,prepare_history,service}.rs`.

Size: **8 files, 4,656 lines** (`dubforge.rs` 1,806 · `production.rs` 1,044 ·
`prepare.rs` 641 · `sequence.rs` 330 · `workflow_ui.rs` 302 · `project_switch.rs` 283 ·
`service.rs` 148 · `prepare_history.rs` 102).

This audit is **text-based**. It reads the drawing code, the state machine and the
request layer. It makes **no claim about visual quality** — whether a panel looks
right, overflows at 1024×700, clips a long project name, or renders dark-on-dark is
`[VISUAL-REVIEW-REQUIRED]`. Screenshots exist in `docs/dubforge/screenshots/`
(`home.png`, `home-compact.png`, `prepare*.png`, `casting*.png`, `ai-visual*.png`,
`script*.png`, `edit*.png`) for a human reviewer.

---

## 1. What the UI actually is

The native DubForge is **not** a standalone app. It is a set of workspace layouts and
panels added to the FilmCraft editor. That single fact explains almost every finding
below, in both directions: it is why delivery-through-the-NLE works, and it is why
half the dubbing vocabulary is missing from the chrome.

### 1.1 Structure

`[SOURCE]`

- `app/frame.rs:71` calls `dubforge::navigation(self, ui, body)` before drawing the
  body. Navigation reserves a 48 px bar (52 px on Home) and returns the remaining rect.
- Navigation then dispatches: Home → `dubforge::home()`, otherwise the docked
  workspace for the current page (`set_workspace` in `window.rs`), whose panels are
  drawn by `production::draw(kind)`.
- Panel kinds used by DubForge (`dock.rs:27-117`): `Production` ("Studio"),
  `Program`, `DialogueStrip` ("Review Timeline"), `SpeakerMap` ("Speaker Mapping"),
  `DubDialogue` ("DubForge Dialogue").
- `production::draw` (`production.rs:105`) is the dispatcher: `Prepare` page shows
  `prepare::controls`; `DubDialogue` shows the script inspector; `SpeakerMap` shows
  the casting map; everything else shows the generic Studio body.

So the "pages" are four authored layout trees over five shared host panels:

```
"Prepare"      = 66% ( 27% Studio | 73% Program ) / 34% Review Timeline
"AI Visual"    = 62% ( 27% Studio | 73% Program ) / 38% Review Timeline
"Casting"      = 22% Studio | 78% ( 48% Program / 52% ( Review Timeline | Speaker Mapping ) )
"Script & Dub" = 62% ( 22% Studio | 78% ( 67% Program | 33% DubForge Dialogue ) ) / 38% Review Timeline
```

`[SOURCE]` `dock.rs:454-470`.

### 1.2 Navigation model

| Element | Behaviour | Evidence |
|---|---|---|
| 5 page buttons: `Prepare`, `Casting`, `AI Visual`, `Script & Dub`, `Edit` | switch layout + persist per-project page | `dubforge.rs:15`, `switch()` at `:309`, persistence at `:338` via `prefs.general.dubforge_project_pages` |
| Project name button | opens Projects overlay | `:525` |
| Utilities: `Jobs`, `Settings`, `Voice Library`, `Models`, `Projects` | floating windows (Home) or nav buttons (pages) | `:543` |
| Home | full-page dashboard with 3 studio cards, recent projects, quick actions | `:1266` |

Pages are remembered per project, but the "Edit" page is the NLE itself: when
`page == "Edit"` the frame uses the editor header and the full docking area
(`frame.rs:62-73`), so the DubForge chrome reduces to a single "DubForge Studio"
button.

---

## 2. Page-by-page

### 2.1 Home (`U-01`, U-05)

`[SOURCE]` `dubforge.rs:1266-1450`

Three cards, each with a CTA:

| Card | CTA | Target |
|---|---|---|
| Video Dubbing | Open Dubbing Studio | opens the saved page (or Prepare) |
| Voice Studio | **Open in Browser** | `api.url("/#/voice")` |
| Transcription | **Open in Browser** | `api.url("/#/transcription")` |

Clicking the second or third card calls `crate::links::open(app, ctx, &url)` with
`http://127.0.0.1:<port>/#/voice`. The native backend has **no `/` route** and no
static mount — `[RUNTIME]` `GET /` → **404**. The native repo has no `frontend/`
directory at all (`paths.py:10` points `FRONTEND_DIR` at `REPO_ROOT/"frontend"` only
when `DUBFORGE_LEGACY_SOURCE` is set). Two of the three primary actions on the
product's front door open a 404 page in a browser.

This is not a broken link in the ordinary sense. It is the residue of a design where
Voice Studio and Transcription were separate web workspaces that were never ported
into the native UI. The backend has the data for both (`/api/voice-library`,
transcript routes), so the cards promise something the shell cannot deliver.

Below the cards: recent projects (5, sorted by `home_project_meta` mtime cache with a
4 s TTL, `:1275-1283`), and quick actions. Compact mode triggers below 750 px height
(`:1287`).

### 2.2 Prepare (`prepare.rs`)

The most complete page, and the only one that behaves like a purpose-built dubbing
workspace.

`[SOURCE]` `prepare.rs:575` `controls()`:

| Control | Calls | State |
|---|---|---|
| Source video import (drop or browse) | `project_switch::Destination::Import` | works |
| Source/Dub language | two free-text fields (`production.rs:73-82`) | works, but see U-05 |
| Separation: target (both/vocals/background), vocal model, background model, allow-CPU, replace | `POST stages/separation/run` | works |
| Stem rows with trash + dependency guard | `prepare/remove-stem/{role}` | works, confirms first (`:128`, `:188`) |
| ASR engine picker filtered by compatibility | `POST stages/transcribe_review/run` | works |
| Speaker mode radios (single/multi), disabled with a reason when a transcript exists | `POST prepare/settings` | works, good affordance |
| Transcript list + per-line editor + re-transcribe | `PUT prepare/transcript/{line_id}`, `POST prepare/retranscribe` | works |
| Progress card with stage label and ETA | `GET /state` | works |
| Prepare history dropdown / checkout | `POST prepare/history/checkout` | works |

Credit where due: the disabled-state reasons (`"Delete the existing transcript before
changing speaker mode."`, `:391`), the confirmation-before-destructive-stem-delete,
and the `PROJECT_BUSY` guard that disables every action while a job runs are the
behaviour of a considered product, not a prototype.

### 2.3 Casting (`production.rs:168-338`, `map()`)

`[SOURCE]` Speaker map panel: per-speaker rows with colour chip, name, line count,
assignment; actions create / rename / assign / delete / validate / use-detected /
overlap; each mutation sends `expected_revision` + `expected_script_revision`
optimistic-concurrency tokens (`production.rs:47-60`). `casting_key` (`:339`) maps
keyboard actions.

The API behind it is the richest part of the migration: 8 speaker actions, workflow
impact preview (`GET /workflow/impact`), and validation that rebuilds final segments
when the mapping becomes valid.

Gaps: no speaker portrait (`/speakers/portraits/{name}` not migrated), and the voice
library shown here is a name list (U-03).

### 2.4 AI Visual (`workflow_ui.rs:14-77`)

Plan blocks → run analysis → per-block result → retry failed blocks → cancel. Uses
`POST /analysis/visual` with `{"action": "retry"|"selected"|...}`, `PUT …/range`,
`POST analysis/cancel`. Runtime health is visible via `GET /analysis/runtime`.

Gap: no human review/approve action (R-33), because `/analysis/visual/{block}/review`
was not migrated, even though `ai_visual.py` still contains the version history code
(`tools/ai_visual.py:573`).

### 2.5 Script & Dub (`workflow_ui.rs:78-279`, `production.rs:887-1021`)

Two halves: the exchange surface (export input JSON → paste response → validate →
save) and the per-line inspector (source text, target draft, annotations, speaker,
take, audition, history).

Strengths: exchange is revision-guarded and refuses unknown line IDs; the per-line
editor keeps a draft/original pair and blocks selection changes while a draft is
dirty (`production.rs:35-36`); take history is browsable and restorable.

Gaps:
- No approve/accept action (U-09) — the take can be generated, auditioned and placed,
  but never marked final.
- No exclude/include (U-15) — a line that should be dropped must be deleted from the
  script, or generated with empty text (which `script.put` rejects).
- "Use fitted audio in Edit" (`production.rs:982`) requires
  `take.fitted_url` **and** `editor.fit_stale == false`. Neither can ever be true
  natively: the fit stage is absent and `/editor` 404s. The button is dead code.

### 2.6 Edit (the NLE)

`[SOURCE]` `sequence.rs`: `place` / `place_fitted` replace or add a clip for a line in
the `Dubbed edit` sequence; `add_generated` bulk-places takes after a TTS batch;
`add_stems` puts `vocals`/`background` on new tracks and mutes `A1`; `audition` plays
a take via `ffplay`.

This is where the architecture is strongest and weakest at once. Strongest: the dub
lands on a real timeline with real trim/effects/export. Weakest: the dubbing-specific
assembly (mix policy, bed ducking, retime plan) does not exist, so "Edit" is a
hand-assembly step, and `add_stems` muting `A1` silently (`:324-327`) means the
source dialogue disappears with no record of why.

---

## 3. Cross-cutting problems

### U-01 (P1) Two primary Home actions are dead ends
Covered above. `[SOURCE]` + `[RUNTIME] 404`.

### U-02 (P1) "Settings" is the wrong settings
`[SOURCE]` `dubforge.rs:589-592`: `if label == "Settings" { app.dialog = Some(Dialog::Preferences); }`.
That opens FilmCraft's editor preferences (keyboard, theme, audio hardware, auto-save).
DubForge's own project settings — background `keep|mute|voice_only`, voice, sync mode,
engines — are served by `POST /api/projects/{slug}/settings` (`production_api.py:193`)
and are reachable only through the Prepare page's partial controls. A user who wants
to change the background policy will open Preferences, find nothing, and conclude the
feature does not exist.

### U-03 (P2) Voice Library is a directory listing
`[SOURCE]` `dubforge.rs:771+` renders profile names and (via `/api/voice-library/{id}/audio`)
preview audio. There is no create, import, favourite, reference-transcript edit, or
assign-from-here. Missing supporting routes: `PUT /voice-library/{id}/reference-transcript`,
`POST /voice-library/{id}/favorite`, `POST /voice-assignments/{validate,test,transcribe-references}`,
`GET /voice-assignments/reference-transcripts`, `/voice/verify`. The consequence is
that a bad reference cannot be detected before it is used to synthesize 300 lines.

### U-04 (P1) Jobs are observable but not controllable
`[SOURCE]` Jobs overlay lists `GET /api/jobs`; `workflow_ui::job` (`:280`) shows
detail. There is no cancel, pause, retry, or per-job log link. The only cancel in the
product is AI-visual cancel. So a 40-minute Fish-Drama3 batch, a stuck UVR run, or a
wedged MOSS transcription can only be escaped by killing the app (B-04).

### U-05 (P2) The new-project form exposes 4 of 8 parameters
`[SOURCE]` `production.rs:73-82` renders exactly two fields. `project_switch.rs:198-203`
sends:

```json
{"name": <file stem>, "video_path": ..., "source_lang": ..., "target_lang": ...,
 "dubbing_workflow": "multi" if source_lang == "zh" else "single"}
```

`CreateProject` also accepts `speaker_mode`, `asr_engine`, `tts_engine`,
`content_profile`, `sync_mode`, `background`. Everything else is defaulted by the
backend. `dubbing_workflow` being derived from `source_lang == "zh"` is a hardcoded
language heuristic in a product that advertises arbitrary source languages.

### U-06 / U-08 (P2 / P3) Errors vanish exactly where the work happens
Two independent mechanisms:

1. `navigation()` suppresses the message banner when `page == "Edit" && !home`
   (`dubforge.rs:604`), because the editor header occupies that space.
2. `dubforge.rs:646` mirrors the message into `app.ui.status`, the editor's 20 px
   status bar — which on the Edit page is the only place a failure appears.

The result: the two 404s from `stages/timing_*` are raised from a panel that is drawn
**only on the Edit page** (`production.rs:900`), and their error is shown in the
smallest text in the window, with no dismiss, while the banner that would say
"Recalculate fit — not found" is suppressed by design. This is a designed silence,
not an oversight, and it is why B-03 is rated P1 rather than P2.

### U-09 (P2) Nothing can be marked final
`[SOURCE]` `tools/tts.py:961 set_approval()` exists; no route calls it; no UI calls
it. Same for `analysis/visual/{block}/review`. The product therefore has no concept of
"this take is accepted". `AGENTS.md` §3 claims "Approved lines are never regenerated
unless `--force`" — that guarantee has no carrier in the native API.

### U-12 (P2) Polling instead of events
`[SOURCE]` `dubforge.rs:273-274`: while a project is open and no request is pending,
if `last_refresh.elapsed() >= 2s`, call `refresh()`. `read()` (`:34-52`) issues:

- `GET /api/projects`, `/api/jobs`, `/api/voice-library`
- `GET /api/projects/{slug}`
- `GET /tts/engines`, `/asr/engines`
- then 8 more: `/editor`, `/segments`, `/speakers?mode=human`, `/voice-assignments`,
  `/analysis/visual`, `/script`, `/takes`, `/tts/config`

That is **14 GETs every 2 seconds** while a project is open (≈7 req/s), each of which
re-reads and re-serialises project JSON on the Python side. Meanwhile the backend has a
`publish()`/`_subscribers` event bus (`prepare_api.py:76-87`) with **no subscribing
endpoint** — the SSE route `/api/projects/{slug}/events` was not migrated. So the cost
is paid and the latency benefit is not: worst-case delay between a job finishing and
the UI noticing is 2 s, and job progress in `jobs` is only as fresh as the last poll.

### U-13 (P1) Accessibility is unverified and structurally thin
`[SOURCE]` `accesskit` is wired into the host (dock tabs set `Role::Tab`,
`dock.rs:731`; `widgets.rs:40` annotates host widgets; `screen_reader` is honoured in
`widgets.rs:646`). The DubForge code registers **automation ids** (`app.auto.add`) for
almost every control — good for the agent protocol, but automation ids are not
accessibility roles or labels. Most DubForge panels are painted directly
(`ui.painter().text(...)`) rather than composed from labelled widgets, so a screen
reader has nothing to read even where the automation tree knows the element exists.
`[VISUAL-REVIEW-REQUIRED]` for focus order, contrast, and whether the painted text
scales with the OS accessibility text size.

### U-11 (P3) Audio audition depends on `ffplay` on PATH
`[SOURCE]` `sequence.rs:294`: `service::hidden("ffplay").args(["-nodisp","-autoexit",...])`.
No volume, no seek, no scrub, no fallback (e.g. cpals/rodio) if `ffplay` is missing —
only an OS error string in the status bar. On this machine it is present via WinGet
FFmpeg; on a fresh install it is not.

### U-10 (P3) `add_stems` mutes the source without a record
`[SOURCE]` `sequence.rs:324-327`: after placing the background stem, the mixer strip
`A1` is muted unconditionally. Whether that is correct depends on `background` policy
(`keep` keeps the bed and needs the source dialogue muted; `voice_only` should mute
everything), and it is never written to `project.json`, so the next person to open the
sequence has no idea why the original audio track is silent.

### U-07 (P2) Five pages, eleven stages
The legacy rail had Input → Separate → Transcribe → Script → Generate & Fit → Fit →
Edit → Export → Speakers → AI Visual → Voices. The native bar has five buttons, with
four legacy stages collapsed into "Prepare" and two (Fit, Export) having no home at
all. There is no Export or Delivery page, and no QC page, so the last third of the job
has no UI: you finish in "Script & Dub", switch to "Edit", and then use FilmCraft's
`File → Export` menu, which knows nothing about dub QC.

### U-14 (P3) No localization
`[SOURCE]` All DubForge strings are English literals inline in the drawing code. The
host has an i18n module (`crates/ui-egui/src/i18n.rs`) used for the editor. Legacy had
no localization either, so this is parity rather than regression — recorded as an
inherited limitation, not as migration debt.

### U-15 (P2) No way to drop a line
Covered in report 02 R-20. The UI has no toggle and the backend has no route; the only
way to silence a line is to delete it from the script, which destroys the timing slot.

---

## 4. State management review

`[SOURCE]` `Studio` (`dubforge.rs:69-120`) holds: `api`, `slug`, `data: Data`, `selected`,
`draft`/`original`/`draft_revision`, `pending: Option<Pending<Update>>`, `message`,
`page`, `home`, `overlay`, `fit_open`, `history`, `audio: Option<Child>`, `stems`,
plus Home caches (`home_meta`, `home_meta_key`, `home_meta_at`).

What is right:

- Every request goes through one `pending` slot; the UI disables mutating controls
  while it is occupied (`command()` at `production.rs:35`, `browse` at `:96`). There is
  no queue, which prevents double-submits.
- Mutations that carry revisions (`expected_revision`, `expected_script_revision`)
  are rejected server-side on conflict (`REVISION_CONFLICT` → 409), and the UI surfaces
  the backend's `hint`/`next_action` (`service.rs:139-146`).
- Draft state is protected: selecting another line while dirty is refused with a
  message (`production.rs:35`), and a background refresh will not overwrite a dirty
  draft (`dubforge.rs:461-467`).

What is fragile:

- **One message slot.** `message: String` is set by ~40 call sites and cleared at the
  start of the next completed request (`dubforge.rs:423`). A success silently erases a
  pending error, and the last error wins regardless of severity.
- **`Data` is replaced wholesale** on every poll (`dubforge.rs:457`), except `models`
  which is preserved by hand (`let models = std::mem::take(&mut app.studio.data.models)`).
  Any per-page ephemeral state not in `Studio` is lost every 2 s.
- **The `editor` slot is permanently poisoned** (B-02): `read()` stores
  `{"error": "HTTP 404: ..."}` once and forever, because the key is always requested
  and always fails.
- **No cancellation of in-flight UI requests** beyond the single `pending` slot, and
  no timeout shorter than the 30 s agent timeout in `service.rs:113`.
- **Playback child processes** (`ffplay`) are killed on stop or on a new audition, but
  not on project switch — a stray audition can outlive the project it belongs to.

---

## 5. Layout, sizing, and what cannot be judged from code

- Home content is clamped to `0.8 × width`, min 1000 px, max 1338 px, and shrinks to
  `width - 40` on narrow windows (`dubforge.rs:1284`). At 1024 px wide the three cards
  get ~330 px each; below ~1000 px the clamp gives cards ~290 px, at which point the
  decorative art is skipped (`if card_w >= 330.` at `:1352`). That is a deliberate
  breakpoint, not an accident.
- Compact Home triggers below 750 px height (`:1287`), reducing card height 240 → 224
  and top padding 30 → 22.
- The Models overlay clamps to `[310×190, body.size]`, is resizable, and persists its
  size in `prefs.general.dubforge_models_size` (`:625-646`). Good.
- Other overlays are a fixed `default_width(410)` window with no size memory.
- Page layouts are ratio splits; at very narrow widths the 22–27% Studio column can
  become unusable. `[VISUAL-REVIEW-REQUIRED]`
- Font scaling: `home_semibold(40)` etc. are absolute points, not scaled by egui's
  zoom. `[VISUAL-REVIEW-REQUIRED]`
- Contrast pairs (`HOME_TEXT` on `HOME_PANEL`, accent colours on dark fills) are literal
  `Color32` values; contrast ratio was not computed. `[VISUAL-REVIEW-REQUIRED]`

---

## 6. Frontend finding summary

| ID | Sev | One line |
|---|---|---|
| U-01 | P1 | Home Voice/Transcription cards open `/#/voice`, `/#/transcription` → 404 |
| U-02 | P1 | "Settings" opens editor Preferences instead of project settings |
| U-04 | P1 | Jobs are read-only |
| U-13 | P1 | Accessibility unverified and structurally thin |
| U-03 | P2 | Voice Library and reference-verify surface incomplete |
| U-05 | P2 | New-project form exposes 4 of 8 parameters; mode guessed from language |
| U-06 | P2 | Fit/timing failures are silent on Edit |
| U-07 | P2 | No Export/QC stage; 5 pages vs 11 legacy stages |
| U-09 | P2 | No approve/accept anywhere in UI or API |
| U-12 | P2 | 14 GETs every 2 s; event bus dead |
| U-15 | P2 | No exclude/include for a line |
| U-08 | P3 | Error banner suppressed on Edit |
| U-10 | P3 | `A1` muted unconditionally, unrecorded |
| U-11 | P3 | Audition depends on `ffplay` on PATH |
| U-14 | P3 | No i18n (parity with legacy) |

All 15 map to requirements in report 02 and to repair steps in report 06. None of them
requires a redesign: U-01/U-02/U-03/U-09/U-15 are wiring and small panels; U-04 needs a
backend verb (B-04); U-12 needs the SSE endpoint that the backend already has
infrastructure for.
