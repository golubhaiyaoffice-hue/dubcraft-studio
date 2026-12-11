//! The header strip (Premiere 26 layout, 38 pt): Home and Import / Edit / Export on the left, the
//! document title centred, the workspace name and quick actions on the right. On macOS the menus
//! live in the native menu bar (set up by the app); elsewhere a compact in-window menu bar follows
//! the mode tabs.
//!
//! DubForge draws a single navigation row instead (`crate::dubforge::navigation`) and borrows the
//! live pieces from here: [`menu_strip`], [`document_title`] and [`right_cluster`]. The strip below
//! stays compiled for hosts that still use it.

use egui::{Color32, Rect, Sense, Stroke, pos2, vec2};

use crate::FilmcraftApp;
use crate::icons::{self, Icon};
use crate::state::Mode;
use crate::theme::Tokens;

/// Height of the header bar. With `integrated_titlebar` it sits in the macOS title-bar strip.
pub const HEIGHT: f32 = 38.0;

/// Draws the header bar in `rect` and handles its clicks: Home, the mode tabs, the workspace name
/// and its menu (the workspaces, then Reset to Saved Layout, Save Changes to this Workspace, Save as
/// New Workspace… and Edit Workspaces…) and the quick actions.
pub fn show(app: &mut FilmcraftApp, ui: &mut egui::Ui, rect: Rect) {
    let t = app.tokens;
    let p = ui.painter().clone();
    p.rect_filled(rect, 0.0, t.header_bg);
    p.line_segment([rect.left_bottom(), rect.right_bottom()], Stroke::new(1.0, Color32::BLACK));
    let drag = ui.interact(rect, egui::Id::unique("header-drag"), Sense::click_and_drag());
    if drag.drag_started_by(egui::PointerButton::Primary) {
        ui.ctx().send_viewport_cmd(egui::ViewportCommand::StartDrag);
    }
    if drag.double_clicked() {
        let max = ui.ctx().input(|i| i.viewport().maximized.unwrap_or(false));
        ui.ctx().send_viewport_cmd(egui::ViewportCommand::Maximized(!max));
    }
    let mut x = rect.min.x + if app.integrated_titlebar { 104.0 } else { 14.0 };
    // Home
    let home = Rect::from_center_size(pos2(x + 10.0, rect.center().y), vec2(26.0, 26.0));
    let hresp = ui.interact(home, egui::Id::unique("hdr-home"), Sense::click()).on_hover_text(tl!("Home"));
    app.auto.add("header.home", home, "Home");
    if hresp.hovered() {
        p.rect_filled(home, 4.0, t.hover);
    }
    icons::paint(&p, home.shrink(5.0), Icon::Home, if hresp.hovered() { t.text } else { t.text_dim });
    if hresp.clicked() {
        app.studio.home = true;
    }
    x = home.max.x + 16.0;
    // Mode tabs (14 pt; active = primary text with a 2 pt underline under the label)
    for (m, label, shown) in [(Mode::Import, "Import", tl!("Import")), (Mode::Edit, "Edit", tl!("Edit")), (Mode::Export, "Export", tl!("Export"))] {
        let active = app.ui.mode == m;
        let galley = p.layout_no_wrap(shown.to_string(), Tokens::ui(14.0), if active { t.tab_text_active } else { t.tab_text });
        let r = Rect::from_min_size(pos2(x - 6.0, rect.min.y + 6.0), vec2(galley.size().x + 12.0, rect.height() - 12.0));
        let resp = ui.interact(r, egui::Id::unique(("mode", label)), Sense::click());
        app.auto.add(&format!("header.mode.{}", label.to_ascii_lowercase()), r, label);
        let col = if active || resp.hovered() { t.tab_text_active } else { t.tab_text };
        let gw = galley.size().x;
        p.galley_with_override_text_color(pos2(x, rect.center().y - galley.size().y / 2.0), galley, col);
        if active {
            p.line_segment([pos2(x, rect.min.y + 29.0), pos2(x + gw, rect.min.y + 29.0)], Stroke::new(2.0, t.tab_text_active));
        }
        if resp.clicked() {
            app.studio.home = false;
            app.ui.mode = m;
        }
        x += gw + 24.0;
    }
    let mut left_end = x;
    // In-window menus when there is no native menu bar.
    if app.ui.show_menu_bar {
        left_end = menu_strip(app, ui, Rect::from_min_max(pos2(x + 6.0, rect.min.y + 7.0), pos2(x + 520.0, rect.max.y - 7.0))).max.x;
    }
    let name = right_cluster(app, ui, rect, 0.);
    document_title(app, ui, rect, left_end, name.min.x);
}

