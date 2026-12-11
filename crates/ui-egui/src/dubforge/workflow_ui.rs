use super::{FilmcraftApp, Pending, Studio, Ui, Value, json, production, rows, sequence, val};
use egui::{Align, Button, Color32, ComboBox, DragValue, Frame, Label, RichText, Sense, Stroke, TextEdit, vec2};
use filmcraft_time::Tick;

#[path = "evidence_ui.rs"]
mod evidence_ui;

const TRANSLATION: &str =
    "Translate every exported dialogue into the target language. Keep names and meaning, write spoken dialogue, and use the source durations to guide pacing.";
const NARRATION: &str = "Write chronological narration for the selected target language. Describe only what is supported by the observed events and audio.";
const TRANSLATION_CONTRACT: &str = "Return one JSON object with target and lines. Copy the target language code and include exactly one {id, speaker, text} per exported ID. Keep each speaker. Put only the translation in text. Do not return new timings or source fields. The project preserves its source segment timing.";

#[derive(Default)]
pub(super) struct Exchange {
    pasted: String,
    exported: Value,
    query: Option<Pending<Value>>,
    error: String,
    explicit: Option<(String, Tick)>,
    remove: Vec<String>,
    delete_script: bool,
    delete_segments: Vec<String>,
    replacement_revision: Option<u64>,
    reveal: bool,
    correction: Option<String>,
    evidence: evidence_ui::Evidence,
}

fn button(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, title: &str, enabled: bool, primary: bool) -> bool {
    let mut control = Button::new(title).min_size(vec2(if primary { ui.available_width() } else { 0. }, if primary { 33. } else { 25. }));
    if primary {
        control = control.fill(app.tokens.accent);
    }
    let response = if primary { ui.vertical_centered(|ui| ui.add_enabled(enabled, control)).inner } else { ui.add_enabled(enabled, control) };
    app.auto.add_response(id, &response, title);
    response.clicked()
}

fn explaining(studio: &Studio) -> bool {
    super::visual_ui::explanation(studio)
}

pub(super) fn ready(studio: &Studio) -> bool {
    studio.data.segments["workflow"]["ready"] == true && (studio.data.segments["workflow"]["narration"] == true) == explaining(studio)
}

fn job(studio: &Studio) -> Option<&Value> {
    rows(&studio.data.jobs["jobs"]).iter().rev().find(|j| j["slug"] == studio.slug && val(j, "tool").starts_with("tts."))
}

pub(super) fn busy(studio: &Studio) -> bool {
    matches!(job(studio).map(|j| val(j, "status")), Some("running" | "queued"))
}

pub(super) fn remember_selection(app: &mut FilmcraftApp) {
    app.studio.exchange.explicit = Some((app.studio.selected.clone(), app.session.playhead()));
    app.studio.exchange.reveal = true;
}

pub(super) fn clear_selection(app: &mut FilmcraftApp) {
    app.studio.exchange.explicit = None;
    if app.studio.draft == app.studio.original {
        app.studio.selected.clear();
    }
}

/// Ask for confirmation before archiving these takes. The timeline's Delete key, a take's
/// context menu and a generated track's header all go through the same question.
pub(super) fn ask_remove(app: &mut FilmcraftApp, ids: Vec<String>) {
    app.studio.exchange.remove = ids;
}

/// True while the archive question is open, so a shortcut never reopens or restarts it.
pub(super) fn awaiting_remove(app: &FilmcraftApp) -> bool {
    !app.studio.exchange.remove.is_empty()
}

/// Delete on the Script and Dub timeline: ask to archive every selected take that still has audio.
pub(super) fn remove_selected(app: &mut FilmcraftApp) {
    if awaiting_remove(app) {
        return;
    }
    let targets: Vec<String> = app
        .studio
        .selected_dialogues
        .iter()
        .filter(|id| {
            rows(&app.studio.data.takes["takes"])
                .iter()
                .any(|take| take["line_id"].as_str() == Some(id.as_str()) && take["audio_missing"] != true)
        })
        .cloned()
        .collect();
    if !targets.is_empty() {
        ask_remove(app, targets);
    }
}

pub(super) fn current(app: &FilmcraftApp) -> Option<&Value> {
    let playhead = app.session.playhead();
    let lines = rows(&app.studio.data.segments["lines"]);
    if !app.playback.playing
        && let Some((id, time)) = &app.studio.exchange.explicit
        && *time == playhead
    {
        return lines.iter().find(|line| production::key(line) == id);
    }
    lines.iter().find(|line| super::prepare::speaking(line, playhead.seconds()))
}

fn target(studio: &Studio, id: &str) -> String {
    rows(&studio.data.script["script"]["lines"])
        .iter()
        .find(|row| production::key(row) == id)
        .map(|row| row["target_tagged_text"].as_str().or(row["target_text"].as_str()).unwrap_or(""))
        .unwrap_or("")
        .to_owned()
}

fn status(studio: &Studio, id: &str, text: &str) -> &'static str {
    let take = rows(&studio.data.takes["takes"]).iter().find(|row| row["line_id"] == id);
    if busy(studio) && studio.data.project["state"]["current_line"] == id {
        "Generating"
    } else if studio.data.script["read_only"] == true || !ready(studio) {
        "Needs review"
    } else if take.is_some_and(|take| take["translation_stale"] == true) {
        "Needs regeneration"
    } else if take.is_some_and(sequence::valid_take) {
        "Generated"
    } else if take.is_some_and(|take| take["status"] == "failed") {
        "Failed"
    } else if text.trim().is_empty() {
        "Needs review"
    } else {
        "Pending"
    }
}

pub(super) fn time_label(row: &Value) -> String {
    let short = |sec: f64| {
        let s = (sec.max(0.) * 100.).round() as u64;
        format!("{:02}:{:02}.{:02}", s / 6000, (s / 100) % 60, s % 100)
    };
    format!("{}–{}", short(row["start"].as_f64().unwrap_or(0.)), short(row["end"].as_f64().unwrap_or(0.)))
}

pub(super) fn imported(studio: &Studio) -> bool {
    (studio.data.segments["workflow"]["narration"] == true) == explaining(studio) && studio.data.script["stats"]["filled"].as_u64().unwrap_or(0) > 0
}

pub(super) fn conflicting_job(studio: &Studio) -> bool {
    rows(&studio.data.jobs["jobs"]).iter().any(|j| j["slug"] == studio.slug && matches!(val(j, "status"), "running" | "queued"))
}

pub(super) fn script_trash(app: &mut FilmcraftApp, ui: &mut Ui, id: &str) {
    let used = !explaining(&app.studio) && sequence::has_edit_references(&app.session, &app.studio.slug);
    let enabled = !used && !conflicting_job(&app.studio) && !app.studio.request_pending() && app.studio.draft == app.studio.original;
    let hint = if used {
        "Generated dialogue is used in Edit. Use a separate project for a replacement script."
    } else {
        "Finish the active job or save your text draft first."
    };
    if super::prepare::trash_button(app, ui, id, "Delete Script", enabled, hint) {
        app.studio.exchange.delete_segments.clear();
        app.studio.exchange.delete_script = true;
    }
}

fn script_toolbar(app: &mut FilmcraftApp, ui: &mut Ui) {
    let available = !app.studio.request_pending() && !conflicting_job(&app.studio) && app.studio.draft == app.studio.original;
    for (label, command, icon, enabled) in [
        ("Undo", "edit.undo", crate::icons::Icon::Undo, app.session.history.can_undo()),
        ("Redo", "edit.redo", crate::icons::Icon::Redo, app.session.history.can_redo()),
    ] {
        let response =
            ui.add_enabled(available && enabled, Button::new("").frame(false).min_size(vec2(21., 21.))).on_hover_text(label).on_disabled_hover_text(label);
        crate::icons::paint(ui.painter(), response.rect.shrink(4.), icon, if available && enabled { app.tokens.text } else { app.tokens.text_dim });
        app.auto.add_response(&format!("studio.script.{command}"), &response, label);
        if response.clicked() {
            app.stop_for_scrub();
            if let Err(error) = crate::menus::invoke(app, ui.ctx(), command, json!({})) {
                app.studio.message = error;
            }
        }
    }
}

