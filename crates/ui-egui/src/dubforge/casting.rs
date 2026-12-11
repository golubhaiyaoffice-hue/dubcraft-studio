mod canvas;

use super::metadata_edits::Edit;
use super::production::{self, Wire, key, select, visible_rows};
use super::{FilmcraftApp, Studio, Ui, Value, json, rows, sequence, val};
use crate::icons::{self, Icon};
use egui::{Button, Color32, FontId, Rect, RichText, Sense, Stroke, pos2, vec2};
use std::{collections::BTreeSet, sync::Arc, time::Instant};

fn speakers(studio: &Studio) -> Vec<Value> {
    if studio.data.project["project"]["dubbing_workflow"] == "single" {
        return vec![json!({"id":"NARRATOR","name":"Narrator","color":"#cdb783","count":visible_rows(studio).len()})];
    }
    rows(&studio.speakers()["speakers"]).to_vec()
}

fn name(card: &Value) -> String {
    let custom = val(card, "name");
    if !custom.is_empty() {
        return custom.to_owned();
    }
    let id = val(card, "id");
    if let Some(number) = id.strip_prefix('S').and_then(|n| n.parse::<u32>().ok()) {
        return format!("S{number}");
    }
    id.to_owned()
}

fn color(card: &Value, fallback: Color32) -> Color32 {
    Color32::from_hex(val(card, "color")).unwrap_or(fallback)
}

pub(super) fn controls(app: &mut FilmcraftApp, ui: &mut Ui) {
    if app.studio.slug.is_empty() {
        ui.weak("Open a dubbing project in Prepare.");
        return;
    }
    ui.spacing_mut().item_spacing = vec2(7., 6.);
    ui.add_space(4.);
    ui.horizontal(|ui| {
        let width = ((ui.available_width() - ui.spacing().item_spacing.x) / 2.).max(1.);
        for (index, title) in ["Speakers", "Voices"].into_iter().enumerate() {
            let selected = app.studio.tab == index;
            let response = ui.add_sized(
                [width, 32.],
                Button::selectable(selected, RichText::new(title).size(14.)).fill(if selected { app.tokens.accent } else { app.tokens.control_surface }),
            );
            app.auto.add_response(&format!("studio.casting.tab.{title}"), &response, title);
            if response.clicked() && app.studio.tab != index {
                if index == 0 {
                    sequence::stop_audition(app);
                }
                app.studio.tab = index;
            }
        }
    });
    let mut cards = speakers(&app.studio);
    if !cards.iter().any(|card| val(card, "id") == app.studio.speaker) {
        app.studio.speaker = cards.first().map_or("", |card| val(card, "id")).to_owned();
    }
    if app.studio.tab == 1 {
        voices(app, ui, &cards);
        return;
    }
    ui.ctx().data_mut(|d| d.remove::<(String, String)>(ui.make_persistent_id("voice-current")));
    let single = app.studio.data.project["project"]["dubbing_workflow"] == "single";
    if !single {
        ui.horizontal(|ui| {
            let width = ((ui.available_width() - ui.spacing().item_spacing.x) * 0.5).max(1.);
            for (mode, title, automation) in [("ai", "Detected", "detected"), ("human", "Manual", "manual")] {
                let selected = app.studio.mapping_mode == mode;
                let button =
                    ui.add_sized([width, 27.], Button::selectable(selected, title).fill(if selected { app.tokens.accent } else { app.tokens.control_surface }));
                app.auto.add_response(&format!("studio.mapping.{automation}"), &button, title);
                if button.clicked() {
                    app.studio.set_mapping_mode(ui.ctx(), mode);
                }
            }
        });
        cards = speakers(&app.studio);
        if app.studio.speaker.is_empty() {
            app.studio.speaker = cards.first().map_or("", |card| val(card, "id")).to_owned();
        }
    }
    let total = visible_rows(&app.studio).len();
    let mapped =
        if single { total } else { rows(&app.studio.speakers()["speakers"]).iter().map(|card| card["count"].as_u64().unwrap_or(0)).sum::<u64>() as usize };
    let assigned = cards.iter().filter(|card| app.studio.cast()["assignments"][val(card, "id")].is_string()).count();
    ui.horizontal_wrapped(|ui| {
        ui.weak(format!("Dialogues mapped {mapped}/{total}"));
        ui.weak(format!("Voices assigned {assigned}/{}", cards.len()));
    });
    if app.studio.edits.active() {
        ui.weak("Assignments pending save");
    } else if app.studio.publishing_mapping {
        ui.horizontal(|ui| {
            ui.spinner();
            ui.label("Publishing dialogue mapping…");
        });
    }
    if let Some(card) = cards.iter().find(|card| val(card, "id") == app.studio.speaker) {
        navigate(app, ui, card);
    }
    if !single {
        administration(app, ui);
    }
    if !single {
        publication(app, ui);
    }
    ui.separator();
    let grid_id = ui.make_persistent_id("speaker-grid-expanded");
    let mut expanded = ui.ctx().data_mut(|d| d.get_persisted::<bool>(grid_id)).unwrap_or(true);
    let title = if expanded { "⌄ Speakers" } else { "› Speakers" };
    let grid = ui.toggle_value(&mut expanded, title);
    app.auto.add_response("studio.speaker.grid", &grid, "Show speaker cards");
    if grid.changed() {
        ui.ctx().data_mut(|d| d.insert_persisted(grid_id, expanded));
    }
    if !expanded {
        return;
    }
    egui::ScrollArea::vertical().id_salt("casting-speaker-grid").auto_shrink([false, false]).show(ui, |ui| {
        let query = app.studio.speaker_query.trim().to_lowercase();
        let cards: Vec<_> = cards.iter().filter(|card| query.is_empty() || name(card).to_lowercase().contains(&query)).collect();
        let gap = ui.spacing().item_spacing.x;
        let columns = (((ui.available_width() + gap) / (100. + gap)).floor().clamp(1., 5.) as usize).min(cards.len().max(1));
        let width = ((ui.available_width() + gap) / columns as f32 - gap).max(1.);
        for row in cards.chunks(columns) {
            ui.horizontal(|ui| {
                for card in row {
                    let id = val(card, "id");
                    let (rect, response) = ui.allocate_exact_size(vec2(width, 54.), Sense::click());
                    let display = name(card);
                    response.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, &display));
                    app.auto.add_response(&format!("studio.speaker.{id}"), &response, &display);
                    paint_card(app, ui, rect, card, response.contains_pointer(), false, false);
                    let response = response.on_hover_text(description(app, card));
                    response.context_menu(|ui| remove_voice(app, ui, id));
                    if response.clicked() {
                        choose_speaker(app, id);
                    }
                    if let Some(wire) = response.dnd_release_payload::<Wire>() {
                        drop_wire(app, ui.ctx(), id, &wire);
                    }
                }
            });
        }
    });
}

