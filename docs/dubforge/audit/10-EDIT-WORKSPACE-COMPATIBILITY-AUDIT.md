# 10 — Edit Workspace Compatibility Audit (Nav, Panels, Docking, Export)

- **Task**: 012 — Final Edit Workspace: Read-Only Architecture and Layout Audit.
- **Repository**: `<repo>`, branch `studio`.
- **Audited HEAD**: `9f3094e` "Task 011.3: Integrate Libra TTS and stabilize Script and Dub controls".
- **FilmCraft baseline**: commit `d739da5` "Baseline local FilmCraft 0.20.1 distribution", imported into this repository, so every DubForge delta below is `git diff d739da5 HEAD -- <path>`.
- **References**: original `<upstream-0.20.1>`, legacy `<legacy-workspace>`.
- **Status**: read-only audit. No production file, project, layout, dependency or git state was changed. Nothing was built, installed, run or rendered. All UI statements come from reading the code that draws it, plus screenshots that already existed in `docs/dubforge/screenshots/`.

## Evidence legend

| Tag | Meaning |
| --- | --- |
| **[SRC]** | Verified by reading the implementation at the audited HEAD. |
| **[TEST]** | Verified by an existing automated test, QA script or QA artifact in the repository. |
| **[DOC]** | Stated by project documentation only; not re-verified. |
| **[ASSUM]** | Reasonable inference from code that was read, but not exercised. |
| **[UNVERIF]** | Runtime behaviour that cannot be established without running the app; listed so it is not mistaken for a finding. |

A control existing in the UI is never treated as evidence that the feature works. Where a button is drawn but its data can never arrive, that is stated explicitly (see §G, §I).

---

## A. Executive summary

### A.1 Verdict

**Yes — a clean, dubbing-oriented Edit workspace is achievable by reorganising the FilmCraft panels, navigation and controls that already exist. The editing architecture does not need to be rebuilt.** [SRC]

Supporting facts:

1. The Edit page **is** the FilmCraft editor, unmodified. `git diff d739da5 HEAD` over `crates/export`, `crates/render`, `crates/edit` is **empty**, and over `crates/ui-egui/src/panels/` is **4 added lines** (four DubForge panels routed to one function). [SRC]
2. The "too many panels" problem is **not an Edit problem**. It is the stock FilmCraft `Editing` workspace (18 panels in 7 groups) plus one forcibly-opened DubForge panel. The four non-Edit DubForge pages already use purpose-built 2–3 panel layouts. The mechanism that makes them do that is already generic and already used by DubForge (`app.set_workspace(page)`, `dock.rs::workspace_root`). [SRC]
3. The redundant navigation is **already hidden on 4 of the 5 DubForge pages**: `app/frame.rs:62-68` draws the whole FilmCraft header row only when `studio.page == "Edit"`. The owner is looking at the one page where the layer is still visible, not at a global problem. [SRC]
4. Export exports **the active sequence with its current edit state** through FilmCraft's own renderer, and an integration script proves an edited dubbing clip reaches the output file. [SRC] [TEST]

### A.2 Smallest safe approach (summary of §J)

| # | Change | Files | Size | Risk |
| --- | --- | --- | --- | --- |
| 1 | Add a 5th DubForge workspace `"Edit"` (Program, DubForge Dialogue, Timeline, Review Timeline, Audio Meters) and select it on entering Edit instead of `"Editing"`. | `dock.rs` (one `workspace_root` arm + `WORKSPACES`), `dubforge.rs` (one line in `switch`) | ~20–30 lines | Low. Same mechanism already used by four pages. |
| 2 | Give `PanelKind::DubDialogue` an anchor beside `Properties` instead of `Project`. | `app/window.rs:46-63` | 1 line | Low. |
| 3 | Add an **Export** page tab to the DubForge navigation row after Edit (sets `Mode::Export`; the Export screen already renders under that row). | `dubforge.rs::navigation` | ~15 lines | Low. |
| 4 | Hide the redundant header controls on the Edit page (Home, Import/Edit/Export mode tabs) while keeping the row's editing access; move the 9 menus into one expandable overflow control in the DubForge row that closes on dismissal/Escape. | `header.rs`, `menus.rs` (new popup), `dubforge.rs` | ~120–180 lines | Medium — this is the only change that can remove a user's route to a command; a menu-availability test already exists and must be extended. |

Nothing in this plan touches project data, undo, placement, rendering or export behaviour. All four items are UI composition over existing state.

### A.3 What this audit found that the owner must not plan around

| Claim | Reality at this HEAD |
| --- | --- |
| Smart Stretch / Stretch / Lip-sync Fit exist in the dubbing Edit panel | **Not implemented.** `POST /stages/timing_validate/run` and `/stages/timing_apply/run` return a structured 501 (`capabilities.DeferredError("fit.validate"/"fit.apply")`), and `GET .../editor` hard-codes `"fit": {"available": false, "deferred": true, "segments": []}`. The panel correctly renders the reason and shows no fake plan. [SRC] |
| "Use fitted audio in Edit" is a dubbing feature | **Unreachable.** The button is gated on `take["fitted_url"].is_string()` and no backend code ever emits `fitted_url` (only `production.rs:937` reads it). The placement code path itself is real and was verified against a fixture that still contains fitted WAVs. [SRC] [TEST] |
| Speed ramps (Time Remapping) can retime dialogue | **Stub.** The `time_remap` effect and its keyframable Speed parameter are editable and undoable, but no renderer reads them; clip media time comes only from `TrackItem.speed`/`reverse`. [SRC] |
| The Libraries panel | Placeholder. It is the only `PanelKind` without an arm in `panels::show` and lands in "coming in a later milestone". It is a tab in the default Edit layout. [SRC] |
| The dubbing mix policy | Deferred. `mix.render` is a deferred capability; no ducking/normalisation policy exists. The mix is whatever FilmCraft's mixer produces from the tracks DubForge created. [SRC] |
| `studio.fcproj` is protected against crashes | Partly. Auto-Save runs on a 5-minute interval but `save_current_project` defaults to `false`, so the dubbing project file is only written by explicit Save, project switch or the quit prompt (a recovery journal still exists). [SRC] |

### A.4 Documented claims that are inconsistent with the code

`docs/dubforge/TEST-RESULTS.md` records "**Fit calculation and WAV artifacts** — Passed at API level: `timing_validate` and `timing_apply` produced 17 fresh fitted WAVs" and "**Native fitted audio replacement and export** — Passed". At this HEAD both routes are stubs and `backend/forge/tools/timing.py` has **never existed in this repository** (`git log --diff-filter=A -- backend/forge/tools/timing.py` is empty; the stubs arrived in `e240200`). The fitted WAVs in `qa/fit/projects/editor-render-qa-20261109/takes/audio/fitted/` still exist and still exercise the placement path, but they were produced by the legacy pipeline, not by the current backend. The results document should be read as legacy-parity evidence, not native capability. [SRC] [DOC]

---

## B. What the Edit page actually is

### B.1 Screen anatomy (one frame, top to bottom)

`crates/ui-egui/src/app/frame.rs` is the entire layout authority; there is no second window shell.

| Band | Height | Drawn by | Shown when |
| --- | --- | --- | --- |
| FilmCraft header row | 38 px (`header.rs::HEIGHT`) | `header::show` | `!studio.home && studio.page == "Edit" && ui.show_header` (`frame.rs:62-68`) — on macOS the menu bar is native, so only the right cluster appears |
| DubForge navigation row | 52 px on Home, 48 px otherwise (`dubforge.rs:759`) | `dubforge::navigation` | always |
| Work area | remainder | `dock_area` (Edit mode) / `import_mode` / `export_mode`, or Home / Voice Studio | `studio.home` → `dubforge::home`; `studio.voice_studio` → `voice_studio_view`; else `ui.mode` |
| Status bar | 20 px raw | `frame.rs:90-140` | `ui.show_status_bar`; carries the running job's progress bar and cancel ✕ |