pub(super) fn script(app: &mut FilmcraftApp, ui: &mut Ui) {
    poll_exchange(app, ui);
    delete_dialog(app, ui);
    let explaining = explaining(&app.studio);
    let lines = rows(&app.studio.data.segments["lines"]).to_vec();
    let imported = imported(&app.studio);
    let slug = app.studio.slug.clone();
    let id = egui::Id::unique(("script-workspace", &slug));
    ui.spacing_mut().item_spacing.y = 6.;
    ui.horizontal(|ui| {
        ui.weak("Active workflow");
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
            let label = if explaining { "Explanation" } else { "Dubbing" };
            if imported || app.studio.exchange.correction.is_some() {
                ui.strong(label);
            } else {
                let enabled = !app.studio.request_pending() && !conflicting_job(&app.studio)
                    && app.studio.exchange.query.is_none();
                ui.add_enabled_ui(enabled, |ui| {
                    let combo = ComboBox::from_id_salt("script-workflow").selected_text(label).show_ui(ui, |ui| {
                        for (mode, title, selected) in [("dubbing", "Dubbing", !explaining), ("explanation", "Explanation", explaining)] {
                            let row = ui.selectable_label(selected, title);
                            app.auto.add_response(&format!("studio.script.workflow.{mode}"), &row, title);
                            if row.clicked() && !selected {
                                let revision = app.studio.data.project["project"]["revision"].clone();
                                app.studio.exchange.error.clear();
                                app.studio.exchange.exported = Value::Null;
                                app.studio.act(ui.ctx(), "POST", "analysis/visual/mode", json!({"mode":mode,"expected_revision":revision}));
                            }
                        }
                    });
                    app.auto.add_response("studio.script.workflow", &combo.response, label);
                });
            }
        });
    });
    if !imported || app.studio.exchange.correction.is_some() || app.studio.exchange.replacement_revision.is_some() {
        ui.horizontal(|ui| {
            if let Some(id) = &app.studio.exchange.correction {
                ui.strong(format!("Exchange {id}"));
                if button(app, ui, "studio.exchange.cancel-correction", "Cancel", app.studio.exchange.query.is_none(), false) {
                    app.studio.exchange.correction = None;
                }
            } else if app.studio.exchange.replacement_revision.is_some() {
                ui.strong("Replace Narration");
                if button(app, ui, "studio.exchange.cancel-replacement", "Cancel", app.studio.exchange.query.is_none(), false) {
                    app.studio.exchange.replacement_revision = None;
                    app.studio.exchange.error.clear();
                    app.studio.exchange.pasted.clear();
                }
            } else {
                ui.strong("Script Exchange");
            }
            script_toolbar(app, ui);
        });
        egui::ScrollArea::vertical().id_salt(id.with("exchange")).show(ui, |ui| exchange(app, ui, explaining, &lines));
        return;
    }
    Frame::new().fill(app.tokens.control_surface).corner_radius(4.).inner_margin(5.).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        ui.horizontal(|ui| {
            ui.strong("Script Imported");
            let revision = app.studio.data.script["script"]["revision"].as_u64();
            let can_replace = revision.is_some() && !conflicting_job(&app.studio)
                && !app.studio.request_pending() && app.studio.draft == app.studio.original;
            if explaining && button(app, ui, "studio.script.replace", "Replace Narration…", can_replace, false) {
                app.studio.exchange.replacement_revision = revision;
                app.studio.exchange.error.clear();
                app.studio.exchange.pasted.clear();
            }
            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| script_trash(app, ui, "studio.script.delete"));
        });
    });
    let generated = rows(&app.studio.data.takes["takes"]).iter().filter(|take| sequence::valid_take(take)).count();
    ui.label(format!("{} dialogues · {generated} generated", lines.len()));
    let (mut search, mut filter, mut follow) =
        ui.ctx().data(|d| d.get_temp::<(String, String, bool)>(id)).unwrap_or_else(|| (String::new(), "All".into(), true));
    ui.horizontal(|ui| {
        let width = (ui.available_width() - 92.).max(75.);
        let input = ui.add(TextEdit::singleline(&mut search).desired_width(width).hint_text("Find a dialogue"));
        app.auto.add_response("studio.script.search", &input, "Find a dialogue");
        ComboBox::from_id_salt("script-filter").width(75.).selected_text(&filter).show_ui(ui, |ui| {
            for name in ["All", "Generated", "Pending", "Failed", "Needs review", "Needs regeneration"] {
                ui.selectable_value(&mut filter, name.into(), name);
            }
        });
    });
    ui.horizontal(|ui| {
        let control = ui.checkbox(&mut follow, "Follow playback");
        app.auto.add_response("studio.script.follow", &control, "Follow playback");
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
            ui.with_layout(egui::Layout::left_to_right(Align::Center), |ui| script_toolbar(app, ui));
        });
    });
    let previous = ui.ctx().data(|d| d.get_temp::<String>(id.with("focus"))).unwrap_or_default();
    let edit = ui.ctx().data(|d| d.get_temp::<String>(id.with("edit"))).unwrap_or_default();
    let edit = if edit == app.studio.selected { edit } else { String::new() };
    let reveal = std::mem::take(&mut app.studio.exchange.reveal);
    let focus = if !edit.is_empty() {
        edit.clone()
    } else if reveal || !follow {
        app.studio.selected.clone()
    } else {
        current(app).map_or_else(String::new, |line| production::key(line).to_owned())
    };
    let search_lower = search.to_lowercase();
    egui::ScrollArea::vertical().id_salt(id.with("cards")).show(ui, |ui| {
        for line in &lines {
            let lid = production::key(line);
            let text = target(&app.studio, lid);
            let state = status(&app.studio, lid, &text);
            if lid != edit
                && ((!search_lower.is_empty() && !lid.to_lowercase().contains(&search_lower) && !text.to_lowercase().contains(&search_lower))
                    || (filter != "All" && filter != state))
            {
                continue;
            }
            let selected = focus == lid;
            let ink = match state {
                "Generated" => Color32::from_rgb(113, 183, 152),
                "Failed" => ui.visuals().error_fg_color,
                "Needs review" | "Needs regeneration" => ui.visuals().warn_fg_color,
                "Generating" => app.tokens.accent_hover,
                _ => app.tokens.text_dim,
            };
            let a = app.tokens.accent_hover;
            let surface = app.tokens.control_surface;
            let frame = Frame::new()
                .fill(if selected { surface.lerp_to_gamma(a, 0.15) } else { surface })
                .stroke(Stroke::new(1., if selected { a } else { app.tokens.control_border }))
                .corner_radius(5.)
                .inner_margin(8.)
                .show(ui, |ui| {
                    ui.set_min_width(ui.available_width());
                    if ui.available_width() > 240. {
                        ui.horizontal(|ui| {
                            ui.strong(lid);
                            ui.weak(time_label(line));
                            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                                ui.label(RichText::new(state).color(ink).size(11.));
                            });
                        });
                    } else {
                        ui.horizontal_wrapped(|ui| {
                            ui.strong(lid);
                            ui.weak(time_label(line));
                            ui.label(RichText::new(state).color(ink).size(11.));
                        });
                    }
                    let editing = lid == edit && app.studio.selected == lid;
                    if editing {
                        let input = ui.add(TextEdit::multiline(&mut app.studio.draft).desired_width(f32::INFINITY).desired_rows(2));
                        app.auto.add_response(&format!("studio.script.edit.{lid}"), &input, "Edit script text");
                        let wants_focus = ui.ctx().data_mut(|d| d.remove_temp::<bool>(id.with("edit-focus"))).unwrap_or(false);
                        if wants_focus {
                            input.request_focus();
                        }
                        ui.horizontal_wrapped(|ui| {
                            if button(
                                app,
                                ui,
                                "studio.script.line.save",
                                "Save",
                                !app.studio.request_pending() && !busy(&app.studio) && app.studio.draft != app.studio.original,
                                false,
                            ) && let Some((route, body)) = app.studio.draft_write()
                            {
                                let slug = app.studio.slug.clone();
                                app.studio.request(ui.ctx(), move |api| {
                                    api.send("PUT", &route, body)?;
                                    Ok((slug, false))
                                });
                            }
                            if button(
                                app,
                                ui,
                                "studio.script.line.close",
                                if app.studio.draft == app.studio.original { "Done" } else { "Discard draft" },
                                !app.studio.request_pending(),
                                false,
                            ) {
                                app.studio.draft = app.studio.original.clone();
                                ui.ctx().data_mut(|d| d.remove::<String>(id.with("edit")));
                            }
                        });
                    } else {
                        let label = if text.trim().is_empty() { "Add script text" } else { &text };
                        let response = ui.add(Label::new(label).wrap().sense(Sense::click())).on_hover_text("Click to edit this dialogue");
                        app.auto.add_response(&format!("studio.script.card.{lid}"), &response, label);
                        if response.clicked() {
                            select_card(app, ui, line, true);
                        }
                    }
                });
            if selected && (previous != focus || reveal) && !ui.clip_rect().contains_rect(frame.response.rect) {
                ui.scroll_to_rect_animation(frame.response.rect, Some(Align::Center), egui::style::ScrollAnimation::none());
            }
            if selected && ui.clip_rect().intersects(frame.response.rect) {
                app.auto.add(&format!("studio.script.active.{lid}"), frame.response.rect.intersect(ui.clip_rect()), "Active dialogue");
            }
            frame.response.context_menu(|ui| clip_menu(app, ui, lid, false));
        }
    });
    ui.ctx().data_mut(|d| {
        d.insert_temp(id, (search, filter, follow));
        d.insert_temp(id.with("focus"), focus);
    });
}

