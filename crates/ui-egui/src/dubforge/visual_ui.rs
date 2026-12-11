use super::{FilmcraftApp, Pending, Studio, Ui, Value, json, production, rows, switch, val};
use crate::icons::Icon;
use egui::{Align, Align2, Button, Color32, DragValue, Frame, Label, Layout, RichText, Sense, Stroke, TextEdit, vec2};

pub(super) mod prompts;
use std::time::{Duration, Instant};

#[derive(Default)]
pub(super) struct Panel {
    runtime: Value,
    runtime_query: Option<Pending<Value>>,
    last_probe: Option<Instant>,
    job_active: bool,
    detail_key: Option<(String, bool, String, String)>,
    detail_query: Option<Pending<Value>>,
    detail: Option<Result<Value, String>>,
    export: Option<(String, Pending<Value>)>,
    reveal_selection: bool,
}

pub(super) fn explanation(studio: &Studio) -> bool {
    studio.data.project["project"]["ai_visual_mode"] == "explanation"
}

pub(super) fn active(studio: &Studio) -> &Value {
    if explanation(studio) { &studio.data.explain } else { &studio.data.visual }
}

pub(super) fn reveal_selected_block(studio: &mut Studio) {
    studio.visual_panel.reveal_selection = true;
}

pub(super) fn fingerprint(studio: &Studio) -> &str {
    val(active(studio), if explanation(studio) { "plan_fingerprint" } else { "fingerprint" })
}

fn job(studio: &Studio) -> Option<&Value> {
    let tool = if explanation(studio) { "stage.ai_explain" } else { "stage.ai_visual" };
    rows(&studio.data.jobs["jobs"]).iter().rev().find(|job| job["slug"] == studio.slug && job["tool"] == tool)
}

fn running(studio: &Studio) -> bool {
    matches!(job(studio).map(|j| val(j, "status")), Some("queued" | "running"))
}

pub(super) fn can_resize(studio: &Studio) -> bool {
    !studio.request_pending()
        && !running(studio)
        && !fingerprint(studio).is_empty()
        && if explanation(studio) { active(studio)["plan_changed"] != true } else { active(studio)["stale"] != true }
}

pub(super) fn block_status<'a>(studio: &'a Studio, block: &'a Value) -> &'a str {
    let analysis = active(studio);
    if running(studio) && analysis["current"].as_str() == Some(production::key(block)) {
        "processing"
    } else if analysis["plan_changed"] == true || analysis["mode"].is_null() && analysis["stale"] == true {
        "stale"
    } else if running(studio) && block["status"] == "completed" {
        "saved"
    } else {
        block["status"].as_str().unwrap_or("pending")
    }
}

pub(super) fn status_color(accent: Color32, dim: Color32, status: &str) -> Color32 {
    match status {
        "processing" => accent,
        "completed" | "saved" => Color32::from_rgb(113, 183, 152),
        "failed" => Color32::from_rgb(217, 124, 126),
        "partial" | "stale" => Color32::from_rgb(215, 172, 104),
        _ => dim,
    }
}

fn action(app: &mut FilmcraftApp, ui: &mut Ui, title: &str, enabled: bool) -> bool {
    let response = ui.add_enabled(enabled, Button::new(title).min_size(egui::vec2(0., 27.)));
    app.auto.add_response(&format!("studio.visual.action.{title}"), &response, title);
    response.clicked()
}

fn submit(app: &mut FilmcraftApp, ui: &Ui, op: &str, id: Option<&str>) {
    let route = if explanation(&app.studio) { "analysis/explain" } else { "analysis/visual" };
    let body = json!({"action":op,"block_id":id,"fingerprint":fingerprint(&app.studio)});
    app.studio.act(ui.ctx(), "POST", route, body);
}

fn query(app: &mut FilmcraftApp, ui: &Ui, analysis: &Value, explaining: bool, busy: bool) {
    let studio = &mut app.studio;
    let Some(api) = studio.api.clone() else { return };
    let panel = &mut studio.visual_panel;
    if panel.job_active != busy {
        panel.job_active = busy;
        panel.runtime_query = None;
        panel.last_probe = None;
        if !busy && panel.runtime["ready"] == true {
            panel.runtime["ready"] = json!(false);
            panel.runtime["message"] = json!("Checking current runtime…");
        }
    }
    if let Some(result) = panel.runtime_query.as_ref().and_then(Pending::poll) {
        panel.runtime_query = None;
        panel.runtime = result.unwrap_or_else(|error| json!({"message":error}));
    }
    if panel.last_probe.is_none_or(|since| since.elapsed() >= Duration::from_secs(3)) && panel.runtime_query.is_none() {
        panel.last_probe = Some(Instant::now());
        let route = format!("/api/projects/{}/analysis/runtime", studio.slug);
        let api = api.clone();
        panel.runtime_query = Some(Pending::spawn(ui.ctx(), move || api.get(&route)));
    }
    ui.ctx().request_repaint_after(Duration::from_secs(2));
    if let Some(result) = panel.detail_query.as_ref().and_then(Pending::poll) {
        panel.detail_query = None;
        panel.detail = Some(result);
    }
    let row = rows(&analysis["blocks"]).iter().find(|row| production::key(row) == studio.selected);
    let key = row.map(|row| {
        let revision = json!([
            analysis["fingerprint"],
            analysis["plan_fingerprint"],
            row["version"],
            row["review_revision"],
            row["attempts"],
            row["status"],
            row["start"],
            row["end"]
        ])
        .to_string();
        (studio.slug.clone(), explaining, studio.selected.clone(), revision)
    });
    if panel.detail_key != key {
        panel.detail_key = key.clone();
        panel.detail = None;
        panel.detail_query = None;
        if let Some((slug, _, id, _)) = key {
            let scope = if explaining { "analysis/explain/blocks" } else { "analysis/blocks" };
            let route = format!("/api/projects/{slug}/{scope}/{id}");
            panel.detail_query = Some(Pending::spawn(ui.ctx(), move || api.get(&route)));
        }
    }
    if let Some((slug, pending)) = &panel.export
        && let Some(result) = pending.poll()
    {
        if slug == &studio.slug {
            match result {
                Ok(data) => {
                    ui.ctx().copy_text(serde_json::to_string_pretty(&data).unwrap_or_default());
                    studio.message = "Narration contract copied. A copy is saved in the project's Explanation exports.".into();
                }
                Err(error) => studio.message = error,
            }
        }
        panel.export = None;
    }
    if busy {
        ui.ctx().request_repaint_after(Duration::from_millis(350));
    }
}

