use super::{
    FilmcraftApp, Pending, Studio, Ui, Value, json, production, rows,
    sequence::{self, Stem},
    transcript_io, val,
};
use crate::icons::Icon;
use egui::{Align, Button, Color32, ComboBox, Frame, Id, Label, Rect, RichText, ScrollArea, Sense, Stroke, pos2, vec2};
use filmcraft_time::Tick;

pub(super) fn lines(studio: &Studio) -> &[Value] {
    let segments = &studio.data.segments;
    rows(if segments["workflow"]["managed"] == true { &segments["review_lines"] } else { &segments["lines"] })
}

pub(super) fn speaking(line: &Value, time: f64) -> bool {
    line["start"].as_f64().is_some_and(|start| start <= time) && line["end"].as_f64().is_some_and(|end| time < end)
}

pub(super) fn speaker_color(line: &Value) -> Option<Color32> {
    line["speaker_ref"].as_str().filter(|id| !id.is_empty())?;
    Color32::from_hex(line["speaker_color"].as_str()?).ok()
}

pub(super) fn select(app: &mut FilmcraftApp, id: &str, start: f64) {
    if app.studio.draft != app.studio.original && id != app.studio.selected {
        app.studio.message = "Save or discard the current script draft before selecting a different dialogue.".into();
        return;
    }
    if id != app.studio.selected {
        app.studio.selected = id.into();
        app.studio.original.clear();
        app.studio.draft.clear();
        app.studio.history = Value::Null;
    }
    app.stop_for_scrub();
    app.session.set_playhead(Tick::from_seconds_f64(start.max(0.)));
}

fn picker(auto: &mut crate::automation::Registry, ui: &mut Ui, label: &str, current: &str, options: &[(&str, &str)]) -> Option<String> {
    let mut chosen = None;
    let selected = options.iter().find(|(key, _)| *key == current).map_or(current, |(_, title)| *title);
    let width = ui.available_width();
    ui.horizontal(|ui| {
        let label_width = (width * 0.39).min(148.);
        ui.add_sized([label_width, 24.], Label::new(label).truncate().halign(Align::Min));
        let response = ComboBox::from_id_salt(label).selected_text(selected).truncate().width(ui.available_width().max(70.) - 14.).show_ui(ui, |ui| {
            for (id, title) in options {
                let choice = ui.selectable_label(*id == current, *title);
                auto.add_response(&format!("studio.option.{label}.{id}"), &choice, title);
                if choice.clicked() {
                    chosen = Some((*id).into());
                    ui.close();
                }
            }
        });
        auto.add_response(&format!("studio.setting.{label}"), &response.response, label);
    });
    chosen
}

fn settings(app: &mut FilmcraftApp, ui: &Ui, key: &str, value: Value) {
    let mut body = json!({"expected_revision":app.studio.data.project["project"]["revision"]});
    body[key] = value;
    app.studio.act(ui.ctx(), "POST", "prepare/settings", body);
}

fn chunk_duration(app: &mut FilmcraftApp, ui: &mut Ui, project: &Value) -> Option<u64> {
    let current = project["asr_window_seconds"].as_u64().unwrap_or(300).clamp(60, 900);
    let id = ui.make_persistent_id(("prepare-chunk-unit", &app.studio.slug));
    let mut minutes = ui.ctx().data(|d| d.get_temp::<bool>(id)).unwrap_or(true);
    let divisor = if minutes { 60. } else { 1. };
    let draft_id = id.with("draft");
    let (observed, draft) = ui.ctx().data(|d| d.get_temp::<(u64, f64)>(draft_id)).unwrap_or((current, current as f64));
    // DragValue commits text before focus is lost. Retain that draft across frames
    // until the existing project settings request acknowledges it (or Undo changes it).
    let mut amount = if observed == current { draft } else { current as f64 } / divisor;
    let mut changed = false;
    ui.horizontal(|ui| {
        ui.label("Chunk duration");
        let decrement = ui.add_enabled(current > 60, Button::new("−"));
        if decrement.clicked() {
            amount = ((current as f64 - divisor).max(60.)) / divisor;
            changed = true;
        }
        let input = ui.add(egui::DragValue::new(&mut amount).range(60. / divisor..=900. / divisor).speed(1. / divisor).max_decimals(3));
        app.auto.add("studio.chunk.duration", input.rect, "Chunk duration");
        changed |= input.drag_stopped() || input.lost_focus() && amount != current as f64 / divisor;
        if ui.add_enabled(current < 900, Button::new("+")).clicked() {
            amount = ((current as f64 + divisor).min(900.)) / divisor;
            changed = true;
        }
        let units = ComboBox::from_id_salt("chunk-unit").selected_text(if minutes { "min" } else { "s" }).show_ui(ui, |ui| {
            for (value, title) in [(false, "s"), (true, "min")] {
                let choice = ui.selectable_value(&mut minutes, value, title);
                app.auto.add_response(&format!("studio.chunk.unit.{title}"), &choice, title);
            }
        });
        app.auto.add_response("studio.chunk.unit", &units.response, "Duration unit");
    });
    ui.ctx().data_mut(|d| d.insert_temp(id, minutes));
    ui.ctx().data_mut(|d| d.insert_temp(draft_id, (current, amount * divisor)));
    if changed {
        let seconds = amount * divisor;
        if seconds.is_finite() && (seconds - seconds.round()).abs() < 0.0001 {
            return Some(seconds.round() as u64);
        } else {
            app.studio.message = "Enter a duration in whole seconds between 60 and 900.".into();
        }
    }
    None
}

