---
type: object
scope: studio
title: Studio shell
cites: [crates/ui-egui/src/dubforge.rs, crates/ui-egui/src/dubforge/project_switch.rs, crates/ui-egui/src/dubforge/service.rs]
updated: 2026-12-07
summary: App owner state, pages, workspaces, project open/switch, backend client.
status_verified: 2026-12-07
---

# Studio shell

## Is

The root of the dubbing studio: `FilmcraftApp.studio` state in
[dubforge.rs:29](../../../crates/ui-egui/src/dubforge.rs#L29) (`PAGES`), navigation, workspace
switching, project open/switch, and the HTTP client to the Python service. ~3 000 lines in
`dubforge.rs` plus `project_switch.rs` (11 KB) and `service.rs` (9 KB).

Every screen is a module declared in [dubforge.rs:1](../../../crates/ui-egui/src/dubforge.rs#L1);
adding a page means adding a module **and** a `PAGES` entry **and** an automation id.

## If you are changing…

| Symptom / task | Start |
| --- | --- |
| A page does not open, or opens in the wrong layout | `switch`/`switch_to` [dubforge.rs:612](../../../crates/ui-egui/src/dubforge.rs#L612); workspace name at :725 |
| A new page or a renamed page label | `PAGES` :29, nav registration :991 (`studio.{page}`), then the page module card |
| Project picker, recent projects, project menu | :1250 project rows, :2135 project menu |
| Project load / slug switch / event poller | [project_switch.rs](../../../crates/ui-egui/src/dubforge/project_switch.rs) |
| Backend calls, retries, ready-state | [service.rs](../../../crates/ui-egui/src/dubforge/service.rs) |
| Home screen, models panel entry points | :1303 models entries, :1333 models actions |

## If you change this…

| You touch | Also move |
| --- | --- |
| `PAGES` or a page label | every `switch(app, "<Page>")` call site, automation ids `studio.<Page>`, QA harnesses in `target/qa/*.py` |
| `switch_to` | `edit_foundation` review/edit sync, `sequence::working_edit` consumers |
| `Studio` state fields | `project_switch.rs` reset paths, event poller in `dubforge.rs` (:836-860), all page modules reading `app.studio.*` |
| `service.rs` request shapes | the matching route in `backend/forge/*_api.py`; `docs/context/07_testing` notes the OpenAPI snapshot gate |

## Persisted shape

- `app.studio.page` is one of `PAGES` plus Home/Export overlays; Edit is special (`Mode::Export`
  guard at :677).
- Project identity is the **slug**; every backend path and every `dubbed_edit` record keys on it.

## Notes

- Navigation is by `switch()` for every page now ([dubforge.rs:992](../../../crates/ui-egui/src/dubforge.rs#L992)
  `app.auto.add(&format!("studio.{page}"), …)` then `switch(app, page)`). Older handoffs claiming the
  native workspace selector bypasses `switch` are stale — see
  [docs/context/08_history](../../../docs/context/08_history/CONTEXT.md).
- The event poller is where review-lane sync happens now
  ([dubforge.rs:852](../../../crates/ui-egui/src/dubforge.rs#L852),
  `sequence::sync_raw_review(&mut app.session, &u.slug, take_rows)`); `take_rows` is `&[]` when the
  workflow is not ready. That is open question Q2 in [05_bugs](../../../docs/context/05_bugs/CONTEXT.md).

## Surfaces

Native UI (owner, QA harnesses via `studio.*` automation ids), service client in `service.rs`. No on-disk format of its own — the project file belongs to `crates/project`.

## See

[dubforge.rs](../../../crates/ui-egui/src/dubforge.rs) (`PAGES` :29, `switch` :612, `switch_to` :654, overlay dispatch :1265). Requirement IDs: `WF-01…07`, `UX-01…04`.

## If you change this — does not hit

`dubforge/mixing_plan.rs`, `smart_fit.rs` (pure logic over recorded segments/takes), the Python service, or `.fcproj` schema.
