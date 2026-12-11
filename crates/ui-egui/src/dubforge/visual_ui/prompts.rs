use super::{FilmcraftApp, Icon, Ui, Value, action, icon, json, val};
use filmcraft_engine::autosave::AnalysisPromptPreset;

#[derive(Clone)]
struct Editor {
    id: Option<String>,
    name: String,
    prompt: String,
    confirm_delete: bool,
    error: String,
}

pub(in crate::dubforge) fn field(
    app: &mut FilmcraftApp,
    ui: &mut Ui,
    analysis: &Value,
    explaining: bool,
    writing: bool,
    options: &mut Value,
    preset: &mut String,
) {
    let title = match (writing, explaining) {
        (true, true) => "Default Narration",
        (true, false) => "Default Translation",
        (false, true) => "Default — Explanation",
        (false, false) => "Default — Dubbing",
    };
    let default = val(analysis, "default_prompt");
    let presets: Vec<_> = app.session.prefs.analysis_prompt_presets.iter().filter(|p| p.explanation == explaining && p.writing == writing).cloned().collect();
    let custom = options["prompt_mode"] == "custom";
    let entry = presets.iter().find(|p| p.id == *preset && custom);
    let label = if custom { entry.map_or("Saved custom prompt", |p| p.name.as_str()) } else { title };
    let current = if custom { val(options, "custom_prompt") } else { default }.to_owned();
    let dialog_id = egui::Id::unique(("analysis-prompt-preset", &app.studio.slug, explaining, writing));
    let mut draft = ui.ctx().data(|data| data.get_temp::<Editor>(dialog_id));
    ui.strong(if writing { "Writing prompt" } else { "Analysis prompt preset" });
    ui.horizontal(|ui| {
        let width = (ui.available_width() - 2. * (26. + ui.spacing().item_spacing.x)).max(48.);
        // The native combo's width is a minimum. Fit the selected name before it can expand the row.
        let text_width = (width - ui.spacing().icon_width - 2. * ui.spacing().button_padding.x - ui.spacing().item_spacing.x).max(1.);
        let mut text = egui::text::LayoutJob::simple(label.to_owned(), egui::TextStyle::Button.resolve(ui.style()), ui.visuals().text_color(), text_width);
        text.wrap.max_rows = 1;
        text.wrap.break_anywhere = true;
        let label_galley = ui.fonts_mut(|fonts| fonts.layout_job(text));
        let combo =
            egui::ComboBox::from_id_salt("analysis-preset-select").width(width).selected_text(egui::WidgetText::Galley(label_galley)).show_ui(ui, |ui| {
                let built_in = ui.selectable_label(!custom, title);
                app.auto.add_response("studio.visual.prompt.default", &built_in, title);
                if built_in.clicked() {
                    preset.clear();
                    options["prompt_mode"] = json!("default");
                    options["custom_prompt"] = json!("");
                }
                for row in &presets {
                    let selected = entry.is_some_and(|p| p.id == row.id) && row.prompt == current;
                    let choice = ui.add(egui::Button::selectable(selected, &row.name).truncate()).on_hover_text(&row.name);
                    app.auto.add_response(&format!("studio.visual.prompt.preset.{}", row.name), &choice, &row.name);
                    if choice.clicked() {
                        preset.clone_from(&row.id);
                        options["prompt_mode"] = json!("custom");
                        options["custom_prompt"] = json!(row.prompt);
                    }
                }
            });
        app.auto.add_response("studio.visual.prompt.combo", &combo.response.on_hover_text(label), "Analysis prompt preset");
        if icon(app, ui, Icon::Plus, "studio.visual.prompt.new", "New custom prompt", true) {
            draft = Some(Editor { id: None, name: String::new(), prompt: current.clone(), confirm_delete: false, error: String::new() });
        }
        let (symbol, tooltip) = if entry.is_some() { (Icon::Pen, "Edit prompt preset") } else { (Icon::Info, "View effective prompt") };
        if icon(app, ui, symbol, "studio.visual.prompt.edit", tooltip, !current.is_empty()) {
            if let Some(entry) = entry {
                draft = Some(Editor {
                    id: Some(entry.id.clone()),
                    name: entry.name.clone(),
                    prompt: entry.prompt.clone(),
                    confirm_delete: false,
                    error: String::new(),
                });
            } else {
                ui.ctx().data_mut(|data| data.insert_temp(dialog_id.with("view"), true));
            }
        }
    });
    if entry.is_some_and(|p| p.prompt != current) {
        ui.weak("Using the saved project prompt. Select this preset again to apply its latest text.");
    }
    if ui.ctx().data(|data| data.get_temp::<bool>(dialog_id.with("view"))).unwrap_or(false) {
        let response = egui::Modal::new(dialog_id.with("view")).show(ui.ctx(), |ui| {
            ui.set_width(390.);
            ui.heading(label);
            egui::ScrollArea::vertical().max_height(270.).show(ui, |ui| {
                ui.label(&current);
            });
            action(app, ui, "Close prompt", true)
        });
        if response.inner || response.should_close() {
            ui.ctx().data_mut(|data| data.remove::<bool>(dialog_id.with("view")));
        }
    }
    let Some(mut editor) = draft else { return };
    let response = egui::Modal::new(dialog_id).show(ui.ctx(), |ui| {
        ui.set_width(410.);
        ui.heading(if editor.id.is_some() { "Edit custom prompt" } else { "New custom prompt" });
        ui.label("Preset name");
        let name = ui.add(egui::TextEdit::singleline(&mut editor.name).desired_width(f32::INFINITY).char_limit(120));
        app.auto.add_response("studio.visual.prompt.name", &name, "Preset name");
        ui.label("Prompt text");
        egui::ScrollArea::vertical().max_height(210.).show(ui, |ui| {
            let text = ui.add(egui::TextEdit::multiline(&mut editor.prompt).desired_width(f32::INFINITY).desired_rows(7).char_limit(3000));
            app.auto.add_response("studio.visual.prompt.text", &text, "Prompt text");
        });
        if !editor.error.is_empty() {
            ui.colored_label(ui.visuals().error_fg_color, &editor.error);
        }
        if editor.confirm_delete {
            ui.label("Delete the preset from your library? Projects keep their saved prompt text.");
        }
        ui.horizontal(|ui| {
            if editor.confirm_delete {
                if action(app, ui, "Confirm Delete Preset", true) {
                    let mut next = app.session.prefs.clone();
                    next.analysis_prompt_presets.retain(|p| Some(&p.id) != editor.id.as_ref());
                    match app.session.set_prefs(next) {
                        Ok(()) => return true,
                        Err(error) => editor.error = error.to_string(),
                    }
                }
            } else {
                let name = editor.name.trim();
                let duplicate = presets.iter().any(|p| Some(&p.id) != editor.id.as_ref() && p.name.eq_ignore_ascii_case(name));
                if duplicate {
                    ui.weak("A preset already uses this name.");
                }
                if action(app, ui, "Save Preset", !duplicate && !name.is_empty() && !editor.prompt.trim().is_empty()) {
                    let mut next = app.session.prefs.clone();
                    let id = editor.id.clone().unwrap_or_else(|| {
                        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
                        format!("{:x}", now.as_nanos())
                    });
                    let entry = AnalysisPromptPreset { id: id.clone(), explanation: explaining, name: name.into(), prompt: editor.prompt.clone(), writing };
                    if let Some(slot) = next.analysis_prompt_presets.iter_mut().find(|p| p.id == id) {
                        *slot = entry;
                    } else {
                        next.analysis_prompt_presets.push(entry);
                    }
                    match app.session.set_prefs(next) {
                        Ok(()) => {
                            if editor.id.is_none() {
                                *preset = id;
                                options["prompt_mode"] = json!("custom");
                                options["custom_prompt"] = json!(editor.prompt);
                            }
                            return true;
                        }
                        Err(error) => editor.error = error.to_string(),
                    }
                }
                if editor.id.is_some() && action(app, ui, "Delete Preset", true) {
                    editor.confirm_delete = true;
                }
            }
            action(app, ui, "Cancel Preset", true)
        })
        .inner
    });
    let close = response.inner || response.should_close();
    ui.ctx().data_mut(|data| {
        if close {
            data.remove::<Editor>(dialog_id);
        } else {
            data.insert_temp(dialog_id, editor);
        }
    });
}
