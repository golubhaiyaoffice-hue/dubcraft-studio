---
type: section
scope: testing
updated: 2026-12-07
---

# 07 Testing — the command you will actually run

Owns: how to verify each surface, and what has been verified. Does not own: the meaning of a
milestone ([02_status](../02_status/CONTEXT.md)) or the acceptance of a task
([06_tasks](../06_tasks/CONTEXT.md)).

Rule: a claim without one of these commands (or a written manual step list with its result) is
**Unverified**.

## 1. Rust — targeted tests (seconds)

```sh
cargo test -p filmcraft-ui-egui mixing_plan      # the cutting pipeline
cargo test -p filmcraft-ui-egui smart_fit
cargo test -p filmcraft-ui-egui
cargo test -p filmcraft-project -p filmcraft-engine -p filmcraft-edit
```

Package names are not crate directory names: `crates/ui-egui` is the package
**`filmcraft-ui-egui`**, not `filmcraft-ui`. Run from the repository root; a test that needs the
workspace metadata will otherwise fail for the wrong reason.

## 2. The documented gate (not run by this session)

```sh
cargo xtask ci
```

Exits non-zero on any gate. It exists in `xtask/src/main.rs`; **this memory has no record of it
passing on the current working tree** — it is the gate to use before a commit, not evidence that
today's tree is green. `cargo fmt` is also part of house rules; do **not** run it while 99 files
carry uncommitted work, because it would rewrite them all.

## 3. Python service

```sh
python -m pytest backend/tests -q
```

`backend/tests/conftest.py` provides the fixtures; `backend/tests/openapi_snapshot.json` pins the
HTTP surface, so a route change without a snapshot update fails here. Start the service the way the
app does with `python scripts/backend.py <ready-file> [data-root] [host-pid]`; it refuses any data
folder that is not the app data folder, a `qa/` subfolder, or `$DUBFORGE_STUDIO_DATA`.

## 4. Native UI (the only proof for anything visual)

The app is driven through its control channel — one JSON line per request:

```text
DubCraft.exe --empty --no-recover --control <port> --data-dir <prefs>
  env: FILMCRAFT_CONTROL_TOKEN, DUBFORGE_STUDIO_DATA
  methods: ui.elements, ui.click, ui.key, ui.screenshot, ui.inspect, engine.execute
```

Working harnesses already exist in `target/qa/*.py` (for example `task014-1-ui.py`,
`task014-2-verify.py`, `native-pipeline-main.py`); they open a project with
`studio.project.<slug>` and then `studio.Script & Dub`. Full method table:
[control-protocol.md](../../control-protocol.md). Automation ids are stable and documented in the
cards (`studio.takes.handoff`, `studio.edit.cut.apply`, `studio.edit.fit.calculate`, …).

For any UI claim: assert on `ui.inspect`/`sequence.inspect`, take `ui.screenshot`, and **open the
PNG**. Pixel evidence beats a passing assertion.

### Responsive and narrow-window checks (added 2026-12-09)

The top bar and the resource strip are the two surfaces that break by width, so any change there needs
at least three captures. Cheap recipe (used by the 2026-12-09 audit, which ran **without** the control
channel because the backend was down — a plain `DubCraft.exe` launch plus window resizes):

```powershell
# 1. launch, wait for the window, resize to each width, screenshot the whole window
$p = Get-Process DubCraft; # or start it and sleep 6
# 2. repeat at 1424 / 1084 / 904 px of client width (the audit's three breakpoints)
```

Inspect at **≥1400 px** (clean reference), **~1080 px** (`Untitled` vs `Prepare`, badge vs
`Script & Dub`) and **~900 px** (every page label). Failure looks like overprinted text, not a
missing widget. Keep the PNGs under `qa/audit-<date>-<topic>/` (gitignored).
With the backend up, also confirm the strip at 540 px and 390 px
([`dubforge.rs:1087`](../../../crates/ui-egui/src/dubforge.rs#L1087)).

Backend-startup regression: kill the app while its backend runs, then relaunch — the app must recover
(B12); with the backend healthy, `CPU/GPU/VRAM` must show numbers, and with it down they must show `—`
plus a reason.

## 5. Publishing the app binary

```sh
cargo build -p filmcraft
mv target/debug/DubCraft.exe target/debug/DubCraft.old-<hhmm>.exe   # only if it is running
cp target/debug/filmcraft.exe target/debug/DubCraft.exe
sha256sum target/debug/DubCraft.exe
```

`scripts/package-dubforge-alpha.ps1` performs the same copy for packaging. Budget: one build per
task. Do not regenerate dialogue or run inference just to see the UI.

## 6. Evidence rules

- Write the command **and its result** into the task card and the handoff entry.
- A screenshot belongs under `docs/dubforge/screenshots/task-<id>-native/` (429 MB already; prefer
  a few decisive frames over a full log).
- Never claim a milestone moved because an older report says so; re-run, then say **Tested**.
- Never leave a lock: `backend.lock` under `target/qa/...` blocks the next run — kill the stray
  `python.exe` and remove the lock file.

## Alpha stability evidence

See [Alpha verification](../06_tasks/alpha-stability-2026-12-09.md) for focused regression commands, native results and physical-hardware checks still pending.

See the [Transcription Studio repair checks](../06_tasks/transcription-studio-repair-2026-12-09.md) for native MOSS Hindi and SenseVoice, exports, and the resident live replay.
