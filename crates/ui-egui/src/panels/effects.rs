//! Effects panel: searchable folder tree of presets, audio/video effects and transitions (from the
//! effect definitions). Drag onto a clip or edit point; double-click applies to the selection.
//!
//! Color Grading Presets: each preset row has a thumbnail (our Color Grading on the procedural preview
//! picture, `filmcraft_render::lumetri_presets`); double-click (or right-click ▸ Apply to Selected
//! Clips, `effects.presetMenu.apply`) applies it (`lumetri.applyPreset`), and dragging it onto a
//! Timeline clip applies it to that clip (rows and grid cells alike).
//! In a wide panel, selecting an expanded Color Grading Presets folder shows its presets as a
//! thumbnail grid to the right of the tree. Automation ids: `effects.lumetriPreset.<name>`,
//! `effects.presetGrid` (the grid area), `effects.presetGrid.<name>`.

use egui::{Align2, Color32, Rect, Sense, pos2, vec2};
use filmcraft_project::vtransition::COLOR_PRESETS_FOLDER_KEY;
use filmcraft_render::lumetri_presets::{self, LumetriPreset};
use serde_json::json;

use crate::FilmcraftApp;
use crate::icons::{self, Icon};
use crate::theme::Tokens;

pub fn show(app: &mut FilmcraftApp, ui: &mut egui::Ui, rect: Rect) {
    let t = app.tokens;
    let sr = Rect::from_min_size(rect.min + vec2(8.0, 6.0), vec2(rect.width() - 16.0, 22.0));
    let mut child = ui.new_child(egui::UiBuilder::new().max_rect(sr));
    let mut q = app.ui.effects_search.clone();
    crate::widgets::search_field(&mut child, &mut q, tl!("Search effects"), sr.width(), &t);
    app.ui.effects_search = q.clone();
    let body = Rect::from_min_max(pos2(rect.min.x, sr.max.y + 6.0), rect.max);
    let filter = q.trim();
    let color_presets: Vec<_> = lumetri_presets::presets().into_iter().filter(|p| crate::i18n::matches_query(p.name, filter)).collect();
    let split = body.width() >= 460.0 && gallery_folder(app, &color_presets).is_some();
    let grid_area = split.then(|| {
        let tree_width = (body.width() * 0.42).clamp(210.0, 300.0);
        Rect::from_min_max(pos2(body.min.x + tree_width, body.min.y), body.max)
    });
    let tree_area = match grid_area {
        Some(g) => Rect::from_min_max(body.min, pos2(g.min.x - 6.0, body.max.y)),
        None => body,
    };
    let mut bui = ui.new_child(egui::UiBuilder::new().max_rect(tree_area).id_salt("fx-body"));
    bui.set_clip_rect(tree_area.intersect(ui.clip_rect()));
    let defs = filmcraft_project::effect_defs();
    // folder tree: top-level categories in Premiere's order
    let tops = filmcraft_project::vtransition::EFFECT_TOP_FOLDERS;
    let mut apply: Option<String> = None;
    let mut lumetri_apply: Option<String> = None;
    let mut set_default: Option<String> = None;
    let mut preset_action: Option<(String, String)> = None;
    egui::ScrollArea::vertical().id_salt("fx-scroll").auto_shrink([false, false]).show(&mut bui, |ui| {
        ui.spacing_mut().item_spacing.y = 2.0;
        for &top in tops {
            if top == "Presets" {
                let was_open = !filter.is_empty() || folder_expanded(app, top);
                let any = app.session.presets.all().iter().any(|p| crate::i18n::matches_query(&p.name, filter));
                if any && presets_folder_row(app, ui, top, 0, filter, &mut preset_action) {
                    // Opening the bin detects files dropped into `<data dir>/Effect Presets`
                    // while the app was running. Unchanged files are skipped by the scan.
                    if !was_open {
                        match app.session.execute("presets.scan", json!({})) {
                            Ok(v) => {
                                let imported = v["imported"].as_u64().unwrap_or(0);
                                let removed = v["removed"].as_u64().unwrap_or(0);
                                if imported > 0 || removed > 0 {
                                    app.ui.status =
                                        tlf!("Preset library updated: {imported} loaded, {removed} removed", imported = imported, removed = removed);
                                } else if let Some(e) = v["errors"].as_array().and_then(|a| a.first()).and_then(|v| v.as_str()) {
                                    app.ui.status = e.to_string();
                                }
                            }
                            Err(e) => app.ui.status = e.to_string(),
                        }
                    }
                    let rows = ui.scope(|ui| crate::panels::presets::folder_rows(app, ui, filter));
                    if rows.response.contains_pointer() && ui.input(|i| i.pointer.primary_clicked()) {
                        app.ui.effects_folder = Some(top.to_string());
                    }
                    preset_action = rows.inner.or(preset_action.take());
                }
                continue;
            }
            if top == COLOR_PRESETS_FOLDER_KEY {
                if let Some(name) = lumetri_rows(app, ui, filter, &color_presets) {
                    lumetri_apply = Some(name);
                }
                continue;
            }
            let mut items: Vec<_> = defs.iter().filter(|d| d.category.first() == Some(&top)).filter(|d| matches_effect(d, filter)).collect();
            // Premiere lists effect folders and effects alphabetically (obsolete ones last)
            if top == "Video Effects" || top == "Legacy" {
                items.sort_by_key(|d| (d.category.get(1) == Some(&"Obsolete"), d.category.get(1).copied().unwrap_or(""), d.name.to_ascii_lowercase()));
            }
            if !filter.is_empty() && items.is_empty() {
                continue;
            }
            let (open, _) = folder_row(app, ui, top, 0, filter);
            if !open {
                continue;
            }
            // Sub-folders in definition order; loose items (no sub-folder, e.g. Audio Effects ▸
            // Balance / Mute / Volume) come last, outside any folder.
            let sub = |d: &filmcraft_project::EffectDef| d.category.get(1).copied().unwrap_or("");
            let mut subs: Vec<&str> = items.iter().map(|d| sub(d)).collect();
            subs.dedup();
            subs.sort_by_key(|s| s.is_empty());
            let mut seen = Vec::new();
            for s in subs {
                if seen.contains(&s) {
                    continue;
                }
                seen.push(s);
                let key = format!("{top}/{s}");
                if !s.is_empty() && !folder_row(app, ui, &key, 1, filter).0 {
                    continue;
                }
                for d in items.iter().filter(|d| sub(d) == s) {
                    let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 22.0), Sense::click_and_drag());
                    if resp.hovered() {
                        ui.painter().rect_filled(r, 0.0, t.hover);
                    }
                    // inside the top folder, or inside its sub-folder
                    let x = r.min.x + tree_x(if s.is_empty() { 1 } else { 2 }) + 30.0;
                    let icon_r = Rect::from_center_size(pos2(x - 12.0, r.center().y), vec2(13.0, 13.0));
                    let is_tr = matches!(d.kind, filmcraft_project::EffectKind::VideoTransition | filmcraft_project::EffectKind::AudioTransition);
                    ui.painter().rect_stroke(icon_r, 2.0, egui::Stroke::new(1.0, t.text_dim), egui::StrokeKind::Inside);
                    if is_tr {
                        ui.painter().line_segment([icon_r.left_bottom(), icon_r.right_top()], egui::Stroke::new(1.0, t.text_dim));
                    } else {
                        ui.painter().text(icon_r.center(), Align2::CENTER_CENTER, "fx", Tokens::ui(8.0), t.text_dim);
                    }
                    ui.painter().text(pos2(x, r.center().y), Align2::LEFT_CENTER, crate::i18n::t(d.name), Tokens::ui(12.0), t.text);
                    // badges: accelerated / 32-bit / YUV
                    let mut bx = r.max.x - 8.0;
                    for (on, label) in [(d.yuv, "YUV"), (d.float32, "32"), (d.accelerated, "⚡")] {
                        if on {
                            let br = Rect::from_min_size(pos2(bx - 22.0, r.min.y + 3.0), vec2(20.0, 14.0));
                            ui.painter().rect_filled(br, 2.0, t.field_border);
                            ui.painter().text(br.center(), Align2::CENTER_CENTER, label, Tokens::ui(8.5), t.text_dim);
                            bx -= 24.0;
                        }
                    }
                    app.auto.add(&format!("effects.item.{}", d.id), r, d.name);
                    if resp.clicked() || resp.drag_started_by(egui::PointerButton::Primary) {
                        app.ui.effects_folder = Some(if s.is_empty() { top.to_string() } else { key.clone() });
                    }
                    if resp.drag_started_by(egui::PointerButton::Primary) {
                        crate::panels::start_drag_effect(ui, d.id);
                    }
                    if resp.double_clicked() {
                        apply = Some(d.id.to_string());
                    }
                    if is_tr && transition_menu(app, &resp) {
                        set_default = Some(d.id.to_string());
                    }
                }
            }
        }
    });
    let folder = gallery_folder(app, &color_presets).map(str::to_owned);
    if split != (body.width() >= 460.0 && folder.is_some()) {
        ui.ctx().request_repaint();
    }
    if let (Some(g), Some(folder)) = (grid_area, folder)
        && let Some(name) = preset_grid(app, ui, g, &folder, &color_presets)
    {
        lumetri_apply = Some(name);
    }
    if let Some(name) = lumetri_apply
        && let Err(e) = app.session.execute("lumetri.applyPreset", json!({"name": name}))
    {
        app.ui.status = e.to_string();
    }
    if let Some((cmd, name)) = preset_action {
        crate::panels::presets::run(app, ui.ctx(), &cmd, &name);
    }
    if let Some(id) = set_default
        && let Err(e) = app.session.execute("effects.setDefaultTransition", json!({"effect": id}))
    {
        app.ui.status = e.to_string();
    }
    if let Some(id) = apply {
        let r = app.session.execute("effects.apply", json!({"effect": id}));
        if let Err(e) = r {
            app.ui.status = e.to_string();
        }
    }
}