fn icon(app: &mut FilmcraftApp, ui: &mut Ui, symbol: Icon, id: &str, label: &str, enabled: bool) -> bool {
    let response =
        ui.add_enabled(enabled, Button::new("").frame(symbol != Icon::Trash).min_size(vec2(26., 24.))).on_hover_text(label).on_disabled_hover_text(label);
    let ink = if symbol == Icon::Trash { ui.visuals().error_fg_color } else { app.tokens.text_dim };
    let rect = egui::Rect::from_center_size(response.rect.center(), vec2(14., 14.));
    crate::icons::paint(ui.painter(), rect, symbol, if enabled { ink } else { ink.gamma_multiply(0.55) });
    app.auto.add_response(id, &response, label);
    response.clicked()
}

fn primary(app: &mut FilmcraftApp, ui: &mut Ui, title: &str, enabled: bool) -> bool {
    let response = ui
        .vertical_centered(|ui| {
            let button = Button::new(RichText::new(title).strong()).fill(app.tokens.accent);
            ui.add_enabled(enabled, button.min_size(vec2(ui.available_width(), 33.)))
        })
        .inner;
    app.auto.add_response(&format!("studio.visual.action.{title}"), &response, title);
    response.clicked()
}

pub(super) fn section(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, title: &str, open: bool, summary: &str, enabled: bool) -> bool {
    let response = ui.add_enabled(enabled, Button::new("").fill(app.tokens.control_surface).min_size(vec2(ui.available_width(), 30.)));
    let at = response.rect.left_center() + vec2(8., 0.);
    let symbol = if open { Icon::ChevronDown } else { Icon::ChevronRight };
    let painter = ui.painter_at(response.rect);
    crate::icons::paint(&painter, egui::Rect::from_center_size(at + vec2(6., 0.), vec2(13., 13.)), symbol, app.tokens.text_dim);
    painter.text(at + vec2(17., 0.), Align2::LEFT_CENTER, title, egui::FontId::proportional(13.), app.tokens.text);
    if !open && response.rect.width() > 167. && !summary.is_empty() {
        painter.text(response.rect.right_center() - vec2(9., 0.), Align2::RIGHT_CENTER, summary, egui::FontId::proportional(12.), app.tokens.text_dim);
    }
    app.auto.add_response(id, &response, title);
    response.clicked()
}

fn timecode(seconds: f64) -> String {
    let ms = (seconds.max(0.) * 1000.).round() as u64;
    format!("{:02}:{:02}:{:02}.{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1_000 % 60, ms % 1_000)
}

fn timing(block: &Value) -> String {
    let start = block["start"].as_f64().unwrap_or_default();
    let end = block["end"].as_f64().unwrap_or_default();
    format!("{}–{}  ·  {:.1}s", timecode(start), timecode(end), end - start)
}

fn coverage(analysis: &Value) -> f64 {
    analysis["coverage"]["covered_s"].as_f64().unwrap_or_else(|| {
        let mut ranges: Vec<_> = rows(&analysis["blocks"]).iter().filter_map(|r| Some((r["start"].as_f64()?, r["end"].as_f64()?))).collect();
        ranges.sort_by(|a, b| a.0.total_cmp(&b.0));
        let mut end: f64 = 0.;
        ranges
            .into_iter()
            .map(|(start, next)| {
                let added = (next - start.max(end)).max(0.);
                end = end.max(next);
                added
            })
            .sum()
    })
}

pub(super) fn status_label(status: &str) -> &str {
    match status {
        "processing" => "Processing",
        "completed" => "Completed",
        "saved" => "Saved",
        "failed" => "Failed",
        "partial" => "Partial",
        "stale" => "Stale",
        _ => "Pending",
    }
}

fn planning_changed(analysis: &Value, explaining: bool) -> bool {
    if explaining { analysis["plan_changed"] == true } else { analysis["stale"] == true || analysis["prompt_update"] == true }
}

fn analyzed(block: &Value) -> bool {
    matches!(val(block, "status"), "completed" | "partial" | "failed")
        || matches!(val(block, "stored_status"), "completed" | "partial" | "failed")
        || !preview(block).is_empty()
}

fn preview(block: &Value) -> &str {
    block["summary"].as_str().or(block["scene"].as_str()).unwrap_or_default()
}

#[derive(Clone, PartialEq)]
struct SetupDraft {
    options: Value,
    preset: String,
}

impl SetupDraft {
    fn body(&self, explaining: bool, revision: &Value) -> Value {
        let options_key = if explaining { "ai_explain_options" } else { "ai_visual_options" };
        let preset_key = prompt_key(explaining);
        json!({(options_key): self.options, (preset_key): self.preset, "expected_revision": revision})
    }
}

fn prompt_key(explaining: bool) -> &'static str {
    if explaining { "ai_explain_prompt_preset" } else { "ai_visual_prompt_preset" }
}