fn action(app: &mut FilmcraftApp, ui: &mut Ui, title: &str, width: f32, primary: bool) -> bool {
    let mut button = Button::new(RichText::new(title).size(13.)).min_size(vec2(width, 34.));
    if primary {
        button = button.fill(app.tokens.accent);
    }
    let response = ui.add(button);
    let response = if app.studio.tab == 0 {
        response.on_hover_text("The UVR adapter computes both stems internally. Only requested output files replace the current results.")
    } else {
        response
    };
    app.auto.add_response(&format!("studio.action.{title}"), &response, title);
    response.clicked()
}

fn confirmation(app: &mut FilmcraftApp, ui: &Ui, title: &str, text: &str, action: &str, suffix: &str, body: Value) -> bool {
    let id = Id::unique(("prepare-confirm", suffix, &app.studio.slug));
    if !ui.ctx().data(|data| data.get_temp::<bool>(id)).unwrap_or(false) {
        return false;
    }
    let mut confirmed = false;
    let result = egui::Modal::new(id).show(ui.ctx(), |ui| {
        ui.heading(title);
        ui.add(Label::new(text).wrap());
        ui.add_space(8.);
        ui.horizontal(|ui| {
            let cancel = ui.button("Cancel");
            app.auto.add("studio.confirm.cancel", cancel.rect, "Cancel");
            if cancel.clicked() {
                ui.close();
            }
            let confirm = ui.add_enabled(!app.studio.request_pending() && !busy(app), Button::new(action));
            app.auto.add(&format!("studio.confirm.{suffix}"), confirm.rect, action);
            if confirm.clicked() {
                app.studio.act(ui.ctx(), "POST", suffix, body);
                confirmed = true;
                ui.close();
            }
        });
    });
    if result.should_close() {
        ui.ctx().data_mut(|data| data.remove::<bool>(id));
    }
    confirmed
}

fn request_confirmation(app: &FilmcraftApp, ui: &Ui, suffix: &str) {
    let id = Id::unique(("prepare-confirm", suffix, &app.studio.slug));
    ui.ctx().data_mut(|data| data.insert_temp(id, true));
}

fn target_id(app: &FilmcraftApp) -> Id {
    Id::unique(("prepare-separation-target", &app.studio.slug))
}

fn stem_dependency(app: &FilmcraftApp, role: Stem) -> Option<&str> {
    if sequence::edit_uses_stem(&app.session, &app.studio.slug, role) {
        return Some("An editing sequence references this stem. Remove the reference in Edit before changing this audio.");
    }
    app.studio.data.project["prepare"]["stem_dependencies"][role.key()].as_str()
}

fn stem_dialog_id(app: &FilmcraftApp) -> Id {
    Id::unique(("prepare-remove-stem", &app.studio.slug))
}

fn timeline_trash(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, label: &str) -> bool {
    let enabled = !app.studio.request_pending() && !busy(app);
    trash_button(app, ui, id, label, enabled, label)
}

pub(super) fn trash_button(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, label: &str, enabled: bool, hint: &str) -> bool {
    let response = ui.add_enabled(enabled, Button::new("").frame(false).min_size(vec2(21., 21.)))
        .on_hover_text(label).on_disabled_hover_text(hint);
    let red = ui.visuals().error_fg_color;
    crate::icons::paint(ui.painter(), response.rect.shrink(4.), Icon::Trash, if enabled { red } else { red.gamma_multiply(0.5) });
    app.auto.add_response(id, &response, label);
    response.clicked()
}

pub(super) fn stem_trash(app: &mut FilmcraftApp, ui: &mut Ui, role: Stem) {
    if timeline_trash(app, ui, &format!("studio.stem.{}.delete", role.key()), &format!("Delete {}", role.label())) {
        ui.ctx().data_mut(|d| d.insert_temp(stem_dialog_id(app), role));
    }
}

pub(super) fn transcript_trash(app: &mut FilmcraftApp, ui: &mut Ui) {
    if timeline_trash(app, ui, "studio.track.transcript.delete", "Delete transcript") {
        request_confirmation(app, ui, "prepare/remove-transcript");
    }
}