fn select_card(app: &mut FilmcraftApp, ui: &Ui, line: &Value, edit: bool) {
    production::select(app, line);
    if app.studio.selected != production::key(line) {
        return;
    }
    if edit && ready(&app.studio) && !busy(&app.studio) {
        let id = egui::Id::unique(("script-workspace", &app.studio.slug));
        ui.ctx().data_mut(|d| {
            d.insert_temp(id.with("edit"), app.studio.selected.clone());
            d.insert_temp(id.with("edit-focus"), true);
        });
    }
}

pub(super) fn take_controls_enabled(app: &FilmcraftApp) -> bool {
    !busy(&app.studio) && !app.studio.request_pending() && ready(&app.studio) && app.studio.draft == app.studio.original
}

pub(super) fn restore_take(app: &mut FilmcraftApp, ctx: &egui::Context, id: &str, take: &Value) {
    if take_controls_enabled(app) && let Some(archive) = take["restore_id"].as_str() {
        app.studio.act(ctx, "POST", &format!("takes/{id}/history/{archive}/restore"), json!({}));
    }
}

pub(super) fn clip_menu(app: &mut FilmcraftApp, ui: &mut Ui, id: &str, generated: bool) {
    let line = rows(&app.studio.data.segments["lines"]).iter().find(|l| production::key(l) == id).cloned();
    let Some(line) = line else { return };
    let enabled = !busy(&app.studio) && !app.studio.request_pending() && ready(&app.studio) && app.studio.draft == app.studio.original;
    if button(app, ui, "studio.script.reveal", "Reveal in Script", true, false) {
        select_card(app, ui, &line, false);
        let key = egui::Id::unique(("script-workspace", &app.studio.slug)).with("focus");
        ui.ctx().data_mut(|d| d.remove::<String>(key));
        ui.close();
    }
    if button(app, ui, "studio.script.edit-context", "Edit Script", enabled, false) {
        select_card(app, ui, &line, true);
        ui.close();
    }
    if !generated
        && !explaining(&app.studio)
        && target(&app.studio, id).trim().is_empty()
        && button(app, ui, "studio.script.exchange-context", "Exchange this dialogue", enabled, false)
    {
        app.studio.exchange.correction = Some(id.into());
        app.studio.exchange.exported = Value::Null;
        app.studio.exchange.pasted.clear();
        app.studio.exchange.error.clear();
        ui.close();
    }
    let take = rows(&app.studio.data.takes["takes"]).iter().find(|row| row["line_id"] == id).cloned();
    // Timeline multi-selection: an action on a selected take applies to every selected take. The rows are cloned
    // above, so acting on `app.studio` below does not hold a borrow of the take list.
    let mut targets: Vec<String> = app.studio.selected_dialogues.iter().cloned().collect();
    if targets.len() < 2 || !targets.iter().any(|selected| selected == id) {
        targets = vec![id.to_owned()];
    }
    if explaining(&app.studio) {
        let title = if targets.len() > 1 { format!("Delete {} Narration Segments…", targets.len()) } else { "Delete Narration Segment…".into() };
        if button(app, ui, "studio.script.remove-segments", &title, enabled && !conflicting_job(&app.studio), false) {
            app.studio.exchange.delete_segments = targets.clone();
            app.studio.exchange.delete_script = true;
            ui.close();
        }
    }
    let count = targets.len();
    let regenerate = generated || take.as_ref().is_some_and(sequence::valid_take);
    let action = if regenerate {
        ("studio.tts.regenerate-context", "Regenerate Audio", "tts/regenerate")
    } else {
        ("studio.tts.generate-context", "Generate Audio", "tts/generate")
    };
    let can_generate =
        enabled && speech_guard(&app.studio, ui).is_none() && preset_ready(&app.studio, &line) && !target(&app.studio, id).trim().is_empty() && app.studio.data.tts_settings["validation_error"].is_null();
    let title = if count > 1 { format!("{} ({count} takes)", action.1) } else { action.1.to_owned() };
    if button(app, ui, action.0, &title, can_generate, false) {
        if count > 1 {
            // The selected model and voice apply to this batch, as they do to one line.
            app.studio.act(ui.ctx(), "POST", "tts/generate", json!({"line_ids":targets,"force":true}));
        } else {
            app.studio.act(ui.ctx(), "POST", action.2, json!({"line_id":id}));
        }
        ui.close();
    }
    if let Some(take) = &take {
        let choices = rows(&take["available_takes"]);
        if !choices.is_empty() {
            let menu = ui.menu_button("Take History", |ui| {
                for choice in choices {
                    let Some(number) = choice["take_number"].as_u64() else { continue; };
                    let active = choice["active"] == true;
                    let title = if active { format!("✓  T{number} · Active") } else { format!("    T{number}") };
                    let response = ui.add_enabled(enabled && !active, egui::Button::new(title));
                    app.auto.add_response(&format!("studio.take.history.{id}.{number}"), &response, "Restore take");
                    if response.clicked() {
                        restore_take(app, ui.ctx(), id, choice);
                        ui.close();
                    }
                }
            });
            app.auto.add_response("studio.take.history-context", &menu.response, "Take History");
        }
    }
    if generated {
        let title = if count > 1 { format!("Delete {count} Takes") } else { "Delete Audio".to_owned() };
        if button(app, ui, "studio.tts.remove-context", &title, enabled, false) {
            app.studio.exchange.remove = targets;
            ui.close();
        }
    }
}

fn delete_dialog(app: &mut FilmcraftApp, ui: &Ui) {
    if app.studio.exchange.delete_script {
        let id = egui::Id::unique(("delete-script", &app.studio.slug));
        let modal = egui::Modal::new(id).show(ui.ctx(), |ui| {
            let explanation = explaining(&app.studio);
            let subset = !app.studio.exchange.delete_segments.is_empty();
            ui.heading(if subset { "Delete selected narration?" } else { "Clear script?" });
            ui.label(if explanation {
                "Archives affected takes. Source media, analysis and manually edited clips stay available."
            } else {
                "Clear the translated script and archive its generated audio. The source transcript, speaker mapping and dialogue timings stay available."
            });
            ui.horizontal(|ui| {
                let enabled = !conflicting_job(&app.studio) && !app.studio.request_pending()
                    && (explanation || !sequence::has_edit_references(&app.session, &app.studio.slug));
                if button(app, ui, "studio.script.delete.confirm", if subset { "Delete Segments" } else { "Clear Script" }, enabled, false) {
                    let mut body = json!({"expected_revision":app.studio.data.script["script"]["revision"]});
                    if subset {
                        body["line_ids"] = json!(app.studio.exchange.delete_segments);
                    }
                    app.studio.act(
                        ui.ctx(),
                        "POST",
                        "script/remove",
                        body,
                    );
                    app.studio.exchange.exported = Value::Null;
                    app.studio.exchange.pasted.clear();
                    app.studio.exchange.error.clear();
                    return true;
                }
                ui.button("Cancel").clicked()
            })
            .inner
        });
        if modal.inner || modal.should_close() {
            app.studio.exchange.delete_script = false;
            app.studio.exchange.delete_segments.clear();
        }
    }
    if app.studio.exchange.remove.is_empty() {
        return;
    }
    let remove = app.studio.exchange.remove.clone();
    let modal = egui::Modal::new(egui::Id::unique(("archive-raw-take", &app.studio.slug))).show(ui.ctx(), |ui| {
        ui.heading("Delete generated audio?");
        ui.label(if remove.len() > 1 {
            format!("{} dialogues stay in the script. Their current audio will move to take history.", remove.len())
        } else {
            format!("{} stays in the script. Its current audio will move to take history.", remove[0])
        });
        ui.horizontal(|ui| {
            if button(app, ui, "studio.tts.remove.confirm", "Archive audio", !busy(&app.studio) && !app.studio.request_pending(), false) {
                app.studio.act(ui.ctx(), "POST", "takes/remove", json!({"line_ids":remove}));
                return true;
            }
            ui.button("Cancel").clicked()
        })
        .inner
    });
    if modal.inner || modal.should_close() {
        app.studio.exchange.remove.clear();
    }
}

