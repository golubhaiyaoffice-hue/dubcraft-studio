# Upstream service isolation

DubForge Studio is built from the FilmCraft editor (`<repo>`, branch `studio`).
FilmCraft shipped with an update feed, a download/install path and a set of support links that belong
to ArtCraft. This build must be an independent product: it must not ask the FilmCraft services for
releases, must not offer or run the upstream installer, and must not send users to FilmCraft/ArtCraft
support pages as if they were DubForge's.

This document records what was disconnected, what was kept, and how to turn the kept machinery back
on against a DubForge-owned destination.

## 1. What the inherited build did

The `craft-update` crate (`storytold/craft-libs`, `crates/update`) drove an updater described by
`crates/ui-egui/src/lib.rs::UPDATE_APP`, which was `craft_update::suite::FILMCRAFT`:

| Behaviour | Address / file |
|---|---|
| Release check (startup and Help ▸ Check for Updates) | `https://api.github.com/repos/storytold/filmcraft/releases?per_page=30`, fallback `.../releases/latest` |
| HTTP user agent | `FilmCraft/Update` |
| Release page ("What's new", Download, Later prompt) | `https://github.com/storytold/filmcraft/releases/...` |
| App website / page in the update prompt | `https://getartcraft.com/apps/filmcraft` |
| Installer / self-update | GitHub release assets (`filmcraft-<ver>-...`), launched by the update helper |
| Saved offers and install records | per-user `FilmCraft` data/cache folders (`Pins`, outcome records) |
| Help ▸ ArtCraft Website / FilmCraft on getartcraft.com / FilmCraft on GitHub / Report an Issue | `getartcraft.com`, `github.com/storytold/filmcraft` |
| Help ▸ FilmCraft Help (F1) | `https://github.com/storytold/filmcraft/tree/main/docs` |
| Home screen and About dialog | ArtCraft wordmark files under `docs/brand/`, "Join us on Discord", `discord.gg/artcraft` |
| Settings ▸ Help | `github.com/storytold/filmcraft/blob/main/docs/project-files.md` |
| macOS app menu | "Join the ArtCraft Discord" item |
| Repository support files | `.github/ISSUE_TEMPLATE/config.yml` (ArtCraft Discord, upstream `SECURITY.md`), `feature_request.yml` (Discord), `SECURITY.md` (Discord as the security channel) |

## 2. What this build does now

### 2.1 Product identity and configuration

`crates/ui-egui/src/product.rs` is the single place that describes the product and every outside
service:

```rust
pub const PRODUCT: Product = Product {
    id: "dubforge-studio",
    name: "DubForge Studio",
    tagline: "Dubbing-first video editing, timing and delivery",
    developer: "DubForge",
    release_repo: None,      // no update source
    check_at_start: false,
    website: None, docs: None, issues: None, community: None,
};
```

No field contains a guessed or placeholder DubForge address. Until a real one exists, the features
that need it are off, not pointed somewhere else.

### 2.2 Updates: no request, no offer, no install

- `updates_ui::Runtime` now holds `Option<Updater>`. It is `None` unless
  `PRODUCT.updates_configured()` (a `release_repo` is set). With `None`:
  - `tick` never calls `check_at_start` / `check_now`, so no HTTP request is made at startup or from
    the menu;
  - `show` never calls `show_if`, so no startup prompt or check-result dialog is drawn;
  - no `Updater` is constructed, so `Pins`/outcome records left by an upstream FilmCraft build are
    never read and a stale upstream offer cannot resurface;
  - `exiting` never calls `start_pending_update`, so nothing is installed or launched on quit.
- `set_startup_update_check(true)` (still called by `apps/filmcraft/src/main.rs`) is gated by
  `PRODUCT.update_check_at_start()`, so it stays off while no source is configured.
- `UPDATE_APP` is now a DubForge descriptor with `repo = ""`, `id = "dubforge-studio"`,
  `name = "DubForge Studio"`, `developer = "DubForge"` and the new placeholder icon. The dialog and
  version-compare code (`craft_update::{StartupPrompt, CheckResultDialog}`) is untouched and still
  compiled, ready for a configured source.
- Help ▸ Check for Updates is hidden while unconfigured (`Product::command_available`). If it is
  invoked anyway (control channel, shortcut), `check` returns `{"available": false}` and shows
  "Update checks are off: this build has no update source configured." — no request is queued.
- About ▸ About states the same: "Update checks are off: this build has no update source
  configured."

### 2.3 Support and community links: hidden, not dead

`crates/ui-egui/src/links.rs::ALL` is an empty table. The Help menu builds only commands whose
destination exists (`menus::menu_items_for` filters through `Product::command_available`), so the
ArtCraft website, getartcraft app page, GitHub repository, issue tracker and FilmCraft Help items are
absent. The Home screen's "Community" row, the About dialog's link buttons, the macOS app-menu
Discord item and Settings ▸ Help's upstream docs link are gone; Settings ▸ Help now points at the
local `docs/project-files.md` in the source tree. F1 (Help) reports that no help site is configured
instead of opening the FilmCraft docs.