/// Draws the in-window menu titles (File…Help) inside `rect` and returns the rect they used.
pub fn menu_strip(app: &mut FilmcraftApp, ui: &mut egui::Ui, rect: Rect) -> Rect {
    let mut mu = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(egui::Layout::left_to_right(egui::Align::Center)));
    menu_visuals(app, &mut mu);
    crate::menus::menu_bar(app, &mut mu);
    mu.min_rect()
}

/// Reveals the editing menus in the caller's row, reserving only the currently visible width.
///
/// [`egui::MenuBar`] takes the full width it is offered (it keeps a menu open while the pointer
/// travels), so the titles are measured first and exactly that much width is offered.
pub fn inline_menus(app: &mut FilmcraftApp, ui: &mut egui::Ui, toggle: &egui::Response) -> Rect {
    let font = egui::TextStyle::Button.resolve(ui.style());
    let padding = ui.spacing().button_padding.x;
    let gap = ui.spacing().item_spacing.x;
    let width = crate::menus::MENUS.iter().map(|top| {
        let label = app.ui.language.tr(top).to_string();
        ui.painter().layout_no_wrap(label, font.clone(), app.tokens.text).size().x + padding * 2.0 + gap
    }).sum::<f32>();
    let row = ui.max_rect();
    let start = ui.cursor().min.x;
    let available = (row.right() - start).max(0.0);
    let bounds = Rect::from_min_max(pos2(start, row.top()), pos2(start + width.min(available), row.bottom()));
    let ctx = ui.ctx().clone();
    let (escape, click) = ui.input(|i| (i.key_pressed(egui::Key::Escape), i.pointer.interact_pos().filter(|_| i.pointer.any_click())));
    let outside = click.is_some_and(|pos| {
        !bounds.contains(pos) && !toggle.rect.contains(pos)
            && !(egui::Popup::is_any_open(&ctx) && ctx.layer_id_at(pos).is_some_and(|layer| layer.order == egui::Order::Foreground))
    });
    if toggle.clicked() {
        app.studio.menu_open = !app.studio.menu_open;
    } else if escape || outside {
        app.studio.menu_open = false;
    }
    if !app.studio.menu_open && (toggle.clicked() || escape) {
        egui::Popup::close_all(&ctx);
    }
    let progress = ctx.animate_bool_with_time(egui::Id::unique("studio-inline-menus"), app.studio.menu_open, ui.style().animation_time);
    let visible = bounds.width() * progress;
    let reveal = Rect::from_min_size(bounds.min, vec2(visible, bounds.height()));
    if visible > 0.0 {
        let mut mu = ui.new_child(egui::UiBuilder::new().id_salt("studio-inline-menu-row").max_rect(bounds).layout(egui::Layout::left_to_right(egui::Align::Center)));
        mu.set_clip_rect(ui.clip_rect().intersect(reveal));
        if !app.studio.menu_open {
            mu.disable();
        }
        mu.style_mut().visuals.widgets.inactive.weak_bg_fill = Color32::TRANSPARENT;
        mu.style_mut().visuals.widgets.inactive.bg_stroke = Stroke::NONE;
        if width > available {
            egui::ScrollArea::horizontal().scroll_bar_visibility(egui::scroll_area::ScrollBarVisibility::AlwaysHidden).show(&mut mu, |ui| {
                ui.set_min_width(width);
                crate::menus::inline_menu_bar(app, ui);
            });
        } else {
            crate::menus::inline_menu_bar(app, &mut mu);
        }
        ui.add_space(visible);
    }
    reveal
}

/// Flat, dimmed titles: the bar draws no widget backgrounds until a menu opens.
fn menu_visuals(app: &FilmcraftApp, ui: &mut egui::Ui) {
    let t = app.tokens;
    ui.style_mut().visuals.widgets.inactive.weak_bg_fill = Color32::TRANSPARENT;
    ui.style_mut().visuals.widgets.inactive.bg_stroke = Stroke::NONE;
    ui.style_mut().visuals.override_text_color = Some(t.text_dim);
}