fn poll_exchange(app: &mut FilmcraftApp, ui: &Ui) {
    let exchange = &mut app.studio.exchange;
    let Some(result) = exchange.query.as_ref().and_then(Pending::poll) else { return };
    exchange.query = None;
    match result {
        Ok(reply) if reply["operation"] == "copy" => {
            exchange.exported = reply["doc"].clone();
            if let Some(payload) = reply["clipboard"].as_str() {
                ui.ctx().copy_text(payload.to_owned());
            }
            app.studio.message = "Script exchange data copied.".into();
        }
        Ok(reply) if reply["ok"] == true => {
            exchange.correction = None;
            exchange.replacement_revision = None;
            exchange.pasted.clear();
            exchange.exported = Value::Null;
            if let Some(tail) = rows(&reply["adjustments"]).iter().find(|item| item["reason"] == "source_end_clamped")
                && let (Some(from), Some(to)) = (tail["from"].as_f64(), tail["to"].as_f64())
            {
                app.studio.message = format!("Imported narration. {} end adjusted from {from:.6} s to {to:.6} s.",
                    val(tail, "external_id"));
            }
            app.studio.refresh(ui.ctx());
        }
        Ok(reply) => {
            exchange.error = rows(&reply["errors"])
                .iter()
                .map(|error| {
                    let id = val(error, "line_id");
                    format!("{}{}", if id.is_empty() { String::new() } else { format!("{id} · ") }, val(error, "message"))
                })
                .collect::<Vec<_>>()
                .join("\n");
        }
        Err(error) => exchange.error = error,
    }
}

fn exchange(app: &mut FilmcraftApp, ui: &mut Ui, explanation: bool, lines: &[Value]) {
    let project = app.studio.data.project["project"].clone();
    let language = val(&project["languages"], "target");
    ui.horizontal_wrapped(|ui| {
        ui.strong("Target language");
        let can_change = !busy(&app.studio) && !app.studio.request_pending() && app.studio.data.script["stats"]["filled"].as_u64().unwrap_or(0) == 0;
        ui.add_enabled_ui(can_change, |ui| {
            let languages = [
                ("en", "English"),
                ("hi", "Hindi"),
                ("zh", "Chinese"),
                ("ja", "Japanese"),
                ("ko", "Korean"),
                ("fr", "French"),
                ("de", "German"),
                ("es", "Spanish"),
                ("pt", "Portuguese"),
                ("ar", "Arabic"),
                ("it", "Italian"),
                ("ru", "Russian"),
                ("pa", "Punjabi"),
                ("bn", "Bengali"),
                ("ur", "Urdu"),
                ("id", "Indonesian"),
            ];
            let title = languages.iter().find(|(id, _)| *id == language).map_or(language, |(_, label)| *label);
            let combo = ComboBox::from_id_salt("script-language").selected_text(title).show_ui(ui, |ui| {
                for (id, name) in languages {
                    let row = ui.selectable_label(id == language, name);
                    app.auto.add_response(&format!("studio.exchange.language.{id}"), &row, name);
                    if row.clicked() && id != language {
                        app.studio.exchange.exported = Value::Null;
                        app.studio.act(ui.ctx(), "POST", "settings", json!({"expected_revision":project["revision"],"target_language":id}));
                    }
                }
            });
            app.auto.add_response("studio.exchange.language", &combo.response, title);
        });
    });
    let key = format!("{}|{}", super::folder(&app.studio.slug).display(), explanation);
    let applied = app.session.prefs.applied_writing_prompts.get(&key).cloned();
    let (mut options, mut preset) = applied.as_ref().map_or_else(
        || (json!({"prompt_mode":"default","custom_prompt":""}), String::new()),
        |snapshot| (json!({"prompt_mode":"custom","custom_prompt":snapshot.text}), snapshot.preset_id.clone()),
    );
    let instructions = if explanation { NARRATION } else { TRANSLATION };
    super::visual_ui::prompts::field(app, ui, &json!({"default_prompt":instructions}), explanation, true, &mut options, &mut preset);
    let next = (options["prompt_mode"] == "custom")
        .then(|| filmcraft_engine::autosave::AppliedWritingPrompt { preset_id: preset, text: val(&options, "custom_prompt").into() });
    if next != applied {
        let mut prefs = app.session.prefs.clone();
        if let Some(snapshot) = next {
            prefs.applied_writing_prompts.insert(key, snapshot);
        } else {
            prefs.applied_writing_prompts.remove(&key);
        }
        if let Err(error) = app.session.set_prefs(prefs) {
            app.studio.message = error.to_string();
        }
    }
    let source = if explanation {
        let valid = app.studio.data.explain["usable"].as_u64().unwrap_or(0);
        format!("{valid} analyzed blocks")
    } else {
        format!("{} source segments", lines.len())
    };
    Frame::new().fill(app.tokens.control_surface).corner_radius(4.).inner_margin(8.).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        ui.weak("Available source data");
        ui.label(source);
    });
    let can_copy = !app.studio.request_pending()
        && app.studio.exchange.query.is_none()
        && if explanation { app.studio.data.explain["usable"].as_u64().unwrap_or(0) > 0 } else { ready(&app.studio) && !lines.is_empty() };
    let prompt = if options["prompt_mode"] == "custom" { val(&options, "custom_prompt") } else { instructions }.to_owned();
    let custom = if options["prompt_mode"] == "custom" { prompt.as_str() } else { "" };
    evidence_ui::show(app, ui, explanation, can_copy, &prompt, custom);
    ui.separator();
    ui.strong("Import Script");
    egui::ScrollArea::vertical().id_salt("script-json-input").max_height(94.).show(ui, |ui| {
        let input = ui.add(
            TextEdit::multiline(&mut app.studio.exchange.pasted)
                .desired_width(f32::INFINITY)
                .desired_rows(4)
                .char_limit(2_000_000)
                .hint_text("Paste Script JSON\nPaste the response from your external writing tool."),
        );
        app.auto.add_response("studio.exchange.output", &input, "Paste Script JSON");
        if input.changed() {
            app.studio.exchange.error.clear();
        }
    });
    let can_import = !busy(&app.studio)
        && !app.studio.request_pending()
        && app.studio.exchange.query.is_none()
        && app.studio.draft == app.studio.original
        && !app.studio.exchange.pasted.trim().is_empty()
        && (explanation || app.studio.exchange.exported["context"].is_object());
    let label = if app.studio.exchange.replacement_revision.is_some() { "Replace Narration" } else { "Import Script" };
    if button(app, ui, "studio.exchange.save", label, can_import, true) {
        query_exchange(app, ui, explanation, None);
    }
    if app.studio.exchange.query.is_some() {
        ui.spinner();
    }
    if !app.studio.exchange.error.is_empty() {
        egui::ScrollArea::vertical().id_salt("script-json-errors").max_height(108.).show(ui, |ui| {
            let response = ui.colored_label(ui.visuals().error_fg_color, &app.studio.exchange.error);
            app.auto.add_response("studio.exchange.error", &response, &app.studio.exchange.error);
        });
    }
    ui.weak(if explanation {
        "Use source-video times. Paste a segments list with start, end, and text. AI Visual evidence is optional."
    } else {
        "Copy data for the required segment IDs and speakers. The source timing stays fixed."
    });
}

fn query_exchange(app: &mut FilmcraftApp, ui: &Ui, explanation: bool, copy: Option<(bool, String)>) {
    let Some(api) = app.studio.api.clone() else { return };
    let exchange = &mut app.studio.exchange;
    let slug = app.studio.slug.clone();
    let output = exchange.pasted.clone();
    let correction = exchange.correction.clone();
    let revision = exchange.replacement_revision;
    let context = exchange.exported["context"].clone();
    exchange.error.clear();
    exchange.query = Some(Pending::spawn(ui.ctx(), move || {
        let root = format!("/api/projects/{slug}");
        if let Some((with_prompt, writing_prompt)) = copy {
            let doc = if explanation {
                api.send("POST", &format!("{root}/analysis/explain/export"), json!({}))?
            } else {
                let body = correction.map_or_else(|| json!({}), |id| json!({"line_ids":[id]}));
                api.send("POST", &format!("{root}/script/exchange/export"), body)?
            };
            let data = if explanation { &doc } else { &doc["input"] };
            let text = serde_json::to_string_pretty(data).map_err(|e| e.to_string())?;
            let contract = if explanation { val(&doc, "narration_prompt") } else { TRANSLATION_CONTRACT };
            let language = if explanation { val(&doc, "target_language") } else { val(data, "target") };
            let payload = if with_prompt { format!("{writing_prompt}\n\nTarget language: {language}\n{contract}\n\n{text}") } else { text };
            return Ok(json!({"operation":"copy","doc":doc,"clipboard":payload}));
        }
        if explanation {
            let body: Value = serde_json::from_str(&output).map_err(|e| format!("Invalid narration JSON: {e}"))?;
            let path = format!("{root}/analysis/narration");
            let path = revision.map_or_else(|| path.clone(), |revision| format!("{path}?expected_revision={revision}"));
            return api.send("POST", &path, body);
        } else {
            let mut body = json!({"context":context,"output":output});
            let validated = api.send("POST", &format!("{root}/script/exchange/validate"), body.clone())?;
            if validated["ok"] != true {
                return Ok(validated);
            }
            body["validation_token"] = validated["validation_token"].clone();
            api.send("POST", &format!("{root}/script/exchange/save"), body)?;
        }
        Ok(json!({"ok":true}))
    }));
}