```mermaid
flowchart TD
  F[frame.rs] --> H{FilmCraft header<br/>visible?}
  H -- "page == Edit" --> H1["Home | Import Edit Export | 9 menus | title | quick actions"]
  H -- "home / Prepare / Casting / AI Visual / Script & Dub / Voice Studio" --> H2["(nothing)"]
  H1 --> N[DubForge navigation row<br/>Home · Project · Prepare · Casting · AI Visual · Script & Dub · Edit]
  H2 --> N
  N --> B{studio.home?}
  B -- yes --> HM["Home screen"]
  B -- "voice_studio" --> VS["Voice Studio"]
  B -- no --> M{ui.mode}
  M -- Edit --> D["dock_area: craft-ui workspaces"]
  M -- Import --> I["FilmCraft Import screen"]
  M -- Export --> E["FilmCraft Export screen"]
  D --> S[status bar + job progress]
  I --> S
  E --> S
```

Notes that matter for the redesign:

- `ui.mode` is a real three-way switch, not a cosmetic tab. `dubforge::switch` always forces `Mode::Edit` (`dubforge.rs:607`), so the DubForge pages never show Import or Export unless the user leaves Edit through the header or a shortcut.
- The FilmCraft header's Home button sets `studio.home = true`, which is the same state the DubForge brand button sets. Both are live; they are duplicates of one another. [SRC]

### B.2 The exact DubForge delta on the Edit page

`git diff --stat d739da5 HEAD` for the files that shape the Edit page:

| File | Delta | Effect on Edit |
| --- | --- | --- |
| `crates/ui-egui/src/app/frame.rs` | 31 lines | Header gate; `dubforge::navigation`; Home/Voice Studio branches |
| `crates/ui-egui/src/header.rs` | 19 lines | Mode tabs and Home clear `studio.home`; bell sets `Mode::Export`; the Discord button was deleted (leaving an empty block and moving `right` to the Workspaces icon) |
| `crates/ui-egui/src/panels.rs` | 4 lines | Four DubForge panels routed to `crate::dubforge::panel`; Program gets an empty-monitor and a trim-monitor special case for Prepare |
| `crates/ui-egui/src/dock.rs` | 26 lines | 4 new `PanelKind`s and titles; 4 `workspace_root` arms for the DubForge pages |
| `crates/ui-egui/src/menus.rs` | 34 lines | Product-name strings and command availability gating; no menu structure change |
| `crates/ui-egui/src/product.rs` | +110 (new) | `dubforge-studio` product identity; hides 5 Help entries; gates update checks |
| `crates/ui-egui/src/dubforge*.rs` | +11.5k (new) | Studio state, five pages, handoff, panels, Home, Voice Studio |
| `crates/engine/src/commands.rs` | 29 real lines | `exactAudioTime` for `timeline.place`; `restore_resources` on open/recover |
| `crates/project/src/lib.rs` | 12 lines | `dubbing_sequences`, `prepare_version`, `casting_positions` in the project JSON |
| `crates/engine/src/autosave.rs` | 25 real lines (2.6k whitespace) | Windows data dir renamed to `DubForge FilmCraft Studio`; AI Visual prompt presets |
| `crates/{export,render,edit}/**`, `crates/format/**` | **0 lines** | Rendering, export, editing operations and the project schema are untouched |

Two consequences worth stating plainly:

1. **The project file is still a FilmCraft project.** The three DubForge fields are `#[serde(default, skip_serializing_if = ...)]` on `filmcraft_project::Project` and the schema version was not bumped (`crates/format` has no diff; `Project` has no `deny_unknown_fields`), so a stock FilmCraft build opens a DubForge project and ignores the extra keys. [SRC] [ASSUM: round-trip through stock FilmCraft drops those three keys, because the stock `Project` struct does not know them]
2. **The only engine change that affects editing semantics is `exactAudioTime`**, and it is opt-in: ordinary placements still snap both ends to the video frame grid; an audio-only placement may ask for exact ticks, with validation (`commands.rs:1256-1261` and `1436-1450`). [SRC]

### B.3 Why the Edit page shows the panels it shows

`dock.rs::workspace_root("Editing")` (the `_ =>` arm, shared by Editing/Learning/Review) builds:

| Group | Panels |
| --- | --- |
| Top-left (57% width, 72% height, left half) | Source · Effect Controls · Audio Clip Mixer · Metadata |
| Top-right of that split | Program |
| Right column | Properties · Essential Graphics · Text |
| Lower-left 29% | Project · Media Browser · **Libraries** · Info · Effects · Markers · History |
| Bottom strips | Tools \| (Timeline \| Audio Meters) |

18 panels in 7 groups. `dubforge::switch` then forces `show_panel(PanelKind::DubDialogue)` on entering Edit, which adds a 19th panel — as a **tab in the Project group**, because `show_panel` has no anchor arm for it and falls through to `_ => PanelKind::Project` (`app/window.rs:46-63`). That is why the dubbing inspector arrives in the media-browser-sized box while the right rail keeps FilmCraft's Properties. [SRC]

---

## C. Window menu panel inventory

### C.1 How the Window menu is built

- All 32 `PanelKind`s are registered as Window-menu items by `menus.rs::external_commands` (line 1243), each with an id `window.panel.<Variant>`, the panel's `title()`, and `window_shortcut()` for nine of them (Project Shift+1, Source Shift+2, Timeline Shift+3, Program Shift+4, Effect Controls Shift+5, Audio Track Mixer Shift+6, Effects Shift+7, Media Browser Shift+8, Audio Clip Mixer Shift+9). [SRC]
- The items carry **no state**: `menu_items` fills `checked` only for `app.language.*` toggles, `engine_toggle` ids and `view.*` ids, and panel entries are pushed with `checked: None, enabled: true`. So the menu shows no tick for an open panel and no dimming for a closed one. [SRC]
- Activating any of them runs `invoke_command` → `app.show_panel(panel)`, which re-floats a closed floating panel, restores the Timeline if needed, opens a closed panel beside an anchor, and activates it. **It never closes a panel.** There is no toggle. [SRC]
- No "New Project" panel exists. The new-project entry point is the Home screen (`dubforge::home`) and the Projects overlay, not a dockable panel. [SRC]
- Panel titles are renamed for four DubForge panels: `Production` → "Studio", `DialogueStrip` → "Review Timeline", `SpeakerMap` → "Speaker Mapping", `DubDialogue` → "DubForge Dialogue" (`dock.rs::title`). Those four names in the Window menu are the only DubForge entries in it. [SRC]

### C.2 Inventory

State in the table is the state on a fresh Edit entry with a project open. "Reopen" is the same for every panel: Window menu item, its shortcut if any, or re-docking if it is floating but closed.

