//! Software updates, background check at startup, and startup prompt modal.
//!
//! The updater machinery is kept whole, but it only runs when [`crate::product::PRODUCT`] names a
//! DubForge release repository. This build names none, so the updater is never constructed: no
//! request is made at start or on request, no cached upstream offer is read, and nothing is
//! downloaded, installed or launched.

use serde_json::Value;

use crate::FilmcraftApp;

#[cfg(not(target_arch = "wasm32"))]
use craft_update::updater::{Action, Status, Updater};
#[cfg(not(target_arch = "wasm32"))]
use craft_update::{CheckResultDialog, CheckResultResponse};

pub(crate) struct Runtime {
    /// `None` when no release source is configured: the updater is not built at all.
    #[cfg(not(target_arch = "wasm32"))]
    updater: Option<Updater>,
    /// The desktop app turns the check at start on; tests and the web build leave it off.
    #[cfg(not(target_arch = "wasm32"))]
    startup_check: bool,
    #[cfg(not(target_arch = "wasm32"))]
    check_requested: bool,
    /// The context of the last frame, to wake the UI when a check is queued from a menu callback.
    #[cfg(not(target_arch = "wasm32"))]
    repaint: Option<egui::Context>,
    pub(crate) manual_window_open: bool,
}

impl Default for Runtime {
    fn default() -> Self {
        Self {
            #[cfg(not(target_arch = "wasm32"))]
            updater: crate::product::PRODUCT
                .updates_configured()
                .then(|| Updater::new(&crate::UPDATE_APP, env!("CARGO_PKG_VERSION"))),
            #[cfg(not(target_arch = "wasm32"))]
            startup_check: false,
            #[cfg(not(target_arch = "wasm32"))]
            check_requested: false,
            #[cfg(not(target_arch = "wasm32"))]
            repaint: None,
            manual_window_open: false,
        }
    }
}

impl FilmcraftApp {
    /// Whether the app asks for a newer release when it starts (off until the desktop app turns
    /// it on, and off whatever the caller asks unless [`crate::product::PRODUCT`] configures a
    /// release source and the start check).
    #[cfg(not(target_arch = "wasm32"))]
    pub fn set_startup_update_check(&mut self, on: bool) {
        self.updates_rt.startup_check = on && crate::product::PRODUCT.update_check_at_start();
    }
}

pub(crate) fn check(app: &mut FilmcraftApp) -> Result<Value, String> {
    #[cfg(not(target_arch = "wasm32"))]
    {
        if app.updates_rt.updater.is_none() {
            return Ok(serde_json::json!({
                "available": false,
                "reason": "no update source is configured for this build",
            }));
        }
        app.updates_rt.check_requested = true;
        app.updates_rt.manual_window_open = true;
        if let Some(ctx) = &app.updates_rt.repaint {
            ctx.request_repaint();
        }
        Ok(serde_json::json!({"available": true}))
    }
    #[cfg(target_arch = "wasm32")]
    {
        app.updates_rt.manual_window_open = true;
        Ok(Value::Null)
    }
}

pub(crate) fn tick(app: &mut FilmcraftApp, ctx: &egui::Context) {
    #[cfg(not(target_arch = "wasm32"))]
    {
        let rt = &mut app.updates_rt;
        rt.repaint = Some(ctx.clone());
        let startup = rt.startup_check;
        let requested = std::mem::take(&mut rt.check_requested);
        let Some(updater) = rt.updater.as_mut() else {
            rt.startup_check = false;
            return;
        };
        if requested {
            updater.check_now(ctx);
        } else if startup {
            updater.check_at_start(ctx);
        }
        updater.tick(ctx);
    }
    #[cfg(target_arch = "wasm32")]
    let _ = (app, ctx);
}

pub(crate) fn show(app: &mut FilmcraftApp, ctx: &egui::Context) {
    #[cfg(not(target_arch = "wasm32"))]
    {
        if app.updates_rt.updater.is_none() {
            app.updates_rt.manual_window_open = false;
            app.updates_rt.check_requested = false;
            return;
        }
        // The restart helper is scheduled before the app closes, so no update starts over unsaved work.
        let clean = !app.session.is_dirty();
        let action = {
            let rt = &mut app.updates_rt;
            let Some(updater) = rt.updater.as_mut() else { return };
            updater.show_if(ctx, clean)
        };
        match action {
            Action::OpenUrl(url) => crate::links::open(app, ctx, &url),
            Action::Close => ctx.send_viewport_cmd(egui::ViewportCommand::Close),
            Action::None => {}
        }
        let rt = &mut app.updates_rt;
        let Some(updater) = rt.updater.as_mut() else { return };
        rt.manual_window_open = result_window_open(rt.manual_window_open, updater.status(), rt.check_requested);
        if rt.manual_window_open {
            let dialog = CheckResultDialog::new(&crate::UPDATE_APP, env!("CARGO_PKG_VERSION"));
            match dialog.show(ctx, updater.status()) {
                CheckResultResponse::Close => {
                    rt.manual_window_open = false;
                    updater.dismiss_status();
                }
                CheckResultResponse::CheckAgain => rt.check_requested = true,
                // The next frame's `show_if` asks the window to close once nothing is unsaved.
                CheckResultResponse::RestartToUpdate => {
                    updater.restart_to_update();
                    ctx.request_repaint();
                }
                CheckResultResponse::None => {}
            }
        }
    }

    #[cfg(target_arch = "wasm32")]
    if app.updates_rt.manual_window_open {
        let mut open = true;
        egui::Window::new(crate::i18n::t("DubCraft Studio Updates"))
            .open(&mut open)
            .collapsible(false)
            .resizable(false)
            .pivot(egui::Align2::CENTER_CENTER)
            .default_pos(ctx.content_rect().center())
            .show(ctx, |ui| {
                ui.label(crate::i18n::t("Update check is not supported in the web browser."));
                ui.add_space(8.0);
                if ui.button(crate::i18n::t("OK")).clicked() {
                    app.updates_rt.manual_window_open = false;
                }
            });
        if !open {
            app.updates_rt.manual_window_open = false;
        }
    }
}