fn stem_dialog(app: &mut FilmcraftApp, ui: &Ui) {
    let id = stem_dialog_id(app);
    let Some(role) = ui.ctx().data(|d| d.get_temp::<Stem>(id)) else { return };
    let reason = stem_dependency(app, role).map(str::to_owned);
    let result = egui::Modal::new(id).show(ui.ctx(), |ui| {
        ui.heading(format!("Delete {}?", role.label()));
        ui.add(Label::new(reason.as_deref().unwrap_or("Only this stem will be moved to the project archive.")).wrap());
        ui.horizontal(|ui| {
            let cancel = ui.button(if reason.is_some() { "Close" } else { "Cancel" });
            app.auto.add("studio.confirm.cancel", cancel.rect, "Close");
            if cancel.clicked() {
                ui.close();
            }
            if reason.is_none() {
                let confirm = ui.add_enabled(!app.studio.request_pending() && !busy(app), Button::new("Delete stem"));
                app.auto.add(&format!("studio.confirm.delete.{}", role.key()), confirm.rect, "Delete stem");
                if confirm.clicked() {
                    app.stop_for_scrub();
                    app.studio.act(ui.ctx(), "POST", &format!("prepare/remove-stem/{}", role.key()), json!({}));
                    ui.ctx().data_mut(|d| d.insert_temp(target_id(app), role.key().to_owned()));
                    ui.close();
                }
            }
        });
    });
    if result.should_close() {
        ui.ctx().data_mut(|d| d.remove::<Stem>(id));
    }
}

fn separation(app: &mut FilmcraftApp, ui: &mut Ui) {
    let config = app.studio.data.project["project"]["separation"].clone();
    let expected = val(&config, "last_target");
    let initial = match (app.studio.stems, expected) {
        ([true, false], "both") => "background",
        ([false, true], "both") => "vocals",
        ([true, false], _) => "vocals",
        ([false, true], _) => "background",
        _ => "both",
    };
    let id = target_id(app);
    let mut target = ui.ctx().data(|d| d.get_temp::<String>(id)).unwrap_or_else(|| initial.into());
    let complete = Stem::ALL.into_iter().filter(|role| target == "both" || target == role.key()).all(|role| app.studio.stems[role.index()]);
    generated_tracks(app, ui);
    ui.add_space(4.);
    if complete {
        let header = egui::CollapsingHeader::new("Settings / Regenerate").id_salt(("separation-results", &app.studio.slug))
            .show(ui, |ui| separation_settings(app, ui, &config, &mut target));
        app.auto.add_response("studio.separation.regenerate", &header.header_response, "Settings / Regenerate");
    } else {
        separation_settings(app, ui, &config, &mut target);
    }
}

pub(super) fn request_model_catalog(studio: &mut Studio, ctx: &egui::Context) {
    if studio.separation_models.is_null()
        && studio.separation_query.is_none()
        && let Some(api) = studio.api.clone()
    {
        studio.separation_query = Some(Pending::spawn(ctx, move || api.get("/api/separation/models")));
    }
}

fn separation_settings(app: &mut FilmcraftApp, ui: &mut Ui, config: &Value, target: &mut String) {
    request_model_catalog(&mut app.studio, ui.ctx());
    let catalog = app.studio.separation_models.clone();
    if let Some(choice) = picker(&mut app.auto, ui, "Separation target", target, &[("both", "Both"), ("vocals", "Vocals"), ("background", "Background")]) {
        *target = choice;
        ui.ctx().data_mut(|d| d.insert_temp(target_id(app), target.clone()));
    }
    let mut chosen = [String::new(), String::new()];
    let mut model_change = None;
    let mut draw_models = |auto: &mut crate::automation::Registry, ui: &mut Ui, open: bool| {
        for (i, (name, setting, capability)) in
            [("Vocal model", "vocal_model", "vocal"), ("Background model", "background_model", "instrumental")].into_iter().enumerate()
        {
            let options: Vec<_> = rows(&catalog["models"])
                .iter()
                .filter(|m| m[capability] == true)
                .map(|m| (val(m, "filename"), m["name"].as_str().unwrap_or(val(m, "filename"))))
                .collect();
            let preferred = config[setting].as_str().unwrap_or(val(&catalog["defaults"], setting));
            let current = options.iter().find(|(id, _)| *id == preferred).or(options.first()).map(|(id, _)| (*id).to_owned());
            let label = current.as_deref().unwrap_or(if catalog.is_null() { "Discovering…" } else { "Unavailable" });
            let mut pick = None;
            if open {
                pick = picker(auto, ui, name, label, &options);
            }
            if let Some(model) = pick {
                model_change = Some((setting, model.clone()));
                chosen[i] = model;
            } else {
                chosen[i] = current.unwrap_or_default();
            }
        }
    };
    draw_models(&mut app.auto, ui, false);
    let mut allow_cpu = app.studio.data.project["project"]["separation_allow_cpu"].as_bool().unwrap_or(false);
    let mut cpu_changed = false;
    let separation_settings = egui::CollapsingHeader::new("Separation Settings").id_salt("prepare-separation-settings").show(ui, |ui| {
        draw_models(&mut app.auto, ui, true);
        ui.weak("Whole audio").on_hover_text("UVR divides the audio internally with overlap. This adapter has no configurable chunk duration.");
        let fallback = ui.checkbox(&mut allow_cpu, "Allow CPU fallback");
        app.auto.add_response("studio.separation.cpu", &fallback, "Allow CPU fallback");
        cpu_changed = fallback.changed();
    });
    app.auto.add("studio.settings.separation", separation_settings.header_response.rect, "Separation Settings");
    if let Some((key, model)) = model_change {
        settings(app, ui, key, json!(model));
    } else if cpu_changed {
        settings(app, ui, "separation_allow_cpu", json!(allow_cpu));
    }
    let cpu = app.studio.data.project["project"]["separation_allow_cpu"].as_bool().unwrap_or(false);
    ui.add_space(5.);
    let target_stems = Stem::ALL.into_iter().filter(|role| target.as_str() == "both" || target.as_str() == role.key());
    let replacing = target_stems.clone().any(|role| app.studio.stems[role.index()]);
    ui.horizontal(|ui| {
        let width = ui.available_width();
        ui.add_enabled_ui(target_stems.clone().all(|role| !chosen[role.index()].is_empty()), |ui| {
            let title = if replacing {
                "Re-run separation"
            } else {
                match target.as_str() {
                    "vocals" => "Generate vocals",
                    "background" => "Generate background",
                    _ => "Separate audio",
                }
            };
            if action(app, ui, title, (width * 0.54).max(125.), true) {
                if let Some(reason) = target_stems.clone().find_map(|role| app.studio.stems[role.index()].then(|| stem_dependency(app, role)).flatten()) {
                    app.studio.message = reason.into();
                } else {
                    app.stop_for_scrub();
                    app.studio.act(
                        ui.ctx(),
                        "POST",
                        "stages/separation/run",
                        json!({
                            "target":target.as_str(),"vocal_model":chosen[0],"background_model":chosen[1],"allow_cpu":cpu,"force":replacing
                        }),
                    );
                }
            }
        });
    });
    if let Some(error) = catalog["error"].as_str() {
        ui.weak(error);
        if ui.small_button("Refresh models").clicked() {
            app.studio.separation_models = Value::Null;
        }
    }
}