| Panel (title) | Origin | Source at `panels.rs:138` | Purpose | Backend / data dependency | Dubbing need | Hide from Edit | Default in Edit |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Studio (`Production`) | DubForge | `dubforge::panel` → `production::inspector` etc. | Dubbing inspector / per-page control surface | `studio.api` + project JSON | **Required** (it is the dialogue inspector on Edit) | No | Hidden unless opened (the Edit page uses the same panel) |
| DubForge Dialogue (`DubDialogue`) | DubForge | `dubforge::panel` | Same inspector, dedicated window | as above | **Required** | No | **Forced open** as a Project tab |
| Review Timeline (`DialogueStrip`) | DubForge | `dubforge::panel` → `production::strip` | Review lanes of dialogue anchors/takes | project JSON + takes | **Required** for attention/selection | No | Closed (open from Window) |
| Speaker Mapping (`SpeakerMap`) | DubForge | `dubforge::panel` → `casting::canvas` | Casting canvas | project JSON | Not needed in Edit | Yes | Closed |
| Program | FilmCraft | `monitor::show(Which::Program)` (trim monitor while `edit_points` is non-empty) | Picture monitor | media decode | **Required** | No | Visible |
| Source | FilmCraft | `monitor::show(Which::Source)` | Source monitor / recent clips | media decode | Optional | Yes | Visible (tab) |
| Timeline | FilmCraft | `timeline::show` | Sequences, tracks, clips, sequence tabs | project | **Required** | No | Visible |
| Tools | FilmCraft | `tools::show` | Tool palette (Selection, Razor, trim tools…) | none | Useful | Optional | Visible (64 px strip) |
| Audio Meters | FilmCraft | `meters::show` | Level meters | playback audio | Useful | Optional | Visible |
| Audio Clip Mixer | FilmCraft | `mixer::clip_mixer` | Per-clip gain/effects | project | Useful for take levels | Optional | Visible (tab) |
| Audio Track Mixer | FilmCraft | `mixer::track_mixer` | Track faders, pans, submixes, automation | project | Useful for stem balance | Optional | Closed |
| Effect Controls | FilmCraft | `effect_controls::show` | Parameters of the effect selected in the timeline | project | Useful (clip gain, audio effects) | Optional | Visible (tab) |
| Properties | FilmCraft | graphics / caption / `effect_controls::properties_panel` | Contextual properties | project | Useful — natural home for the dubbing inspector | No (repurpose) | Visible |
| Effects | FilmCraft | `effects::show` | Effect browser (also the header Search target) | none | Not needed | Yes | Visible (tab) |
| Essential Graphics / Text | FilmCraft | `graphics_templates`, `text` | Titles, captions, transcripts | project + captions | Optional (subtitles later) | Optional | Visible (tabs) |
| Essential Sound | FilmCraft | `essential_sound::show` | Audio-mix assistant | project | Optional | Yes | Closed |
| Project | FilmCraft | `project::show` | Bins and clips | project | **Required** (media only) | No | Visible |
| Media Browser | FilmCraft | `media_browser::show` | Filesystem browser | disk | Not needed | Yes | Visible (tab) |
| **Libraries** | FilmCraft | **`other =>` placeholder** | Intended asset libraries | — | No | **Yes (dead tab)** | Visible (tab) |
| Info | FilmCraft | `misc::info` | Selected item info | project | Optional | Optional | Visible (tab) |
| Markers | FilmCraft | `misc::markers` | Marker list | project | Useful | Optional | Visible (tab) |
| History | FilmCraft | `misc::history` | Undo stack with labels | project | Useful | Optional | Visible (tab) |
| Metadata | FilmCraft | `metadata::show` | Clip metadata | project | No | Yes | Visible (tab) |
| Timecode | FilmCraft | `timecode::show` | Timecode entry/display | playhead | No | Yes | Closed |
| Events | FilmCraft | `events::events` | Job/event list | engine | Optional | Yes | Closed |
| Progress | FilmCraft | `events::progress` | Export/render progress panel | engine | Optional (status bar already shows it) | Yes | Closed |
| Reference Monitor | FilmCraft | `reference::show` | Second, ungraded reference picture | media decode | No | Yes | Closed |
| Scopes (`LumetriScopes`) | FilmCraft | `scopes::show` | Waveform/vectorscope | picture | No | Yes | Closed |
| Color Grade (`LumetriColor`) | FilmCraft | `lumetri::show` | Grading | project | No | Yes | Closed |
| Text to Speech | FilmCraft | `tts::show` | FilmCraft's own TTS | filmcraft-tts | No (DubForge has its own pipeline) | Yes | Closed |
| Project Notes | FilmCraft | `notes::show` | Notes | project | Optional | Yes | Closed |

[SRC] for every row: the `Origin`/`Source` cells were read from `panels.rs::show`, `dock.rs::title`/`ALL`, and the presence or absence of the corresponding file.

### C.3 Behavioural facts about the Window menu that constrain the redesign

1. **It cannot close anything.** Hiding the redundant panels from the default layout is therefore safe; the user can always bring a panel back but never send it away from the menu. Closing is only available from the panel's own "≡" menu (Close Panel, Close Panel Group, Close Other Panels, Maximize) or by middle-clicking a tab (both configured in `dock_ui.rs::dock_style`, 444-472). [SRC]
2. **It shows no visibility state**, so after a deliberate layout change the menu gives no feedback about what is open. This is a FilmCraft-wide property, not a DubForge regression. [SRC]
3. **The menu lives in the header row**, which is drawn only on the Edit page. On the other four DubForge pages the Window menu is unreachable from the UI (only the macOS native menu, or a shortcut, reaches those panels). Since those pages use dedicated small layouts, this has been harmless so far. [SRC]
4. **The same menu rebuild feeds the native macOS menu** (`menus::NATIVE_APP_MENU` from `default_menu_items()`), so any change to menu structure must be checked on both paths. `apps/filmcraft/src/main.rs:468` sets `show_menu_bar = false` on macOS and installs the native menu. [SRC]

### C.4 What each DubForge panel needs to be usable

All four DubForge panels render through `crate::dubforge::panel` and share one dependency set: a loaded dubbing project (`studio.slug`), the project JSON read over the local FastAPI service (`studio.api`), and, for Studio/DubDialogue, a selected line (`studio.selected`). With no project they show guidance text ("Import a video to review its audio", "Select a dialogue in the strip"). The Edit inspector additionally calls `sequence::selected_line` to auto-select the dialogue under the playhead, so a FilmCraft timeline selection is enough to populate it. [SRC]

---
## D. Navigation and menu dependency analysis

### D.1 What the header row contains, and what each control depends on

`header::show` draws, left to right: Home icon, Import/Edit/Export mode tabs, the in-window menu bar, the document title, then a right cluster (right-to-left): Fullscreen, Volume, Search, Progress/bell, Quick Export, Appearance Mode, Workspaces icon, workspace name.

| Control | What it does | Depends on | Keep for dubbing? |
| --- | --- | --- | --- |
| Home | `studio.home = true` → Home screen (same destination as the DubForge brand button) | — | **Redundant**, hidden on 4 pages already |
| Import tab | `ui.mode = Mode::Import` → FilmCraft's import screen. DubForge has its own import path (Home/Prepare). | — | **Redundant** |
| Edit tab | `ui.mode = Mode::Edit` → dock area | — | **Redundant** (the DubForge `Edit` page already selects it) |
| Export tab | `ui.mode = Mode::Export` → export screen | active sequence | **Required** (the owner wants it after Edit, in the DubForge row) |
| File…Help menus (9) | `menus::menu_bar` → `menus::invoke` → `invoke_command` | engine command table, `UI_COMMANDS`, `keyboard::COMMANDS`, panel commands | **Required** — must survive the redesign in one overflow control |
| Title ("name — Edited") | dirty indicator | session | Nice to have |
| Fullscreen | window state | — | Keep somewhere |
| Volume / speaker | writes a status hint: master volume is in the Audio Track Mixer | — | **Dead control**, replace with the mixer link or drop |
| Search | opens `PanelKind::Effects` | — | Not needed |
| Progress / bell | clears Home, sets `Mode::Export`, toggles the Quick Export popup | export | Replace by the Export tab |
| Quick Export popup | `export.quick` with preset + path | export | Optional |
| Appearance Mode | theme | prefs | Keep (Settings also exposes it) |
| Workspaces icon + name | popup listing `dock::names` + reset/save actions | `workspaces.json` | **Required** while users still arrange panels |
| Document title clipping | between menu end and workspace name | — | — |