/// The document title with its dirty marker, centred in the gap `left..right`. Hidden when the gap
/// is too narrow for a readable title (narrow windows, localized menus wider than English).
pub fn document_title(app: &mut FilmcraftApp, ui: &mut egui::Ui, rect: Rect, left: f32, right: f32) {
    let t = app.tokens;
    let p = ui.painter().clone();
    let title = if app.session.is_dirty() { tlf!("{name} - Edited", name = app.session.project.name) } else { app.session.project.name.clone() };
    // Localized menus and user titles can be wider than English. Use the actual gap.
    let left = left + 12.0;
    let right = right - 12.0;
    if right > left + 40.0 {
        let mut job = egui::text::LayoutJob::simple_singleline(title, Tokens::ui(14.0), t.tab_text_active);
        job.wrap.max_width = right - left;
        job.wrap.max_rows = 1;
        let galley = p.layout_job(job);
        let half = galley.size().x / 2.0;
        let center = if rect.center().x - half >= left && rect.center().x + half <= right { rect.center().x } else { (left + right) / 2.0 };
        p.with_clip_rect(Rect::from_min_max(pos2(left, rect.min.y), pos2(right, rect.max.y))).galley(
            pos2(center - half, rect.center().y - galley.size().y / 2.0),
            galley,
            t.tab_text_active,
        );
    }
}