fn speaker_dialogues(studio: &Studio, speaker: &str) -> Vec<Value> {
    let mut assigned: Vec<_> = visible_rows(studio)
        .iter()
        .filter(|row| speaker == "NARRATOR" || studio.speakers()["line_speakers"][key(row)]["speaker_ref"] == speaker)
        .cloned()
        .collect();
    assigned.sort_by(|a, b| a["start"].as_f64().unwrap_or_default().total_cmp(&b["start"].as_f64().unwrap_or_default()));
    assigned
}

fn select_dialogue(app: &mut FilmcraftApp, row: &Value) {
    if app.studio.draft == app.studio.original {
        app.studio.selected_dialogues.clear();
        app.studio.selected_dialogues.insert(key(row).to_owned());
    }
    select(app, row);
}

fn choose_speaker(app: &mut FilmcraftApp, id: &str) {
    if app.studio.speaker == id {
        return;
    }
    app.studio.speaker = id.to_owned();
    let assigned = speaker_dialogues(&app.studio, id);
    let time = app.session.playhead().seconds();
    if let Some(row) = assigned
        .iter()
        .find(|r| super::prepare::speaking(r, time))
        .or_else(|| assigned.iter().find(|r| r["start"].as_f64().is_some_and(|start| start >= time)))
        .or_else(|| assigned.last())
    {
        select_dialogue(app, row);
    } else {
        app.studio.selected_dialogues.clear();
    }
}