pub(super) fn draw(app: &mut FilmcraftApp, ui: &mut Ui) {
    let explaining = explanation(&app.studio);
    let analysis = active(&app.studio).clone();
    let busy = running(&app.studio);
    let locked = busy || app.studio.request_pending();
    let project = &app.studio.data.project["project"];
    let revision = project["revision"].clone();
    let saved = SetupDraft { options: analysis["options"].clone(), preset: val(project, prompt_key(explaining)).to_owned() };
    query(app, ui, &analysis, explaining, busy);

    ui.spacing_mut().item_spacing.y = 6.;
    ui.horizontal(|ui| {
        let width = ((ui.available_width() - ui.spacing().item_spacing.x) / 2.).max(1.);
        for (label, mode, selected) in [("Dubbing", "dubbing", !explaining), ("Explanation", "explanation", explaining)] {
            let response = ui.add_enabled(!locked, Button::selectable(selected, label).min_size(vec2(width, 28.)));
            app.auto.add_response(&format!("studio.visual.mode.{mode}"), &response, label);
            if response.clicked() && !selected {
                app.studio.selected.clear();
                app.studio.act(ui.ctx(), "POST", "analysis/visual/mode", json!({"mode":mode,"expected_revision":revision}));
            }
        }
    });

    let blocks = rows(&analysis["blocks"]);
    let changed_plan = planning_changed(&analysis, explaining);
    let state = val(&analysis, "state");
    let skipped = state == "skipped";
    let setup_id = egui::Id::unique(("analysis-setup", &app.studio.slug, explaining));
    let draft_id = setup_id.with("settings");
    let mut setup = ui.ctx().data(|d| d.get_temp::<bool>(setup_id)).unwrap_or(blocks.is_empty() && !skipped || changed_plan);
    let duration_key = if explaining { "block_s" } else { "preferred_s" };
    let duration = saved.options[duration_key].as_f64().unwrap_or(if explaining { 30. } else { 15. });
    let model = if saved.options["model"] == "wemm_video_2b" { "WeMM" } else { "LFM3" };
    let summary = format!("{model} · {duration:.0}s");
    if section(app, ui, "studio.visual.setup", "Setup", setup && !busy, &summary, !locked) {
        setup = !setup;
    }
    let mut draft = ui
        .ctx()
        .data(|d| d.get_temp::<(SetupDraft, SetupDraft)>(draft_id))
        .filter(|(initial, _)| *initial == saved)
        .map_or_else(|| saved.clone(), |(_, draft)| draft);

    if setup && !busy {
        let footer = if explaining { 45. } else { 72. };
        egui::ScrollArea::vertical().id_salt(setup_id.with("form")).max_height((ui.available_height() - footer).max(26.)).show(ui, |ui| {
            ui.add_enabled_ui(!locked, |ui| settings(app, ui, &analysis, explaining, &mut draft));
            if changed_plan {
                ui.colored_label(ui.visuals().warn_fg_color, "Settings or source changed. Plan the blocks again when ready.");
            } else if !blocks.is_empty() {
                ui.weak(format!("{} planned {}", blocks.len(), if blocks.len() == 1 { "block" } else { "blocks" }));
            }
            if let Some(error) = analysis["error"].as_str().or(analysis["options_warning"].as_str()) {
                ui.colored_label(ui.visuals().warn_fg_color, error);
            }
            if !explaining && !source_ready(&app.studio) {
                ui.weak("Publish current source dialogue segments before planning Dubbing blocks.");
            }
        });
        let valid = valid_draft(&draft, explaining);
        let dirty = draft != saved;
        let ready = explaining || source_ready(&app.studio);
        if primary(app, ui, "Plan Blocks", !locked && ready && valid) {
            if dirty {
                let slug = app.studio.slug.clone();
                let body = draft.body(explaining, &revision);
                let suffix = if explaining { "analysis/explain" } else { "analysis/visual" };
                app.studio.request(ui.ctx(), move |api| {
                    api.send("POST", &format!("/api/projects/{slug}/settings"), body)?;
                    api.send("POST", &format!("/api/projects/{slug}/{suffix}"), json!({"action":"plan"}))?;
                    Ok((slug, false))
                });
            } else {
                submit(app, ui, "plan", None);
            }
            setup = false;
        }
        ui.horizontal(|ui| {
            if !explaining && action(app, ui, "Skip AI Visual", !locked && ready) {
                submit(app, ui, "skip", None);
                setup = false;
            }
            if dirty && action(app, ui, "Apply settings", !locked && valid) {
                app.studio.act(ui.ctx(), "POST", "settings", draft.body(explaining, &revision));
            }
        });
    } else {
        results(app, ui, &analysis, explaining, busy, locked, &mut setup);
    }
    ui.ctx().data_mut(|d| {
        d.insert_temp(setup_id, setup);
        d.insert_temp(draft_id, (saved, draft));
    });
    reset_dialog(app, ui);
}

fn source_ready(studio: &Studio) -> bool {
    studio.data.segments["workflow"]["ready"] == true && studio.data.segments["workflow"]["narration"] != true
}

fn valid_draft(draft: &SetupDraft, explaining: bool) -> bool {
    let options = &draft.options;
    !options.is_null()
        && (options["prompt_mode"] != "custom" || !val(options, "custom_prompt").trim().is_empty())
        && if explaining {
            options["block_s"].as_f64() >= options["min_block_s"].as_f64()
        } else {
            options["preferred_s"].as_f64() <= options["soft_max_s"].as_f64()
        }
}