Adding a link later is one table row plus filling the matching `PRODUCT` field; `menu_hint` and the
link tests pick it up automatically.

### 2.4 Branding and provenance

- `docs/brand/` (the ArtCraft wordmark/mark files and their restrictive licence) is removed from this
  tree, as the upstream attribution requires of forks.
- `crates/ui-egui/src/brand.rs` (which embedded those files) is removed; the Home and About screens no
  longer draw the ArtCraft wordmark.
- The running app no longer uses the FilmCraft owl as its identity: the window/taskbar icon and the
  Windows `VERSIONINFO` icon are `assets/app-icon/dubforge-placeholder.png` / `.ico`, a neutral
  placeholder tile generated by `packaging/dubforge-icon.py` (standard library only, no third-party
  artwork). Replace both once DubForge has an icon of its own.
- `build.rs` writes `ProductName = DubForge Studio`, `FileDescription = DubForge Studio dubbing and
  video editor` and a copyright line that credits FilmCraft and its MIT OR Apache-2.0 licence.
- The binary is still `filmcraft.exe` and the crate names are unchanged: the task deliberately avoids
  a repository-wide rename. `.fcproj` files, the engine, the Python backend and existing settings are
  untouched, and the per-user data folder name (`DubForge FilmCraft Studio` on Windows) is unchanged,
  so no migration or reset is needed.
- `NOTICE` and `ATTRIBUTION.md` now state the provenance: built from FilmCraft under MIT OR
  Apache-2.0, not made/endorsed/affiliated with ArtCraft, ArtCraft marks not included, placeholder
  icon credited.
- `.github/ISSUE_TEMPLATE/*` and `SECURITY.md` no longer route reports to the ArtCraft Discord or the
  upstream security policy.
- `[workspace.package] repository` was removed rather than left pointing at the upstream repository.

### 2.5 Deliberately kept

- The whole editing engine, timeline, monitors, playback, waveform, codecs, render/export, save and
  reopen, undo, and the Python backend/model registry.
- Legitimate network use: model downloads (e.g. UVR separation model data), local model runtimes
  (`127.0.0.1` Fish server, AI Visual server), and third-party credits links (model authors on
  GitHub). Outbound HTTP is not blocked wholesale.
- The `craft-update` dependency and its dialog/version-compare code, as reusable infrastructure.

## 3. Turning updates on later

1. Publish DubForge Studio releases in a GitHub repository DubForge owns.
2. Set `PRODUCT.release_repo = Some("owner/repo")` in `crates/ui-egui/src/product.rs` and
   `check_at_start = true` if the start check should run.
3. Keep `craft_update`'s safety rules: assets are only downloaded from that repository; on Windows
   self-update only runs for a signed executable or an explicitly opted-in dev copy. Configure a real
   signing identity before relying on self-update.
4. Optionally set `website`, `docs`, `issues` and `community` and add matching rows to `links::ALL`;
   every item appears only when its destination is set.
5. Set the placeholder icon files to DubForge's own artwork and update `ATTRIBUTION.md`.

## 4. Verification performed

- `cargo check --offline -p filmcraft-ui-egui --lib` — clean.
- `cargo test --offline -p filmcraft-ui-egui --lib` — 359 passed, 0 failed, 1 ignored.
  New tests assert: no release source is configured; the start check stays off even when the desktop
  app asks for it; `check` queues nothing and opens no window; the updater descriptor's repository is
  empty; `links::ALL` is empty and every removed command is unavailable; configuring a source turns
  the check and its menu item back on.
- `cargo build --offline -p filmcraft` — succeeded.
- Runtime probe (`--control`, disposable prefs under `target/qa/refinement/prefs`): the app opened on
  Home; `ui.menu.list` returned only `help.revealLogFiles`,
  `help.systemCompatibilityReport` and `app.about` as Help items — no website/repository/issue/Help/
  Check for Updates entries; `ui.menu.invoke app.checkForUpdates` returned
  `{"available": false, "reason": "no update source is configured for this build"}` without opening a
  window; `help.github` is an unknown command. The app was left running on Home with no jobs.
- `cargo xtask assets` reports the two new icons as covered (sidecars and `ATTRIBUTION.md` rows) and
  no complaint about `docs/brand`; it still lists the pre-existing, unlisted
  `docs/dubforge/screenshots/*.png` from earlier work.
- `.github` YAML templates were rewritten by hand; no YAML linter was run here.

Not verified: a packaged Windows installer, macOS/Linux builds and `.desktop`/Flatpak identities
(`APP_ID` remains `ai.storyteller.filmcraft` in `main.rs` and `packaging/linux/`), and parity of the
translated UI strings that changed (new strings fall back to English until the catalogs are
updated). No Premiere/Premiere-style export was re-tested for this change; the editing and export
code was not touched.
