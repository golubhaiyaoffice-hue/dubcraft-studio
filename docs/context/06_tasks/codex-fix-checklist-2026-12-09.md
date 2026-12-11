---
type: task
scope: qa
updated: 2026-12-09
status: open — prioritised fix queue for Codex
---

# Codex fix checklist — from the 2026-12-09 owner QA audit

Source: [qa-audit-2026-12-09](qa-audit-2026-12-09.md) (evidence, screenshots, exact lines).
Work top-down. Each item states the smallest safe change, how to prove it, and what it could break.
**Nothing here changes the approved layout, the FilmCraft project/undo architecture, or Dubbing's
dependencies.** Do not bundle unrelated cleanup into these items.

## P0 — release blockers (the app or its build is unusable)

- [ ] **1. Backend startup must survive an orphan / stale lock** — `scripts/backend.py`,
  `crates/ui-egui/src/dubforge/service.rs`, `backend/forge/job_control.py`.
  Reproduced natively: `PermissionError` at `backend.py:107` because an orphaned backend (PID 12624,
  dead parent) still holds `data/backend.lock`; the app then only shows "Local Python backend did not
  start". Fix: write `data/backend.port` (`{pid, port, data_root, started}`) before locking; on
  `PermissionError` (and in `service.rs` when the child exits) health-check that port once and **adopt**
  it only if it serves the same data root; otherwise return an actionable message. Make
  `job_control._process_gone` never return `False` on a generic exception, and bound `_host_gone()` on
  `'unverified'`. *Prove:* kill the app with the backend running, relaunch → app works; kill backend +
  leave a stale lock + no listener → clear message naming the lock. *Risk:* the lock is the
  single-instance guarantee — the adoption check must compare the data root.
- [ ] **2. Commit the working tree** — 108 dirty paths, `HEAD 9f3094e` (2026-12-02). The published
  `DubCraft.exe` (2026-12-08 13:04) is built from the *dirty* tree, so a clone cannot reproduce it.
  Requires owner approval (no commit/push in the audit). *Prove:* `git status --porcelain` empty;
  `cargo build -p filmcraft` from a clean clone succeeds.

## P1 — confirmed defects the owner reported

- [ ] **3. Evidence ZIP frame coverage = full duration × interval** — `backend/forge/tools/visual_evidence.py`
  (`:250-251` select expression, `:428` per-block loop). Sample once over `[0, duration_s)` at
  `settings.frame_interval_s` and map frames to blocks for captions. *Prove:* export evidence for a
  source whose plan covers 2 of 3 blocks → frame count ≈ `duration / interval`, no timestamp gap.
  *Risk:* FFmpeg run time and ZIP size grow; check the paging maths at `:236-243`.
- [ ] **4. Branding: "DubForge Studio" → "DubCraft Studio"** — `crates/ui-egui/src/dubforge.rs:925`,
  `:2248`; `crates/ui-egui/src/menus.rs:157`; `crates/ui-egui/src/panels/dialogs.rs:41,470`;
  `crates/ui-egui/src/panels/keyboard.rs:136-137,236`; `crates/ui-egui/src/updates_ui.rs:149`; and the
  user-facing "FilmCraft" strings in `dubforge/utilities.rs:240`, `panels/sequence_settings.rs:37-38`,
  `panels/settings.rs:772`, `dubforge/sequence.rs:637`, `app/frame.rs:254`, `panels/file_dialogs.rs:57`.
  **Do not touch** `dubforge/service.rs:36` (`"DubForge Studio"` is the on-disk data folder), crate or
  package ids, or `*.fcproj`. *Prove:* screenshot Home + About + Help + Shortcuts; `grep -rn "DubForge"`
  in `crates/ui-egui/src` returns only the data-dir path and internal comments.
- [ ] **5. Top bar must clip instead of overpaint** — `crates/ui-egui/src/dubforge.rs:912-916` (wrap the
  `new_child` row draw in `ui.set_clip_rect(bar)`), then reserve a title zone and hide the duplicate
  PREPARE badge below the measured width (`crates/ui-egui/src/header.rs:209` also needs the monitor
  offset accounted for). *Prove:* screenshots at 1424 / 1084 / 904 px — no label on top of another.
  *Risk:* low for the clip; hiding the badge must be width-derived, not layout-destructive.