fn generated_tracks(app: &mut FilmcraftApp, ui: &mut Ui) {
    ui.separator();
    ui.strong("Generated tracks");
    for (i, name) in ["Vocals", "Background"].into_iter().enumerate() {
        ui.horizontal(|ui| {
            let (rect, _) = ui.allocate_exact_size(vec2(15., 15.), Sense::hover());
            crate::icons::paint(ui.painter(), rect, if i == 0 { Icon::Mic } else { Icon::Audio }, app.tokens.icon);
            ui.label(name);
            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                ui.weak(if app.studio.stems[i] { "Available in review" } else { "Not generated" });
            });
        });
    }
}

const LANGUAGES: &[(&str, &str)] = &[
    ("auto", "Auto Detect"), ("zh", "Chinese"), ("en", "English"),
    ("yue", "Cantonese"), ("ja", "Japanese"), ("ko", "Korean"),
];

fn asr_defaults(project: &Value) -> Value {
    let mode = project["dubbing_workflow"].as_str().or_else(|| project["speaker_mode"].as_str()).unwrap_or("single");
    json!({
        "dubbing_workflow": mode,
        "asr_engine": project["asr_engine"].as_str().filter(|id| !id.is_empty())
            .unwrap_or(if mode == "multi" { "moss" } else { "sensevoice" }),
        "asr_audio_source": project["asr_audio_source"].as_str().unwrap_or("auto"),
        "asr_language": project["asr_language"].as_str().filter(|language| !language.is_empty())
            .or_else(|| project["languages"]["source"].as_str().filter(|language| !language.is_empty())).unwrap_or("auto"),
        "asr_processing": project["asr_processing"].as_str().unwrap_or("full"),
        "asr_window_seconds": project["asr_window_seconds"].as_u64().unwrap_or(300),
    })
}