fn selected_runtime<'a>(runtime: &'a Value, options: &Value) -> &'a Value {
    let selected = options["model"].as_str().unwrap_or("lfm3_omni");
    rows(&runtime["models"]).iter().find(|model| model["id"] == selected).unwrap_or(runtime)
}

fn settings(app: &mut FilmcraftApp, ui: &mut Ui, analysis: &Value, explaining: bool, draft: &mut SetupDraft) {
    let runtime = app.studio.visual_panel.runtime.clone();
    let selected = selected_runtime(&runtime, &draft.options);
    let model = selected["label"].as_str().or(selected["model"].as_str()).unwrap_or("Checking registered models…");
    ui.strong("Analysis model");
    let combo = egui::ComboBox::from_id_salt("vision-model").width(ui.available_width()).truncate().selected_text(model).show_ui(ui, |ui| {
        let current = draft.options["model"].as_str().unwrap_or("lfm3_omni").to_owned();
        for entry in rows(&runtime["models"]) {
            let id = val(entry, "id");
            let label = val(entry, "label");
            let available = entry["installed"] == true || entry["ready"] == true;
            let row = ui.add_enabled(available, Button::selectable(id == current, label));
            let automation_id = if id == "lfm3_omni" { "studio.visual.model.lfm3" } else { "studio.visual.model.wemm" };
            app.auto.add_response(automation_id, &row, label);
            if row.clicked() {
                draft.options["model"] = json!(id);
                ui.close();
            }
        }
    });
    app.auto.add_response("studio.visual.model", &combo.response, model);
    let selected = selected_runtime(&runtime, &draft.options);
    ui.weak(selected["message"].as_str().unwrap_or("Checking vision runtime…"));

    if draft.options.is_null() {
        return;
    }
    if draft.options["model"] == "wemm_video_2b" {
        option(app, ui, draft, "wemm_fps", "Sampling FPS", 1.0..=6.0, " FPS", 1);
        option(app, ui, draft, "wemm_max_frames", "Maximum frames", 4.0..=240.0, "", 0);
        option(app, ui, draft, "wemm_pixels", "Total pixels", 4096.0..=25_165_824.0, "", 0);
        option(app, ui, draft, "wemm_context", "Context tokens", 4096.0..=49_152.0, "", 0);
    }
    let (key, range) = if explaining { ("block_s", 10.0..=35.0) } else { ("preferred_s", 5.0..=25.0) };
    let mut seconds = draft.options[key].as_f64().unwrap_or(*range.start());
    let mut changed = number(app, ui, &mut seconds, key, "Preferred block duration", range.clone(), " s", 1);
    ui.spacing_mut().slider_width = ui.available_width() - 1.;
    let slider = ui.add(egui::Slider::new(&mut seconds, range).show_value(false).fixed_decimals(1));
    app.auto.add_response("studio.visual.setting.duration.slider", &slider, "Preferred block duration slider");
    changed |= slider.changed();
    if changed {
        draft.options[key] = json!(seconds);
    }
    ui.weak(if explaining { "Balanced blocks · Full-video coverage" } else { "Dialogue-based block planning" });
    if explaining {
        let mut include = draft.options["include_transcript"] == true;
        let control = ui.checkbox(&mut include, "Include transcript when available");
        app.auto.add_response("studio.visual.setting.include_transcript", &control, "Include transcript when available");
        if control.changed() {
            draft.options["include_transcript"] = json!(include);
        }
    }

    let advanced_id = ui.make_persistent_id(("visual-advanced", explaining));
    let mut advanced = ui.ctx().data(|d| d.get_temp::<bool>(advanced_id)).unwrap_or(false);
    if section(app, ui, "studio.visual.advanced", "Advanced settings", advanced, "", true) {
        advanced = !advanced;
    }
    if advanced {
        if explaining {
            option(app, ui, draft, "min_block_s", "Minimum duration", 4.0..=20.0, " s", 1);
        } else {
            for (key, label, limits, suffix, precision) in [
                ("soft_max_s", "Soft maximum", 10.0..=60.0, " s", 1),
                ("padding_s", "Context padding", 0.0..=2.0, " s", 2),
                ("pause_s", "Pause threshold", 0.2..=5.0, " s", 1),
                ("turns", "Dialogue turns", 1.0..=25.0, "", 0),
                ("speakers", "Speakers per block", 1.0..=25.0, "", 0),
            ] {
                option(app, ui, draft, key, label, limits, suffix, precision);
            }
        }
        option(app, ui, draft, "attempts", "Attempts per block", 1.0..=5.0, "", 0);
        option(app, ui, draft, "max_tokens", "Response token limit", 256.0..=2048.0, "", 0);
        let mut failure = val(&draft.options, "on_failure").to_owned();
        ui.allocate_ui_with_layout(vec2(ui.available_width(), 24.), Layout::left_to_right(Align::Center), |ui| {
            row_label(ui, "Failure policy", 98.);
            let combo = egui::ComboBox::from_id_salt("failure-policy").width(98.).selected_text(if failure == "stop" { "Stop" } else { "Continue" }).show_ui(
                ui,
                |ui| {
                    for (key, label) in [("continue", "Continue after a failed block"), ("stop", "Stop after a failed block")] {
                        ui.selectable_value(&mut failure, key.to_owned(), label);
                    }
                },
            );
            app.auto.add_response("studio.visual.setting.on_failure", &combo.response, "Failure policy");
        });
        draft.options["on_failure"] = json!(failure);
    }
    ui.ctx().data_mut(|d| d.insert_temp(advanced_id, advanced));
    ui.separator();
    prompts::field(app, ui, analysis, explaining, false, &mut draft.options, &mut draft.preset);
    if !valid_draft(draft, explaining) {
        ui.colored_label(ui.visuals().warn_fg_color, "Check the duration limits before planning.");
    }
}