[SRC] `header.rs::show`, `menus.rs`, `panels/export_mode/quick.rs`.

### D.2 The menu system is data-driven, which makes the overflow control cheap

- One list drives the bar: `menus::menu_items(app)` builds `Vec<MenuItem>` from the engine command specs, `UI_COMMANDS`, `panels::keyboard::COMMANDS` and the 32 synthetic panel commands; each item carries `id`, translated `label`, `path` (a menu trail), `checked`, `enabled`, `shortcut`. [SRC]
- `menu_bar` draws the nine top-level names from `MENUS` and delegates each level to `menu_level`, which renders submenus, check marks, `switch_on_hover` behaviour and separators. Both functions are pure functions of that list plus `app`. [SRC]
- Activation is a single funnel: every item's click calls `menus::invoke(app, ctx, id, json!({}))` → `invoke_command`. A different container can therefore drive every command without touching any handler. [SRC]
- Shortcuts do not go through the menu at all: `app.rs:391` calls `handle_shortcuts` before any header drawing, resolving chords against the same command catalog. Hiding the menu bar therefore does **not** disable Cmd+Z, Cmd+K, Cmd+M, Shift+1… etc. [SRC]
- On macOS `show_menu_bar` is false and `native_menu::install` builds the AppKit menu from the same list (`apps/filmcraft/src/main.rs:462-468`); the overflow control must therefore not be the only path to a command on macOS, but the native menu already covers it. [SRC]
- A `cargo xtask parity` style test already asserts that every item sits under a top-level menu and that Window ▸ Workspaces has a specific shape (`menus.rs:1579-1590`), and `default_menu_items()` exists for parity tests. Any menu change must keep those green. [SRC]

Feasibility conclusion: an overflow control is one new function that opens an egui popup and renders `menu_level` for each of the nine top-level menus as submenus inside it. No new command plumbing. The existing popup pattern (the Workspaces popup, `egui::Popup`-style with click-outside dismissal and Escape) is already used in the header, so "closes on dismissal" is a property of the widget type, not new logic. [SRC]

### D.3 Consequences of the current gating (why the owner sees this as an Edit problem)

1. The header row is the **only** route to the menus on Windows/Linux. On Home, Prepare, Casting, AI Visual and Script & Dub it is not drawn, so those pages have no menu bar. They rely on page-local controls and shortcuts. [SRC]
2. Export is therefore reachable from Edit only (or `Cmd+M`, or `File ▸ Export`, which are also in the header). From Script & Dub, the user must click Edit first, then Export. That is exactly the gap the owner described. [SRC]
3. The two rows are visually unrelated: row 1 is FilmCraft's chrome (dark header band, small icons), row 2 is the DubForge nav (near-white band, five page tabs). On the Edit page they stack, which reads as "two applications". [SRC] [assumption matching the owner's complaint; the visual claim rests on the stored screenshot `docs/dubforge/screenshots/edit.png`, not on a fresh run]
4. Both rows contain a Home control, an Edit control and an Export control in different places. There is no state synchronisation problem — they write the same fields — but there is a discoverability problem. [SRC]

---

## E. Docking and workspace management

### E.1 What the docking engine supports

craft-ui's dock area (git dependency `craft-libs` @ `b72cb4d`, wired in `dock_ui.rs`) gives FilmCraft, and therefore DubForge, a full docking model: a `Node<PanelKind>` tree of tabs and splits plus floating windows (each floating group is its own native OS window/viewport).

| Capability | How the user does it | Code |
| --- | --- | --- |
| Open a closed panel | Window menu / shortcut / panel "≡" reopen | `show_panel` → `open_near` |
| Close a panel | panel "≡" ▸ Close Panel; middle-click tab | `Action::Close`, `dock_style.middle_click_closes_tabs` |
| Close a group / window / others | "≡" ▸ Close Panel Group, Close Other Panels | `close_group_label`, `close_others_item`, `Action::CloseGroup/CloseWindow/CloseOthers` |
| Undock to a floating window | Ctrl/Cmd-drag a tab, or "≡" ▸ Undock Panel | `command_press_floats`, `float_label` |
| Re-dock | drag the floating group by its title bar over a target | `side_edge_zones = true`, `new_dock_zones = false` (four window edges) |
| Move to another tab group | drag a tab between groups | `Action::Move` |
| Resize | drag any gutter, corner, or a floating window's edge | `SplitSize::Ratio/FixedFirst/FixedSecond` |
| Cycle tabs | mouse wheel over a tab strip | `wheel_selects_tabs` |
| Overflow tabs | "›" overflow menu in the strip | `Hit::Overflow`, `panel.tabs.more.` |
| Maximize a panel | "≡" ▸ Maximize Panel, or the panel header control | `DockEvent::ToggleMaximize` → `panels::keyboard::toggle_maximize` |
| Refuse to leave nothing docked | moving/floating the last docked panel is rejected | `check_last_docked` |

[SRC] `dock_ui.rs:184-197, 378-436, 444-472`; `dock.rs::LayoutExt`.

One hazard for the plan: while a panel is maximized, **floating windows are hidden** (the comment in `timeline_drop_target` states it, and `maximized` is only honoured for docked panels). A user can therefore have a floating DubForge panel that is "open" but invisible; pressing the maximize toggle again restores it. Worth knowing before recommending a floating-first layout. [SRC]

A second hazard: closing the Timeline while a sequence is open closes **the active sequence** instead (`close_keeping_timeline`, `dock_ui.rs:364-376`), and the Timeline panel stays. "Hide the timeline" is never a no-op with respect to data. [SRC]

### E.2 Persistence

| Concern | Behaviour |
| --- | --- |
| Where layouts live | `workspaces.json` beside `preferences.json` (`dock::WORKSPACES_FILE`; loaded at app construction, `app.rs:30`; written by `set_workspaces`) |
| Data directory | `Session::prefs_path` = `<data_dir>/preferences.json`; on Windows the data dir was renamed by DubForge to `%APPDATA%\DubForge FilmCraft Studio` (`autosave.rs::default_data_dir`) |
| Schema | `dock::WorkspacePrefs { saved: Vec<SavedWorkspace>, current: String }`; a missing/old file is tolerated (test `saved_workspaces_read_earlier_files_and_round_trip`) |
| Restored at startup | Yes — the prefs tick reopens `current` once (`app/prefs.rs:169-175`) |
| Per-workspace layouts | Yes: every workspace name has its own `Workspace { root, floating, closed… }`; switching loads it, and leaving saves the current tree under the outgoing name |
| Reset | Window ▸ Workspaces ▸ "Reset to Saved Layout" (`window.workspace.reset`) — restores **the saved copy**, not the shipped default |
| Built-in defaults | `dock::window(name)` returns the shipped tree; a built-in cannot be deleted, but its edited copy can be saved and restored |
| Session state kept with the project | `filmcraft_project::ProjectView`: open sequences, active sequence, per-sequence zoom/scroll/track heights, playheads — saved inside `.fcproj` and restored unless `prefs.timeline.restore_open_sequences` is off |

[SRC] `dock.rs`, `app/window.rs`, `app/prefs.rs`, `panels/workspaces.rs`, `engine/src/lib.rs:960-994`.

### E.3 How the DubForge pages already use workspaces

- Ten built-ins: `Editing, Assembly, Color, Effects, Audio, Captions and Graphics, Vertical, Learning, Review, All Panels` (`dock::WORKSPACES`).
- Four **extra** roots exist only for DubForge: `"Prepare"`, `"Casting"`, `"AI Visual"`, `"Script & Dub"` (`dock.rs::workspace_root`). They are not in `WORKSPACES`.
- `dubforge::switch` calls `app.set_workspace(page)` for everything except Edit, and `app.set_workspace("Editing")` for Edit (`dubforge.rs:608`).
- Because `saved_docking(name)` returns the user's saved copy when one exists, and `switch` saves the outgoing tree under the old name first, each page keeps its own arrangement across switches and restarts. [TEST] `docs/dubforge/TEST-RESULTS.md`: "The native app resized a dock and restored its new proportions after switching away and back."