fn transcript_settings(app: &mut FilmcraftApp, ui: &mut Ui, mut config: Value, replacing: bool) -> Value {
    let mode = val(&config, "dubbing_workflow").to_owned();
    let language = val(&config, "asr_language").to_owned();
    let engine = val(&config, "asr_engine").to_owned();
    let source = val(&config, "asr_audio_source").to_owned();
    let catalog = app.studio.data.asr.clone();
    let installed = rows(&catalog["engines"]);
    let supports_language = |row: &Value, lang: &str| {
        row["languages"].as_array().is_none_or(|langs| langs.iter().any(|option| option == lang))
            || (row["id"] == "moss" && lang == "auto")
    };
    let mut sources = vec![("auto", "Auto"), ("original", "Original audio")];
    if app.studio.stems[0] {
        sources.push(("vocals", "Separated vocals"));
    } else if source == "vocals" {
        sources.push(("vocals", "Vocals unavailable"));
    }
    let vocals_missing = source == "vocals" && !app.studio.stems[0];
    let mut patch = json!({});
    if let Some(value) = picker(&mut app.auto, ui, "Audio source", &source, &sources) {
        patch["asr_audio_source"] = json!(value);
    }
    ui.horizontal_wrapped(|ui| {
        for (id, label, default_engine) in [("single", "Single Speaker", "sensevoice"), ("multi", "Multi Speaker", "moss")] {
            let supported = installed.iter().any(|row| row["id"] == default_engine && row["available"] == true);
            let radio = ui.add_enabled(supported, egui::RadioButton::new(mode == id, label))
                .on_disabled_hover_text("The required recognition engine is unavailable.");
            app.auto.add_response(&format!("studio.mode.{id}"), &radio, label);
            if radio.clicked() && mode != id {
                patch["dubbing_workflow"] = json!(id);
                patch["asr_engine"] = json!(default_engine);
                if !installed.iter().any(|row| row["id"] == default_engine && supports_language(row, &language)) {
                    app.studio.message = "Choose Chinese or Auto Detect before switching to Multi Speaker.".into();
                    if !replacing {
                        // The saved settings must always form a runnable combination.
                        patch = json!({});
                    }
                }
            }
        }
    });
    let header = egui::CollapsingHeader::new("Transcription Settings").id_salt("prepare-asr-settings").default_open(replacing).show(ui, |ui| {
        if engine == "moss" {
            ui.weak("MOSS recognizes Chinese only in this installation.")
                .on_hover_text("MOSS does not detect source language in this workflow. The saved language preference still applies when using SenseVoice.");
        } else if let Some(value) = picker(&mut app.auto, ui, "Source language", &language, LANGUAGES) {
            patch["asr_language"] = json!(value);
        }
        let engines: Vec<_> = installed.iter().filter(|row| row["available"] == true
            && (mode != "multi" || row["diarization"] == true) && supports_language(row, &language))
            .map(|row| (val(row, "id"), val(row, "label"))).collect();
        if let Some(value) = picker(&mut app.auto, ui, "ASR model", &engine, &engines) {
            patch["asr_engine"] = json!(value);
        }
        let processing = val(&config, "asr_processing");
        if let Some(value) = picker(&mut app.auto, ui, "Processing", processing, &[("full", "Whole audio"), ("windows", "Chunked")]) {
            patch["asr_processing"] = json!(value);
        }
        if processing == "windows" && let Some(seconds) = chunk_duration(app, ui, &config) {
            patch["asr_window_seconds"] = json!(seconds);
        }
    });
    app.auto.add_response("studio.settings.transcript", &header.header_response, "Transcription Settings");
    let compatible = installed.iter().any(|row| row["id"] == engine && row["available"] == true
        && (mode != "multi" || row["diarization"] == true) && supports_language(row, &language));
    if vocals_missing {
        ui.weak("Separated vocals are unavailable. Select Original audio or generate vocals.");
    } else if !compatible {
        ui.weak("Choose an installed ASR model that supports the source language and speaker mode.");
    }

    if let Some(fields) = patch.as_object().filter(|fields| !fields.is_empty()) {
        for (key, value) in fields {
            config[key] = value.clone();
        }
        if !replacing {
            let preview = transcript_preview_id(app);
            ui.ctx().data_mut(|d| d.insert_temp(preview, config.clone()));
            patch["expected_revision"] = app.studio.data.project["project"]["revision"].clone();
            let slug = app.studio.slug.clone();
            app.studio.request_with_scope(ui.ctx(), super::Scope::Progress, move |api| {
                api.send("POST", &format!("/api/projects/{slug}/prepare/settings"), patch)?;
                Ok((slug, false))
            });
        }
    }
    ui.add_enabled_ui(compatible && !vocals_missing && !app.studio.request_pending(), |ui| {
        if action(app, ui, if replacing { "Re-transcribe" } else { "Transcribe" }, 125., true) {
            if replacing {
                request_confirmation(app, ui, "prepare/retranscribe");
            } else {
                app.studio.act(ui.ctx(), "POST", "stages/transcribe_review/run", json!({}));
            }
        }
    });
    config
}

fn transcript_preview_id(app: &FilmcraftApp) -> Id {
    Id::unique(("prepare-asr-preview", &app.studio.slug))
}

fn follow_id(app: &FilmcraftApp) -> Id {
    Id::unique(("prepare-follow-playback", &app.studio.slug))
}

pub(super) fn follow_playback(app: &FilmcraftApp, ctx: &egui::Context) -> bool {
    ctx.data_mut(|d| d.get_persisted::<bool>(follow_id(app))).unwrap_or(true)
}

fn icon_button(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, label: &str, icon: Icon, enabled: bool) -> egui::Response {
    let response = ui.add_enabled(enabled, Button::new("").min_size(vec2(25., 24.))).on_hover_text(label);
    app.auto.add_response(id, &response, label);
    crate::icons::paint(ui.painter(), response.rect.shrink(5.), icon, app.tokens.icon);
    response
}