/// Where a tree row at `depth` starts (its chevron): folders at 0 (top) and 1 (sub-folders), and
/// what a folder holds one level deeper than the folder (#2329), so an effect is never level with,
/// or left of, the folder it is in. A row's icon is centred 18 points in, its label 30.
pub(crate) fn tree_x(depth: usize) -> f32 {
    8.0 + depth as f32 * 16.0
}

fn presets_folder_row(app: &mut FilmcraftApp, ui: &mut egui::Ui, key: &str, depth: usize, filter: &str, action: &mut Option<(String, String)>) -> bool {
    let (open, resp) = folder_row(app, ui, key, depth, filter);
    resp.context_menu(|ui| {
        if ui.button(tl!("Import Presets…")).clicked() {
            *action = Some(("presets.import".to_string(), String::new()));
            ui.close();
        }
        if ui.button(tl!("Open Presets Folder")).clicked() {
            *action = Some(("presets.revealFolder".to_string(), String::new()));
            ui.close();
        }
        if ui.button(tl!("Scan Presets Folder")).clicked() {
            *action = Some(("presets.scan".to_string(), String::new()));
            ui.close();
        }
    });

    open
}

/// Whether the Effects panel's search shows `d` for `filter`: its label in the interface language,
/// or a name the effect used to have (`"Lumetri"` still finds Color Grading).
fn matches_effect(d: &filmcraft_project::EffectDef, filter: &str) -> bool {
    crate::i18n::matches_query(d.name, filter) || filmcraft_project::search_aliases(d).iter().any(|alias| crate::i18n::matches_query(alias, filter))
}