fn property(ui: &mut Ui, label: &str, value: impl Into<egui::WidgetText>) -> egui::Response {
    ui.horizontal(|ui| {
        ui.weak(label);
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| ui.add(Label::new(value).truncate()));
    })
    .response
}

fn preset_voices(studio: &Studio) -> &[Value] {
    let model = &studio.data.project["project"]["tts_engine"];
    let settings = &studio.data.tts_settings;
    if &settings["engine"] == model {
        return rows(&settings["preset_voices"]);
    }
    rows(&studio.data.engines["engines"]).iter().find(|item| &item["id"] == model && item["cloning"] == false).map_or(&[], |item| rows(&item["builtin_voices"]))
}

fn speaker_key<'a>(studio: &Studio, line: &'a Value) -> &'a str {
    if explaining(studio) || studio.data.project["project"]["dubbing_workflow"] == "single" { "NARRATOR" } else { val(line, "speaker_ref") }
}

fn speech_guard(studio: &Studio, ui: &Ui) -> Option<String> {
    let engine = val(&studio.data.project["project"], "tts_engine");
    let source = egui::Id::unique(("tts-source", &studio.slug, engine));
    let cloud = engine.starts_with("cloud-");
    let browsing = ui.ctx().data(|d| d.get_temp::<bool>(source)).unwrap_or(cloud);
    if cloud != browsing {
        return Some(if browsing { "Select a Cloud API model before generating." } else { "Select a local model before generating." }.into());
    }
    if !cloud { return None; }
    let active = rows(&studio.data.engines["engines"]).iter().find(|item| item["id"] == engine);
    let Some(active) = active else { return Some("Refresh cloud models, then select a configured model.".into()); };
    if active["available"] != true {
        return Some(active["reason"].as_str().unwrap_or("This cloud model is unavailable.").into());
    }
    let provider = egui::Id::unique(("tts-provider", &studio.slug, engine));
    if ui.ctx().data(|d| d.get_temp::<String>(provider)).is_some_and(|id| active["provider_id"] != id) {
        return Some("Choose a model for the selected provider.".into());
    }
    let free = egui::Id::unique(("tts-free", &studio.slug));
    if ui.ctx().data(|d| d.get_temp::<bool>(free)).unwrap_or(true) && active["free"] != true {
        return Some("Choose a verified free model, or turn off Free Models Only.".into());
    }
    if studio.data.tts_settings["options"]["voice_mode"] == "clone" {
        let project = &studio.data.project["project"];
        let assigned = if explaining(studio) {
            project["narration_voice_profile"].is_string() || project["voice"]["profile_id"].is_string()
        } else if project["dubbing_workflow"] == "single" {
            studio.data.cast["assignments"]["NARRATOR"].is_string() || project["voice"]["profile_id"].is_string()
        } else {
            studio.data.cast["capabilities"]["assignment_complete"] == true
        };
        if !assigned { return Some("Assign a Voice Library reference before generating.".into()); }
    }
    None
}

fn preset_ready(studio: &Studio, line: &Value) -> bool {
    let voices = preset_voices(studio);
    voices.is_empty() || voices.contains(&studio.data.tts_settings["preset_assignments"][speaker_key(studio, line)])
        || (voices.len() == 1 && voices.first().is_some_and(|voice| voice == "Provider default"))
}

fn dialogue_properties(app: &mut FilmcraftApp, ui: &mut Ui, shown: Option<&Value>, active: bool, editable: bool) {
    Frame::new().fill(app.tokens.control_surface).stroke(Stroke::new(1., app.tokens.control_border)).inner_margin(8.).corner_radius(5.).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        let line = shown.unwrap_or(&Value::Null);
        let lid = production::key(line);
        let project = app.studio.data.project["project"].clone();
        let narration = explaining(&app.studio);
        let narrator = narration || project["dubbing_workflow"] == "single";
        let speaker = if shown.is_some() { speaker_key(&app.studio, line) } else { "" };
        let cast = app.studio.data.cast.clone();
        let speaker_name =
            rows(&cast["speakers"]).iter().find(|r| r["id"] == speaker).map(|r| val(r, "name")).filter(|s| !s.is_empty()).unwrap_or(if shown.is_none() {
                "—"
            } else if narrator {
                "Narrator"
            } else {
                speaker
            });
        let current = if lid.is_empty() { "—" } else { lid };
        let header = property(ui, "Current dialogue", RichText::new(current).strong());
        app.auto.add("studio.tts.properties.dialogue", header.rect, current);
        property(ui, "Speaker", if speaker_name.is_empty() { "Unassigned" } else { speaker_name });
        let select_model = speech_guard(&app.studio, ui).is_some_and(|reason| reason.starts_with("Select") || reason.starts_with("Choose") || reason.starts_with("Refresh"));
        ui.horizontal(|ui| {
            ui.strong("Assigned voice");
            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                let presets = preset_voices(&app.studio);
                let preset = !presets.is_empty();
                let (mut assignments, profile, choices) = if preset {
                    let assignments = app.studio.data.tts_settings["preset_assignments"].as_object().cloned().unwrap_or_default();
                    let default = if presets.len() == 1 && presets.first().is_some_and(|v| v == "Provider default") { "Provider default" } else { "" };
                    let profile = assignments.get(speaker).and_then(Value::as_str).unwrap_or(default).to_owned();
                    let choices = presets
                        .iter()
                        .filter_map(Value::as_str)
                        .map(|id| {
                            let mut name = id.to_owned();
                            if let Some(first) = name.get_mut(..1) {
                                first.make_ascii_uppercase();
                            }
                            (id.to_owned(), name)
                        })
                        .collect::<Vec<_>>();
                    (assignments, profile, choices)
                } else {
                    let assignments = if narration { Default::default() } else { cast["assignments"].as_object().cloned().unwrap_or_default() };
                    let profile = project
                        .get("narration_voice_profile")
                        .filter(|_| narration)
                        .or_else(|| assignments.get(speaker))
                        .and_then(Value::as_str)
                        .or_else(|| narrator.then(|| project["voice"]["profile_id"].as_str()).flatten())
                        .unwrap_or("")
                        .to_owned();
                    let choices =
                        rows(&app.studio.data.voices["profiles"]).iter().map(|row| (val(row, "id").to_owned(), val(row, "name").to_owned())).collect();
                    (assignments, profile, choices)
                };
                let title = choices
                    .iter()
                    .find(|(id, _)| id == &profile)
                    .map_or(if preset { "Choose a built-in voice" } else { "Choose a library voice" }, |(_, name)| name.as_str());
                let title = if shown.is_none() { "—" } else if select_model { "Select a model" } else { title };
                ui.add_enabled_ui(active && editable && !select_model && !speaker.is_empty(), |ui| {
                    let combo =
                        ComboBox::from_id_salt("script-shared-voice").width(ui.available_width().max(72.)).truncate().selected_text(title).show_ui(ui, |ui| {
                            for (id, name) in &choices {
                                let response = ui.selectable_label(id == &profile, name);
                                app.auto.add_response(&format!("studio.tts.voice.{id}"), &response, name);
                                if response.clicked() && id != &profile {
                                    assignments.insert(speaker.into(), json!(id));
                                    let mut body = json!({"expected_revision":project["revision"],"assignments":assignments,"bind_narrator":narrator});
                                    if preset {
                                        body["preset_engine"] = project["tts_engine"].clone();
                                    }
                                    app.studio.act(ui.ctx(), "POST", "voice-assignments", body);
                                    ui.close();
                                }
                            }
                        });
                    let scope = if narrator { "Voice for the narrator" } else { "Voice for this speaker across all assigned dialogue" };
                    app.auto.add_response("studio.tts.voice", &combo.response.on_hover_text(scope), title);
                });
            });
        });
        let engine = &project["tts_engine"];
        let can_clone = rows(&app.studio.data.engines["engines"]).iter()
            .any(|model| &model["id"] == engine && model["cloning"] == true);
        let clone_mode = app.studio.data.tts_settings["options"]["voice_mode"] != "builtin" || preset_voices(&app.studio).is_empty();
        if can_clone && clone_mode {
            ui.horizontal_wrapped(|ui| {
                let problem = speech_guard(&app.studio, ui);
                super::cloud_ui::custom_voice(app, ui, speaker, narration, active && editable && problem.as_ref().is_none_or(|e| e.starts_with("Assign")));
                super::cloud_ui::project_preview(app, ui, active && editable && problem.is_none());
            });
        }
        ui.separator();
        let planned = shown.map(|line| line["end"].as_f64().unwrap_or(0.) - line["start"].as_f64().unwrap_or(0.));
        let take = rows(&app.studio.data.takes["takes"]).iter().find(|take| take["line_id"] == lid);
        let actual = take.and_then(|take| take["natural_duration_s"].as_f64());
        let difference = actual.zip(planned).map(|(actual, planned)| actual - planned);
        let warning = ui.visuals().warn_fg_color;
        let overrun = difference.is_some_and(|difference| difference > 0.005);
        let stale = take.is_some_and(|take| !sequence::valid_take(take));
        let length = |value: Option<f64>| value.map_or_else(|| "—".into(), |value| format!("{value:.2} s"));
        property(ui, "Planned duration", length(planned));
        let color = if stale || overrun {
            warning
        } else if actual.is_some() {
            Color32::from_rgb(113, 183, 152)
        } else {
            ui.visuals().text_color()
        };
        property(ui, "Generated duration", RichText::new(length(actual)).color(color));
        let difference = difference.map_or_else(|| "—".into(), |value| format!("{value:+.2} s"));
        property(ui, "Difference", RichText::new(difference).color(if overrun { warning } else { ui.visuals().text_color() }));

        let error = take.and_then(|take| take["regeneration_error"]["reason"].as_str().or(take["error"]["reason"].as_str()));
        let (notice, tone) = if !active {
            (if shown.is_some() { "Playhead outside a dialogue" } else { "No dialogue selected" }, app.tokens.text_dim)
        } else if let Some(error) = error {
            (error, ui.visuals().error_fg_color)
        } else if stale {
            ("Previous audio requires regeneration", warning)
        } else {
            (" ", app.tokens.text_dim)
        };
        let notice_row = ui.add(Label::new(RichText::new(notice).color(tone)).truncate());
        app.auto.add_response("studio.tts.properties.notice", &notice_row.on_hover_text(notice), notice);
    });
}