fn option(
    app: &mut FilmcraftApp,
    ui: &mut Ui,
    draft: &mut SetupDraft,
    key: &str,
    label: &str,
    range: std::ops::RangeInclusive<f64>,
    suffix: &str,
    precision: usize,
) {
    let mut value = draft.options[key].as_f64().unwrap_or(*range.start());
    if number(app, ui, &mut value, key, label, range, suffix, precision) {
        draft.options[key] = if precision == 0 { json!(value.round() as i64) } else { json!(value) };
    }
}

fn number(
    app: &mut FilmcraftApp,
    ui: &mut Ui,
    value: &mut f64,
    key: &str,
    label: &str,
    range: std::ops::RangeInclusive<f64>,
    suffix: &str,
    precision: usize,
) -> bool {
    ui.allocate_ui_with_layout(vec2(ui.available_width(), 24.), Layout::left_to_right(Align::Center), |ui| {
        row_label(ui, label, 68.);
        let response =
            ui.add_sized([68., 23.], DragValue::new(value).range(range).speed(if precision == 0 { 1. } else { 0.1 }).max_decimals(precision).suffix(suffix));
        app.auto.add_response(&format!("studio.visual.setting.{key}"), &response, label);
        response.changed()
    })
    .inner
}

fn row_label(ui: &mut Ui, label: &str, control_width: f32) {
    let width = (ui.available_width() - control_width - ui.spacing().item_spacing.x).max(1.);
    ui.allocate_ui_with_layout(vec2(width, 24.), Layout::top_down(Align::Min).with_main_align(Align::Center), |ui| {
        ui.set_min_width(width);
        ui.add(Label::new(label).truncate()).on_hover_text(label);
    });
}