fn folder_key_matches(saved: &str, key: &str) -> bool {
    if saved == key {
        return true;
    }
    let Some(tail) = key.strip_prefix(COLOR_PRESETS_FOLDER_KEY) else { return false };
    (tail.is_empty() || tail.starts_with('/')) && ["Color Grade Presets", "Color Grading Presets"].iter().any(|alias| saved.strip_prefix(alias) == Some(tail))
}

fn folder_expanded(app: &FilmcraftApp, key: &str) -> bool {
    app.ui.expanded_fx.iter().any(|saved| folder_key_matches(saved, key))
}

fn gallery_folder<'a>(app: &'a FilmcraftApp, presets: &[LumetriPreset]) -> Option<&'a str> {
    let selected = app.ui.effects_folder.as_deref()?;
    let suffix = selected.strip_prefix(COLOR_PRESETS_FOLDER_KEY)?;
    let folder = if suffix.is_empty() { "" } else { suffix.strip_prefix('/')? };
    (folder_expanded(app, COLOR_PRESETS_FOLDER_KEY) && folder_expanded(app, selected)
        && presets.iter().any(|preset| folder.is_empty() || preset.folder == folder)).then_some(folder)
}

fn folder_row(app: &mut FilmcraftApp, ui: &mut egui::Ui, key: &str, depth: usize, filter: &str) -> (bool, egui::Response) {
    let t = app.tokens;
    let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 22.0), Sense::click());
    let x = r.min.x + tree_x(depth);
    let mut expanded = folder_expanded(app, key);
    let mut selected = app.ui.effects_folder.as_deref() == Some(key);
    if resp.clicked() {
        let disclosure = resp.interact_pointer_pos().is_some_and(|pos| pos.x < x + 12.0);
        // Selecting an open branch keeps it open. Its chevron or a second click can collapse it.
        if expanded && (selected || disclosure) {
            app.ui.expanded_fx.retain(|saved| !folder_key_matches(saved, key));
            expanded = false;
        } else if !expanded {
            app.ui.expanded_fx.push(key.to_string());
            expanded = true;
        }
        app.ui.effects_folder = Some(key.to_string());
        selected = true;
    }
    let open = expanded || !filter.is_empty();
    if selected || resp.hovered() {
        ui.painter().rect_filled(r.shrink2(vec2(3.0, 0.0)), 3.0, if selected { t.pressed } else { t.hover });
    }
    icons::paint(
        ui.painter(),
        Rect::from_center_size(pos2(x + 4.0, r.center().y), vec2(10.0, 10.0)),
        if open { Icon::ChevronDown } else { Icon::ChevronRight },
        t.text_dim,
    );
    icons::paint(ui.painter(), Rect::from_center_size(pos2(x + 18.0, r.center().y), vec2(13.0, 13.0)), Icon::Folder, t.text_dim);
    // a sub-folder key is `<top>/<folder>`; folder names may themselves contain a slash
    // (Audio Effects ▸ Noise Reduction/Restoration), so split once, after the top folder
    let name = if depth == 0 { filmcraft_project::vtransition::effect_folder_label(key) } else { key.split_once('/').map_or(key, |(_, folder)| folder) };
    ui.painter().text(pos2(x + 30.0, r.center().y), Align2::LEFT_CENTER, crate::i18n::t(name), Tokens::ui(12.0), t.text);
    app.auto.add(&format!("effects.folder.{key}"), r, name);
    if let Some(tail) = key.strip_prefix(COLOR_PRESETS_FOLDER_KEY) {
        for alias in ["Color Grade Presets", "Color Grading Presets"] {
            app.auto.add(&format!("effects.folder.{alias}{tail}"), r, name);
        }
    }
    (open, resp)
}