pub(super) fn generation(app: &mut FilmcraftApp, ui: &mut Ui) {
    ui.spacing_mut().item_spacing.y = 6.;
    let running = busy(&app.studio);
    let chosen = current(app).cloned();
    let properties = egui::Id::unique(("tts-properties", &app.studio.slug));
    let last = properties.with(explaining(&app.studio));
    let shown = if let Some(line) = &chosen {
        ui.ctx().data_mut(|data| data.insert_temp(last, production::key(line).to_owned()));
        chosen.clone()
    } else {
        ui.ctx()
            .data(|data| data.get_temp::<String>(last))
            .and_then(|id| rows(&app.studio.data.segments["lines"]).iter().find(|line| production::key(line) == id).cloned())
    };
    let mut properties_open = ui.ctx().data(|data| data.get_temp::<bool>(properties)).unwrap_or(true);
    let blocked = conflicting_job(&app.studio) || app.studio.request_pending() || app.studio.draft != app.studio.original;
    let editable = !blocked && ready(&app.studio);
    let model = val(&app.studio.data.project["project"], "tts_engine").to_owned();
    let model = rows(&app.studio.data.engines["engines"]).iter().find(|item| item["id"] == model).map(|item| val(item, "display").to_owned()).unwrap_or(model);
    let id = egui::Id::unique(("tts-settings", &app.studio.slug));
    let mut expanded = ui.ctx().data(|d| d.get_temp::<bool>(id)).unwrap_or(false);
    if running {
        expanded = false;
    }
    egui::ScrollArea::vertical().id_salt("script-generation").max_height(ui.available_height()).show(ui, |ui| {
        // Floating scroll bars overlay the content; keep right-aligned values clear of them.
        let scroll = ui.spacing().scroll;
        let bar = scroll.bar_width + scroll.bar_inner_margin + scroll.bar_outer_margin;
        ui.set_max_width((ui.available_width() - bar).max(1.));
        if super::visual_ui::section(app, ui, "studio.tts.settings", "TTS Settings", expanded, &model, !blocked) {
            expanded = !expanded;
        }
        if expanded {
            ui.add_enabled_ui(!blocked, |ui| synthesis_settings(app, ui));
        }
        let summary = if chosen.is_some() {
            ""
        } else if shown.is_some() {
            "Outside dialogue"
        } else {
            "No dialogue selected"
        };
        if super::visual_ui::section(app, ui, "studio.tts.properties", "Dialogue Properties", properties_open, summary, true) {
            properties_open = !properties_open;
        }
        if properties_open {
            dialogue_properties(app, ui, shown.as_ref(), chosen.is_some(), editable);
        }
        generation_controls(app, ui, chosen.as_ref(), editable);
    });
    ui.ctx().data_mut(|d| {
        d.insert_temp(id, expanded);
        d.insert_temp(properties, properties_open);
    });
    confirm_model_switch(app, ui, blocked);
    super::cloud_ui::voice_dialog(app, ui);
}

fn generation_controls(app: &mut FilmcraftApp, ui: &mut Ui, chosen: Option<&Value>, editable: bool) {
    let lines = rows(&app.studio.data.segments["lines"]);
    let takes = rows(&app.studio.data.takes["takes"]);
    let done = lines.iter().filter(|row| takes.iter().any(|t| t["line_id"] == production::key(row) && sequence::valid_take(t))).count();
    let total = lines.len();
    let complete = ready(&app.studio) && total > 0 && done == total;
    let latest = job(&app.studio).cloned();
    let running = busy(&app.studio);
    let status = if running {
        "Processing"
    } else if complete {
        "Completed"
    } else {
        match latest.as_ref().map(|job| val(job, "status")) {
            Some("cancelled") => "Cancelled",
            Some("failed") => "Failed",
            Some("done") if latest.as_ref().is_some_and(|job| !rows(&job["result"]["failed"]).is_empty()) => "Needs attention",
            _ => "Ready",
        }
    };
    ui.horizontal(|ui| {
        ui.strong("Generation");
        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| ui.weak(status));
    });
    if running {
        if let Some(job) = latest {
            let st = &app.studio.data.project["state"];
            let progress = &st["progress"];
            if st["stage"] == "tts"
                && st["status"] == "running"
                && let Some(total) = progress["total"].as_u64().filter(|n| *n > 0)
            {
                let done = progress["done"].as_u64().unwrap_or(0).min(total);
                property(ui, "Batch processed", format!("{done}/{total}"));
                ui.add(egui::ProgressBar::new(done as f32 / total as f32).desired_width(ui.available_width()).show_percentage());
                ui.label(st["current_line"].as_str().map(|id| format!("Generating {id}…")).unwrap_or_else(|| val(progress, "label").to_owned()));
            } else {
                ui.horizontal(|ui| {
                    ui.spinner();
                    ui.weak("Starting voice generation…");
                });
            }
            ui.weak(format!("Project · {done}/{total} generated"));
            let id = egui::Id::unique(("tts-cancel", val(&job, "job_id")));
            let stopping = ui.ctx().data(|d| d.get_temp::<bool>(id)).unwrap_or(false);
            if button(app, ui, "studio.tts.cancel", if stopping { "Cancel requested" } else { "Cancel" }, !stopping && !app.studio.request_pending(), false) {
                app.studio.act(ui.ctx(), "POST", "tts/control", json!({"action":"cancel","job_id":job["job_id"]}));
                ui.ctx().data_mut(|d| d.insert_temp(id, true));
            }
        }
        return;
    }
    if total > 0 {
        property(ui, "Project generated", format!("{done}/{total}"));
        ui.add(egui::ProgressBar::new(done as f32 / total as f32).desired_width(ui.available_width()).show_percentage());
    }
    if let Some(error) = latest.as_ref().and_then(|j| j["error"]["reason"].as_str()) {
        ui.colored_label(ui.visuals().error_fg_color, error);
    } else if let Some(failed) = latest.as_ref().and_then(|j| rows(&j["result"]["failed"]).first()) {
        ui.colored_label(
            ui.visuals().error_fg_color,
            failed["reason"].as_str().unwrap_or("One or more dialogues failed. Select a dialogue to review its error."),
        );
    }
    let handoff = ready(&app.studio) && {
        let mut control = Button::new("Continue to Edit").min_size(vec2(0., 25.));
        if complete {
            control = control.min_size(vec2(ui.available_width(), 33.)).fill(app.tokens.accent);
        }
        let response = ui.add_enabled(editable, control);
        app.auto.add_response("studio.takes.handoff", &response, "Continue to Edit");
        response.clicked()
    };
    if handoff {
        super::fresh_working_edit(app);
        return;
    }
    if complete { return; }
    let id = egui::Id::unique(("script-range", &app.studio.slug));
    let (mut next, mut count) = ui.ctx().data(|d| d.get_temp::<(bool, usize)>(id)).unwrap_or((false, 3));
    let combo = ComboBox::from_id_salt("generation-range")
        .width(ui.available_width())
        .selected_text(if next { "Next N dialogues" } else { "All remaining dialogues" })
        .show_ui(ui, |ui| {
            for (label, value, id) in [("All remaining dialogues", false, "studio.tts.batch.all"), ("Next N dialogues", true, "studio.tts.batch.next")] {
                let response = ui.selectable_value(&mut next, value, label);
                app.auto.add_response(id, &response, label);
            }
        });
    app.auto.add_response("studio.tts.range", &combo.response, "Generation range");
    if next {
        ui.horizontal(|ui| {
            ui.label("Dialogue count");
            let amount = ui.add(DragValue::new(&mut count).range(1..=1000));
            app.auto.add_response("studio.tts.batch.count", &amount, "Dialogue count");
        });
    }
    ui.ctx().data_mut(|d| d.insert_temp(id, (next, count)));
    let start = chosen
        .and_then(|line| lines.iter().position(|row| production::key(row) == production::key(line)))
        .or_else(|| lines.iter().position(|row| row["start"].as_f64().unwrap_or(0.) >= app.session.playhead().seconds()));
    let candidates = if next { start.map_or(&[][..], |start| &lines[start..]) } else { lines };
    let selected: Vec<_> = candidates
        .iter()
        .filter(|row| {
            let key = production::key(row);
            !target(&app.studio, key).trim().is_empty() && !takes.iter().any(|take| take["line_id"] == key && sequence::valid_take(take))
        })
        .take(if next { count } else { usize::MAX })
        .collect();
    let missing = selected.iter().any(|row| !preset_ready(&app.studio, row));
    if missing {
        ui.weak("Assign a built-in voice to each speaker in this range.");
    }
    let ids: Vec<_> = selected.into_iter().map(production::key).map(str::to_owned).collect();
    let validation = app.studio.data.tts_settings["validation_error"].as_str();
    if let Some(error) = validation {
        ui.colored_label(ui.visuals().warn_fg_color, error);
    }
    let label = if next { format!("Generate Next {count}") } else { "Generate All Remaining".into() };
    let guard = speech_guard(&app.studio, ui);
    if let Some(reason) = &guard { ui.weak(reason); }
    if button(app, ui, "studio.tts.generate", &label, editable && guard.is_none() && !ids.is_empty() && !missing && validation.is_none(), true) {
        app.studio.act(ui.ctx(), "POST", "tts/generate", json!({"line_ids":ids}));
    }
}

