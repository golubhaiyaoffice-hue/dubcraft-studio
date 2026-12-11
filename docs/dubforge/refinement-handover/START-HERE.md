# Refinement handover — start here

This package is for the next person (Codex or a human) picking up the DubForge
refinement pass that follows the audit handover and Codex's native
implementation. It records what changed, how each claim was checked, and what is
still unproven. The running log with every batch is
[`../OPENCode-REFINEMENT-PROGRESS.md`](../OPENCode-REFINEMENT-PROGRESS.md).

## State of the tree

Branch `studio` in `<repo>`:

| Commit | What it is |
|---|---|
| `295e5b5` | Codex's native workspace work recovered and checkpointed as-is |
| `6986147` | Workers and the service stop when the app stops |
| `501c7c7` | Shared header controls, Detected/Manual mapping, idle unload |
| `443a6cb` | Runtime panel reachable and honest; stale-analysis notice |

The working tree was clean at handover. An automated checkpoint tag points at
the recovered Codex tree (`refs/dubforge/checkpoints/codex-native-complete`).

## Build and run

```powershell
cd <repo>
cargo build --offline -p filmcraft
target\debug\filmcraft.exe
```

The app starts its own backend on a free loopback port and keeps the data root
under `data\` unless told otherwise. For disposable work:

```powershell
$env:DUBFORGE_STUDIO_DATA = "<repo>\target\qa\refinement\casting-data"
target\debug\filmcraft.exe --control 9876 --control-input-only --data-dir <repo>\target\qa\refinement\prefs
```

The control channel needs `FILMCRAFT_CONTROL_TOKEN` (64 hex characters) in the
app's environment; see `../../control-protocol.md`.

## What this pass changed

- Workers and the retained service now die with the app, on Windows, without
  signalling a process it does not own (`01-RUNTIME-AND-WORKER-LIFECYCLE.md`).
- Casting and Script & Dub share the Dialogue timeline header: settings moved
  into the panel header, canvas zoom into the Speaker Mapping header, and an
  explicit Detected/Manual mapping switch selects which registry is shown
  (`02-SHARED-WORKSPACES.md`).
- Idle unload is a real setting that survives a restart, and the Models panel
  states each runtime in words and disables actions it cannot perform
  (`01-RUNTIME-AND-WORKER-LIFECYCLE.md`).
- AI Visual says when its blocks predate current inputs and blocks range edits
  until they are re-planned; Script & Dub's exchange, model settings and take
  states were reviewed (`03-AI-VISUAL-AND-SCRIPT-DUB.md`).
- Every claim above has an id-and-rect or API-level check recorded in
  `04-VERIFICATION-EVIDENCE.md`.

## What is deliberately not done

- No redesign, no Edit-milestone features, no retiming, no mix, no Premiere
  export, no second renderer. FilmCraft owns those (D-01).
- No model downloads, no paid APIs, no re-deployment of weights. The owner's
  shared `D:\` model directory is untouched.
- No publish to GitHub.

## Read next

1. `01-RUNTIME-AND-WORKER-LIFECYCLE.md` — the leak fix and runtime settings.
2. `02-SHARED-WORKSPACES.md` — header controls, cards, mapping modes.
3. `03-AI-VISUAL-AND-SCRIPT-DUB.md` — analysis and dubbing panels.
4. `04-VERIFICATION-EVIDENCE.md` — every probe, with numbers.
5. `05-OPEN-ITEMS-AND-NEXT-STEPS.md` — what still needs a human or a GPU run.