/// Right-click menu of a video or audio transition: Set as Default Transition (automation id
/// `effects.itemMenu.setDefaultTransition`). True when chosen (#3573).
fn transition_menu(app: &mut FilmcraftApp, resp: &egui::Response) -> bool {
    let mut chosen = false;
    resp.context_menu(|ui| {
        let b = ui.button(tl!("Set as Default Transition"));
        app.auto.add("effects.itemMenu.setDefaultTransition", b.rect, "Set as Default Transition");
        if b.clicked() {
            chosen = true;
            ui.close();
        }
    });
    chosen
}

/// Right-click menu of a Color Grading preset: Apply to Selected Clips (automation id
/// `effects.presetMenu.apply`). True when chosen.
fn apply_menu(app: &mut FilmcraftApp, resp: &egui::Response) -> bool {
    let mut chosen = false;
    resp.context_menu(|ui| {
        let b = ui.button(tl!("Apply to Selected Clips"));
        app.auto.add("effects.presetMenu.apply", b.rect, "Apply to Selected Clips");
        if b.clicked() {
            chosen = true;
            ui.close();
        }
    });
    chosen
}

/// A preset's thumbnail texture (rendered once per size, cached by name).
fn preset_texture(app: &mut FilmcraftApp, ctx: &egui::Context, p: &filmcraft_render::lumetri_presets::LumetriPreset, w: usize) -> egui::TextureId {
    let name = format!("lumetri-preset-{}-{w}", p.name);
    if let Some((id, _)) = app.texture_existing(&name) {
        return id;
    }
    let h = (w * 9 / 16).max(1);
    let img = filmcraft_render::lumetri_presets::thumbnail(p, w, h);
    let rgba = crate::frames::Rgba { w: img.w, h: img.h, px: img.over_black_rgba8() };
    let key = crate::frames::FrameKey {
        target: crate::frames::Target::Item(filmcraft_project::ItemId(u64::MAX)),
        frame: 0,
        size: w as u32,
        revision: 0,
        draft: false,
    };
    app.texture_for(ctx, &name, key, &rgba)
}