fn results(app: &mut FilmcraftApp, ui: &mut Ui, analysis: &Value, explaining: bool, busy: bool, locked: bool, setup: &mut bool) {
    let blocks = rows(&analysis["blocks"]);
    let state = val(analysis, "state");
    let stale_plan = planning_changed(analysis, explaining);
    let complete = analysis["completed"].as_u64().unwrap_or_default() as usize;
    let failed = blocks.iter().filter(|row| row["status"] == "failed" || row["stored_status"] == "failed").count();
    let usable = analysis["usable"].as_u64().unwrap_or_else(|| complete as u64 + analysis["partial"].as_u64().unwrap_or(0));
    let has_results = state == "skipped" || blocks.iter().any(analyzed);
    let paused = job(&app.studio).is_some_and(|job| job["result"]["paused"] == true);
    let runtime = selected_runtime(&app.studio.visual_panel.runtime, &analysis["options"]);
    let available = runtime["installed"] == true || runtime["ready"] == true;
    let can_run = !locked && !stale_plan && available;
    let unfinished = blocks.iter().any(|row| row["status"] != "completed");
    let can_continue = !busy && !stale_plan && (usable > 0 || state == "skipped");

    ui.horizontal(|ui| {
        ui.heading(if busy {
            "Analyzing blocks"
        } else if has_results {
            "Analysis Results"
        } else {
            "Planned blocks"
        });
        if !locked && !blocks.is_empty() && (has_results || explaining && can_continue) {
            ui.allocate_ui_with_layout(vec2(ui.available_width(), 24.), Layout::right_to_left(Align::Center), |ui| {
                let menu = ui.menu_button("...", |ui| {
                    let rerun = action(app, ui, "Re-analyze All", can_run && has_results && state != "skipped");
                    if rerun {
                        submit(app, ui, if explaining { "reanalyze" } else { "analyze" }, None);
                        ui.close();
                    }
                    if explaining
                        && can_continue
                        && action(app, ui, "Export Narration Contract", app.studio.visual_panel.export.is_none())
                        && let Some(api) = app.studio.api.clone()
                    {
                        let slug = app.studio.slug.clone();
                        let route = format!("/api/projects/{slug}/analysis/explain/export");
                        app.studio.visual_panel.export = Some((slug, Pending::spawn(ui.ctx(), move || api.send("POST", &route, json!({})))));
                        ui.close();
                    }
                });
                app.auto.add_response("studio.visual.actions", &menu.response.on_hover_text("Analysis actions"), "Analysis actions");
            });
        }
    });
    if stale_plan {
        ui.colored_label(ui.visuals().warn_fg_color, "Settings or source changed. Open Setup to plan again.");
    }
    if busy {
        let stage = &app.studio.data.project["state"];
        let progress = &stage["progress"];
        if stage["stage"] == "analyzing" && stage["status"] == "running" {
            ui.label(progress["label"].as_str().unwrap_or("Preparing analysis…"));
            if let Some(total) = progress["total"].as_u64().filter(|total| *total > 0) {
                let done = progress["done"].as_u64().unwrap_or_default().min(total);
                ui.add(egui::ProgressBar::new(done as f32 / total as f32).show_percentage().desired_width(ui.available_width()));
                ui.weak(format!("{done}/{total} processed"));
            }
        } else {
            ui.label("Waiting for the analysis job…");
            ui.spinner();
        }
    } else if has_results && !blocks.is_empty() {
        ui.horizontal_wrapped(|ui| {
            ui.label(format!("{complete} of {} completed", blocks.len()));
            if failed > 0 {
                ui.colored_label(ui.visuals().error_fg_color, format!("{failed} failed"));
            }
            if paused {
                ui.weak("Paused");
            }
        });
        ui.add(
            egui::ProgressBar::new(complete as f32 / blocks.len() as f32)
                .fill(status_color(app.tokens.accent_hover, app.tokens.text_dim, "completed"))
                .desired_width(ui.available_width()),
        );
    } else if !blocks.is_empty() {
        let noun = if blocks.len() == 1 { "block" } else { "blocks" };
        ui.weak(format!("{} {noun} · {} coverage", blocks.len(), timecode(coverage(analysis))));
    } else if state == "skipped" {
        ui.weak("AI Visual skipped for this Dubbing project.");
    } else {
        ui.weak("Open Setup to plan analysis blocks.");
    }
    if !busy && let Some(error) = job(&app.studio).and_then(|j| j["error"]["reason"].as_str()).or(analysis["error"].as_str()) {
        ui.colored_label(ui.visuals().error_fg_color, error);
    }
    if !busy && !available && !blocks.is_empty() {
        ui.weak(selected_runtime(&app.studio.visual_panel.runtime, &analysis["options"])["message"]
            .as_str().unwrap_or("Checking vision runtime…"));
    }

    let selection = app.studio.selected.clone();
    let selected = blocks.iter().any(|b| production::key(b) == selection);
    let list_id = egui::Id::unique(("analysis-block-list", &app.studio.slug, explaining));
    let previous = ui.ctx().data(|d| d.get_temp::<String>(list_id.with("selection")));
    let reveal = std::mem::take(&mut app.studio.visual_panel.reveal_selection) || previous.as_deref() != Some(selection.as_str());
    let mut expanded = ui.ctx().data(|d| d.get_temp::<String>(list_id.with("expanded"))).unwrap_or_default();
    if !busy && reveal {
        expanded.clone_from(&selection);
    }
    let footer = if busy {
        44.
    } else if (can_continue && unfinished) || (!has_results && selected) {
        73.
    } else {
        43.
    };
    egui::ScrollArea::vertical().id_salt(list_id).max_height((ui.available_height() - footer).max(30.)).show(ui, |ui| {
        for block in blocks {
            let id = production::key(block);
            block_card(app, ui, block, explaining, busy, locked, can_run, &mut expanded, reveal && id == selection);
        }
    });
    ui.ctx().data_mut(|d| {
        d.insert_temp(list_id.with("selection"), app.studio.selected.clone());
        d.insert_temp(list_id.with("expanded"), expanded);
    });

    if busy {
        let cancel_key = ui.make_persistent_id(("visual-cancel", job(&app.studio).map(|j| val(j, "job_id")).unwrap_or("")));
        let stopping = ui.ctx().data(|d| d.get_temp::<bool>(cancel_key)).unwrap_or(false);
        if primary(app, ui, if stopping { "Cancel requested" } else { "Cancel" }, !stopping && !app.studio.request_pending()) {
            let route = if explaining { "analysis/explain/cancel" } else { "analysis/cancel" };
            app.studio.act(ui.ctx(), "POST", route, json!({}));
            ui.ctx().data_mut(|d| d.insert_temp(cancel_key, true));
        }
    } else if stale_plan {
        if primary(app, ui, "Replan in Setup", !locked) {
            *setup = true;
        }
    } else if !blocks.is_empty() && unfinished {
        let label = if failed > 0 {
            "Retry Failed"
        } else if has_results || paused {
            "Resume"
        } else {
            "Analyze All"
        };
        if primary(app, ui, label, can_run) {
            submit(app, ui, if failed > 0 { "retry" } else { "resume" }, None);
        }
        ui.horizontal(|ui| {
            if failed > 0 && blocks.iter().any(|b| b["status"] != "failed" && b["status"] != "completed") && action(app, ui, "Resume", can_run) {
                submit(app, ui, "resume", None);
            } else if selected && !has_results && action(app, ui, "Analyze Selected", can_run) {
                submit(app, ui, "selected", Some(&selection));
            }
            if can_continue && action(app, ui, "Continue to Script & Dub", !locked) {
                switch(app, "Script & Dub");
            }
        });
    } else if can_continue && primary(app, ui, "Continue to Script & Dub", !locked) {
        switch(app, "Script & Dub");
    }
}