fn navigate(app: &mut FilmcraftApp, ui: &mut Ui, card: &Value) {
    let speaker = val(card, "id");
    let assigned = speaker_dialogues(&app.studio, speaker);
    let index = assigned.iter().position(|row| key(row) == app.studio.selected);
    egui::Frame::new().fill(app.tokens.control_surface).corner_radius(4.).inner_margin(9.).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        ui.horizontal(|ui| {
            ui.label(RichText::new(name(card)).font(super::home_semibold(15.)).color(color(card, app.tokens.text)));
            ui.weak(index.map_or_else(|| format!("{} dialogue units", assigned.len()), |i| format!("Dialogue {} / {}", i + 1, assigned.len())));
            if let Some(row) = index.and_then(|i| assigned.get(i)) {
                let start = row["start"].as_f64().unwrap_or_default().max(0.);
                let duration = row["end"].as_f64().unwrap_or(start) - start;
                ui.weak(format!("{:02}:{:06.3}  ·  {:.2} s", (start / 60.) as u64, start % 60., duration.max(0.)));
            }
        });
        let voice = val(&app.studio.cast()["assignment_names"], speaker);
        if !voice.is_empty() {
            ui.add(egui::Label::new(voice).truncate()).on_hover_text(voice);
        }
        ui.horizontal(|ui| {
            let playhead = app.session.playhead().seconds();
            let pivot = assigned.partition_point(|row| row["start"].as_f64().is_some_and(|start| start < playhead));
            let previous = index.unwrap_or(pivot).checked_sub(1);
            let next = index.map_or(pivot, |i| i + 1);
            let width = ((ui.available_width() - ui.spacing().item_spacing.x) / 2.).max(1.);
            for (title, row) in [("Previous", previous.and_then(|i| assigned.get(i))), ("Next", assigned.get(next))] {
                let button = ui.add_enabled(row.is_some(), Button::new(title).min_size(vec2(width, 34.)).truncate());
                app.auto.add_response(&format!("studio.speaker.{title}"), &button, title);
                if button.clicked()
                    && let Some(row) = row
                {
                    select_dialogue(app, row);
                }
            }
        });
    });
}

fn administration(app: &mut FilmcraftApp, ui: &mut Ui) {
    let sid = app.studio.speaker.clone();
    let manual = app.studio.mapping_mode == "human";
    let can_edit = !app.studio.request_pending();
    ui.horizontal(|ui| {
        ui.add_sized([(ui.available_width() - 80.).max(32.), 25.], egui::TextEdit::singleline(&mut app.studio.speaker_query).hint_text("Find speaker"));
        ui.menu_button("Manage", |ui| {
            ui.add(egui::TextEdit::singleline(&mut app.studio.name).hint_text("Speaker name"));
            let name = app.studio.name.trim().to_owned();
            for (action, title, enabled) in [
                ("create", "Add speaker", !name.is_empty()),
                ("rename", "Rename selected", !sid.is_empty() && !name.is_empty()),
                ("delete", "Delete selected", manual && !sid.is_empty()),
                ("use_detected", "Add detected speakers", manual),
            ] {
                let button = ui.add_enabled(can_edit && enabled, Button::new(title));
                app.auto.add_response(&format!("studio.speaker.{action}"), &button, title);
                let button = if action == "delete" { button.on_hover_text("Reassign any dialogue and remove the voice before deleting.") } else { button };
                if button.clicked() {
                    production::speaker(&mut app.studio, ui.ctx(), action, json!({"name":name,"speaker_id":sid}));
                    app.studio.name.clear();
                    ui.close();
                }
            }
            if !sid.is_empty() {
                production::speaker_shortcut(app, ui, &sid);
            }
        });
    });
}

fn publication(app: &mut FilmcraftApp, ui: &mut Ui) {
    let ready = app.studio.data.segments["workflow"]["ready"] == true;
    let manual = app.studio.mapping_mode == "human";
    let had_publication = app.studio.speakers()["published_revision"].is_number();
    let status = if app.studio.mapping_edit_pending() {
        "Mapping has pending edits"
    } else if ready {
        "Mapping published"
    } else if had_publication {
        "Published mapping is stale"
    } else {
        "Mapping unpublished"
    };
    let menu = ui.menu_button(status, |ui| {
        let valid = app.studio.speakers()["validation"]["ok"] == true;
        let can_publish = manual && valid && !ready && !app.studio.request_pending();
        let button = ui.add_enabled(can_publish, Button::new("Publish mapping"));
        app.auto.add_response("studio.speaker.publish", &button, "Publish mapping");
        if button.clicked() {
            production::speaker(&mut app.studio, ui.ctx(), "validate", json!({}));
            ui.close();
        }
        if !manual {
            ui.weak("Publish from Manual mapping.");
        } else if !valid && let Some(issue) = rows(&app.studio.speakers()["validation"]["issues"]).first() {
            ui.weak(val(issue, "message"));
        }
        let selection = app.studio.selected_dialogues.clone();
        clear_assignment(app, ui, selection);
    });
    app.auto.add_response("studio.speaker.publication", &menu.response, status);
}