- [ ] **6. VRAM indicator: show used/total and clip the text** — `crates/ui-egui/src/dubforge/resources.rs:106`
  (`format!("{:.1}/{:.0}G", used/1024., total/1024.)`) and wrap both `painter.text` calls (`:114`, `:116`)
  in `painter.with_clip_rect(rect)`. Add "backend not running" to the hover text when the sample is
  empty. *Prove:* run with the backend up → `1.8/8G`-style label; kill the backend → `—` with a reason;
  check 540 px and 390 px (`dubforge.rs:1087`). *Risk:* low.
- [ ] **7. Remove the hardcoded owner path** — `backend/forge/tools/vision_models.py:61`
  `roots.append(Path("<machine-local-model-root>"))`. Delete the line; `:59 roots = [model_storage()]` already covers
  the configured directory. *Prove:* with the folder absent, vision model discovery still lists the
  configured storage; `grep -rn "<machine-local-model-root>" backend/` → 0.
- [ ] **8. Home must use the editor theme** — `crates/ui-egui/src/dubforge.rs:1385-1394`: point
  `HOME_HEADER/HOME_CARD/HOME_LINE/HOME_TEXT/HOME_DIM/HOME_BLUE/HOME_GREEN/HOME_AMBER` at `app.tokens`.
  Leave every size, spacing and card geometry constant untouched. *Prove:* screenshots of Home in Dark
  and Light; contrast still legible on the gradients at `:1591`/`:1612`. *Risk:* medium-low (Light mode
  is new for Home).

## P2 — missing features the owner asked for

- [ ] **9. Transcript copy / export** — one read-only `GET …/prepare/transcript/export?format=srt|vtt|txt`
  in `backend/forge/prepare_api.py` rendering `line_id,start,end,source_text` from `review_path()`, and
  three items in the existing kebab menu `crates/ui-egui/src/dubforge/visual_ui.rs:889` (sibling already
  calls `copy_text` at `:891`): Copy Timed Transcript, Copy JSON, Export SRT. Do not implement the
  deferred `export.srt` media export (`capabilities.py:69`). *Prove:* copy each form from a real project
  and paste; SRT opens in a player.
- [ ] **10. Per-segment transcript delete** — `POST …/prepare/transcript/{line_id}/remove` in
  `prepare_api.py` that archives that line's take (`tts.retire_takes(root, [line_id], batch)`) and drops
  the line from `review_path()`; expose it on the existing per-row trash affordance
  (`crates/ui-egui/src/dubforge/prepare.rs:184`). Never unlink take audio. *Prove:* delete one segment →
  row gone, take under `takes/history/`, other segments untouched, `TRANSCRIPT_IN_USE` still blocks when
  a delivery exists.
- [ ] **11. Timed transcript inside the Evidence ZIP** — `backend/forge/tools/visual_evidence.py:76-97`
  currently returns `{"source": None, "lines": []}` for `policy == "narration"`. Emit the narration
  lines (`start/end/text`) when the document has them. *Prove:* export from an Explanation project → the
  ZIP's transcript file has lines.
- [ ] **12. Register model weights that already exist on disk** — extend
  `backend/forge/system_api.py:286-297` so `PUT /api/system/model-storage` also reports recognised
  files found in the directory (read-only glob per adapter) and the UI can say "found N, not configured".
  Never imply executability (`model_registry.py:13`). *Prove:* point at a folder with a known ASR model →
  response lists it; no re-download offered.
- [ ] **13. Startup preflight** — in `crates/ui-egui/src/dubforge/service.rs`, before spawning, check
  Python ≥ 3.11, `ffmpeg`/`ffprobe`, and a writable data root, and name the missing one in the banner
  instead of "did not start". *Prove:* unset `FORGE_FFMPEG` and hide ffmpeg → banner names ffmpeg.

## Not to be "fixed" (verified as correct by the audit)

- `dubbing_workflow.py:552-557` narration early-return — moving it would re-apply ASR/speaker validation
  to Explanation.
- `narration.py` import gates — only mode + no-takes, by design.
- Dubbing's transcription / speaker-validation / fresh-segment preconditions.
- Delete-transcript and remove-script archiving behaviour (nothing is unlinked; prepare history records
  every change).
- `dubforge/service.rs:36` data folder name.
- The Home layout, card sizes and spacing (owner: preserve the layout).

## Manual owner recovery for the currently stuck backend

Not performed by the audit: the orphaned backend PID 12624 (parent gone, 127.0.0.1:55237) still holds
`data/backend.lock`. End that process — or confirm no python backend is running and delete
`data/backend.lock` — then relaunch. Item 1 makes this unnecessary.