Consequences:

| # | Finding | Evidence | Impact |
| --- | --- | --- | --- |
| W1 | Edit is the only DubForge page without its own layout; it borrows the FilmCraft `Editing` default. | `dubforge.rs:608` | The panel clutter is a one-line inheritance decision, not a design constraint. |
| W2 | The outgoing layout is saved on **every** page switch, including the built-in `Editing`. | `dubforge.rs:557-566` | "Editing" in the Workspaces menu stops meaning "FilmCraft's default" after the first arrangement; Reset restores the last-used arrangement. Users cannot get the stock editor layout back without deleting `workspaces.json`. |
| W3 | The four page workspaces are invisible in both workspace menus (`dock::names` only lists `WORKSPACES` + saved). | `dock.rs::names`, `workspaces::menu` | No check mark shows which layout a page uses; users cannot reset, rename or save them by name. |
| W4 | `set_workspace` clears `keys.maximized` and any pending panel raise. | `app/window.rs::set_workspace` | A maximized panel is silently un-maximized when the page changes. Acceptable, but should be understood before adding a fifth page layout. |
| W5 | `show_panel` has no anchor for `DubDialogue`, so it lands in the Project group. | `app/window.rs:46-63` | The dubbing inspector opens away from Properties, in a small box. |
| W6 | Closing the last docked panel is refused; closing the Timeline with an open sequence closes the sequence. | `dock_ui.rs::check_last_docked`, `close_keeping_timeline` | Layout edits can have data consequences; the plan never asks the user to close the Timeline. |

---

## F. Script & Dub → Edit data flow

### F.1 The two sequences

`bind` creates both sequences once, when a project is first opened, and records them in the project file:

```text
Project.dubbing_sequences = (slug, review_sequence, edit_sequence)      // crates/project/src/lib.rs
                              │         │               └─ "Dubbed edit"  : the deliverable
                              │         └─ "Source review" : the four production pages' context
                              └─ project folder name
```

Both are made with `file.newSequenceFromClip` from the imported source, so both start as `V1` = the untouched source picture + its linked `A1` sound. The **dubbing-specific** content is added on top by `sequence.rs`:

| Sequence | Extra content | When |
| --- | --- | --- |
| Source review | Two stem strips (vocals + background) and one lane per speaker holding the *raw* takes at their source anchors | Stems at bind time; raw takes **only while the user is on Script & Dub** (`sync_raw_review` adds and removes them, commented "These lanes are present only during Script & Dub review") |
| Dubbed edit | Background stem only; `A1` muted; dubbed takes on their own lanes | At bind time; takes added/replaced by explicit user action in the Dialogue panel |

[SRC] `dubforge.rs::bind` (629-680), `dubforge/sequence.rs::add_stems` (508), `sync_raw_review` (234), `raw_lane` (226).

### F.2 Handoff sequence

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant P as DubForge Dialogue panel (production.rs)
  participant S as sequence.rs
  participant E as FilmCraft engine (Session)
  participant B as Python backend (FastAPI)
  participant T as Timeline / export

  U->>P: selects a take, clicks "Use take in Edit"
  P->>S: place(session, slug, take)
  S->>B: (already cached) takes JSON holds wav path + sha256 + start
  S->>S: cached_audio → copies takes/audio/<line>.wav into work/filmcraft-takes/<line>/<sha256>.wav
  alt an edit clip already references this line
    S->>E: media.replaceFootage on that clip (link stays, trim may warn)
  else first placement
    S->>E: file.import (WAV) → new project item
    S->>E: timeline.place { time = take.start, exactAudioTime: true, video:false, audio:true }
    Note over E: tick-exact start and duration,<br/>no frame snap (commands.rs:1256)
    S->>E: choose a non-overlapping dubbed lane, or add a track
  end
  E-->>T: clip appears at the source anchor on the shared timeline
  P->>P: studio.message reports the outcome