pub(super) fn clear_assignment(app: &mut FilmcraftApp, ui: &mut Ui, lines: BTreeSet<String>) {
    let enabled = lines.iter().any(|id| app.studio.speakers()["line_speakers"][id]["speaker_ref"].is_string());
    let action = ui.add_enabled(enabled, Button::new("Clear speaker assignment"));
    app.auto.add_response("studio.speaker.clear", &action, "Clear speaker assignment");
    if action.clicked() {
        production::speaker(&mut app.studio, ui.ctx(), "assign", json!({"speaker_id":null,"line_ids":lines}));
        ui.close();
    }
}

#[derive(Default)]
pub(super) struct Audition {
    voice: String,
    pub(super) audio: Option<Arc<filmcraft_tts::Audio>>,
    pub(super) started: Option<Instant>,
    offset: f64,
}

fn audition(app: &mut FilmcraftApp, ctx: &egui::Context, profile: &Value) {
    let id = val(profile, "id");
    if let Some(mut preview) = app.studio.casting_audition.take().filter(|preview| preview.voice == id) {
        if let Some(started) = preview.started.take() {
            let elapsed = app
                .audio
                .as_ref()
                .and_then(|audio| audio.played_frames().map(|frames| frames as f64 / f64::from(audio.sample_rate().max(1))))
                .unwrap_or_else(|| started.elapsed().as_secs_f64());
            preview.offset += elapsed;
            app.stop();
            app.studio.audition_end = None;
            app.studio.casting_audition = Some(preview);
        } else if let Some(audio) = preview.audio.clone() {
            if preview.offset >= audio.seconds() {
                preview.offset = 0.;
            }
            match sequence::play_audition_audio(app, audio, preview.offset) {
                Ok(()) => {
                    preview.started = Some(Instant::now());
                    app.studio.casting_audition = Some(preview);
                }
                Err(error) => app.studio.message = error,
            }
        } else {
            sequence::stop_audition(app);
        }
    } else {
        match sequence::audition(app, ctx, val(profile, "audio_url")) {
            Ok(()) => app.studio.casting_audition = Some(Audition { voice: id.to_owned(), ..Default::default() }),
            Err(error) => app.studio.message = error,
        }
    }
    ctx.request_repaint();
}

#[derive(Clone, Default)]
struct Filters([String; 3]);
const FACETS: [(&str, &str); 3] = [("language", "Language"), ("gender", "Gender"), ("age", "Age")];

fn matches_profile(profile: &Value, query: &str, filters: &Filters) -> bool {
    val(profile, "name").to_lowercase().contains(query)
        && FACETS.iter().enumerate().all(|(i, &(key, _))| filters.0[i].is_empty() || val(profile, key) == filters.0[i])
}