fn synthesis_settings(app: &mut FilmcraftApp, ui: &mut Ui) {
    let project = app.studio.data.project["project"].clone();
    let model = val(&project, "tts_engine");
    let models = app.studio.data.engines.clone();
    let settings = app.studio.data.tts_settings.clone();
    let language = val(&project["languages"], "target");
    if app.studio.tts_catalog.is_some() {
        ui.weak("Checking synthesis models…");
    } else if let Some(error) = models["error"].as_str()
        && ui.small_button("Retry model discovery").on_hover_text(error).clicked()
    {
        app.studio.data.engines = Value::Null;
    }
    let active = rows(&models["engines"]).iter().find(|item| item["id"] == model);
    let builtin = active.map_or_else(|| !rows(&settings["preset_voices"]).is_empty(), |item| item["cloning"] == false);
    let active_cloud = model.starts_with("cloud-");
    let source = egui::Id::unique(("tts-source", &app.studio.slug, model));
    let provider_id = egui::Id::unique(("tts-provider", &app.studio.slug, model));
    // A browse filter belongs to the engine that was active when it was selected.
    let category_model = egui::Id::unique(("tts-category-model", &app.studio.slug));
    let same_model = ui.ctx().data(|data| data.get_temp::<String>(category_model)).is_some_and(|last| last == model);
    if !same_model {
        ui.ctx().data_mut(|data| {
            data.remove::<bool>(source);
            data.remove::<String>(provider_id);
            data.insert_temp(category_model, model.to_owned());
        });
    }
    let mut browse_cloud = ui.ctx().data(|data| data.get_temp::<bool>(source)).unwrap_or(active_cloud);
    ui.columns(2, |columns| {
        for (column, (label, cloud, key)) in columns.iter_mut().zip([
            ("Local Models", false, "studio.tts.source.local"), ("Cloud API", true, "studio.tts.source.cloud"),
        ]) {
            let tab = column.add(Button::selectable(browse_cloud == cloud, label).truncate().min_size(vec2(column.available_width(), 26.)));
            app.auto.add_response(key, &tab, label);
            if tab.clicked() { browse_cloud = cloud; }
        }
    });
    ui.ctx().data_mut(|data| data.insert_temp(source, browse_cloud));
    let category = egui::Id::unique(("tts-category", &app.studio.slug, model, browse_cloud));
    if !same_model {
        ui.ctx().data_mut(|data| {
            data.remove::<bool>(category);
        });
    }
    let mut browse_builtin = ui.ctx().data(|data| data.get_temp::<bool>(category)).unwrap_or(if browse_cloud == active_cloud { builtin } else { false });
    ui.columns(2, |columns| {
        for (column, (label, preset, id)) in
            columns.iter_mut().zip([("Voice Cloning", false, "studio.tts.category.clone"), ("Built-in Voices", true, "studio.tts.category.builtin")])
        {
            let tab =
                column.add(Button::selectable(browse_builtin == preset, label).truncate().min_size(vec2(column.available_width(), 26.))).on_hover_text(label);
            app.auto.add_response(id, &tab, label);
            if tab.clicked() {
                browse_builtin = preset;
            }
        }
    });
    ui.ctx().data_mut(|data| data.insert_temp(category, browse_builtin));

    let default_provider = [json!({"id":"openrouter","name":"OpenRouter","kind":"openrouter",
        "base_url":"https://openrouter.ai/api/v1","configured":false,"free_only":true})];
    let registered = rows(&models["providers"]);
    let providers = if registered.is_empty() { &default_provider[..] } else { registered };
    let mut provider = ui.ctx().data(|data| data.get_temp::<String>(provider_id))
        .filter(|id| id == "custom" || providers.iter().any(|row| row["id"] == *id))
        .or_else(|| active.and_then(|item| item["provider_id"].as_str()).map(str::to_owned))
        .or_else(|| providers.first().map(|row| val(row, "id").to_owned())).unwrap_or_default();
    let free_id = egui::Id::unique(("tts-free", &app.studio.slug));
    let mut free = ui.ctx().data(|data| data.get_temp::<bool>(free_id)).unwrap_or(true);
    if browse_cloud {
        let selected = providers.iter().find(|row| row["id"] == provider);
        let control = ComboBox::from_id_salt("tts-cloud-provider").width(ui.available_width()).truncate()
            .selected_text(selected.map_or("Custom Provider", |row| val(row, "name"))).show_ui(ui, |ui| {
                for row in providers {
                    let id = val(row, "id");
                    let name = val(row, "name");
                    let choice = ui.selectable_value(&mut provider, id.to_owned(), name);
                    app.auto.add_response(&format!("studio.tts.provider.{id}"), &choice, name);
                }
                let custom = ui.selectable_value(&mut provider, "custom".into(), "Custom Provider");
                app.auto.add_response("studio.tts.provider.custom", &custom, "Custom Provider");
            });
        app.auto.add_response("studio.tts.provider", &control.response, "Cloud provider");
        let selected = providers.iter().find(|row| row["id"] == provider);
        ui.horizontal_wrapped(|ui| {
            let setup = ui.small_button("Configure Provider");
            app.auto.add_response("studio.tts.cloud.configure", &setup, "Configure Provider");
            if setup.clicked() { super::cloud_ui::configure(app, selected, false); }
            let manual = ui.add_enabled(selected.is_some_and(|row| row["configured"] == true), Button::new("+ Add Custom Model").small());
            app.auto.add_response("studio.tts.cloud.manual", &manual, "Add Custom Model");
            if manual.clicked() { super::cloud_ui::configure(app, selected, true); }
        });
        if let Some(row) = selected {
            if row["kind"] == "openrouter" && row["has_credential"] != true {
                ui.weak("Add the OpenRouter API key to discover speech models.");
            } else if row["model_count"] == 0 {
                ui.weak("No speech models discovered. Refresh or add a custom model.");
            }
        } else {
            ui.weak("Configure the endpoint and credentials for your custom provider.");
        }
        if let Some(error) = models["error"].as_str() { ui.weak(error); }
        let filter = ui.checkbox(&mut free, "Free Models Only");
        app.auto.add_response("studio.tts.free", &filter, "Free Models Only");
        ui.ctx().data_mut(|data| {
            data.insert_temp(provider_id, provider.clone());
            data.insert_temp(free_id, free);
        });
    }
    let matching = browse_builtin == builtin && browse_cloud == active_cloud
        && (!browse_cloud || active.is_some_and(|item| item["provider_id"] == provider && (!free || item["free"] == true)));
    let title = if matching { active.map_or(model, |item| val(item, "display")) } else { "Select a model" };
    let combo = ComboBox::from_id_salt("tts-model").width(ui.available_width()).truncate().selected_text(title).show_ui(ui, |ui| {
        let mut found = false;
        for item in rows(&models["engines"]).iter().filter(|item| {
            let category = if browse_builtin { item["cloning"] == false && !rows(&item["builtin_voices"]).is_empty() } else { item["cloning"] == true };
            category && (item["cloud"] == true) == browse_cloud
                && (!browse_cloud || (item["provider_id"] == provider && (!free || item["free"] == true)))
                && rows(&item["languages"]).iter().any(|value| value == language || value == "auto")
        }) {
            found = true;
            let id = val(item, "id");
            let name = val(item, "display");
            let caption = if item["cloud"] == true && item["free"] == true { format!("{name} · Free") } else { name.to_owned() };
            let row = ui.add_enabled(item["available"] == true, Button::selectable(model == id, caption)).on_disabled_hover_text(val(item, "reason"));
            app.auto.add_response(&format!("studio.tts.model.{id}"), &row, name);
            if row.clicked() && model != id {
                let references = project["voice"]["ref_wav"].is_string()
                    || project["narration_voice_profile"].is_string()
                    || project["voice_assignments"].as_object().is_some_and(|m| !m.is_empty());
                if browse_builtin && !builtin && references {
                    let key = egui::Id::unique(("tts-confirm-model", &app.studio.slug));
                    ui.ctx().data_mut(|data| data.insert_temp(key, (id.to_owned(), name.to_owned(), project["revision"].clone())));
                } else {
                    app.studio.act(ui.ctx(), "POST", "settings", json!({"expected_revision":project["revision"],"tts_engine":id}));
                }
                ui.close();
            }
        }
        if !found {
            ui.weak(if browse_cloud { "No compatible models in this category. Check the language, free filter and verified capabilities." }
                else { "No registered models for this language." });
        }
    });
    app.auto.add_response("studio.tts.model", &combo.response, title);
    if settings["engine"] != model || !matching {
        return;
    }
    if active_cloud && let Some(item) = active {
        if item["cloning"] == true && !rows(&item["builtin_voices"]).is_empty() {
            let selected = val(&settings["options"], "voice_mode");
            let modes = ComboBox::from_id_salt("cloud-voice-mode")
                .selected_text(if selected == "clone" { "Reference voice" } else { "Built-in voice" })
                .show_ui(ui, |ui| {
                    for (mode, label) in [("builtin", "Built-in voice"), ("clone", "Reference voice")] {
                        let row = ui.selectable_label(selected == mode, label);
                        app.auto.add_response(&format!("studio.tts.cloud-mode.{mode}"), &row, label);
                        if row.clicked() && selected != mode {
                            app.studio.act(ui.ctx(), "POST", "settings", json!({
                                "expected_revision":project["revision"],"tts_options":{"voice_mode":mode}}));
                        }
                    }
                });
            app.auto.add_response("studio.tts.cloud-mode", &modes.response, "Voice source");
        }
        if settings["options"]["voice_mode"] == "clone" {
            ui.weak("Cloud generation and Test Voice send your assigned voice reference to this provider.");
        }
        if settings["options"]["voice_mode"] == "builtin" {
            let can_preview = speech_guard(&app.studio, ui).is_none();
            super::cloud_ui::project_preview(app, ui, can_preview);
        }
    }
    if builtin {
        ui.weak("Uses the model’s built-in voices.");
    }
    let config = egui::CollapsingHeader::new("Model configuration").show(ui, |ui| {
        if builtin {
            property(ui, "Language", language);
        }
        model_configuration(app, ui, &project, &settings, model);
    });
    app.auto.add_response("studio.tts.configuration", &config.header_response, "Model configuration");
}