#[allow(clippy::too_many_arguments)]
fn block_card(
    app: &mut FilmcraftApp,
    ui: &mut Ui,
    block: &Value,
    explaining: bool,
    busy: bool,
    locked: bool,
    can_run: bool,
    expanded: &mut String,
    reveal: bool,
) {
    let id = production::key(block);
    let state = block_status(&app.studio, block).to_owned();
    let ink = status_color(app.tokens.accent_hover, app.tokens.text_dim, &state);
    let selected = id == app.studio.selected;
    let has_detail = state != "pending";
    let opened = !busy && has_detail && id == expanded;
    let surface = app.tokens.control_surface;
    let accent = app.tokens.accent_hover;
    let fill = if selected { surface.lerp_to_gamma(accent, 0.13) } else { surface };
    let border = if selected { accent } else { app.tokens.control_border };
    Frame::new().fill(fill).stroke(Stroke::new(1., border)).corner_radius(5.).inner_margin(8.).show(ui, |ui| {
        ui.set_width(ui.available_width());
        let header = ui.allocate_ui_with_layout(vec2(ui.available_width(), 24.), Layout::right_to_left(Align::Center), |ui| {
            let mut toggle = false;
            if !busy && has_detail {
                let (glyph, tip) = if opened { (Icon::ChevronDown, "Collapse result") } else { (Icon::ChevronRight, "Expand result") };
                toggle = icon(app, ui, glyph, &format!("studio.visual.card.{id}.expand"), tip, true);
                if analyzed(block) {
                    let enabled = !locked && can_resize(&app.studio);
                    if icon(app, ui, Icon::Trash, &format!("studio.visual.card.{id}.reset"), "Reset block result", enabled) {
                        request_reset(app, ui, Some(id));
                    }
                    let tip = if state == "failed" { "Retry block" } else { "Re-analyze block" };
                    if icon(app, ui, Icon::Reset, &format!("studio.visual.card.{id}.retry"), tip, can_run) {
                        submit(app, ui, "selected", Some(id));
                    }
                }
            }
            let (rect, response) = ui.allocate_exact_size(vec2(ui.available_width(), 24.), Sense::click());
            ui.painter_at(rect).text(rect.left_center(), Align2::LEFT_CENTER, id, egui::FontId::proportional(13.), app.tokens.text);
            let response = response.on_hover_text("Select block and seek");
            app.auto.add_response(&format!("studio.visual.list.{id}"), &response, id);
            (toggle, response)
        });
        if reveal {
            ui.scroll_to_rect(header.response.rect, Some(Align::Min));
        }
        let mut body = false;
        ui.horizontal_wrapped(|ui| {
            body |= ui.add(Label::new(timing(block)).sense(Sense::click())).clicked();
            ui.label(RichText::new(status_label(&state)).color(ink).strong().size(11.));
            if busy && state == "processing" && (!preview(block).is_empty() || block["usable"] == true) {
                ui.weak("Previous result saved");
            }
        });
        let summary = preview(block);
        if !opened && !summary.is_empty() {
            let mut text = egui::text::LayoutJob::simple(summary.to_owned(), egui::FontId::proportional(12.5), app.tokens.text, ui.available_width());
            text.wrap.max_rows = 2;
            body |= ui.add(Label::new(text).sense(Sense::click())).clicked();
        } else if !opened && state == "failed" {
            ui.weak("The planned interval is available for retry.");
        }
        if header.inner.0 || header.inner.1.clicked() || body {
            let already_selected = app.studio.selected == id;
            if !already_selected || header.inner.1.clicked() || body {
                production::select(app, block);
            }
            if !busy {
                if opened && header.inner.0 {
                    expanded.clear();
                } else {
                    *expanded = id.to_owned();
                }
            }
        }
        if opened {
            if app.studio.visual_panel.detail_key.as_ref().is_some_and(|(_, _, key, _)| key == id)
                && let Some(detail) = app.studio.visual_panel.detail.clone()
            {
                ui.separator();
                match detail {
                    Ok(data) => detail_card(app, ui, id, &data, explaining, locked),
                    Err(error) => {
                        ui.weak(error);
                    }
                }
            } else {
                ui.weak("Loading result…");
            }
        }
    });
}

fn reset_id(studio: &Studio) -> egui::Id {
    egui::Id::unique(("analysis-reset", &studio.slug, explanation(studio)))
}

fn request_reset(app: &FilmcraftApp, ui: &Ui, block: Option<&str>) {
    ui.ctx().data_mut(|d| d.insert_temp(reset_id(&app.studio), block.map(str::to_owned)));
}

pub(super) fn track_trash(app: &mut FilmcraftApp, ui: &mut Ui) {
    let enabled = can_resize(&app.studio) && rows(&active(&app.studio)["blocks"]).iter().any(analyzed);
    if icon(app, ui, Icon::Trash, "studio.visual.track.reset", "Reset analysis results for this mode", enabled) {
        request_reset(app, ui, None);
    }
}

fn reset_dialog(app: &mut FilmcraftApp, ui: &Ui) {
    let id = reset_id(&app.studio);
    let Some(block) = ui.ctx().data(|d| d.get_temp::<Option<String>>(id)) else { return };
    if !can_resize(&app.studio) {
        ui.ctx().data_mut(|d| d.remove::<Option<String>>(id));
        return;
    }
    let explaining = explanation(&app.studio);
    let modal = egui::Modal::new(id).show(ui.ctx(), |ui| {
        ui.set_width(320.);
        ui.heading(block.as_ref().map_or_else(
            || {
                if explaining { "Reset Explanation results?".into() } else { "Reset Dubbing results?".into() }
            },
            |id| format!("Reset {id} result?"),
        ));
        ui.label("The result and review will move to the archive. The planned ranges, source media, and other mode’s results will stay in place.");
        ui.horizontal(|ui| {
            if action(app, ui, "Confirm Reset", true) {
                let mode = if explaining { "explain" } else { "visual" };
                let route = block.as_ref().map_or_else(|| format!("analysis/{mode}/reset"), |bid| format!("analysis/{mode}/blocks/{bid}/reset"));
                let body = json!({"fingerprint":fingerprint(&app.studio)});
                app.studio.act(ui.ctx(), "POST", &route, body);
                return true;
            }
            action(app, ui, "Cancel Reset", true)
        })
        .inner
    });
    if modal.inner || modal.should_close() {
        ui.ctx().data_mut(|d| d.remove::<Option<String>>(id));
    }
}