fn voices(app: &mut FilmcraftApp, ui: &mut Ui, cards: &[Value]) {
    let speaker = cards.iter().find(|speaker| val(speaker, "id") == app.studio.speaker).map_or("Choose speaker".into(), name);
    ui.horizontal(|ui| {
        ui.label(RichText::new("Library").font(super::home_semibold(15.)));
        let select = egui::ComboBox::from_id_salt("casting-voice-speaker").selected_text(speaker).show_ui(ui, |ui| {
            for card in cards {
                let id = val(card, "id");
                let row = ui.selectable_value(&mut app.studio.speaker, id.to_owned(), name(card));
                app.auto.add_response(&format!("studio.voice.speaker.{id}"), &row, id);
            }
        });
        app.auto.add_response("studio.voice.speaker", &select.response, "Select speaker");
    });
    let sid = app.studio.speaker.clone();
    let profiles = rows(&app.studio.data.voices["profiles"]).to_vec();
    let filter_id = ui.make_persistent_id("voice-filter");
    let mut filters = ui.ctx().data(|d| d.get_temp::<Filters>(filter_id)).unwrap_or_default();
    ui.horizontal(|ui| {
        let width = (ui.available_width() - 36. - ui.spacing().item_spacing.x).max(1.);
        let search = ui.add_sized([width, 28.], egui::TextEdit::singleline(&mut app.studio.query).hint_text("Find a voice"));
        app.auto.add_response("studio.voice.search", &search, "Find a voice");
        let active = filters.0.iter().any(|value| !value.is_empty());
        let menu = ui.menu_button("     ", |ui| {
            egui::ScrollArea::vertical().max_height(260.).show(ui, |ui| {
                let mut available = false;
                for (i, &(key, label)) in FACETS.iter().enumerate() {
                    let values: BTreeSet<_> = profiles.iter().map(|row| val(row, key)).filter(|value| !value.is_empty()).collect();
                    if values.is_empty() {
                        continue;
                    }
                    available = true;
                    ui.strong(label);
                    let choice = &mut filters.0[i];
                    ui.horizontal_wrapped(|ui| {
                        let all = ui.selectable_value(choice, String::new(), "All");
                        app.auto.add_response(&format!("studio.voice.filter.{key}.all"), &all, "All");
                        for entry in values {
                            let button = ui.selectable_value(choice, entry.to_owned(), entry);
                            app.auto.add_response(&format!("studio.voice.filter.{key}.{entry}"), &button, entry);
                        }
                    });
                }
                if !available {
                    ui.weak("No filter metadata is available.");
                }
            });
        });
        let center = menu.response.rect.center();
        icons::paint(
            ui.painter(),
            Rect::from_center_size(center, vec2(17., 17.)),
            Icon::Adjust,
            if active { app.tokens.accent_hover } else { app.tokens.text },
        );
        app.auto.add_response("studio.voice.filters", &menu.response, "Voice filters");
        menu.response.on_hover_text("Voice filters");
    });
    let assigned = val(&app.studio.cast()["assignments"], &sid).to_owned();
    let mut query = app.studio.query.trim().to_lowercase();
    let focus_id = ui.make_persistent_id("voice-current");
    let current = (sid, assigned.clone());
    let mut reveal = ui.ctx().data(|d| d.get_temp::<(String, String)>(focus_id)).as_ref() != Some(&current);
    if let Some(voice) = profiles.iter().find(|profile| val(profile, "id") == assigned)
        && !matches_profile(voice, &query, &filters)
    {
        ui.horizontal(|ui| {
            ui.weak("Assigned voice is filtered out.");
            let button = ui.small_button("Reveal");
            app.auto.add_response("studio.voice.reveal", &button, "Reveal assigned voice");
            if button.clicked() {
                filters = Filters::default();
                app.studio.query.clear();
                query.clear();
                reveal = true;
            }
        });
    }
    ui.ctx().data_mut(|d| {
        d.insert_temp(filter_id, filters.clone());
        d.insert_temp(focus_id, current);
    });
    if rows(&app.studio.data.cast["speakers"]).is_empty() && !profiles.is_empty() {
        ui.weak("Publish dialogue mapping before generating dubbed audio.");
    }
    egui::ScrollArea::vertical().id_salt("casting-voice-list").show(ui, |ui| {
        let mut found = false;
        for profile in profiles.iter().filter(|row| matches_profile(row, &query, &filters)) {
            found = true;
            voice_card(app, ui, profile, &assigned, reveal);
        }
        if !found {
            ui.weak(if profiles.is_empty() { "The Voice Library has no saved references." } else { "No voices match the search." });
        }
    });
}