fn transcript_review(app: &mut FilmcraftApp, ui: &mut Ui, active: bool) {
    let count = lines(&app.studio).len();
    let config_id = ui.make_persistent_id(("prepare-rerun", &app.studio.slug));
    let mut config = ui.ctx().data(|d| d.get_temp::<Value>(config_id));
    let can_change = !active && !busy(app) && !app.studio.request_pending();
    ui.horizontal_wrapped(|ui| {
        ui.strong(format!("Transcript ({count})"));
        let mut follow = follow_playback(app, ui.ctx());
        let response = ui.checkbox(&mut follow, "Follow Playback");
        app.auto.add_response("studio.transcript.follow", &response, "Follow Playback");
        if response.changed() {
            ui.ctx().data_mut(|d| d.insert_persisted(follow_id(app), follow));
        }
        if icon_button(app, ui, "studio.transcript.settings", "Settings / Re-transcribe", Icon::Gear, can_change).clicked() {
            config = if config.is_some() { None } else { Some(asr_defaults(&app.studio.data.project["project"])) };
        }
        let menu = ui.menu_button("⋯", |ui| {
            for (id, label, format, copy) in transcript_io::ACTIONS {
                let action = ui.add_enabled(count > 0, Button::new(label));
                app.auto.add_response(&format!("studio.transcript.{id}"), &action, label);
                if action.clicked() {
                    let project = &app.studio.data.project["project"];
                    let language = project["languages"]["source"].as_str();
                    let text = transcript_io::render(lines(&app.studio), language, format);
                    if copy {
                        ui.ctx().copy_text(text);
                    } else {
                        let name = format!("{}-transcript", app.studio.slug);
                        if let Err(error) = transcript_io::save(&name, format, &text) {
                            app.studio.message = error;
                        }
                    }
                    ui.close();
                }
            }
            ui.separator();
            let clear = ui.add_enabled(can_change && count > 0, Button::new("Clear transcription…"));
            app.auto.add_response("studio.transcript.delete", &clear, "Clear transcription");
            if clear.clicked() {
                request_confirmation(app, ui, "prepare/remove-transcript");
                ui.close();
            }
        });
        app.auto.add_response("studio.transcript.actions", &menu.response, "Transcript actions");
    });
    if let Some(draft) = config.take() && !active {
        config = Some(ui.add_enabled_ui(can_change, |ui| transcript_settings(app, ui, draft, true)).inner);
    }
    let mut body = config.clone().unwrap_or_default();
    if body.is_object() {
        body["expected_revision"] = app.studio.data.project["project"]["revision"].clone();
    }
    ui.ctx().data_mut(|d| d.remove::<Value>(config_id));
    if let Some(draft) = config {
        ui.ctx().data_mut(|d| d.insert_temp(config_id, draft));
    }
    if confirmation(app, ui, "Re-transcribe the source?",
        "Runs recognition with these settings. If processing fails or is cancelled, the current transcript is restored.",
        "Re-transcribe", "prepare/retranscribe", body) {
        ui.ctx().data_mut(|d| d.remove::<Value>(config_id));
    }
    transcript_list(app, ui);
}

fn timestamp(seconds: f64) -> String {
    let ms = (seconds.max(0.) * 1000.).round() as u64;
    format!("{:02}:{:02}.{:03}", ms / 60_000, ms / 1000 % 60, ms % 1000)
}

fn transcript_list(app: &mut FilmcraftApp, ui: &mut Ui) {
    let data = app.studio.data.segments.clone();
    let list = rows(if data["workflow"]["managed"] == true { &data["review_lines"] } else { &data["lines"] });
    let project = &app.studio.data.project["project"];
    let multi = project["dubbing_workflow"] == "multi" || project["dubbing_workflow"].is_null() && project["speaker_mode"] == "multi";
    let time = app.session.playhead().seconds();
    let follow = follow_playback(app, ui.ctx());
    let spoken = follow.then(|| list.iter().find(|line| speaking(line, time))).flatten().map(|line| val(line, "line_id"));
    let id = ui.make_persistent_id(("transcript-review", &app.studio.slug));
    let edit_id = id.with("edit");
    let mut editing = ui.ctx().data(|d| d.get_temp::<String>(edit_id));
    let selected = app.studio.selected.clone();
    let focus = spoken.or(Some(selected.as_str()));
    let previous = ui.ctx().data(|d| d.get_temp::<String>(id));
    let keep_scrolled = focus != previous.as_deref() && editing.is_none() && !ui.input(|i| i.pointer.primary_down());
    let mut choose = None;
    ScrollArea::vertical().id_salt(id).auto_shrink([false, false]).show(ui, |ui| {
        for (number, line) in list.iter().enumerate() {
            let key = val(line, "line_id");
            let text = val(line, "source_text");
            let start = line["start"].as_f64().unwrap_or_default();
            let end = line["end"].as_f64().unwrap_or(start);
            let active = spoken == Some(key);
            let picked = key == selected;
            let t = app.tokens;
            let block = Frame::new().fill(if active { t.accent.gamma_multiply(0.22) } else { t.control_surface })
                .stroke(Stroke::new(1., if active || picked { t.accent_hover } else { t.control_border }))
                .corner_radius(5).inner_margin(8).show(ui, |ui| {
                    ui.set_min_width(ui.available_width());
                    ui.horizontal(|ui| {
                        let timecode = ui.add(Label::new(RichText::new(format!("{:02}   {} – {}", number + 1, timestamp(start), timestamp(end))).monospace()).sense(Sense::click()));
                        app.auto.add_response(&format!("studio.transcript.time.{key}"), &timecode, "Seek to transcript segment");
                        if timecode.clicked() {
                            choose = Some((key, start));
                        }
                        if multi && let Some(color) = speaker_color(line) {
                            ui.colored_label(color, val(line, "speaker_ref"));
                        }
                        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                            if icon_button(app, ui, &format!("studio.transcript.edit.{key}"), "Correct dialogue", Icon::Pen, !busy(app)).clicked() {
                                editing = Some(key.into());
                                choose = Some((key, start));
                            }
                        });
                    });
                    if editing.as_deref() == Some(key) {
                        let draft_id = edit_id.with((key, text));
                        let mut draft = ui.ctx().data(|d| d.get_temp::<String>(draft_id)).unwrap_or_else(|| text.to_owned());
                        let editor = ui.add(egui::TextEdit::multiline(&mut draft).desired_width(f32::INFINITY).desired_rows(2));
                        app.auto.add_response("studio.transcript.correction", &editor, "Correct dialogue");
                        if editor.changed() {
                            ui.ctx().data_mut(|d| d.insert_temp(draft_id, draft.clone()));
                        }
                        ui.horizontal(|ui| {
                            let save = ui.add_enabled(!app.studio.request_pending() && !busy(app) && draft.trim() != text && !draft.trim().is_empty(), Button::new("Save correction"));
                            app.auto.add_response("studio.transcript.save", &save, "Save correction");
                            if save.clicked() && super::valid_slug(key) {
                                app.studio.act(ui.ctx(), "PUT", &format!("prepare/transcript/{key}"), json!({"text":draft,"expected_text":text}));
                            }
                            let close = ui.small_button("Close");
                            app.auto.add_response("studio.transcript.close_edit", &close, "Close editor");
                            if close.clicked() {
                                ui.ctx().data_mut(|d| d.remove::<String>(draft_id));
                                editing = None;
                            }
                        });
                    } else {
                        let response = ui.with_layout(egui::Layout::top_down(Align::Min), |ui| {
                            ui.add(Label::new(text).wrap().halign(Align::Min).sense(Sense::click()))
                        }).inner;
                        app.auto.add_response(&format!("studio.transcript.{key}"), &response, text);
                        if response.clicked() {
                            choose = Some((key, start));
                        }
                    }
                }).response;
            if active {
                app.auto.add(&format!("studio.speaking.list.{key}"), block.rect.intersect(ui.clip_rect()), "Spoken dialogue");
            }
            if keep_scrolled && focus == Some(key) && !ui.clip_rect().contains_rect(block.rect) {
                block.scroll_to_me(Some(Align::Center));
            }
        }
    });
    ui.ctx().data_mut(|d| {
        d.insert_temp(id, focus.unwrap_or("").to_owned());
        d.remove::<String>(edit_id);
        if let Some(key) = editing {
            d.insert_temp(edit_id, key);
        }
    });
    if let Some((key, start)) = choose {
        select(app, key, start);
    }
}