/// The right-hand cluster: full screen, volume, search, progress, quick export, appearance mode,
/// the workspaces menu and the uppercase workspace name. Right-aligned inside `rect`; returns the
/// workspace-name rect so a caller can centre the document title against it.
pub fn right_cluster(app: &mut FilmcraftApp, ui: &mut egui::Ui, rect: Rect, monitor_width: f32) -> Rect {
    let t = app.tokens;
    let p = ui.painter().clone();
    let pitch: f32 = if rect.width() >= monitor_width + 320. { 38. } else { ((rect.width() - monitor_width - 8.) / 7.).clamp(16., 24.) };
    let inset = if pitch == 38. { 14. } else { 2. };
    let hit = pitch.min(28.);
    let mut rx = rect.max.x - inset;
    let mut btn = |ui: &mut egui::Ui, icon: Icon, id: &str, tip: &str, app: &mut FilmcraftApp| -> egui::Response {
        if id == "appearance" && monitor_width > 0. {
            let monitor = Rect::from_center_size(pos2(rx - monitor_width * 0.5, rect.center().y), vec2(monitor_width, 26.));
            crate::dubforge::resources::show(app, ui, monitor);
            rx -= monitor_width + 6.;
        }
        let r = Rect::from_center_size(pos2(rx - hit * 0.5, rect.center().y), vec2(hit, 28.));
        rx -= pitch;
        let resp = ui.interact(r, egui::Id::unique(("hdr", id)), Sense::click()).on_hover_text(tip);
        app.auto.add(&format!("header.{id}"), r, tip);
        if resp.hovered() {
            ui.painter().rect_filled(r, 4.0, t.hover);
        }
        icons::paint(ui.painter(), r.shrink(4.0), icon, if resp.hovered() { t.text } else { t.text_dim });
        resp
    };
    if btn(ui, Icon::Fullscreen, "fullscreen", tl!("Full screen"), app).clicked() {
        let fs = ui.ctx().input(|i| i.viewport().fullscreen.unwrap_or(false));
        ui.ctx().send_viewport_cmd(egui::ViewportCommand::Fullscreen(!fs));
    }
    if btn(ui, Icon::Speaker, "volume", tl!("Volume"), app).clicked() {
        app.ui.status = tl!("Master volume: use the Audio Track Mixer").into();
    }
    if btn(ui, Icon::Search, "search", tl!("Search"), app).clicked() {
        app.show_panel(crate::dock::PanelKind::Effects);
    }
    if btn(ui, Icon::Bell, "notifications", tl!("Progress"), app).clicked() {
        app.ui.mode = Mode::Export;
    }
    // Quick Export: a popup with File Name & Location, a preset list and Export (Premiere 26)
    let qx = rect.max.x - inset - 4.0 * pitch; // the fifth button from the right
    if btn(ui, Icon::Export, "quickExport", tl!("Quick Export"), app).clicked() {
        app.ui.export.quick_open = !app.ui.export.quick_open;
        ui.ctx().data_mut(|d| d.insert_temp(egui::Id::unique("quick-export-toggled"), true));
    }
    crate::panels::export_mode::quick_export(app, ui.ctx(), pos2(qx - 340.0, rect.max.y + 4.0));
    // Appearance Mode: click for the next one (Auto, Light, Dark); the icon shows the current one.
    let (icon, mode) = match app.session.prefs.appearance.appearance_mode.as_str() {
        "auto" => (Icon::Monitor, tl!("Sync with system")),
        "light" => (Icon::Sun, tl!("Light")),
        _ => (Icon::Moon, tl!("Dark")),
    };
    let tip = format!("{}: {mode}", tl!("Appearance Mode"));
    let appearance = btn(ui, icon, "appearance", &tip, app);
    appearance.context_menu(|ui| crate::panels::settings::appearance_context_menu(app, ui));
    if appearance.clicked() {
        crate::panels::settings::cycle_appearance(app, ui.ctx());
    }
    let ws_resp = btn(ui, Icon::Workspaces, "workspaces", tl!("Workspaces"), app);
    // workspace name (caps)
    let ws = crate::i18n::to_uppercase(crate::i18n::t(&app.ui.workspace));
    let wg = p.layout_no_wrap(ws.clone(), Tokens::ui(11.0), t.text_dim);
    let label_width = wg.size().x + 8.;
    let (wr, name_clicked) = if rx - label_width >= rect.left() {
        let wr = Rect::from_min_size(pos2(rx - label_width, rect.center().y - 10.), vec2(label_width, 20.));
        let response = ui.interact(wr, egui::Id::unique("hdr-ws-name"), Sense::click());
        app.auto.add("header.workspaceName", wr, &ws);
        p.galley_with_override_text_color(pos2(wr.min.x + 4., rect.center().y - wg.size().y / 2.), wg, if response.hovered() { t.text } else { t.text_dim });
        (wr, response.clicked())
    } else {
        (ws_resp.rect, false)
    };
    let popup_id = egui::Id::unique("workspaces-popup");
    if ws_resp.clicked() || name_clicked {
        ui.ctx().data_mut(|d| d.insert_temp(popup_id, true));
    }
    let open = ui.ctx().data(|d| d.get_temp::<bool>(popup_id).unwrap_or(false));
    if open {
        let anchor = pos2(wr.min.x, rect.max.y + 4.0);
        let area = egui::Area::new(popup_id.with("area")).order(egui::Order::Foreground).fixed_pos(anchor).show(ui.ctx(), |ui| {
            egui::Frame::popup(ui.style()).show(ui, |ui| {
                ui.with_layout(egui::Layout::top_down_justified(egui::Align::Min), |ui| {
                    ui.set_min_width(220.0);
                    for w in crate::dock::names(&app.workspaces) {
                        let sel = app.ui.workspace == w;
                        if ui.selectable_label(sel, crate::i18n::t(&w)).clicked() {
                            app.set_workspace(&w);
                            ui.ctx().data_mut(|d| d.insert_temp(popup_id, false));
                        }
                    }
                    ui.separator();
                    // the actions of Window ▸ Workspaces, as in Premiere's workspace menu
                    let actions = [
                        ("reset", tl!("Reset to Saved Layout")),
                        ("saveChanges", tl!("Save Changes to this Workspace")),
                        ("saveAs", tl!("Save as New Workspace…")),
                        ("edit", tl!("Edit Workspaces…")),
                    ];
                    for (action, label) in actions {
                        let resp = ui.button(label);
                        app.auto.add(&format!("header.workspaces.{action}"), resp.rect, label);
                        if resp.clicked() {
                            ui.ctx().data_mut(|d| d.insert_temp(popup_id, false));
                            let ctx = ui.ctx().clone();
                            if let Err(e) = crate::menus::invoke(app, &ctx, &format!("window.workspace.{action}"), serde_json::json!({})) {
                                app.ui.status = e;
                            }
                        }
                    }
                });
            });
        });
        if area.response.clicked_elsewhere() && !(ws_resp.clicked() || name_clicked) {
            ui.ctx().data_mut(|d| d.insert_temp(popup_id, false));
        }
    }
    wr
}

#[cfg(test)]
mod tests {
    #[test]
    fn workspace_name_uppercasing_is_turkish_aware() {
        crate::i18n::set_current(crate::i18n::Language::Tr);
        assert_eq!(crate::i18n::to_uppercase("Birleştirme"), "BİRLEŞTİRME");
        assert_eq!(crate::i18n::to_uppercase("Altyazılar ve Grafikler"), "ALTYAZILAR VE GRAFİKLER");
        crate::i18n::set_current(crate::i18n::Language::En);
        assert_eq!(crate::i18n::to_uppercase("Birleştirme"), "BIRLEŞTIRME");
    }
}