fn voice_card(app: &mut FilmcraftApp, ui: &mut Ui, profile: &Value, assigned: &str, reveal: bool) {
    let id = val(profile, "id");
    let name = val(profile, "name");
    let assigned = id == assigned;
    let state = app.studio.casting_audition.as_ref().filter(|preview| preview.voice == id);
    let action = match state {
        Some(preview) if preview.started.is_some() => "Playing",
        Some(preview) if preview.audio.is_some() => "Paused",
        Some(_) => "Loading",
        None => "Audition",
    };
    let details = FACETS.iter().map(|(field, _)| val(profile, field)).filter(|v| !v.is_empty()).collect::<Vec<_>>().join(" · ");
    let width = ui.available_width();
    let mut title = egui::text::LayoutJob::simple(name.to_owned(), super::home_semibold(13.5), app.tokens.text, (width - 82.).max(1.));
    title.wrap.max_rows = 2;
    let title = ui.painter().layout_job(title);
    let height = (title.size().y + if details.is_empty() { 19. } else { 34. }).max(48.);
    let (rect, _) = ui.allocate_exact_size(vec2(width, height), Sense::hover());
    let link = Rect::from_center_size(rect.right_center() - vec2(15., 0.), vec2(23., 27.));
    let card = Rect::from_min_max(rect.min, pos2(link.left(), rect.bottom()));
    let button = ui.interact(card, ui.scope_id().with(("voice-card", id)), Sense::click_and_drag());
    let port = ui.interact(link, ui.scope_id().with(("voice-link", id)), Sense::drag()).on_hover_text("Connect voice to a speaker");
    let outline = if assigned || button.has_focus() { app.tokens.accent_hover } else { app.tokens.control_border };
    let fill = if assigned {
        app.tokens.control_surface.lerp_to_gamma(app.tokens.accent, 0.3)
    } else if button.hovered() {
        app.tokens.control_surface.lerp_to_gamma(app.tokens.text, 0.07)
    } else {
        app.tokens.control_surface
    };
    let paint = ui.painter_at(rect);
    paint.rect(rect, 5., fill, Stroke::new(1., outline), egui::StrokeKind::Inside);
    let badge = Rect::from_center_size(rect.left_center() + vec2(20., 0.), vec2(27., 27.));
    paint.rect_filled(badge, 5., app.tokens.control_well);
    icons::paint(
        &paint,
        badge.shrink(6.),
        if action == "Playing" { Icon::Pause } else { Icon::Play },
        if state.is_some() { app.tokens.accent_hover } else { app.tokens.text_dim },
    );
    let left = rect.left() + 41.;
    let base = rect.top() + if details.is_empty() { (height - title.size().y) / 2. } else { 8. };
    let metadata_y = base + title.size().y + 3.;
    paint.galley(pos2(left, base), title, app.tokens.text);
    if !details.is_empty() {
        let galley = super::home_ellipsized(&paint, &details, FontId::proportional(11.), app.tokens.text_dim, (card.right() - left - 4.).max(1.));
        paint.galley(pos2(left, metadata_y), galley, app.tokens.text_dim);
    }
    icons::paint(&paint, link.shrink(5.), Icon::Link, if port.hovered() { app.tokens.text } else { app.tokens.text_dim });
    let label = format!("{name} · {action}{}", if assigned { " · Assigned" } else { "" });
    button.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, true, &label));
    app.auto.add_response(&format!("studio.voice.{id}"), &button, &label);
    app.auto.add_response(&format!("studio.voice.{id}.wire"), &port, "Voice connection");
    let button = button.on_hover_text(format!("{name}\\n{action}  ·  drag to assign"));
    production::start_wire(ui.ctx(), &button, Wire::Voice(id.to_owned()), button.rect.right_center());
    production::start_wire(ui.ctx(), &port, Wire::Voice(id.to_owned()), link.center());
    if button.clicked() {
        audition(app, ui.ctx(), profile);
    }
    if let Some(wire) = button.dnd_release_payload::<Wire>()
        && let Wire::SpeakerVoice(speaker) = wire.as_ref()
    {
        assign_voice(app, ui.ctx(), speaker, Some(id));
    }
    if assigned {
        if reveal {
            ui.scroll_to_rect(rect, Some(egui::Align::Center));
        }
        let speaker = app.studio.speaker.clone();
        button.context_menu(|ui| remove_voice(app, ui, &speaker));
    }
}

fn can_assign_voice(studio: &Studio, id: &str) -> bool {
    rows(&studio.data.cast["speakers"]).iter().any(|row| val(row, "id") == id)
        || studio.mapping_mode == "human"
            && rows(&studio.speakers()["speakers"]).iter().any(|row| val(row, "id") == id)
}

fn assign_voice(app: &mut FilmcraftApp, ctx: &egui::Context, speaker: &str, profile: Option<&str>) {
    if profile.is_some() && !can_assign_voice(&app.studio, speaker) {
        app.studio.message = "Select a Manual speaker or a speaker in the published mapping.".into();
        return;
    }
    if app.studio.cast()["assignments"][speaker].as_str() != profile {
        app.studio.enqueue_edit(ctx, Edit::Voice { speaker: speaker.to_owned(), profile: profile.map(str::to_owned) });
    }
}