/// The Color Grading Presets folder of the tree: sub-folders and preset rows with thumbnails. Returns
/// the preset to apply (double-click).
fn lumetri_rows(app: &mut FilmcraftApp, ui: &mut egui::Ui, filter: &str, presets: &[LumetriPreset]) -> Option<String> {
    let t = app.tokens;
    if !filter.is_empty() && presets.is_empty() {
        return None;
    }
    if !folder_row(app, ui, COLOR_PRESETS_FOLDER_KEY, 0, filter).0 {
        return None;
    }
    let mut apply = None;
    for folder in lumetri_presets::FOLDERS {
        let items: Vec<_> = presets.iter().filter(|p| p.folder == folder).collect();
        if items.is_empty() {
            continue;
        }
        let key = format!("{COLOR_PRESETS_FOLDER_KEY}/{folder}");
        if !folder_row(app, ui, &key, 1, filter).0 {
            continue;
        }
        for p in items {
            let (r, resp) = ui.allocate_exact_size(vec2(ui.available_width(), 24.0), Sense::click_and_drag());
            if resp.hovered() {
                ui.painter().rect_filled(r, 0.0, t.hover);
            }
            let tex = preset_texture(app, ui.ctx(), p, 64);
            // inside a Color Grading Presets sub-folder: one level deeper than it
            let tr = Rect::from_min_size(pos2(r.min.x + tree_x(2) + 12.0, r.min.y + 3.0), vec2(32.0, 18.0));
            ui.painter().image(tex, tr, Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
            ui.painter().text(pos2(tr.max.x + 8.0, r.center().y), Align2::LEFT_CENTER, crate::i18n::t(p.name), Tokens::ui(12.0), t.text);
            app.auto.add(&format!("effects.lumetriPreset.{}", p.name), r, p.name);
            if resp.clicked() {
                app.ui.effects_folder = Some(key.clone());
            }
            let resp = resp.on_hover_text(crate::i18n::t(p.description));
            if resp.drag_started_by(egui::PointerButton::Primary) {
                crate::panels::start_drag_lumetri_preset(ui, p.name);
            }
            if apply_menu(app, &resp) {
                apply = Some(p.name.to_string());
            }
            if resp.double_clicked() {
                apply = Some(p.name.to_string());
            }
        }
    }
    apply
}

/// The wide Effects panel's thumbnail grid of the selected Color Grading Presets folder. Returns the
/// preset to apply (double-click).
fn preset_grid(app: &mut FilmcraftApp, ui: &mut egui::Ui, area: Rect, folder: &str, presets: &[LumetriPreset]) -> Option<String> {
    let t = app.tokens;
    app.auto.add("effects.presetGrid", area, if folder.is_empty() { "Color Grading Presets" } else { folder });
    let presets: Vec<_> = presets.iter().filter(|p| folder.is_empty() || p.folder == folder).collect();
    let mut grid = ui.new_child(egui::UiBuilder::new().max_rect(area).id_salt("fx-gallery"));
    grid.set_clip_rect(area.intersect(ui.clip_rect()));
    egui::ScrollArea::vertical().id_salt(folder).auto_shrink([false, false]).show(&mut grid, |ui| {
        let gap = 8.0;
        let width = (ui.available_width() - 2.0 * gap).max(1.0);
        let columns = (((width + gap) / (112.0 + gap)).floor() as usize).max(1);
        let card_width = ((width + gap) / columns as f32 - gap).min(144.0);
        let image_height = card_width * 9.0 / 16.0;
        let card_height = image_height + 20.0;
        let rows = presets.len().div_ceil(columns);
        let (content, _) = ui.allocate_exact_size(vec2(ui.available_width(), gap + rows as f32 * (card_height + gap)), Sense::hover());
        let mut apply = None;
        for (index, preset) in presets.iter().enumerate() {
            let offset = vec2(gap + (index % columns) as f32 * (card_width + gap), gap + (index / columns) as f32 * (card_height + gap));
            let cell = Rect::from_min_size(content.min + offset, vec2(card_width, card_height));
            if !ui.is_rect_visible(cell) {
                continue;
            }
            let picture = Rect::from_min_size(cell.min, vec2(card_width, image_height));
            let texture = preset_texture(app, ui.ctx(), preset, 160);
            let name = crate::i18n::t(preset.name);
            let tooltip = format!("{name}\n{}", crate::i18n::t(preset.description));
            let response = ui.interact(cell, ui.scope_id().with(preset.name), Sense::click_and_drag()).on_hover_text(tooltip);
            ui.painter().rect_filled(cell, 3.0, if response.hovered() { t.hover } else { t.field_bg });
            ui.painter().image(texture, picture.shrink(2.0), Rect::from_min_max(pos2(0.0, 0.0), pos2(1.0, 1.0)), Color32::WHITE);
            let mut label = egui::text::LayoutJob::simple_singleline(name.to_string(), Tokens::ui(11.0), t.text);
            label.wrap.max_width = card_width - 8.0;
            label.wrap.max_rows = 1;
            ui.painter().galley(pos2(cell.min.x + 4.0, picture.max.y + 2.0), ui.painter().layout_job(label), t.text);
            app.auto.add(&format!("effects.presetGrid.{}", preset.name), cell, preset.name);
            if response.drag_started_by(egui::PointerButton::Primary) {
                crate::panels::start_drag_lumetri_preset(ui, preset.name);
            }
            if apply_menu(app, &response) || response.double_clicked() {
                apply = Some(preset.name.to_string());
            }
        }
        apply
    }).inner
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gallery_requires_the_selected_preview_folder_and_its_parent_open() {
        let mut app = FilmcraftApp::new(filmcraft_engine::Session::default());
        let presets = lumetri_presets::presets();
        let child = format!("{COLOR_PRESETS_FOLDER_KEY}/Cinematic");
        assert!(app.ui.expanded_fx.is_empty());
        app.ui.expanded_fx = vec![COLOR_PRESETS_FOLDER_KEY.into(), child.clone()];
        app.ui.effects_folder = Some(child.clone());
        assert_eq!(gallery_folder(&app, &presets), Some("Cinematic"));
        assert_eq!(gallery_folder(&app, &[]), None);
        app.ui.effects_folder = Some("Audio Effects".into());
        assert_eq!(gallery_folder(&app, &presets), None);
        app.ui.effects_folder = Some(child);
        app.ui.expanded_fx.remove(0);
        assert_eq!(gallery_folder(&app, &presets), None);
    }

    #[test]
    fn effects_search_matches_turkish_casing() {
        crate::i18n::set_current(crate::i18n::Language::Tr);
        let ctx = egui::Context::default();
        let session = filmcraft_engine::Session::default();
        let mut app = FilmcraftApp::new(session);
        let rect = Rect::from_min_size(pos2(0.0, 0.0), vec2(400.0, 600.0));
        for query in ["IŞIK", "ışık", "Işık"] {
            app.ui.effects_search = query.to_string();
            app.auto.begin_frame();
            let mut out = ctx.run_ui(egui::RawInput::default(), |ui| {
                show(&mut app, ui, rect);
            });
            out.textures_delta.clear();
            assert!(app.auto.find("effects.item.light_leaks").is_some(), "query `{query}` through effects search caller must find `light_leaks`",);
        }
        crate::i18n::set_current(crate::i18n::Language::En);
    }

    /// #1868: the search still finds Color Grading by the names it used to have, so someone who
    /// types "Lumetri" is not left with an empty panel.
    #[test]
    fn effects_search_finds_grading_by_its_old_names() {
        let ctx = egui::Context::default();
        let mut app = FilmcraftApp::new(filmcraft_engine::Session::default());
        let rect = Rect::from_min_size(pos2(0.0, 0.0), vec2(400.0, 600.0));
        let shows = |app: &mut FilmcraftApp, query: &str| {
            app.ui.effects_search = query.to_string();
            app.auto.begin_frame();
            let mut out = ctx.run_ui(egui::RawInput::default(), |ui| {
                show(app, ui, rect);
            });
            out.textures_delta.clear();
            app.auto.find("effects.item.lumetri").is_some()
        };
        for query in ["Lumetri", "lumetri color", "LUMETRI", "Color Grade", "Color Grading"] {
            assert!(shows(&mut app, query), "query `{query}` must find Color Grading");
        }
        for query in ["Gaussian", "Ultra", "Scopes"] {
            assert!(!shows(&mut app, query), "query `{query}` must not show Color Grading");
        }
    }
}

#[cfg(test)]
mod naming_tests {
    use super::folder_key_matches;

    #[test]
    fn color_preset_labels_do_not_change_saved_folder_identity() {
        let key = filmcraft_project::vtransition::COLOR_PRESETS_FOLDER_KEY;
        assert_eq!(key, "Lumetri Presets");
        assert_eq!(filmcraft_project::vtransition::effect_folder_label(key), "Color Grading Presets");
        for saved in ["Lumetri Presets", "Color Grade Presets", "Color Grading Presets"] {
            assert!(folder_key_matches(saved, key));
            assert!(folder_key_matches(&format!("{saved}/Cinematic"), &format!("{key}/Cinematic")));
            assert!(!folder_key_matches(&format!("{saved}/Other"), &format!("{key}/Cinematic")));
        }
    }
}