fn confirm_model_switch(app: &mut FilmcraftApp, ui: &Ui, blocked: bool) {
    let key = egui::Id::unique(("tts-confirm-model", &app.studio.slug));
    let Some((id, name, revision)) = ui.ctx().data(|data| data.get_temp::<(String, String, Value)>(key)) else { return };
    let modal = egui::Modal::new(key).show(ui.ctx(), |ui| {
        ui.heading("Switch to built-in voices?");
        ui.label(format!("{name} uses its own voices. Your reference assignments are kept and will be available when you switch back."));
        ui.horizontal(|ui| {
            if button(app, ui, "studio.tts.model.confirm", "Switch model", !blocked, false) {
                app.studio.act(ui.ctx(), "POST", "settings", json!({"expected_revision":revision,"tts_engine":id}));
                return true;
            }
            let cancel = ui.button("Cancel");
            app.auto.add_response("studio.tts.model.cancel", &cancel, "Cancel");
            cancel.clicked()
        })
        .inner
    });
    if modal.inner || modal.should_close() {
        ui.ctx().data_mut(|data| data.remove::<(String, String, Value)>(key));
    }
}

fn model_configuration(app: &mut FilmcraftApp, ui: &mut Ui, project: &Value, settings: &Value, model: &str) {
    let saved = settings["options"]["params"].clone();
    let Some(schema) = settings["schema"].as_object() else {
        return;
    };
    let id = ui.make_persistent_id(("tts-draft", model, &app.studio.slug));
    let (revision, mut params) = ui.ctx().data(|data| data.get_temp::<(Value, Value)>(id)).unwrap_or_else(|| (Value::Null, saved.clone()));
    if revision != settings["revision"] {
        params = saved.clone();
    }
    for (name, field) in schema {
        let current = params.get(name).unwrap_or(&field["default"]).clone();
        let title = val(field, "label");
        ui.horizontal(|ui| {
            let width = ui.available_width();
            ui.allocate_ui_with_layout(vec2(width * 0.54, 22.), egui::Layout::left_to_right(Align::Center), |ui| {
                ui.add(Label::new(title).truncate()).on_hover_text(title);
            });
            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| match val(field, "type") {
                "integer" | "number" => {
                    let mut value = current.as_f64().unwrap_or_default();
                    let range = field["min"].as_f64().unwrap_or(0.)..=field["max"].as_f64().unwrap_or(1.);
                    let response = ui.add(DragValue::new(&mut value).range(range).speed(field["step"].as_f64().unwrap_or(1.)));
                    app.auto.add_response(&format!("studio.tts.param.{name}"), &response, title);
                    if response.changed() {
                        params[name] = if field["type"] == "integer" { json!(value as i64) } else { json!(value) };
                    }
                }
                "boolean" => {
                    let mut value = current.as_bool().unwrap_or(false);
                    let response = ui.checkbox(&mut value, "");
                    app.auto.add_response(&format!("studio.tts.param.{name}"), &response, title);
                    if response.changed() {
                        params[name] = json!(value);
                    }
                }
                "select" => {
                    let mut value = current.as_str().unwrap_or("").to_owned();
                    let dropdown = ComboBox::from_id_salt(name).selected_text(&value).truncate().show_ui(ui, |ui| {
                        for option in rows(&field["options"]).iter().filter_map(Value::as_str) {
                            let response = ui.selectable_label(value == option, option);
                            app.auto.add_response(&format!("studio.tts.param.{name}.{option}"), &response, option);
                            if response.clicked() {
                                value = option.to_owned();
                            }
                        }
                    });
                    app.auto.add_response(&format!("studio.tts.param.{name}"), &dropdown.response, title);
                    params[name] = json!(value);
                }
                "text" => {
                    let mut value = current.as_str().unwrap_or("").to_owned();
                    let response = ui.add(TextEdit::singleline(&mut value).desired_width(ui.available_width()).char_limit(200));
                    app.auto.add_response(&format!("studio.tts.param.{name}"), &response, title);
                    if response.changed() {
                        params[name] = json!(value);
                    }
                }
                _ => {}
            });
        });
    }
    let invalid = model == "libra" && params["style"] == "default" && params["pace"] != "normal";
    if invalid {
        ui.colored_label(ui.visuals().warn_fg_color, "Choose a Speaking style to save this Pace.");
    } else if model == "libra" && params["style"] == "default" {
        ui.weak("Slow and Fast require a named Speaking style in Libra.");
    }
    ui.ctx().data_mut(|data| data.insert_temp(id, (settings["revision"].clone(), params.clone())));
    let save = ui.add_enabled(params != saved && !invalid, Button::new("Save model settings"));
    app.auto.add_response("studio.tts.param.save", &save, "Save model settings");
    if save.clicked() {
        app.studio.act(ui.ctx(), "POST", "settings", json!({"expected_revision":project["revision"],"tts_options":{"params":params}}));
    }
}