fn busy(app: &FilmcraftApp) -> bool {
    rows(&app.studio.data.jobs["jobs"]).iter().any(|job| val(job, "slug") == app.studio.slug && matches!(val(job, "status"), "queued" | "running"))
}

fn current_job(app: &FilmcraftApp) -> Option<&Value> {
    let tool = if app.studio.tab == 0 { "stage.separation" } else { "stage.transcribe_review" };
    rows(&app.studio.data.jobs["jobs"]).iter().rev().find(|job| val(job, "slug") == app.studio.slug && val(job, "tool") == tool)
}

fn progress(app: &mut FilmcraftApp, ui: &mut Ui, job: &Value) {
    let id = ui.make_persistent_id(val(job, "job_id"));
    let status = val(job, "status");
    let running = matches!(status, "queued" | "running");
    if !running {
        if status == "failed" || status == "cancelled" {
            let message = job["error"]["reason"].as_str().unwrap_or("Processing was cancelled. You can try again.");
            ui.colored_label(if status == "failed" { ui.visuals().error_fg_color } else { app.tokens.text_dim }, message);
        }
        return;
    }
    let title = match status {
        "running" => "Running",
        "queued" => "Queued",
        "failed" => "Failed",
        "cancelled" => "Cancelled",
        other => other,
    };
    let now = ui.input(|input| input.time);
    let sample = job["elapsed_seconds"].as_u64().unwrap_or(0);
    let clock = id.with("elapsed");
    let (last_sample, sampled_at) = ui.ctx().data(|d| d.get_temp::<(u64, f64)>(clock)).unwrap_or((sample, now));
    let sampled_at = if last_sample == sample { sampled_at } else { now };
    ui.ctx().data_mut(|d| d.insert_temp(clock, (sample, sampled_at)));
    let elapsed = sample + if running { (now - sampled_at).max(0.) as u64 } else { 0 };
    let state = &app.studio.data.project["state"];
    let counters = &state["progress"];
    let expected_stage = if app.studio.tab == 0 { "separating" } else { "transcribing" };
    let current_stage = state["stage"] == expected_stage;
    let value = (running && current_stage && state["status"] == "running")
        .then(|| {
            let total = counters["total"].as_u64().filter(|total| *total > 0)?;
            Some((counters["done"].as_u64()? as f32 / total as f32).clamp(0., 1.))
        })
        .flatten();
    ui.horizontal(|ui| {
        let badge = format!("{elapsed} s");
        let (bar, _) = ui.allocate_exact_size(vec2((ui.available_width() - 68.).max(24.), 17.), Sense::hover());
        ui.painter().rect_filled(bar, 5., app.tokens.field_bg);
        if running {
            if let Some(fraction) = value {
                let draw = ui.ctx().animate_value_with_time(id.with("fill"), fraction, 0.22);
                ui.painter().rect_filled(Rect::from_min_size(bar.min, vec2(bar.width() * draw, bar.height())), 5., app.tokens.accent);
            } else {
                ui.ctx().animate_value_with_time(id.with("fill"), 0., 0.);
                let phase = (now * 0.85).fract() as f32;
                let width = bar.width() * 0.28;
                let x = bar.left() - width + phase * (bar.width() + width);
                let segment = Rect::from_min_size(pos2(x, bar.top()), vec2(width, bar.height())).intersect(bar);
                if segment.is_positive() {
                    ui.painter().rect_filled(segment, 5., app.tokens.accent);
                }
                ui.ctx().request_repaint_after(std::time::Duration::from_millis(16));
            }
            ui.ctx().request_repaint_after(std::time::Duration::from_millis(125));
        }
        let label = value.map_or_else(|| title.to_owned(), |fraction| format!("{title} · {:.0}%", fraction * 100.));
        let ink = if status == "failed" { ui.visuals().error_fg_color } else { app.tokens.text };
        ui.painter().text(bar.center(), egui::Align2::CENTER_CENTER, &label, egui::FontId::proportional(12.), ink);
        app.auto.add("studio.prepare.progress", bar, &label);
        let timer = ui.monospace(&badge);
        app.auto.add("studio.prepare.elapsed", timer.rect, &badge);
    });
    let label =
        job["error"]["reason"].as_str().or_else(|| (current_stage || running && state["status"] == "running").then(|| counters["label"].as_str()).flatten());
    if let Some(message) = label.filter(|label| !label.is_empty()) {
        let response = ui.add(Label::new(message).wrap());
        app.auto.add("studio.prepare.status", response.rect, message);
    }
    let cancellation = id.with("cancel");
    let stopping = ui.ctx().data(|d| d.get_temp::<bool>(cancellation)).unwrap_or(false);
    let can_cancel = status == "running" && state["status"] == "running";
    let cancel = ui.add_enabled(can_cancel && !app.studio.request_pending() && (!stopping || !app.studio.message.is_empty()),
        Button::new(if stopping { "Cancelling…" } else { "Cancel processing" }));
    app.auto.add_response("studio.prepare.cancel", &cancel, "Cancel processing");
    if cancel.clicked() {
        app.studio.act(ui.ctx(), "POST", "jobs/control", json!({"action":"cancel","job_id":job["job_id"]}));
        ui.ctx().data_mut(|d| d.insert_temp(cancellation, true));
    }
}