```

[SRC] `production.rs:929-943`, `sequence.rs::place/place_fitted/replace_or_place` (345-420), `engine/src/commands.rs:1253-1265, 1436-1450`.

### F.3 Data that crosses the boundary

| Direction | Payload | Transport |
| --- | --- | --- |
| Backend → Edit | take rows: `line_id`, `start`, `natural_duration_s`, `slot_duration_s`, `wav_sha256`, `status`, `url`, `fitted_url` (never present), staleness flags | project JSON read by the DubForge panel (`GET /api/projects/{slug}/takes`) |
| Edit → project | `file.import` of the copied WAV, `timeline.place`, `media.replaceFootage`, `clip.audioGain` if the user changes it | FilmCraft engine commands, all undoable |
| Edit → backend | **nothing** on placement. Replacement is local to FilmCraft. | — |
| Shared state | the active sequence and playhead; `switch` sets both per page | `sequence.open`, `set_playhead` |

The only backend involvement after placement is regeneration (which archives the old take and writes a new WAV + receipt), and the proof script shows the authoritative row is re-read when the project is reopened. [SRC] [TEST] `scripts/native_edit_proof.py`.

### F.4 Which sequence is authoritative

**The Dubbed edit sequence is the deliverable.** Reasons, all verified:

1. `switch("Edit")` opens `dubbing_sequences.2` and `switch(<any other page>)` opens `.1` (`dubforge.rs:571`).
2. The Export screen exports `Session::state.active_sequence`; on the Edit page that is the Dubbed edit. §H.
3. The source picture is never modified in either sequence; the review sequence exists to give the production pages a timeline context and to show raw anchors, not to be rendered.
4. If a user exports while the review sequence is active (for example after clicking its Timeline tab, or from Script & Dub via `Cmd+M`), they export the review, which contains raw take lanes and no background bed. Nothing prevents that: Export has no "which sequence" control. [SRC]

### F.5 Failure modes at the handoff (all handled, all worth knowing)

| Situation | Behaviour |
| --- | --- |
| Project not open, or the edit sequence is not active | `place`/`place_fitted` refuse with "Open Edit to place or replace this take." |
| Take WAV changed under FilmCraft | `cached_audio` verifies `wav_sha256`; on mismatch: "Take {line} changed. Refresh before replacing." (fitted audio is exempt) |
| Take is translation-stale or audio-missing | "Use take in Edit" is disabled |
| A clip already exists for the line | `media.replaceFootage`; the clip keeps its start; duration follows the new media, and the status text tells the user to review the trim ("Review the existing trim and fit.") |
| Placement would overlap | a different lane is chosen, or a new track is added |
| Fitted audio | only reachable when a `fitted_wav` exists; the current backend never emits one (§G) |

[SRC] `sequence.rs`, `production.rs:929-943`.

---

## G. Dubbing-specific functionality in Edit, and the legacy comparison

### G.1 What the Edit page actually offers today

| Capability | Where | Status |
| --- | --- | --- |
| Select the dialogue under the playhead | `production.rs::inspector` → `sequence::selected_line` (first selected audio clip in the active sequence → line from its `work/filmcraft-takes/<line>` parent) | **Works** [SRC] |
| Read source text, edit target text, save/discard draft | inspector: "Source dialogue", "Translation", "Save translation", "Discard draft" | **Works** (writes through the backend) [SRC] |
| Current take facts | "N.NN s audio · N.NN s dialogue · ±N.NN s" from `natural_duration_s` / `slot_duration_s` | **Works** [SRC] |
| Approve / withdraw a take | `takes/{id}/approve` | **Works** [SRC] |
| Listen / Stop (audition) | ≤300 s mono mixdown at 24 kHz, played through a temp file | **Works** [SRC] |
| Use take in Edit | `sequence::place` | **Works** [SRC] [TEST] `native_edit_proof.py` (clip start unchanged, media hash changed, export written) |
| Take history: preview and restore | `takes/{line}/history` + restore | **Works** [SRC] [TEST] same script, legacy-take branch |
| Regenerate / Generate line | `tts/regenerate`, `tts/generate` | **Works** (Task 011.3) [SRC] [DOC] |
| Timing & Fit | `production.rs::timing` (977-1002) | **Visible but unavailable**: expands to the deferred-capability reason; `fit_stale` is hard-coded false; no segments |
| Create fitted audio / Recalculate fit | buttons appear only inside an available fit plan | **Unreachable** (both the plan and `fitted_url` are absent) |
| Use fitted audio in Edit | gated on `take["fitted_url"].is_string()` | **Dead code**; placement path itself exists and was verified with the legacy fixture (`--fit-proof`) |
| Any dubbing-specific mix (ducking, loudness, background trim) | — | **Absent**; `mix.render` deferred |
| Lip-sync / viseme alignment | — | **Absent in both codebases** |

### G.2 Legacy DubForge vs native Edit

| Legacy feature (for reference) | Legacy implementation | Native today | Gap that matters |
| --- | --- | --- | --- |
| Boundary cutting / chunking at speech pauses | `backend/forge/tools/segment.py`, `smart_chunk.py`, `source_pauses.py` | **Ported**, same modules | None |
| Smart Stretch (retime video+audio to fit the slot) | `tools/timing.py` (decision + per-segment ratio plan), legacy ffmpeg command with `setpts` per segment | **Not ported**: no plan, no per-segment retime, routes return 501 | This is the "Smart Stretch" the owner remembers. Nothing in the native build produces it. FilmCraft's own rate stretch can retime a clip by hand, but nothing computes a dubbing plan. |
| Stretch (fixed-ratio audio) | `tools/timing.py` rubberband/atempo | **Absent as a dubbing feature.** Native has WSOLA/pitch code (`crates/audio-dsp/src/stretch.rs`, `effects.rs::PitchShifter`) and clip Speed/Duration; neither is called from `crates/ui-egui/src/dubforge/`. | Audio-only stretch of a take to its slot cannot be done from the dubbing UI today. |
| Lip-sync Fit | Not present as an algorithm in legacy either; legacy surfaced fit ratios and QC | **Absent** | Do not promise it. |
| Fit limits and diagnostics (`AUDIO_SPEED_LIMIT`, `MAXIMUM_FIT_AVAILABLE`, `FIT_PLAN_STALE`, `NEIGHBOR_TIMELINE_CONFLICT`, `MISSING_TTS`) | legacy `line_diagnostic` reason codes | Not ported; the native panel shows only `translation_stale`, `audio_missing`, `fit_stale` | The reason codes are the reference specification for the future milestone, not current features. |
| Slot arithmetic with gap borrowing (`gap_borrow_s=0.25`, `gap_guard_s=0.05`) | `_slot_detail` | Native uses `slot_duration_s = row["end"] - row["start"]` from the dialogue rows | The two disagree by design; the native value is what the panel shows today. |
| Take replacement | Python placed the WAV in FFmpeg inputs | **Ported natively** via `media.replaceFootage` | Better: undoable, hash-checked, placement preserved. |
| Final audio mix | `tools/mix.py` | **Not ported**; FilmCraft's mixer is used | `mix.render` deferred |
| Dubbing QC (`audio_qc.compare`) | present | present as a backend tool, not surfaced in the Edit UI | Not an Edit-workspace feature. |

[SRC] legacy comparison from `<legacy-workspace>` and the earlier backend audit (§04, §07); native code points as cited. [DOC] `capabilities.py:46-92` lists every deferred item with its milestone wording.

### G.3 The honest summary for the owner

The Edit page is a **verified take-placement and take-versioning surface** on a professional timeline. It is not yet a **timing/fitting** surface: the panel exists, its structure is ready, and the backend deliberately refuses to invent an answer. That is the correct shape for this stage, but it means "clean dubbing Edit workspace" can only mean *layout and workflow*, not *new dubbing DSP*.

---

## H. Export compatibility

### H.1 Routes into export

| Route | Exists | Sequence exported |
| --- | --- | --- |
| FilmCraft header ▸ Export tab | Yes (header only drawn on Edit) | active sequence |
| Progress/bell icon | Yes (sets `Mode::Export`, toggles Quick Export) | active sequence |
| Quick Export popup → "Export" | Yes → `export.quick` with preset + path | active sequence |
| `Cmd+M` (`mode.export`), Premiere preset `Cmd+E` | Yes (independent of the header) | active sequence |
| File ▸ Export ▸ Media… | Yes; without `path` it only switches to Export mode (`menus.rs:551`) | active sequence |
| `file.exportMedia` with a `path` (automation/CLI) | Yes | `sequence` param if given, else active |

[SRC] `header.rs`, `menus.rs:149,514,551`, `panels/export_mode.rs:163,212`, `export_tools.rs:348`.

### H.2 What Export renders

- **Sequence**: `export_mode::export_params` sends only `path`, `settings`, `range`; the engine falls back to `state.active_sequence`. There is no sequence picker in Export mode. [SRC]
- **Range**: whole sequence, or the sequence's In/Out when marks exist (auto-selected), or a work area, or a custom start/end. [SRC]
- **Edits included**: the export queue snapshots the project and the renderer reads it, so the current cut, gains, fades and clip effects are in the output. [SRC] [TEST] `native_edit_proof.py` exports after moving a clip and setting `clip.audioGain -6 dB`, and `export_tests.rs::every_builtin_preset_exports_and_ffprobe_confirms` ffprobes every built-in preset.
- **Dubbed audio**: export mixes through the *same* renderer as playback (`render::audio::mix_sequence_layout`), so the dubbed lanes, the muted `A1`, mixes and pan are exactly what the user hears. Audio-only normalisation is an export-time pre-pass (BS.1770 meter + true-peak limiter). [SRC]
- **Subtitles**: burn-in captions, or an SRT/VTT sidecar from the first caption track. No muxed caption track. [SRC]
- **Output path**: Export mode offers a folder plus a file name derived from the sequence name; only Quick Export opens a save dialog. A typed name silently overwrites the same destination. [SRC]
- **Progress / cancel**: job progress with ETA appears in the status bar (with ✕), in Export mode (the button becomes Cancel), in the queue rows, and in the Progress panel. [SRC]

### H.3 DubForge deltas in the export path

**None.** `git diff d739da5 HEAD -- crates/export crates/render crates/ui-egui/src/panels/export_mode* crates/engine/src/export_tools.rs` is empty. The only related changes are in `header.rs` (bell/mode handling) and `menus.rs` (product gating). So any export defect in the Edit milestone is a FilmCraft defect, not something the dubbing work introduced. [SRC]

### H.4 Verified export evidence specific to dubbing

`scripts/native_edit_proof.py` (two modes) drives the real app through the control channel:

1. open the Dubbed edit sequence;
2. move the clip and set `clip.audioGain`;
3. `file.save`, close, reopen through Home, assert the clip state survived;
4. replace a take through the Dialogue panel (`studio.take.place`), assert the start did not change and the media hash did;
5. `file.exportMedia { format: "h264", range: "custom", startSeconds: 4, endSeconds: 8, wait: true }`, assert the file exists and is larger than 1 KB;
6. `--fit-proof` does the same for a fitted WAV and asserts the linked media's stem equals the SHA-256 of `takes/audio/fitted/L500002.wav`.

The `docs/dubforge/NATIVE-PIPELINE-VERIFICATION.md` Windows QA table independently records native H.264 export of the regenerated WAV, 120 frames for the 4-second range, and ffprobe-level measurements. [TEST] [DOC]

### H.5 Export controls that are dead or misleading (FilmCraft-wide)

| Control | Problem |
| --- | --- |
| Render at Maximum Depth | Checkbox with no reader anywhere in the renderer. |
| AV1 format | Listed but permanently unavailable: no encoder registration, so it greys with "Not supported by FilmCraft's encoders yet". |
| HEVC | Only with a hardware encoder; otherwise greyed. |
| GPU Rendering | Honoured by the pipeline, not exposed in Export mode. |
| Metadata fields | Written only for MP4/MOV; silently dropped for MXF and image sequences. |
| File Name/Location | No save dialog; a mistyped name reuses/overwrites the destination. |

[SRC] `crates/export/src/{format,settings,encoders,registry,pipeline,job}.rs`, `panels/export_mode/settings.rs`.

---

## I. Actual architectural problems, disconnects and regressions

These are reported, not fixed. Severity is the risk to the dubbing milestone; none of them requires rebuilding the editor.

| # | Severity | Problem | Evidence | Impact |
| --- | --- | --- | --- | --- |
| P1 | **High** | Edit inherits the FilmCraft `Editing` layout and then forces one more panel into the wrong group. | `dubforge.rs:608`, `app/window.rs:46-63` | Exactly the owner's complaint; 19 panels, dubbing inspector in a browser-sized tab group. Fixable with a layout, not a rebuild. |
| P2 | **High** | The header row doubles the navigation and is the only menuless-route-free path; it is drawn only on Edit. | `frame.rs:62-68` | Two visual languages on one page; Export unreachable from Script & Dub; menus unreachable on four pages. |
| P3 | **High** | "Reset to Saved Layout" no longer returns a built-in default, because every page switch overwrites the saved copy of the outgoing workspace (including `Editing`). | `dubforge.rs:557-566`, `panels/workspaces.rs::route` | Users cannot recover the stock editor layout through the UI; support burden; layout drift is invisible. |
| P4 | **High** | The dubbing timing feature is advertised by a panel but refused by the backend, and one of its buttons can never appear. | `capabilities.py`, `system_api.py:335-353`, `production.rs:937` | Any demo of "Smart Stretch" fails. The UI is honest (shows the reason), but the *presence* of the Timing & Fit toggle oversells. |
| P5 | **Medium** | `docs/dubforge/TEST-RESULTS.md` records the fit stage as natively passed although the routes have been stubs since `e240200` and `tools/timing.py` never existed here. | git history; `qa/fit` artifacts | Misleads planning and acceptance. |
| P6 | **Medium** | The four DubForge page workspaces are not in `WORKSPACES`, so no menu lists them and no check mark identifies the current layout. | `dock.rs::WORKSPACES/names` | Inconsistent workspace UX; a fifth page layout would join the same blind spot unless `WORKSPACES` is extended. |
| P7 | **Medium** | Export always uses the active sequence and shows no sequence identity. | `export_mode.rs:163,212` | A user can export the Source review by accident (raw lanes, no background bed) and never be told which sequence produced the file. |
| P8 | **Medium** | `studio.fcproj` changes are only persisted on explicit Save / project switch / quit prompt. Auto-Save does not save the current project by default. | `autosave.rs::AutoSavePrefs`, `project_switch.rs`, `clip_dialogs.rs::intercept_quit` | Losing a session loses take placements (the takes themselves survive on disk). |
| P9 | **Medium** | The `Libraries` tab in the default Edit layout is a placeholder. | `panels.rs:174` | A visible dead end in the most important workspace. |
| P10 | **Medium** | The Volume/speaker control only prints a hint; the bell duplicates Export; the Discord button left an empty block. | `header.rs` (delta) | Half the right cluster does nothing useful, which feeds the "clutter" impression. |
| P11 | **Low** | Closing the Timeline with an open sequence closes the sequence rather than hiding the panel. | `dock_ui.rs:364-376` | Surprising data action from a layout gesture. |
| P12 | **Low** | Speed ramps are editable but not rendered; `render_at_max_depth` is a dead setting; GPU rendering is not exposed. | inventory §G, §H.5 | Users can make changes that have no effect. |
| P13 | **Low** | Panel menu items show no visibility state. | `menus.rs:1243` | No feedback after arranging; contributes to confusion about what is open. |
| P14 | **Low** | The Dialogue panel's empty state says "Select a dialogue in the strip", but the Review Timeline panel is closed in the Edit layout. | `production.rs:856`, `dubforge.rs:609-611` | The instruction points at a panel the user cannot see. |

Regression check: nothing in the DubForge delta changes FilmCraft editing, export or project behaviour. The `exactAudioTime` flag is additive and validated; the three project fields are additive and defaulted. There is **no** regression found in the renderer, the mixer, the exporter or the project schema. [SRC]

---

## J. Minimal phased implementation plan (for approval — not executed)

Sequence matters: each phase is independently shippable and reversible. No phase touches project data, undo semantics, placement or export behaviour.

### Phase 0 — Lock the baseline (0.5 day, verification only)

1. Capture the stock `Editing` layout before any change (`workspaces.json` copy) so P3's drift can be measured.
2. Add a regression test that the Edit page's visible panel set is exactly the intended one (the existing `LayoutExt::visible_panels` makes this a three-line assertion).
3. Re-run `scripts/native_edit_proof.py` (both modes) so the take/export baselines are recorded *before* UI work.

**Exit**: a written baseline of panels per page, and a passing proof log stored under `qa/`.

### Phase 1 — Edit layout and a correct anchor (1–2 days)

- `dock.rs`: add `"Edit"` to the workspace roots (a 5-panel tree: Program; `Tabs[DubForge Dialogue, Properties, Effect Controls]`; `Tabs[Project, Review Timeline]`; Timeline; `AudioMeters`), and add it to `WORKSPACES` **or** explicitly accept that it is page-private like the other four (see K2).
- `dubforge.rs:608`: `app.set_workspace("Edit")` instead of `"Editing"`.
- `app/window.rs`: `PanelKind::DubDialogue => PanelKind::Properties` (mirroring the `TextToSpeech` arm).
- Update the empty-state copy to name the panel: "Select a dialogue in the Review Timeline or click a dubbed clip."

**Exit**: on entering Edit, exactly 5–6 panel groups are visible, the inspector sits in the right rail, the timeline keeps its full height, and every other panel is one Window-menu click away. Nothing is removed.

**Risk**: users with a saved `"Editing"` layout keep it for the other pages; no project or layout data is deleted. Reversible by reverting one line.

### Phase 2 — Navigation consolidation (2–3 days)

- Add "Export" to the DubForge page list rendered after Edit (the row already iterates `PAGES`; this is a separate trailing button that sets `Mode::Export` so the page model stays clean). While `Mode::Export`, the DubForge row keeps showing Edit and Export with Export selected.
- Keep Home/Import/Edit/Export mode tabs **in code** but stop drawing them (a `show_mode_tabs: bool` in `UiState`, default off for the DubForge product). The requirement is "hidden, not removed".
- Keep the document title and dirty marker by moving them into the DubForge row (the row already knows the project name).

**Exit**: one navigation row; Export is one click after Edit from every DubForge page; no command lost (all nine menus still reachable via Phase 3 or shortcuts).

### Phase 3 — Editing-menu overflow (2–3 days, the only medium-risk item)

- New `menus::overflow_control(app, ui)`: one compact "☰"/"More" button in the DubForge row that opens a popup containing the nine top-level menus as submenus, built from the same `menu_items` and `menu_level`. Popup closes on outside click and Escape.
- Draw it only when `app.ui.show_menu_bar` is false (macOS keeps the native menu) **or** always, as a shortcut to the same commands.
- Extend the parity test: every `MenuItem` path in `default_menu_items()` is reachable from the overflow tree; nothing is duplicated into a hidden-but-unreachable state.
- Each item keeps its existing automation id, so existing UI tests that click by id keep working.

**Exit**: with the header row hidden, every command has a visible route; the parity test proves it; no new command was added.

### Phase 4 — Workspace semantics (1 day, optional but recommended)

- Include the DubForge page layouts in `dock::names` (or add a "page layouts" section to the Window ▸ Workspaces submenu) so the current one can be checked, reset and saved.
- Make "Reset to Saved Layout" honest for built-ins: either keep a pristine copy of the shipped tree per built-in, or offer an explicit "Reset to FilmCraft Default".
- Update `show_panel`'s anchor table documentation.

**Exit**: no layout can become unreachable or unresettable; the Workspaces menu matches what pages actually use.

### Phase 5 — Truth in the dubbing panel (0.5 day)

- While `fit.available == false`, render Timing & Fit as an inline note rather than an expandable control (or keep the control but stop presenting it as a feature).
- Remove or disable the `fitted_url` branch until the backend emits fitted audio (a comment pointing at the deferred capability is enough).
- Correct `TEST-RESULTS.md`'s fit rows to say "legacy" explicitly.

**Exit**: no control in Edit implies a capability the backend refuses.

### Phase 6 — Deferred dubbing DSP (separate milestone, **not** this task)

Smart Stretch, Stretch, Lip-sync Fit and the mix policy are new engineering. They need their own milestone and owner decisions (§K). The Edit workspace audit is complete without them.

### Effort summary

| Phase | Size | Risk | Reversible |
| --- | --- | --- | --- |
| 0 Baseline | tiny | none | n/a |
| 1 Edit layout | ~30 lines | low | one line |
| 2 Navigation | ~60 lines | low | one flag |
| 3 Menu overflow | ~180 lines + test | medium | one condition |
| 4 Workspace semantics | ~80 lines | medium | yes |
| 5 Panel truthfulness | ~20 lines | none | yes |

---

## K. Owner approval questions

| # | Question | Recommended default |
| --- | --- | --- |
| K1 | Should the FilmCraft header row disappear entirely on Edit, or stay as a slim strip (title + workspace menu + appearance) with only Home/Import/Edit/Export hidden? | **Hide the mode tabs and Home; keep a single 38 px strip with the title, overflow menu, and workspace controls** — least risk of losing a control, and no second navigation row. |
| K2 | Should the new `Edit` layout be listed in Window ▸ Workspaces as a user-visible workspace (like `Editing`), or stay a page-private layout like Prepare/Casting/AI Visual/Script & Dub? | **List it.** The five dubbing pages are the primary navigation; making their layouts visible removes the W2/W3 inconsistency instead of adding a fifth invisible one. |
| K3 | Is the intended Edit panel set Program, DubForge Dialogue, Timeline, Review Timeline, Audio Meters (+ Project for media management)? | **Yes.** Everything else stays one Window-menu click away; nothing is deleted. |
| K4 | Should Export be a sixth page tab, or a trailing action button in the same row? | **Trailing action button** (page model stays five stages; Export is a destination, not a workflow stage). |
| K5 | Is the Take history / regenerate UI allowed to stay in the Edit inspector, or should Edit only expose "Listen, approve, use take"? | **Keep as is for now**; it is the same panel as Script & Dub and users need regeneration after a timing change. |
| K6 | Do you accept that Smart Stretch / Stretch / Lip-sync Fit are **not** in this milestone and that the panel will show the deferred reason until they are? | **Yes** — needs an explicit decision, because the current Timing & Fit toggle reads as a shipped feature. |
| K7 | Should the review sequence be hidden from the Timeline tabs on the Edit page (so only the Dubbed edit is visible), or kept visible for reference? | **Keep it visible but make the Edit page's active sequence always the Dubbed edit**; consider a read-only indicator. Hiding it entirely is a data-model change (a second sequence still exists and is opened by the other pages). |
| K8 | May the "Libraries" tab be removed from the Edit layout while it is a placeholder? | **Yes** — remove it from this layout only; the panel stays in the code and in the Window menu. |
| K9 | Should the Volume/bell/Search right-cluster controls be reorganised now, or only when the header row is finalised? | **With Phase 2**, since they live in the row being changed. |
| K10 | After Phase 1–3, may I add a screenshot to `docs/dubforge/screenshots/` and a pass entry in `TEST-RESULTS.md`, or do you want that only after implementation review? | **After implementation**, with a fresh capture from the running app. |

---

## Appendix A — Files read for this audit

| Area | Files |
| --- | --- |
| Shell and layout | `crates/ui-egui/src/{lib,app,app/frame,app/window,app/prefs,app/keys,header,menus,product,state,panels,dock,dock_ui,control}.rs` |
| Dubbing | `crates/ui-egui/src/dubforge.rs`, `dubforge/{sequence,production,project_switch,workflow_ui,casting,visual_ui,prepare}.rs` |
| Workspaces | `crates/ui-egui/src/panels/workspaces.rs`, `panels/keyboard.rs`, `panels/clip_dialogs.rs`, `panels/export_mode*` |
| Engine | `crates/engine/src/{lib,commands,autosave,project_tools,settings/prefs}.rs` |
| Project / format | `crates/project/src/lib.rs`, `crates/format/src/lib.rs` |
| Export / render | `crates/export/src/{format,settings,encoders,registry,pipeline,job,audio_out,presets}.rs` |
| Backend | `backend/forge/{capabilities,system_api,job_control}.py`, `backend/forge/tools/{tts,audio_qc,segment,smart_chunk,source_pauses}.py`, `backend/tests/test_contract_api.py` |
| Evidence | `scripts/native_edit_proof.py`, `scripts/smoke-native.py`, `qa/fit/**`, `qa/native-pipeline/**`, `docs/dubforge/{TEST-RESULTS,NATIVE-PIPELINE-VERIFICATION,NATIVE-COMPLETION-REPORT}.md` |
| Screenshots | `docs/dubforge/screenshots/{edit,edit-fit,edit-compact,home,script-dub,casting,prepare,ai-visual}.png` |
| Baseline diff | `git diff d739da5 HEAD -- <path>` for every file above |

## Appendix B — Research limits of this audit

| Limit | Consequence |
| --- | --- |
| Nothing was built or run. | Runtime behaviour (docking gestures, popup dismissal, drag-and-drop, export throughput) is described from code and from existing test evidence, never from a fresh session. |
| Screenshots predate this audit. | Visual claims (two-row appearance, panel sizes) rest on `docs/dubforge/screenshots/edit.png` and its companions, which were captured during earlier tasks at the same HEAD family. |
| The Libra TTS work was in flight. | `AGENTS.md`, `dock_ui.rs`, `dubforge.rs`, `casting/canvas.rs` were modified in the working tree by another agent; this audit was read-only against them and drew no conclusion from their uncommitted diff. |
| Legacy behaviour comes from reading the legacy tree. | Legacy "Smart Stretch" is described from its implementation and the earlier audits (§04, §07), not from running the legacy pipeline. |
| No automated test exercises docking after the DubForge changes. | The dock tests that exist (`open_near` fallback, saved-workspace round trip, float/close behaviour) are FilmCraft's; none asserts per-page layouts. That is why Phase 0 recommends adding one. |

---

*End of audit. No implementation, build, dependency install, project change, commit or push was performed. Awaiting owner approval before any code change.*