fn field(app: &mut FilmcraftApp, ui: &mut Ui, value: &mut Value, key: &str, title: &str, id: &str, editing: bool) {
    let mut content = val(value, key).to_owned();
    if !editing && content.trim().is_empty() {
        return;
    }
    ui.weak(title);
    if editing {
        let response = ui.add(TextEdit::multiline(&mut content).desired_width(f32::INFINITY).desired_rows(2).char_limit(8000));
        app.auto.add_response(&format!("studio.visual.review.{id}.{key}"), &response, title);
        if response.changed() {
            value[key] = json!(content);
        }
    } else {
        ui.add(Label::new(content).wrap());
    }
}

fn detail_card(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, detail: &Value, explaining: bool, locked: bool) {
    let result = &detail["result"];
    let review = &detail["review"];
    let token = val(review, "token");
    let saved = if explaining { &detail["editable_observations"] } else { &detail["editable_analysis"] };
    let error = result["last_attempt_error"].as_str().or(result["error"].as_str());
    if let Some(error) = error {
        ui.colored_label(ui.visuals().warn_fg_color, error);
    }
    if result.is_null() {
        if error.is_none() {
            ui.weak("No analysis result yet.");
        }
        return;
    }
    let draft_id = ui.make_persistent_id(("visual-review", &app.studio.slug, explaining, id, token));
    let draft = ui.ctx().data(|d| d.get_temp::<Value>(draft_id));
    let editing = draft.is_some() && !locked;
    let mut display = if editing { draft.unwrap_or_else(|| saved.clone()) } else { saved.clone() };
    let value = &mut display;

    ui.separator();
    let can_edit = !locked && !token.is_empty() && saved.is_object() && can_resize(&app.studio);
    let route = if explaining { format!("analysis/explain/blocks/{id}/review") } else { format!("analysis/blocks/{id}/review") };
    let approved = review["status"] == "approved";
    let mut keep_editing = editing;
    ui.horizontal_wrapped(|ui| {
        if editing {
            if action(app, ui, "Save Review", can_edit && value != saved) {
                let key = if explaining { "observations" } else { "analysis" };
                app.studio.act(ui.ctx(), "POST", &route, json!({"action":"save","token":token,(key):value}));
            }
            if action(app, ui, "Cancel Review", true) {
                keep_editing = false;
            }
        } else if saved.is_object() {
            ui.weak(if approved { "Approved" } else { review["status"].as_str().unwrap_or("Unreviewed") });
            if !locked && action(app, ui, "Edit Review", can_edit) {
                keep_editing = true;
            }
            if !locked && !approved && action(app, ui, "Approve", can_edit) {
                app.studio.act(ui.ctx(), "POST", &route, json!({"action":"approve","token":token}));
            }
        }
        if let Some(raw) = detail["raw_response"].as_str().filter(|s| !s.is_empty()) {
            let menu = ui.menu_button("...", |ui| {
                if action(app, ui, "Copy raw result", true) {
                    ui.ctx().copy_text(raw.to_owned());
                    ui.close();
                }
            });
            app.auto.add_response(&format!("studio.visual.card.{id}.menu"), &menu.response.on_hover_text("Result actions"), "Result actions");
        }
    });
    if explaining && saved.is_object() {
        for (key, title) in [("setting", "Setting"), ("actions", "Chronological actions"), ("sounds", "Audio context"), ("uncertainty", "Uncertainty")] {
            field(app, ui, value, key, title, id, editing);
        }
        let mut characters = rows(&value["characters"]).iter().filter_map(Value::as_str).collect::<Vec<_>>().join("\n");
        if editing {
            ui.weak("Characters · one description per line");
            let response = ui.add(TextEdit::multiline(&mut characters).desired_width(f32::INFINITY).desired_rows(2));
            app.auto.add_response(&format!("studio.visual.review.{id}.characters"), &response, "Characters");
            if response.changed() {
                value["characters"] = json!(characters.lines().map(str::trim).filter(|s| !s.is_empty()).collect::<Vec<_>>());
            }
        } else if !characters.is_empty() {
            ui.weak("Characters");
            ui.label(characters);
        }
        let context = rows(&detail["transcript_context"]);
        if !context.is_empty() {
            ui.collapsing(format!("Transcript context ({})", context.len()), |ui| {
                for row in context {
                    ui.label(val(row, "text"));
                }
            });
        }
    } else if !explaining && saved.is_object() {
        for (key, title) in [
            ("scene_situation", "Scene"),
            ("visible_actions", "Visible actions"),
            ("visible_characters", "Visible characters"),
            ("atmosphere", "Atmosphere"),
            ("uncertainty", "Uncertainty"),
        ] {
            field(app, ui, &mut value["scene"], key, title, id, editing);
        }
        if let Some(dialogues) = value["dialogues"].as_array_mut() {
            for (i, row) in dialogues.iter_mut().enumerate() {
                let line = &detail["lines"][i];
                let lid = val(row, "line_id").to_owned();
                ui.collapsing(format!("{lid} · {}", val(line, "speaker_id")), |ui| {
                    if let Some(text) = line["source_text"].as_str().or(line["original_text"].as_str()).or(line["text"].as_str()) {
                        ui.label(text);
                    }
                    for (key, title) in [
                        ("vocal_emotion", "Emotion"),
                        ("vocal_delivery", "Delivery"),
                        ("visual_context", "Reactions"),
                        ("observation", "Observation"),
                        ("uncertainty", "Uncertainty"),
                    ] {
                        field(app, ui, row, key, title, &lid, editing);
                    }
                });
            }
        }
    }

    if locked {
        return;
    }
    ui.ctx().data_mut(|d| {
        if keep_editing {
            d.insert_temp(draft_id, display);
        } else {
            d.remove::<Value>(draft_id);
        }
    });
}