fn drop_wire(app: &mut FilmcraftApp, ctx: &egui::Context, speaker: &str, wire: &Wire) {
    match wire {
        Wire::Dialogue(lines) if speaker != "NARRATOR" => {
            production::speaker(&mut app.studio, ctx, "assign", json!({"speaker_id":speaker,"line_ids":lines}));
        }
        Wire::Voice(profile) => assign_voice(app, ctx, speaker, Some(profile)),
        _ => {}
    }
}

fn valid_drop(app: &FilmcraftApp, ui: &Ui, id: &str) -> bool {
    egui::DragAndDrop::payload::<Wire>(ui.ctx()).is_some_and(|payload| match payload.as_ref() {
        Wire::Dialogue(_) => id != "NARRATOR",
        Wire::Voice(_) => can_assign_voice(&app.studio, id),
        Wire::SpeakerVoice(_) => false,
    })
}

fn remove_voice(app: &mut FilmcraftApp, ui: &mut Ui, speaker: &str) {
    let assigned = app.studio.cast()["assignments"][speaker].is_string();
    let button = ui.add_enabled(assigned, Button::new("Remove assigned voice"));
    app.auto.add_response("studio.voice.remove", &button, "Remove assigned voice");
    if button.clicked() {
        assign_voice(app, ui.ctx(), speaker, None);
        ui.close();
    }
}

fn compact_voice(voice: &str) -> &str {
    voice.split_once(" — ").map_or(voice, |(short, _)| short)
}

fn description(app: &FilmcraftApp, card: &Value) -> String {
    let id = val(card, "id");
    let voice = val(&app.studio.cast()["assignment_names"], id);
    let info = format!("{} · {} dialogue units", name(card), card["count"].as_u64().unwrap_or(0));
    if voice.is_empty() { info } else { format!("{info}\\nVoice · {voice}") }
}

fn paint_card(app: &FilmcraftApp, ui: &Ui, rect: Rect, card: &Value, hovered: bool, node: bool, small: bool) {
    let id = val(card, "id");
    let ink = color(card, app.tokens.accent);
    let selected = app.studio.speaker == id;
    let target = hovered && valid_drop(app, ui, id);
    let fill = app.tokens.control_surface.lerp_to_gamma(
        ink,
        if selected || target {
            0.41
        } else if hovered {
            0.32
        } else {
            0.25
        },
    );
    let border = if target || selected { app.tokens.accent_hover } else { ink.gamma_multiply(0.63) };
    let paint = ui.painter_at(rect);
    paint.rect(rect, 5., fill, Stroke::new(if selected || target { 1.5 } else { 1. }, border), egui::StrokeKind::Inside);
    let display = name(card);
    let count = card["count"].as_u64().unwrap_or(0);
    let voice = compact_voice(val(&app.studio.cast()["assignment_names"], id));
    if small {
        let galley = super::home_ellipsized(&paint, &display, super::home_semibold(13.), app.tokens.text, (rect.width() - 8.).max(1.));
        paint.galley(rect.center() - galley.size() / 2., galley, app.tokens.text);
        return;
    }
    let pad = if node { 27. } else { 8. };
    let count = format!("{count}D");
    let count_galley = paint.layout_no_wrap(count, FontId::proportional(11.), app.tokens.text_dim);
    let left = rect.left() + 9.;
    let top = rect.top() + 9.;
    let right = rect.right() - pad;
    let width = (right - left - count_galley.size().x - 6.).max(1.);
    let galley = super::home_ellipsized(&paint, &display, super::home_semibold(14.), app.tokens.text, width);
    paint.galley(pos2(left, top), galley, app.tokens.text);
    paint.galley(pos2(right - count_galley.size().x, top + 2.), count_galley, app.tokens.text_dim);
    if !voice.is_empty() {
        let voice = super::home_ellipsized(&paint, voice, FontId::proportional(12.), app.tokens.text, (right - left).max(1.));
        paint.galley(pos2(left, top + 19.), voice, app.tokens.text);
    }
}

pub(super) use canvas::show as canvas;