/// Whether the check result dialog shows this frame. It answers Help ▸ Check for Updates until the
/// requested check ends, and it shows whenever the status is not idle: at the first start after an
/// update, the check at start leaves `Updated` or `InstallFailed`. A check that finds a release
/// leaves the status idle and the startup prompt takes over, so the dialog closes then.
#[cfg(not(target_arch = "wasm32"))]
fn result_window_open(open: bool, status: &Status, check_requested: bool) -> bool {
    !matches!(status, Status::Idle) || (open && check_requested)
}

/// Starts an update that waits for the app to exit. Called from `on_exit`; dropping the updater
/// does the same, and later calls do nothing.
pub(crate) fn exiting(app: &mut FilmcraftApp) {
    #[cfg(not(target_arch = "wasm32"))]
    if let Some(updater) = app.updates_rt.updater.as_mut() {
        updater.start_pending_update();
    }
    #[cfg(target_arch = "wasm32")]
    let _ = app;
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_runtime_is_idle() {
        let rt = Runtime::default();
        assert!(!rt.manual_window_open);
        #[cfg(not(target_arch = "wasm32"))]
        {
            assert!(!rt.startup_check);
            assert!(rt.updater.is_none(), "no release source is configured, so the updater is not built");
        }
    }

    /// Even if the desktop app asks for the start check, an unconfigured build keeps it off.
    #[test]
    #[cfg(not(target_arch = "wasm32"))]
    fn start_check_needs_a_configured_release_source() {
        let mut app = FilmcraftApp::new(filmcraft_engine::Session::default());
        app.set_startup_update_check(true);
        assert!(!app.updates_rt.startup_check);
        assert!(!crate::product::PRODUCT.updates_configured());
    }

    /// Requesting a check without a release source queues nothing and opens no window.
    #[test]
    #[cfg(not(target_arch = "wasm32"))]
    fn check_is_refused_without_a_release_source() {
        let mut app = FilmcraftApp::new(filmcraft_engine::Session::default());
        let result = check(&mut app).unwrap();
        assert_eq!(result["available"], serde_json::Value::Bool(false));
        assert!(!app.updates_rt.check_requested);
        assert!(!app.updates_rt.manual_window_open);
    }

    #[test]
    #[cfg(not(target_arch = "wasm32"))]
    fn startup_prompt_shows_and_closes() {
        let mut app = FilmcraftApp::new(filmcraft_engine::Session::default());
        // A test builds the updater by hand to exercise the kept dialog code.
        app.updates_rt.updater = Some(Updater::new(&crate::UPDATE_APP, env!("CARGO_PKG_VERSION")));
        let ctx = egui::Context::default();
        let release = craft_update::Release {
            tag: "v99.0.0".into(),
            version: craft_update::parse_version("99.0.0"),
            name: "DubCraft Studio 99.0.0".into(),
            html_url: "https://example.invalid/dubforge-studio/releases/tag/v99.0.0".into(),
            ..Default::default()
        };
        if let Some(updater) = app.updates_rt.updater.as_mut() {
            updater.offer(release);
        }

        let mut output = ctx.run_ui(egui::RawInput::default(), |ui| {
            show(&mut app, ui.ctx());
        });
        output.textures_delta.clear();
        assert!(app.updates_rt.updater.as_ref().is_some_and(Updater::prompt_open));
    }

    #[test]
    #[cfg(not(target_arch = "wasm32"))]
    fn result_window_shows_every_status_but_idle() {
        let shown = [
            Status::Checking,
            Status::UpToDate,
            Status::Failed("offline".into()),
            Status::Installing,
            Status::Ready,
            Status::Managed,
            Status::Updated("1.2.3".into()),
            Status::InstallFailed("access denied".into()),
        ];
        for status in &shown {
            assert!(result_window_open(false, status, false), "{status:?} opens the dialog without a requested check");
        }
        assert!(!result_window_open(false, &Status::Idle, false));
        assert!(!result_window_open(true, &Status::Idle, false), "a check that found a release closes it");
        assert!(result_window_open(true, &Status::Idle, true), "a queued check keeps it open");
        assert!(!result_window_open(false, &Status::Idle, true), "a queued check does not open it");
    }
}