pub(super) fn controls(app: &mut FilmcraftApp, ui: &mut Ui) {
    ui.spacing_mut().item_spacing = vec2(7., 6.);
    ui.add_space(4.);
    let has_source = !app.studio.new_input && !app.studio.slug.is_empty();
    ui.horizontal(|ui| {
        let gap = ui.spacing().item_spacing.x;
        let width = ((ui.available_width() - gap) / 2.).max(1.);
        for (index, title) in ["Separation", "Transcript"].into_iter().enumerate() {
            let selected = app.studio.tab == index;
            let button = Button::selectable(selected, RichText::new(title).size(14.))
                .fill(if selected { app.tokens.accent } else { app.tokens.control_surface });
            let response = ui.add_sized([width, 32.], button);
            app.auto.add_response(&format!("studio.tab.{title}"), &response, title);
            if response.clicked() {
                app.studio.tab = index;
            }
        }
    });
    if !has_source {
        ScrollArea::vertical().show(ui, |ui| {
            production::import(app, ui);
            production::browse_video(app, ui, "Add Video");
        });
        return;
    }

    let job = current_job(app).cloned();
    let active = job.as_ref().is_some_and(|job| matches!(val(job, "status"), "queued" | "running"));
    if let Some(job) = &job {
        progress(app, ui, job);
    }
    if app.studio.tab == 0 {
        ScrollArea::vertical().id_salt("prepare-separation").show(ui, |ui| {
            if active {
                generated_tracks(app, ui);
            } else {
                ui.add_enabled_ui(!busy(app) && !app.studio.request_pending(), |ui| separation(app, ui));
            }
        });
    } else if !lines(&app.studio).is_empty() {
        transcript_review(app, ui, active);
    } else if !active {
        let preview = transcript_preview_id(app);
        let project = &app.studio.data.project["project"];
        let config = if app.studio.request_pending() {
            ui.ctx().data(|d| d.get_temp::<Value>(preview)).unwrap_or_else(|| asr_defaults(project))
        } else {
            ui.ctx().data_mut(|d| d.remove::<Value>(preview));
            asr_defaults(project)
        };
        ScrollArea::vertical().id_salt("prepare-transcription").show(ui, |ui| {
            ui.add_enabled_ui(!busy(app) && !app.studio.request_pending(), |ui| transcript_settings(app, ui, config, false));
        });
    }
    stem_dialog(app, ui);
    confirmation(app, ui, "Delete the current transcript?",
        "Archives dialogue and transcription results. The audio tracks are preserved.",
        "Delete transcript", "prepare/remove-transcript", json!({}));
}
