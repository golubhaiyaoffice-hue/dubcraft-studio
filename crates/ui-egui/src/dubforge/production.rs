use super::{FilmcraftApp, PanelKind, PathBuf, Pending, Rect, Studio, Ui, UiBuilder, Value, json, prepare, rows, sequence, switch, val};
use egui::{Align2, Color32, FontId, Sense, Stroke, pos2, vec2};
use filmcraft_time::Tick;

#[derive(Clone)]
pub(super) enum Wire {
    Dialogue(std::collections::BTreeSet<String>),
    Voice(String),
    SpeakerVoice(String),
}
pub(super) fn key(row: &Value) -> &str {
    ["line_id", "id", "block_id"].into_iter().find_map(|k| row[k].as_str()).unwrap_or("")
}
pub(super) fn label(row: &Value) -> &str {
    ["target_text", "text", "source_text", "summary", "block_id", "id"].into_iter().filter_map(|k| row[k].as_str()).find(|s| !s.is_empty()).unwrap_or("")
}
pub(super) fn visible_rows(s: &Studio) -> &[Value] {
    if s.page == "AI Visual" {
        rows(&super::visual_ui::active(s)["blocks"])
    } else if s.page == "Casting" || s.page == "Prepare" {
        let raw = rows(&s.data.segments["review_lines"]);
        if raw.is_empty() { rows(&s.data.segments["lines"]) } else { raw }
    } else {
        rows(&s.data.segments["lines"])
    }
}
pub(super) fn select(app: &mut FilmcraftApp, row: &Value) {
    if app.studio.draft != app.studio.original {
        app.studio.message = "Save or discard the current script draft first.".into();
        return;
    }
    let id = key(row);
    app.studio.selected = id.into();
    if app.studio.page == "Casting" {
        let speaker = val(&app.studio.speakers()["line_speakers"][id], "speaker_ref").to_owned();
        if !speaker.is_empty() { app.studio.speaker = speaker; }
    }
    app.studio.history = Value::Null;
    let script = &app.studio.data.script["script"];
    let target = rows(&script["lines"]).iter().find(|x| key(x) == id);
    app.studio.original = target.and_then(|x| x["target_tagged_text"].as_str().or(x["target_text"].as_str())).unwrap_or("").into();
    app.studio.draft = app.studio.original.clone();
    app.studio.draft_revision = script["revision"].clone();
    app.stop_for_scrub();
    app.session.set_playhead(Tick::from_seconds_f64(row["start"].as_f64().unwrap_or(0.)));
    if app.studio.page == "Script & Dub" { super::workflow_ui::remember_selection(app); }
}
pub(super) fn command(app: &mut FilmcraftApp, ui: &mut Ui, title: &str, path: &str, body: Value) {
    let busy = rows(&app.studio.data.jobs["jobs"]).iter().any(|j| val(j, "slug") == app.studio.slug && matches!(val(j, "status"), "queued" | "running"));
    let enabled = !app.studio.slug.is_empty() && !app.studio.request_pending() && (!busy || path.ends_with("/cancel"));
    let r = ui.add_enabled(enabled, egui::Button::new(title).min_size(vec2(ui.available_width().min(256.), 30.)));
    app.auto.add_response(&format!("studio.action.{title}"), &r, title);
    if r.clicked() {
        app.studio.act(ui.ctx(), "POST", path, body)
    }
}
pub(super) fn speaker(s: &mut Studio, ctx: &egui::Context, op: &str, payload: Value) {
    if op == "assign" {
        let id = payload["speaker_id"].as_str();
        let doc = s.speakers();
        if !doc["revision"].is_number() || id.is_some_and(|id| !rows(&doc["speakers"]).iter().any(|speaker| val(speaker,"id") == id)) {
            return;
        }
        let lines: std::collections::BTreeSet<_> = rows(&payload["line_ids"]).iter().filter_map(Value::as_str)
            .filter(|line| doc["line_speakers"][line].is_object() && doc["line_speakers"][line]["speaker_ref"].as_str() != id)
            .map(str::to_owned).collect();
        if !lines.is_empty() {
            s.enqueue_edit(ctx, super::metadata_edits::Edit::Dialogue { mode:s.mapping_mode.clone(), lines, speaker:id.map(str::to_owned) });
        }
        return;
    }
    let doc = &s.data.speakers;
    if doc["revision"].is_number() {
        let mode = if s.mapping_mode == "ai" { "ai" } else { "human" };
        s.act(
            ctx,
            "POST",
            &format!("speakers/{op}?mode={mode}"),
            json!({"payload":payload,"expected_revision":doc["revision"],"expected_script_revision":doc["script_revision"]}),
        );
    }
}
pub(super) fn create_project(app: &mut FilmcraftApp, ctx: &egui::Context, path: PathBuf) {
    if !path.extension().and_then(|s| s.to_str()).is_some_and(|s| ["mp4", "mov", "mkv", "avi", "webm", "m4v"].contains(&s.to_lowercase().as_str())) {
        app.studio.message = "Choose one source video.".into();
        return;
    }
    if app.studio.api.is_none() || app.studio.pending.is_some() {
        app.studio.message = "Wait for local processing to be ready, then import your video.".into();
        return;
    }
    super::project_switch::begin(app, ctx, super::project_switch::Destination::Import(path));
}
pub(super) fn import(app: &mut FilmcraftApp, ui: &mut Ui) {
    ui.heading("Primary source");
    ui.horizontal(|ui| {
        ui.label("Source language");
        ui.text_edit_singleline(&mut app.studio.src_lang);
    });
    ui.label("Speaker mode");
    ui.horizontal_wrapped(|ui| {
        for (multi, label) in [(false, "Single Speaker"), (true, "Multi Speaker")] {
            let button = ui.selectable_value(&mut app.studio.import_multi_speaker, multi, label);
            app.auto.add(&format!("studio.import.speaker.{multi}"), button.rect, label);
        }
    });
}
pub(crate) fn empty_monitor(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect) {
    let t = app.tokens;
    ui.painter().rect_filled(rect, 0., t.field_bg);
    let mut child = ui.new_child(UiBuilder::new().max_rect(rect.shrink(18.)).layout(egui::Layout::top_down(egui::Align::Center)));
    child.add_space((rect.height() * 0.45 - 57.).max(0.));
    let (icon, _) = child.allocate_exact_size(vec2(44., 44.), Sense::hover());
    crate::icons::paint(child.painter(), icon, crate::icons::Icon::Film, t.icon);
    child.add_space(10.);
    child.heading("Drop your source video here");
    child.add_space(10.);
    browse_video(app, &mut child, "Browse video…");
}
pub(super) fn browse_video(app: &mut FilmcraftApp, ui: &mut Ui, label: &str) {
    let browse = ui.add_enabled(app.studio.api.is_some() && app.studio.pending.is_none(), egui::Button::new(label).min_size(vec2(125., 32.)));
    app.auto.add("studio.import", browse.rect, label);
    if browse.clicked()
        && let Some(path) = rfd::FileDialog::new().add_filter("Video", &["mp4", "mov", "mkv", "avi", "webm", "m4v"]).pick_file()
    {
        create_project(app, ui.ctx(), path);
    }
}
pub(super) fn draw(app: &mut FilmcraftApp, ui: &mut Ui, kind: PanelKind) {
    if kind == PanelKind::DialogueStrip {
        strip(app, ui);
        return;
    }
    if app.studio.page == "Prepare" && kind != PanelKind::DubDialogue {
        super::prepare::controls(app, ui);
        return;
    }
    if kind == PanelKind::SpeakerMap {
        super::casting::canvas(app, ui);
        paint_wire(app, ui);
        return;
    }
    if kind != PanelKind::DubDialogue && app.studio.page == "Casting" {
        super::casting::controls(app, ui);
        return;
    }
    if kind == PanelKind::Production && app.studio.page == "AI Visual" && !app.studio.slug.is_empty() {
        super::visual_ui::draw(app, ui);
        return;
    }
    if app.studio.page == "Script & Dub" {
        if kind == PanelKind::DubDialogue {
            super::workflow_ui::generation(app, ui);
        } else if !app.studio.slug.is_empty() {
            super::workflow_ui::script(app, ui);
        }
        return;
    }
    egui::ScrollArea::vertical().show(ui, |ui| {
        if kind == PanelKind::DubDialogue {
            if app.studio.page == "Edit" {
                timing(app, ui);
            } else {
                inspector(app, ui);
            }
            return;
        }
        ui.spacing_mut().item_spacing.y = 7.;
        if app.studio.slug.is_empty() {
            ui.label("Open a dubbing project in Prepare.");
            return;
        }
        if ui.button("Refresh").clicked() {
            app.studio.refresh(ui.ctx())
        }
    });
}
pub(super) fn speaker_shortcut(app: &mut FilmcraftApp, ui: &mut Ui, sid: &str) {
    let hotkey = shortcut_id(&app.studio.slug, sid);
    let current = ui.ctx().data_mut(|d| d.get_persisted::<String>(hotkey)).unwrap_or_default();
    egui::ComboBox::from_id_salt("speaker-shortcut").selected_text(if current.is_empty() { "No shortcut" } else { &current }).show_ui(ui, |ui| {
        for candidate in ["", "A", "B", "C", "D", "E", "F", "G", "H"] {
            if ui.selectable_label(current == candidate, if candidate.is_empty() { "None" } else { candidate }).clicked() {
                ui.ctx().data_mut(|d| {
                    for card in rows(&app.studio.speakers()["speakers"]) {
                        let other = shortcut_id(&app.studio.slug, val(card, "id"));
                        if !candidate.is_empty() && d.get_persisted::<String>(other).as_deref() == Some(candidate) {
                            d.remove::<String>(other);
                        }
                    }
                    d.insert_persisted(hotkey, candidate.to_owned());
                });
                ui.close();
            }
        }
    });
}

fn shortcut_id(slug: &str, speaker: &str) -> egui::Id {
    egui::Id::unique(("casting-shortcut", slug, speaker))
}

fn assign_selection(app: &mut FilmcraftApp, ctx: &egui::Context, sid: &str) {
    let ids = app.studio.selected_dialogues.clone();
    if !ids.is_empty() {
        speaker(&mut app.studio, ctx, "assign", json!({"line_ids":ids,"speaker_id":sid}));
    }
}

pub(super) fn casting_key(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if app.studio.home || app.studio.page != "Casting" || ctx.text_edit_focused()
        || ctx.any_popup_open() || ctx.memory(|memory| memory.top_modal_layer().is_some())
    {
        return;
    }
    if ctx.input(|i| i.key_pressed(egui::Key::Escape)) {
        let dragging = egui::DragAndDrop::take_payload::<Wire>(ctx).is_some();
        let had_wire = ctx.data_mut(|d| d.remove_temp::<egui::Pos2>(egui::Id::unique("casting-wire"))).is_some();
        if !dragging && !had_wire {
            app.studio.selected_dialogues.clear();
        }
        return;
    }
    if app.studio.selected_dialogues.is_empty() { return; }
    let letter = ctx.input(|i| {
        if i.modifiers.any() { return None; }
        [(egui::Key::A, "A"), (egui::Key::B, "B"), (egui::Key::C, "C"), (egui::Key::D, "D"),
         (egui::Key::E, "E"), (egui::Key::F, "F"), (egui::Key::G, "G"), (egui::Key::H, "H")]
            .into_iter().find(|(key, _)| i.key_pressed(*key)).map(|(_, letter)| letter)
    });
    if let Some(letter) = letter {
        let sid = rows(&app.studio.data.speakers["speakers"]).iter().map(|row| val(row, "id")).find(|sid| {
            ctx.data_mut(|d| d.get_persisted::<String>(shortcut_id(&app.studio.slug, sid))).as_deref() == Some(letter)
        }).map(str::to_owned);
        if let Some(sid) = sid { assign_selection(app, ctx, &sid); }
    }
}

#[derive(Clone, Copy, Default)]
struct ReviewFollow {
    playing: bool,
    manual: bool,
    last_playhead: Option<Tick>,
    seek_epoch: u64,
}

fn take_arrows(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect, id: &str, take: &Value) {
    if rect.width() < 88. || !super::workflow_ui::take_controls_enabled(app) { return; }
    let choices = rows(&take["available_takes"]);
    let Some(index) = choices.iter().position(|choice| choice["active"] == true) else { return; };
    let adjacent = [
        (index.checked_sub(1).and_then(|i| choices.get(i)), "prev", "Previous Take", -1., crate::icons::Icon::ChevronRight),
        (choices.get(index + 1), "next", "Next Take", 1., crate::icons::Icon::ChevronRight),
    ];
    for (choice, action, label, side, icon) in adjacent {
        let Some(choice) = choice else { continue; };
        let center = pos2(if side < 0. { rect.left() + 13. } else { rect.right() - 13. }, rect.center().y + 3.);
        let button = Rect::from_center_size(center, vec2(21., 24.));
        let clipped = button.intersect(ui.clip_rect());
        if clipped.width() < 18. || clipped.height() < 15. { continue; }
        let response = ui.interact(clipped, ui.scope_id().with((id, action)), Sense::click()).on_hover_text(label);
        app.auto.add_response(&format!("studio.take.{action}.{id}"), &response, label);
        let painter = ui.painter().with_clip_rect(clipped);
        painter.rect_filled(button, 3., if response.hovered() { app.tokens.hover } else { app.tokens.panel_bg });
        if side < 0. {
            painter.line_segment([center + vec2(2., -4.), center + vec2(-2., 0.)], Stroke::new(1.2, app.tokens.text));
            painter.line_segment([center + vec2(-2., 0.), center + vec2(2., 4.)], Stroke::new(1.2, app.tokens.text));
        } else {
            crate::icons::paint(&painter, button.shrink(4.), icon, app.tokens.text);
        }
        if response.clicked() {
            super::workflow_ui::restore_take(app, ui.ctx(), id, choice);
        }
    }
}

fn strip(app: &mut FilmcraftApp, ui: &mut Ui) {
    let preparing = app.studio.page == "Prepare";
    let separation = preparing && app.studio.tab == 0;
    if app.studio.new_input || app.studio.slug.is_empty() {
        ui.weak("Import a video to review its audio.");
        return;
    }
    let Some(seq) = app.session.active_sequence() else {
        return;
    };
    let dur = seq.duration().seconds().max(0.001);
    let rate = seq.settings.frame_rate;
    let mut tracks = Vec::new();
    let page = app.studio.page;
    let t = app.tokens;
    let track_id = ui.make_persistent_id(("review-track-height", page, &app.studio.slug));
    let chart_id = ui.make_persistent_id(("review-scroll", page, &app.studio.slug));
    let layout_id = chart_id.with("zoom");
    app.studio.zoom = ui.ctx().data_mut(|d| d.get_persisted::<f32>(layout_id)).unwrap_or(1.);
    let lane_height = |ui: &Ui, name: &str| ui.ctx().data_mut(|d| d.get_persisted::<f32>(track_id.with(name))).unwrap_or(44.);
    let vis_id = chart_id.with(("tracks", if preparing {app.studio.tab} else {0}));
    let mut hidden = ui.ctx().data_mut(|d| d.get_persisted::<std::collections::BTreeMap<String, bool>>(vis_id)).unwrap_or_default();
    let review = prepare::lines(&app.studio);
    let mut lanes: Vec<(&str, Vec<Value>)> = Vec::new();
    if preparing && !separation {
        lanes.push(("Transcript", review.to_vec()));
    }
    if page != "Prepare" {
        let mut content = visible_rows(&app.studio).to_vec();
        for row in &mut content {
            let id = key(row).to_owned();
            if page == "Casting" {
                let mapping = &app.studio.speakers()["line_speakers"][&id];
                if mapping.is_object() {
                    row["speaker_color"] = mapping["speaker_color"].clone();
                    row["speaker_ref"] = mapping["speaker_ref"].clone();
                }
            } else if page == "Script & Dub"
                && let Some(line) = rows(&app.studio.data.script["script"]["lines"]).iter().find(|line| key(line)==id)
            {
                row["target_text"] = line["target_text"].clone();
            }
        }
        lanes.push((match page {"AI Visual"=>"AI Visual Blocks","Casting"=>"Dialogue Mapping",_=>"Script"},content));
    }
    if page == "AI Visual" {
        lanes.push(("Transcript", review.to_vec()));
    }
    lanes.retain(|(_,content)|!content.is_empty());
    let raw_names: Vec<_> = if page == "Script & Dub" { seq.audio_tracks.iter().map(|track| track.name.clone()).collect() } else { Vec::new() };
    for (index, track) in seq.audio_tracks.iter().enumerate() {
        let Some(clip) = track.items.first() else { continue; };
        if page == "Script & Dub" && sequence::raw_lane(track, &app.session, &app.studio.slug) {
            tracks.push((index + 10_000, raw_names[index].as_str(), track.muted, track.solo, track.volume_db, track.items.clone(), None));
            continue;
        }
        if page == "Script & Dub" && index > 0 { continue; }
        let role = if index == 0 { None } else {
            let Some(role) = sequence::Stem::for_item(&app.session, &app.studio.slug, clip.item).filter(|role| app.studio.stems[role.index()]) else {continue};
            Some(role)
        };
        let name = role.map_or("Original audio", sequence::Stem::label);
        tracks.push((index, name, track.muted, track.solo, track.volume_db, vec![clip.clone()], role));
    }
    tracks.sort_by_key(|track|track.6.map_or(0,|role|role.index()+1));
    let used = app.studio.data.project["prepare"]["transcription_source"].as_str()
        .or(app.studio.data.project["project"]["asr_audio_source"].as_str());
    let default_audio = if used != Some("original") && tracks.iter().any(|track|track.1=="Vocals" && !track.2) { "Vocals" } else {"Original audio"};
    let dur = tracks.iter().filter(|track| track.0 >= 10_000).flat_map(|track| &track.5)
        .map(|clip| (clip.start + clip.duration).seconds()).fold(dur, f64::max);
    let default_hidden = |name| !separation && matches!(name, "Original audio" | "Vocals" | "Background") && name != default_audio;
    let mut display = app.session.prefs.general.dubforge_take_display;
    let take_display = page == "Script & Dub";
    let mut reset_offset = false;
    let mut close_menu = false;
    {
        let mut menu = |app: &mut FilmcraftApp, ui: &mut Ui| {
            if take_display {
                for (id, label, setting) in [
                    ("waveforms", "Show Audio Waveforms", &mut display.waveforms),
                    ("names", "Show Audio Names", &mut display.names),
                    ("numbers", "Show Take Numbers", &mut display.numbers),
                    ("navigation", "Show Take Navigation", &mut display.navigation),
                ] {
                    let response = ui.checkbox(setting, label);
                    app.auto.add_response(&format!("studio.review.display.{id}"), &response, label);
                }
                ui.separator();
            }
            let names: std::collections::BTreeSet<_> = tracks.iter().map(|t|t.1).chain(lanes.iter().map(|t|t.0)).collect();
            for name in names {
                let mut show = !hidden.get(name).copied().unwrap_or_else(||default_hidden(name));
                let response = ui.checkbox(&mut show,name);
                app.auto.add_response(&format!("studio.review.visibility.{name}"),&response,name);
                if response.changed() { hidden.insert(name.to_owned(),!show); }
            }
            let fit = ui.button("Fit Timeline");
            app.auto.add_response("studio.review.fit",&fit,"Fit Timeline");
            if fit.clicked() { app.studio.zoom = 1.; reset_offset = true; close_menu = true; ui.close(); }
        };
        if let Some(pos) = app.studio.strip_settings_at {
            let area = egui::Area::new(egui::Id::unique("studio-strip-settings"))
                .order(egui::Order::Foreground)
                .fixed_pos(pos)
                .show(ui.ctx(), |ui| {
                    egui::Frame::popup(ui.style()).show(ui, |ui| menu(app, ui));
                });
            let inside = area.response.rect.contains(ui.input(|i| i.pointer.interact_pos()).unwrap_or_default());
            // The click that opened the menu is still "pressed" this frame.
            let opened = ui.ctx().data(|d| d.get_temp::<u64>(egui::Id::unique("studio-strip-settings-frame")));
            let same_frame = opened == Some(ui.ctx().cumulative_frame_nr());
            let dismissed = !same_frame && (!inside && ui.input(|i| i.pointer.any_pressed())
                || ui.input(|i| i.key_pressed(egui::Key::Escape)));
            if close_menu || dismissed {
                app.studio.strip_settings_at = None;
            }
        }
    }
    ui.ctx().data_mut(|d| d.insert_persisted(vis_id, hidden.clone()));
    if display != app.session.prefs.general.dubforge_take_display {
        let mut prefs = app.session.prefs.clone();
        prefs.general.dubforge_take_display = display;
        if let Err(error) = app.session.set_prefs(prefs) {
            app.studio.message = format!("Could not save timeline display preferences. {error}");
        }
    }
    tracks.retain(|track| !hidden.get(track.1).copied().unwrap_or_else(||default_hidden(track.1)));
    lanes.retain(|lane| !hidden.get(lane.0).copied().unwrap_or(false));
    ui.add_space(6.);
    let row_top = 30.;
    let draw = |ui: &mut Ui| {
        let head = if tracks.is_empty() && lanes.is_empty() { 0. } else { (ui.available_width() * 0.17).clamp(207., 280.) };
        let available_width = ui.available_width();
        let origin = ui.cursor().min;
        let mut lane_positions = Vec::with_capacity(tracks.len());
        let mut resize_edges = Vec::with_capacity(tracks.len() + 1);
        let mut next_row = row_top;
        let mut lane_rows = Vec::new();
        for (name, _) in &lanes {
            let height = lane_height(ui,name);
            lane_rows.push((next_row,height));
            let label = Rect::from_min_size(origin + vec2(0.,next_row+3.),vec2(head-5.,height-5.));
            ui.painter().rect_filled(label,4.,t.control_surface);
            let visual_header = *name == "AI Visual Blocks";
            let script_header = page == "Script & Dub" && *name == "Script" && super::workflow_ui::imported(&app.studio);
            let can_delete = visual_header || script_header || preparing && *name == "Transcript";
            if can_delete {
                let id = if visual_header { "analysis-block-header" } else if script_header {
                    "script-track-header"
                } else { "prepare-transcript-header" };
                let mut header = ui.new_child(
                    UiBuilder::new().id_salt(id).max_rect(label.shrink2(vec2(5., 0.))).layout(egui::Layout::left_to_right(egui::Align::Center)),
                );
                if visual_header {
                    super::visual_ui::track_trash(app, &mut header);
                } else if script_header {
                    super::workflow_ui::script_trash(app, &mut header, "studio.track.script.delete");
                } else {
                    prepare::transcript_trash(app, &mut header);
                }
            }
            ui.painter().text(label.left_center()+vec2(if can_delete { 34. } else { 12. },0.),
                Align2::LEFT_CENTER,*name,FontId::proportional(13.),t.text);
            next_row += height;
            resize_edges.push((name.to_string(),format!("studio.track.{}.resize",name.to_ascii_lowercase().replace(' ',"-")),next_row,height));
        }
        if head > 0. {
            for (i, name, mute, solo, volume, clips, role) in &tracks {
                let lane_key = if *i >= 10_000 {format!("{name} {i}")} else {name.to_string()};
                let track_height = lane_height(ui,&lane_key);
                let rect = Rect::from_min_size(origin + vec2(0., next_row), vec2(head - 5., track_height - 4.));
                lane_positions.push((next_row, track_height));
                next_row += track_height;
                resize_edges.push((lane_key, format!("studio.track.{i}.resize"), next_row, track_height));
                ui.painter().rect_filled(rect, 4., t.control_surface);
                let mut row = ui.new_child(
                    UiBuilder::new().id_salt(("strip", i)).max_rect(rect.shrink2(vec2(5., 0.))).layout(egui::Layout::left_to_right(egui::Align::Center)),
                );
                let can_delete = separation && role.is_some();
                if separation && let Some(stem) = role {
                    prepare::stem_trash(app, &mut row, *stem);
                }
                let track_name = egui::Label::new(*name).truncate();
                let track_name = if can_delete { track_name.halign(egui::Align::Min) } else { track_name };
                let name_response = row.add_sized([head - if can_delete { 154. } else { 126. }, 24.], track_name);
                if *i >= 10_000 {
                    // A generated lane holds one take per dialogue: its header removes them all.
                    let lines: Vec<String> = clips.iter().filter_map(|clip| sequence::line_for(&app.session, &app.studio.slug, clip.item)).collect();
                    if !lines.is_empty() {
                        name_response.context_menu(|ui| {
                            if ui.button(format!("Remove All Generated Audio on This Track ({})", lines.len())).clicked() {
                                super::workflow_ui::ask_remove(app, lines.clone());
                                ui.close();
                            }
                        });
                    }
                }
                let mut fields = json!({"strip":format!("A{}", if *i >= 10_000 { i - 10_000 + 1 } else { i + 1 })});
                let mut dirty = false;
                for (key, symbol, enabled) in [("muted", "M", *mute), ("solo", "S", *solo)] {
                    let response = row.selectable_label(enabled, symbol).on_hover_text(if key == "muted" { "Mute track" } else { "Solo track" });
                    app.auto.add(&format!("studio.track.{i}.{key}"), response.rect, name);
                    if response.clicked() {
                        fields[key] = json!(!enabled);
                        dirty = true;
                    }
                }
                let mut db = *volume;
                let gain = row.add(egui::DragValue::new(&mut db).range(-90.0..=12.0).speed(0.25).suffix(" dB"));
                app.auto.add(&format!("studio.track.{i}.gain"), gain.rect, "Track gain");
                if gain.changed() {
                    fields["volumeDb"] = json!(db);
                    dirty = true;
                }
                if dirty && let Err(e) = app.session.execute("mixer.setStrip", fields) {
                    app.studio.message = e.to_string();
                }
            }
        }
        let height = next_row.max(row_top + 15.);
        let area = Rect::from_min_size(origin + vec2(head, 0.), vec2((available_width - head).max(1.), height + 13.));
        let mut chart = ui.new_child(UiBuilder::new().max_rect(area).id_salt("review-chart"));
        chart.set_clip_rect(area.intersect(ui.clip_rect()));
        let base = area.width();
        let mut offset = ui.ctx().data_mut(|d| d.get_persisted(chart_id)).unwrap_or(0_f32);
        let follow_id = chart_id.with("follow");
        let mut follow = ui.ctx().data(|d| d.get_temp::<ReviewFollow>(follow_id)).unwrap_or_default();
        let playing = app.playback.playing;
        if playing && !follow.playing {
            follow.manual = false;
        }
        follow.playing = playing;
        let pointer_inside = ui.ctx().pointer_hover_pos().is_some_and(|pointer| area.intersect(ui.clip_rect()).contains(pointer));
        let dragging = pointer_inside && ui.input(|input| input.pointer.primary_down());
        if reset_offset {
            offset = 0.;
            follow.manual = false;
        }
        let wheel_rect = Rect::from_min_max(
            origin,
            pos2(origin.x + available_width, (origin.y + height + 13.).max(ui.clip_rect().bottom())),
        ).intersect(ui.clip_rect());
        if ui.rect_contains_pointer(wheel_rect)
            && let Some(pointer) = ui.ctx().pointer_hover_pos()
        {
            let wheel = crate::panels::timeline::wheel_input(ui.ctx());
            let delta = if wheel.delta.x.abs() > wheel.delta.y.abs() { wheel.delta.x } else { wheel.delta.y };
            if delta.abs() > 0.01 || (wheel.pinch - 1.).abs() > 0.0001 {
                follow.manual |= playing;
                if wheel.alt || wheel.command || (wheel.pinch - 1.).abs() > 0.0001 {
                    let anchor = (pointer.x - area.left()).clamp(0., base);
                    let factor = if (wheel.pinch - 1.).abs() > 0.0001 { wheel.pinch } else { (1. + delta * 0.01).clamp(0.5, 2.) };
                    let zoom = (app.studio.zoom * factor).clamp(1., 64.);
                    offset = (offset + anchor) * zoom / app.studio.zoom - anchor;
                    app.studio.zoom = zoom;
                } else {
                    offset -= delta;
                }
                ui.input_mut(|input| input.smooth_scroll_delta = egui::Vec2::ZERO);
            }
        }
        let width = base * app.studio.zoom;
        let max_offset = (width - base).max(0.);
        offset = offset.clamp(0., max_offset);
        let follow_transcript = page != "Prepare" || app.studio.tab != 1 || prepare::follow_playback(app, ui.ctx());
        let playhead = app.session.playhead();
        let explicit_seek = follow.seek_epoch != app.studio.review_seek_epoch
            || !playing && follow.last_playhead != Some(playhead);
        let scrub = chart_id.with("scrub");
        let scrubbing = ui.ctx().is_being_dragged(scrub);
        if scrubbing && let Some(pointer) = ui.ctx().pointer_interact_pos() {
            let edge = 28_f32.min(base * 0.25);
            let distance = (pointer.x - area.left()).clamp(0., base);
            let velocity = if distance < edge { (distance - edge) / edge }
                else if distance > base - edge { (distance - (base - edge)) / edge }
                else { 0. };
            if velocity != 0. {
                let dt = ui.input(|i| i.stable_dt).clamp(0., 0.05);
                let next = (offset + velocity * 720. * dt).clamp(0., max_offset);
                if next != offset {
                    offset = next;
                    ui.ctx().request_repaint();
                }
            }
        } else if !reset_offset && !dragging {
            if explicit_seek { follow.manual = false; }
            let cursor = width * (playhead.seconds() / dur).clamp(0., 1.) as f32;
            if (explicit_seek || playing && follow_transcript && !follow.manual)
                && !(offset..=offset + base).contains(&cursor)
            {
                offset = (cursor - base * 0.5).clamp(0., max_offset);
            }
        }
        let scroll = egui::ScrollArea::horizontal().id_salt((page, &app.studio.slug))
            .horizontal_scroll_offset(offset.clamp(0., (width - base).max(0.)))
            .scroll_source(egui::scroll_area::ScrollSource::SCROLL_BAR);
        let output = scroll.show_viewport(&mut chart, |ui, view| {
            let (rect, _) = ui.allocate_exact_size(vec2(width, height), Sense::hover());
            // Give scrubbing and block edges distinct hit targets, so a range drag
            // never gets captured by the full timeline's playhead interaction first.
            let ruler = Rect::from_min_size(rect.min, vec2(rect.width(), 29.));
            let response = ui.interact(ruler, scrub, Sense::click_and_drag());
            let x = |sec: f64| rect.left() + width * (sec / dur) as f32;
            let paint = ui.painter_at(rect);
            let fps = rate.as_f64().max(1.);
            let (minor, major) = crate::panels::timeline::ruler_steps(width as f64 / dur / fps, rate.timecode_base());
            let frame_at = |px: f32| (px.max(0.) as f64 / width as f64 * dur * fps) as i64;
            let first = frame_at(view.left()) / minor * minor;
            for frame in (first..=frame_at(view.right()).saturating_add(minor)).step_by(minor as usize) {
                let sec = frame as f64 / fps;
                let px = x(sec);
                paint.vline(px, rect.top() + 20.0..=rect.top() + 27., Stroke::new(1., t.control_border));
                if frame % major == 0 {
                    paint.text(
                        pos2(px + 2., rect.top()),
                        Align2::LEFT_TOP,
                        format!("{:02}:{:02}.{:02}", sec as u64 / 60, sec as u64 % 60, frame % rate.timecode_base().max(1)),
                        FontId::monospace(11.),
                        t.text_dim,
                    );
                }
            }
            if (response.clicked() || response.dragged() || response.drag_stopped())
                && let Some(p) =
                    response.interact_pointer_pos().or_else(|| response.drag_stopped().then(|| ui.input(|input| input.pointer.latest_pos())).flatten())
            {
                app.stop_for_scrub();
                app.session.set_playhead(Tick::from_seconds_f64(((((p.x - area.left()).clamp(0., base) + view.left()) / width).clamp(0., 1.) as f64) * dur));
            }
            let time = app.session.playhead().seconds();
            let empty = ui.interact(Rect::from_min_max(pos2(rect.left(), ruler.bottom()), rect.max), chart_id.with("empty"), Sense::click());
            let mut generated_selection = None;
            for ((i, name, mute, _, _, clips, _), (row, height)) in tracks.iter().zip(&lane_positions) {
                for clip in clips {
                let top = rect.top() + row;
                let r = Rect::from_min_max(pos2(x(clip.start.seconds()), top), pos2(x((clip.start + clip.duration).seconds()), top + height - 4.));
                let col = match *name {
                    "Vocals" => Color32::from_rgb(145, 142, 214),
                    "Background" => Color32::from_rgb(74, 169, 163),
                    _ if *i >= 10_000 => Color32::from_rgb(113, 183, 152),
                    _ => Color32::from_rgb(115, 165, 208),
                };
                let generated_id = (*i >= 10_000).then(|| sequence::line_for(&app.session, &app.studio.slug, clip.item)).flatten();
                let selected = generated_id.as_ref().is_some_and(|id| {
                    id == &app.studio.selected || app.studio.selected_dialogues.contains(id)
                });
                paint.rect_filled(r, 3., col.gamma_multiply(if *mute { 0.24 } else if selected { 0.58 } else { 0.40 }));
                if let Some(id) = &generated_id {
                    let hit = r.intersect(ui.clip_rect());
                    if hit.is_positive() {
                        let response = ui.interact(hit, chart_id.with((clip.id, "generated-take")), Sense::click())
                            .on_hover_text(format!("{id} · {:.3} s", clip.duration.seconds()));
                        app.auto.add_response(&format!("studio.take.clip.{id}"), &response, id);
                        response.context_menu(|ui| super::workflow_ui::clip_menu(app, ui, id, true));
                        if response.clicked() {
                            // A click selects one take; Cmd/Ctrl or Shift adds it to the selection,
                            // so the context menu and Delete act on every selected take.
                            let modifiers = ui.input(|input| input.modifiers);
                            if modifiers.command || modifiers.shift {
                                if !app.studio.selected_dialogues.remove(id) {
                                    app.studio.selected_dialogues.insert(id.clone());
                                }
                                app.studio.selected = id.clone();
                            } else {
                                app.studio.selected_dialogues.clear();
                                app.studio.selected_dialogues.insert(id.clone());
                                generated_selection = Some(id.clone());
                            }
                        }
                        if selected { paint.rect_stroke(r, 3., Stroke::new(2., t.accent_hover), egui::StrokeKind::Inside); }
                    }
                }
                if !take_display || display.waveforms {
                    let peaks = crate::panels::timeline::request_peaks(app, clip.item, clip.audio_stream);
                    if peaks.as_ref().is_some_and(|v| !v.is_empty()) {
                        crate::panels::timeline::draw_review_waveform(app, &paint, r, clip, if *mute { col.gamma_multiply(0.62) } else { col });
                        let id = if let Some(line) = &generated_id { format!("studio.take.waveform.{line}") }
                            else {format!("studio.waveform.{i}")};
                        app.auto.add(&id,r.intersect(area),name);
                    } else {
                        paint.text(
                            pos2(rect.left() + view.left() + 10., r.center().y),
                            Align2::LEFT_CENTER,
                            if peaks.is_none() { "Reading audio waveform…" } else { "Audio waveform unavailable" },
                            FontId::proportional(12.),
                            t.text_dim,
                        );
                        if peaks.is_none() {
                            ui.ctx().request_repaint_after(std::time::Duration::from_millis(250));
                        }
                    }
                }
                if let Some(id) = generated_id.as_deref() {
                    let hit = r.intersect(ui.clip_rect());
                    let clip_paint = paint.with_clip_rect(hit);
                    if display.names && r.width() >= 32. {
                        let badge = Rect::from_min_size(r.left_top() + vec2(3., 2.), vec2(59., 15.));
                        clip_paint.rect_filled(badge, 2., t.panel_bg);
                        clip_paint.text(badge.left_center() + vec2(3., 0.), Align2::LEFT_CENTER, id, FontId::proportional(11.), t.text);
                    }
                    if display.numbers && r.width() >= if display.names { 89. } else { 29. }
                        && let Some(number) = sequence::item_take_number(&app.session.project, clip.item)
                    {
                        clip_paint.text(r.right_top() + vec2(-6., 3.), Align2::RIGHT_TOP, format!("T{number}"), FontId::proportional(11.), t.text);
                    }
                    if display.navigation && (selected || ui.rect_contains_pointer(hit))
                        && let Some(take) = rows(&app.studio.data.takes["takes"]).iter().find(|take| take["line_id"] == id).cloned()
                    {
                        take_arrows(app, ui, r, id, &take);
                    }
                }
            }
            }
            if let Some(id) = generated_selection
                && let Some(row) = visible_rows(&app.studio).iter().find(|row| key(row) == id).cloned()
            {
                select(app, &row);

            }
            let mut chosen = None;
            let mut range = None;
            for ((name, lines),(y,height)) in lanes.iter().zip(&lane_rows) {
                for row in lines {
                    let start = row["start"].as_f64().unwrap_or(0.);
                    let end = row["end"].as_f64().unwrap_or(start);
                    if end <= start {continue;}
                    let top = rect.top()+y;
                    let block = Rect::from_min_max(pos2(x(start),top+4.),pos2(x(end).max(x(start)+1.),top+height-4.));
                    if !ui.is_rect_visible(block) {continue;}
                    let id = key(row);
                    let is_visual = *name=="AI Visual Blocks";
                    let speaking = !is_visual && follow_transcript && prepare::speaking(row, time);
                    let selected = if page == "Casting" { app.studio.selected_dialogues.contains(id) } else { app.studio.selected == id };
                    let speaker_color = prepare::speaker_color(row);
                    let status = if is_visual { super::visual_ui::block_status(&app.studio, row) } else { "" };
                    let ink = if is_visual {
                        super::visual_ui::status_color(t.accent_hover, t.text_dim, status)
                    } else {
                        speaker_color.unwrap_or(t.text_dim)
                    };
                    paint.rect_filled(block,4.,ink.gamma_multiply(if speaking || selected {0.52} else {0.29}));
                    let border = if speaking || selected {t.accent_hover} else {ink.gamma_multiply(0.60)};
                    paint.rect_stroke(block,4.,Stroke::new(if speaking || selected {2.} else {1.},border),egui::StrokeKind::Inside);
                    if speaking && !is_visual {
                        app.auto.add(&format!("studio.speaking.timeline.{id}"),block.intersect(ui.clip_rect()),"Spoken dialogue");
                    }
                    if let Some(color) = speaker_color {
                        app.auto.add(&format!("studio.speaker-color.{id}"),block.intersect(ui.clip_rect()),
                            &format!("{} #{:02x}{:02x}{:02x}",val(row,"speaker_ref"),color.r(),color.g(),color.b()));
                    }
                    let script = page == "Script & Dub";
                    let dialogue = val(row, "target_text");
                    let text = if script {
                        if block.width() < 48. || dialogue.trim().is_empty() { id.to_owned() } else { dialogue.to_owned() }
                    } else if is_visual && block.width() >= 112. {
                        format!("{id} · {}", super::visual_ui::status_label(status))
                    } else if is_visual {
                        id.to_owned()
                    } else {
                        label(row).to_owned()
                    };
                    let mut job = egui::text::LayoutJob::simple(text.clone(),FontId::proportional(13.),t.text,(block.width()-12.).max(1.));
                    job.wrap.max_rows = if script && block.width() >= 174. && block.height() >= 34. { 2 } else { 1 };
                    job.wrap.break_anywhere = true;
                    let galley = paint.layout_job(job);
                    ui.painter_at(block.intersect(ui.clip_rect())).galley(block.left_center()+vec2(6.,-galley.size().y/2.),galley,t.text);
                    let sense = if page == "Casting" {Sense::click_and_drag()} else {Sense::click()};
                    let hit = block.intersect(ui.clip_rect());
                    let tooltip = if script { format!("{id} · {}\n{dialogue}", super::workflow_ui::time_label(row)) } else { text.clone() };
                    let response = ui.interact(hit,ui.scope_id().with(("dialogue",name,id)),sense).on_hover_text(tooltip);
                    app.auto.add_response(&format!("studio.line.{id}"), &response, &text);
                    if page == "Script & Dub" {
                        response.context_menu(|ui| super::workflow_ui::clip_menu(app, ui, id, false));
                    }
                    if page == "Casting" {
                        if app.studio.data.project["project"]["dubbing_workflow"] != "single" {
                            response.context_menu(|ui| {
                                let selection = if app.studio.selected_dialogues.contains(id) {
                                    app.studio.selected_dialogues.clone()
                                } else {
                                    std::collections::BTreeSet::from([id.to_owned()])
                                };
                                super::casting::clear_assignment(app, ui, selection);
                            });
                        }
                        if response.hovered() || response.dragged() {
                            paint.circle_filled(block.center_bottom()-vec2(0.,2.),2.,border);
                        }
                        if response.drag_started() {
                            let selection = if app.studio.selected_dialogues.contains(id) {
                                app.studio.selected_dialogues.clone()
                            } else {
                                std::collections::BTreeSet::from([id.to_owned()])
                            };
                            start_wire(ui.ctx(), &response, Wire::Dialogue(selection), block.center_bottom());
                        }
                    }
                    if response.clicked() {
                        chosen = Some(row.clone());
                        if is_visual {
                            super::visual_ui::reveal_selected_block(&mut app.studio);
                        }
                    }
                    if is_visual && block.width() >= 7. && super::visual_ui::can_resize(&app.studio) {
                        for (edge, x) in [("start",block.left()),("end",block.right())] {
                            if super::visual_ui::explanation(&app.studio)
                                && (edge == "start" && start == 0. || edge == "end" && key(lines.last().unwrap_or(row)) == id)
                            { continue; }
                            let grip_width = (block.width() * 0.25).min(10.);
                            let inset = if edge == "start" { grip_width * 0.5 } else { -grip_width * 0.5 };
                            let hit = Rect::from_center_size(pos2(x + inset,block.center().y),vec2(grip_width,block.height()));
                            let edge_time = if edge == "start" {start} else {end};
                            let grip = ui.interact(hit,ui.scope_id().with((id,edge)),Sense::drag()).on_hover_cursor(egui::CursorIcon::ResizeHorizontal);
                            app.auto.add_response(&format!("studio.visual.{id}.{edge}"),&grip,edge);
                            let drag_id = grip.id.with("visual-boundary");
                            if grip.dragged() {
                                let position = ui.ctx().data(|data| data.get_temp::<f32>(drag_id)).unwrap_or(x);
                                let position = (position + grip.drag_delta().x).clamp(rect.left(), rect.right());
                                ui.ctx().data_mut(|data| data.insert_temp(drag_id,position));
                                paint.vline(position,block.y_range(),Stroke::new(2.,t.accent_hover));
                            } else if grip.hovered() {
                                paint.vline(x + inset,block.y_range().shrink(6.),Stroke::new(2.,t.accent_hover));
                            }
                            if grip.drag_stopped() {
                                let position = ui.ctx().data_mut(|data| data.remove_temp::<f32>(drag_id)).unwrap_or(x);
                                let value = (edge_time + (position-x) as f64*dur/width as f64).clamp(0.,dur);
                                if !app.studio.request_pending() && (value-edge_time).abs() > 0.001 {
                                    range = Some((id.to_owned(),if edge=="start" {value} else {start},if edge=="end" {value} else {end}));
                                }
                            }
                        }
                    }
                }
            }
            if let Some((id,start,end)) = range {
                let explanation = super::visual_ui::explanation(&app.studio);
                let fingerprint = super::visual_ui::fingerprint(&app.studio).to_owned();
                let route = if explanation { format!("analysis/explain/blocks/{id}/range") } else { format!("analysis/visual/{id}/range") };
                app.studio.act(ui.ctx(),"PUT",&route,json!({"start":start,"end":end,"fingerprint":fingerprint}));
            }
            if page == "Casting" && (empty.clicked() || response.clicked()) && chosen.is_none() {
                app.studio.selected_dialogues.clear();
            }
            if page == "Script & Dub" && empty.clicked() && chosen.is_none() {
                super::workflow_ui::clear_selection(app);
                if let Some(pointer) = empty.interact_pointer_pos() {
                    app.stop_for_scrub();
                    let fraction = ((pointer.x - area.left() + view.left()) / width).clamp(0., 1.) as f64;
                    app.session.set_playhead(Tick::from_seconds_f64(fraction * dur));
                }
            }
            if let Some(row) = chosen {
                if preparing {
                    prepare::select(app, key(&row), row["start"].as_f64().unwrap_or_default());
                } else {
                    if app.studio.page == "Casting" {
                        let id = key(&row).to_owned();
                        let modifiers = crate::panels::project_views::click_modifiers(ui);
                        if modifiers.shift {
                            let source = visible_rows(&app.studio);
                            let bounds = source.iter().position(|row| key(row)==app.studio.selected).zip(source.iter().position(|row| key(row)==id));
                            if let Some((a,b)) = bounds {
                                app.studio.selected_dialogues = source[a.min(b)..=a.max(b)].iter().map(|row|key(row).to_owned()).collect();
                            } else {
                                app.studio.selected_dialogues.insert(id);
                            }
                        } else if modifiers.command {
                            if !app.studio.selected_dialogues.remove(&id) { app.studio.selected_dialogues.insert(id); }
                        } else {
                            app.studio.selected_dialogues.clear();
                            app.studio.selected_dialogues.insert(id);
                        }
                    }
                    select(app, &row);
                }
            }
            let playhead = x(app.session.playhead().seconds());
            let ink = if preparing { t.accent_hover } else { Color32::from_rgb(220, 172, 94) };
            paint.vline(playhead, rect.y_range(), Stroke::new(1.4, ink));
            {
                let top = rect.top() + 19.;
                paint.add(egui::Shape::convex_polygon(
                    vec![
                        pos2(playhead - 5., top),
                        pos2(playhead + 5., top),
                        pos2(playhead + 5., top + 5.),
                        pos2(playhead, top + 10.),
                        pos2(playhead - 5., top + 5.),
                    ],
                    ink,
                    Stroke::NONE,
                ));
                app.auto.add(
                    "studio.review.ruler",
                    Rect::from_min_size(pos2(rect.left(), rect.top()), vec2(width, row_top)).intersect(ui.clip_rect()),
                    &format!("{:.3}s to {:.3}s", view.left() as f64 * dur / width as f64, view.right() as f64 * dur / width as f64),
                );
                let marker = Rect::from_center_size(pos2(playhead, top + 5.), vec2(10., 10.));
                if ui.is_rect_visible(marker) {
                    app.auto.add("studio.review.playhead", marker.intersect(ui.clip_rect()), "Review playhead");
                }
            }
        });
        {
            let actual = output.state.clamped_offset().x;
            follow.manual |= dragging && !scrubbing && (actual - offset).abs() > 1.;
            follow.last_playhead = Some(app.session.playhead());
            follow.seek_epoch = app.studio.review_seek_epoch;
            ui.ctx().data_mut(|d| {
                d.insert_persisted(chart_id, actual);
                d.insert_persisted(layout_id,app.studio.zoom);
                d.insert_temp(follow_id, follow);
            });
            for (lane, automation_id, bottom, height) in resize_edges {
                let id = track_id.with(lane.as_str());
                let grip = Rect::from_min_size(origin + vec2(0., bottom - 5.), vec2(available_width, 8.)).intersect(ui.clip_rect());
                if !grip.is_positive() {
                    continue;
                }
                let drag = ui.interact(grip, id.with("resize"), Sense::drag()).on_hover_cursor(egui::CursorIcon::ResizeVertical);
                app.auto.add(&automation_id, Rect::from_min_size(grip.min, vec2(head.min(grip.width()), grip.height())), "Resize track");
                if drag.hovered() || drag.dragged() {
                    ui.painter().hline(grip.x_range(), origin.y + bottom - 2., Stroke::new(1., t.accent_hover));
                }
                if drag.dragged() || drag.drag_stopped() {
                    let new_height = (height + drag.drag_delta().y).clamp(28., 175.);
                    ui.ctx().data_mut(|d| d.insert_persisted(id, new_height));
                }
            }
        }
        ui.advance_cursor_after_rect(area);
    };
    egui::ScrollArea::vertical().id_salt("review-height")
        .scroll_source(egui::scroll_area::ScrollSource::SCROLL_BAR | egui::scroll_area::ScrollSource::MOUSE_WHEEL)
        .show(ui, draw);
}

pub(super) fn start_wire(ctx: &egui::Context, response: &egui::Response, payload: Wire, start: egui::Pos2) {
    if response.drag_started() {
        egui::DragAndDrop::set_payload(ctx, payload);
        ctx.data_mut(|data| data.insert_temp(egui::Id::unique("casting-wire"), start));
    }
}

fn paint_wire(app: &FilmcraftApp, ui: &Ui) {
    if egui::DragAndDrop::payload::<Wire>(ui.ctx()).is_some()
        && let Some(start) = ui.ctx().data(|d| d.get_temp::<egui::Pos2>(egui::Id::unique("casting-wire")))
        && let Some(end) = ui.ctx().pointer_interact_pos()
    {
        let mid = (start.y + end.y) * 0.5;
        let p = ui.ctx().layer_painter(egui::LayerId::new(egui::Order::Tooltip, egui::Id::unique("mapping-wire")));
        p.add(egui::epaint::CubicBezierShape::from_points_stroke(
            [start, pos2(start.x, mid), pos2(end.x, mid), end],
            false,
            Color32::TRANSPARENT,
            Stroke::new(2., app.tokens.focus),
        ));
    } else if !ui.input(|i| i.pointer.primary_down()) {
        ui.ctx().data_mut(|d| d.remove_temp::<egui::Pos2>(egui::Id::unique("casting-wire")));
    }
}
fn inspector(app: &mut FilmcraftApp, ui: &mut Ui) {
    if app.studio.page == "Edit"
        && let Some(line) = sequence::selected_line(&app.session, &app.studio.slug)
        && app.studio.selected != line
        && app.studio.draft == app.studio.original
        && let Some(row) = rows(&app.studio.data.segments["lines"]).iter().find(|r| key(r) == line).cloned()
    {
        let time = app.session.playhead();
        select(app, &row);
        app.session.set_playhead(time);
    }
    if !rows(&app.studio.data.segments["lines"]).iter().any(|row| key(row) == app.studio.selected) {
        ui.weak("Select a dialogue in the strip.");
        return;
    }
    ui.heading(&app.studio.selected);
    let project = &app.studio.data.project["project"];
    if app.studio.page == "Script & Dub" {
        ui.weak(format!(
            "{} → {}   ·   {}",
            val(&project["languages"], "source").to_uppercase(),
            val(&project["languages"], "target").to_uppercase(),
            val(project, "tts_engine")
        ));
    }
    ui.add_space(5.);
    ui.strong("Source dialogue");
    if let Some(row) = rows(&app.studio.data.segments["lines"]).iter().find(|r| key(r) == app.studio.selected) {
        ui.label(row["source_text"].as_str().or(row["text"].as_str()).unwrap_or_else(|| label(row)));
        if app.studio.page == "Script & Dub" {
            let sid = if project["dubbing_workflow"] == "single" { "NARRATOR" } else { val(row, "speaker_ref") };
            let pid = val(&app.studio.data.cast["assignments"], sid);
            let voice = rows(&app.studio.data.voices["profiles"]).iter().find(|p| val(p, "id") == pid).map(|p| val(p, "name")).unwrap_or(if pid.is_empty() {
                "No saved voice"
            } else {
                pid
            });
            ui.weak(format!("{sid}   ·   {voice}"));
        }
    }
    ui.add_space(6.);
    ui.strong("Translation");
    let draft = ui.add(egui::TextEdit::multiline(&mut app.studio.draft).desired_width(f32::INFINITY).desired_rows(3).hint_text("Enter dubbed dialogue"));
    app.auto.add_response("studio.script.line.edit", &draft, "Edit translation");
    let id = app.studio.selected.clone();
    if app.studio.draft != app.studio.original && !app.studio.request_pending() {
        ui.horizontal(|ui| {
            let save = ui.button("Save translation");
            app.auto.add_response("studio.script.line.save", &save, "Save translation");
            if save.clicked()
                && let Some((route, body)) = app.studio.draft_write()
            {
                let slug = app.studio.slug.clone();
                app.studio.request(ui.ctx(), move |api| {
                    api.send("PUT", &route, body)?;
                    Ok((slug, false))
                });
            }
            if ui.button("Discard draft").clicked() {
                app.studio.draft = app.studio.original.clone();
            }
        });
    }
    if let Some(take) = rows(&app.studio.data.takes["takes"]).iter().find(|t| val(t, "line_id") == id).cloned() {
        ui.separator();
        let approved = take["status"] == "approved";
        ui.strong(if approved { "Current take · Approved" } else { "Current take" });
        if let (Some(natural), Some(slot)) = (take["natural_duration_s"].as_f64(), take["slot_duration_s"].as_f64()) {
            let difference = natural - slot;
            ui.label(format!("{natural:.2} s audio · {slot:.2} s dialogue · {difference:+.2} s"));
        }
        if app.studio.page == "Edit" && sequence::changed_take_duration(&app.session, &app.studio.slug, &take) {
            ui.colored_label(ui.visuals().warn_fg_color, "Take duration changed. The placed clip needs fitting.");
        }
        if take["translation_stale"] == true {
            ui.colored_label(ui.visuals().warn_fg_color, "The translation changed after this take was generated.");
        }
        if take["voice_mismatch"] == true && take["audio_missing"] != true {
            // Informational only: the take keeps its audio and its place. The current model
            // and voice are used by the next take, and by Regenerate Audio.
            ui.label(egui::RichText::new("This take was made with a different model or voice. The selection applies to the next take.").color(ui.visuals().weak_text_color()));
        }
        if take["audio_missing"] != true && matches!(take["status"].as_str(), Some("generated" | "approved")) {
            command(app, ui, if approved { "Withdraw approval" } else { "Approve take" },
                &format!("takes/{id}/approve"), json!({"approved": !approved}));
        }
        ui.horizontal(|ui| {
            if let Some(url) = take["url"].as_str().filter(|s| !s.is_empty()) {
                let button = ui.button("Listen");
                app.auto.add_response("studio.take.listen", &button, "Listen to current take");
                if button.clicked() && let Err(error) = sequence::audition(app, ui.ctx(), url) {
                    app.studio.message = error;
                }
            }
            if ui.small_button("Stop").clicked() { sequence::stop_audition(app); }
        });
        let use_take = ui.add_enabled(take["audio_missing"] != true && take["translation_stale"] != true, egui::Button::new("Use take in Edit"));
        app.auto.add("studio.take.place", use_take.rect, "Use take in Edit");
        if use_take.clicked() {
            if app.studio.page != "Edit" {
                switch(app, "Edit");
            }
            app.studio.message = sequence::place(&mut app.session, &app.studio.slug, &take).unwrap_or_else(|e| e);
        }
        if app.studio.page == "Edit" && take["fitted_url"].is_string() && take["fit_outdated"] != true && app.studio.data.editor["fit_stale"] == false {
            let use_fitted = ui.button("Use fitted audio in Edit");
            app.auto.add("studio.take.fitted", use_fitted.rect, "Use fitted audio in Edit");
            if use_fitted.clicked() {
                app.studio.message = sequence::place_fitted(&mut app.session, &app.studio.slug, &take).unwrap_or_else(|e| e);
            }
        }
    }
    if ui.add_enabled(app.studio.detail_query.is_none(), egui::Button::new("Take history")).clicked()
        && let Some(api) = app.studio.api.clone()
    {
        let line = id.clone();
        let slug = app.studio.slug.clone();
        app.studio.detail_query = Some(Pending::spawn(ui.ctx(), move || {
            let v = api.get(&format!("/api/projects/{slug}/takes/{line}/history"))?;
            Ok((slug, line, v))
        }));
    }
    for take in rows(&app.studio.history["takes"]).to_vec() {
        let older = val(&take, "id");
        ui.horizontal(|ui| {
            ui.label(older);
            if let Some(url) = take["url"].as_str()
                && ui.small_button("Preview").clicked()
                && let Err(e) = sequence::audition(app, ui.ctx(), url)
            {
                app.studio.message = e;
            }
            command(app, ui, "Restore", &format!("takes/{id}/history/{older}/restore"), json!({}));
        });
    }
    if app.studio.draft == app.studio.original {
        if rows(&app.studio.data.takes["takes"]).iter().any(|take| val(take, "line_id") == id && take["audio_missing"] != true) {
            command(app, ui, "Regenerate line", "tts/regenerate", json!({"line_id":id}));
        } else if !app.studio.original.trim().is_empty() {
            command(app, ui, "Generate line", "tts/generate", json!({"line_id":id}));
        }
    }
}

fn timing(app: &mut FilmcraftApp, ui: &mut Ui) {
    use super::{mixing_plan, smart_fit};
    let edit = app.session.state.active_sequence.filter(|id| app.session.project.dubbed_edit_for(*id).is_some());
    if app.studio.timing_sequence != edit {
        app.studio.timing_sequence = edit;
        app.studio.mixing_plan = edit.and_then(|id| mixing_plan::read_plan(&app.studio.slug, id));
        app.studio.cut_message.clear();
        app.studio.fit_result = None;
        app.studio.fit_applied = false;
        app.studio.fit_error.clear();
    }
    let Some(edit) = edit else {
        let working = sequence::working_edit(&app.session, &app.studio.slug)
            .filter(|id| sequence::valid_edit(&app.session, *id));
        if let Some(id) = working {
            ui.weak("The working Edit timeline tab is closed.");
            let open = ui.button("Reopen Edit Sequence");
            app.auto.add_response("studio.edit.reopen", &open, "Reopen Edit Sequence");
            if open.clicked() && let Err(error) = app.session.execute("sequence.open", json!({"item":id.0})) {
                app.studio.message = error.to_string();
            }
        } else {
            ui.weak("No working Edit sequence is available.");
            let create = ui.add_enabled(!app.studio.slug.is_empty() && !app.studio.request_pending(),
                egui::Button::new("Create Edit Sequence"));
            app.auto.add_response("studio.edit.create", &create, "Create Edit Sequence");
            if create.clicked() { super::fresh_working_edit(app); }
        }
        return;
    };
    let ready = super::workflow_ui::ready(&app.studio) && !app.studio.request_pending();
    let native_layout = |app: &FilmcraftApp| {
        app.studio.mixing_plan.as_ref().is_some_and(|plan| mixing_plan::layout_matches(&app.session, plan))
    };

    if super::visual_ui::section(app, ui, "studio.edit.cutting", "Cutting Settings", app.studio.fit_open, "", true) {
        app.studio.fit_open = !app.studio.fit_open;
    }
    if app.studio.fit_open {
        let saved = app.session.prefs.general.dubforge_cut_gap_ms.min(mixing_plan::GAP_MAX_MS);
        let mut gap = app.studio.edit_gap_draft.unwrap_or(saved);
        ui.horizontal(|ui| {
            ui.label("Gap threshold");
            let response = ui.add(egui::DragValue::new(&mut gap).range(0..=mixing_plan::GAP_MAX_MS).speed(5).suffix(" ms"));
            app.auto.add_response("studio.edit.gap.ms", &response, "Gap threshold in milliseconds");
            if response.dragged() {
                app.studio.edit_gap_draft = Some(gap);
            } else if response.changed() || response.drag_stopped() {
                app.studio.edit_gap_draft = None;
                if gap != saved {
                    let mut prefs = app.session.prefs.clone();
                    prefs.general.dubforge_cut_gap_ms = gap;
                    if let Err(error) = app.session.set_prefs(prefs) {
                        app.studio.cut_message = format!("Could not save the gap threshold. {error}");
                    }
                }
            }
        });
        let response = ui.add_enabled(ready, egui::Button::new("Apply Cuts"))
            .on_hover_text("Small gaps share one cut. Larger gaps keep an independent clip.");
        app.auto.add_response("studio.edit.cut.apply", &response, "Apply Cuts");
        if response.clicked() {
            let outcome = mixing_plan::apply(&mut app.session, &app.studio.slug, edit, &app.studio.data.segments, &app.studio.data.takes, gap, true);
            app.studio.mixing_plan = mixing_plan::read_plan(&app.studio.slug, edit);
            app.studio.cut_message = match outcome {
                Ok(mixing_plan::Outcome::Applied(_)) => {
                    app.studio.fit_result = None;
                    app.studio.fit_applied = false;
                    app.studio.fit_error.clear();
                    String::new()
                }
                Ok(mixing_plan::Outcome::AlreadyApplied) => String::new(),
                Err(error) => error,
            };
        }
        if !app.studio.cut_message.is_empty() {
            ui.label(&app.studio.cut_message);
        } else if let Some(plan) = &app.studio.mixing_plan {
            if native_layout(app) {
                ui.weak(plan.summary());
                if ready && !plan.matches_segments(&app.studio.data.segments) {
                    ui.weak("The current Final Segments differ from this sequence's Mixing Plan.");
                }
            } else {
                ui.weak("The saved cuts no longer match this sequence.");
            }
        } else {
            ui.weak("Source cuts are ready to apply when Final Segments are available.");
        }
    }

    if super::visual_ui::section(app, ui, "studio.edit.smart-fit", "Smart Fit", app.studio.smart_settings_open, "", true) {
        app.studio.smart_settings_open = !app.studio.smart_settings_open;
    }
    if app.studio.smart_settings_open {
        let settings = &mut app.studio.smart_settings;
        egui::Grid::new("smart-fit-speeds").spacing(egui::vec2(12., 4.)).show(ui, |ui| {
            for (id, name, value) in [
                ("video.min", "Video minimum", &mut settings.video_min),
                ("video.max", "Video maximum", &mut settings.video_max),
                ("audio.min", "Audio minimum", &mut settings.audio_min),
                ("audio.max", "Audio maximum", &mut settings.audio_max),
            ] {
                ui.label(name);
                let response = ui.add(egui::Slider::new(value, 50..=200).suffix("%"));
                app.auto.add_response(&format!("studio.edit.fit.{id}"), &response, name);
                ui.end_row();
            }
        });
        let pitch = ui.checkbox(&mut settings.pitch, "Automatic Pitch Correction");
        app.auto.add_response("studio.edit.fit.pitch", &pitch, "Automatic Pitch Correction");
    }

    let layout_matches = native_layout(app);
    let matches = layout_matches && app.studio.mixing_plan.as_ref()
        .is_some_and(|plan| plan.matches_segments(&app.studio.data.segments));
    let has_applied = layout_matches && app.session.project.dubbed_edit_for(edit).is_some_and(|state| state.fit.is_some());
    let calculated = app.studio.fit_result.as_ref().is_some_and(|fit| fit.settings == app.studio.smart_settings);
    let valid = app.studio.smart_settings.valid();
    ui.horizontal_wrapped(|ui| {
        let calculate = ui.add_enabled(ready && matches && valid, egui::Button::new("Calculate"));
        app.auto.add_response("studio.edit.fit.calculate", &calculate, "Calculate");
        let apply = ui.add_enabled(ready && matches && calculated && !(app.studio.fit_applied && has_applied), egui::Button::new("Apply Fit"));
        app.auto.add_response("studio.edit.fit.apply", &apply, "Apply Fit");
        if calculate.clicked() || apply.clicked() {
            let result = mixing_plan::read_plan(&app.studio.slug, edit).ok_or_else(|| "Apply source cuts before calculating fit.".to_string())
                .and_then(|plan| smart_fit::calculate(&app.session, &app.studio.slug, &plan, &app.studio.data.segments,
                    &app.studio.data.takes, app.studio.smart_settings));
            app.studio.fit_error.clear();
            app.studio.fit_applied = false;
            match result {
                Ok(fit) if apply.clicked() => {
                    if app.studio.fit_result.as_ref() != Some(&fit) {
                        app.studio.fit_error = "The sequence or take changed. Review the refreshed calculation before applying it.".into();
                    } else {
                        match smart_fit::apply(&mut app.session, &fit) {
                            Ok(()) => app.studio.fit_applied = true,
                            Err(error) => app.studio.fit_error = error,
                        }
                    }
                    app.studio.fit_result = Some(fit);
                }
                Ok(fit) => app.studio.fit_result = Some(fit),
                Err(error) => {
                    app.studio.fit_result = None;
                    app.studio.fit_error = error;
                }
            }
        }
    });
    if !valid {
        ui.colored_label(ui.visuals().warn_fg_color, "Each minimum speed must be at or below its maximum.");
    }
    if !app.studio.fit_error.is_empty() {
        ui.colored_label(ui.visuals().warn_fg_color, &app.studio.fit_error);
    }
    let native_fit = app.session.project.dubbed_edit_for(edit).and_then(|state| state.fit.as_ref());
    let fitted_now = native_layout(app) && native_fit.is_some();
    if let Some(fit) = app.studio.fit_result.as_ref().filter(|fit| {
        if app.studio.fit_applied { fitted_now } else { matches && smart_fit::calculation_matches(&app.session, fit) }
    }) {
        let applied = app.studio.fit_applied && fitted_now;
        let accepted = fit.total.saturating_sub(fit.review.len());
        ui.label(format!("{} dialogues · {accepted} {} · {} need review", fit.total, if applied { "fitted" } else { "ready to fit" }, fit.review.len()));
        if !calculated { ui.weak("Speed settings changed. Calculate again before applying."); }
        let review: Vec<_> = fit.review.iter().map(|issue| (issue.line.clone(), issue.clip, if applied { issue.after } else { issue.at }, issue.reason.clone())).collect();
        for (line, clip, at, reason) in review {
            fit_issue(app, ui, &line, clip, at, &reason);
        }
    } else if let Some(fit) = native_fit.filter(|_| fitted_now) {
        let review: Vec<_> = fit.markers.iter().map(|m| (m.name.trim_start_matches("Smart Fit · ").to_owned(), m.start, m.comment.clone())).collect();
        ui.weak(format!("{} dialogues · {} fitted · {} need review", fit.total, fit.total.saturating_sub(review.len()), review.len()));
        for (line, at, reason) in review {
            fit_issue(app, ui, &line, None, at, &reason);
        }
    }
}

fn fit_issue(app: &mut FilmcraftApp, ui: &mut Ui, line: &str, clip: Option<filmcraft_project::ClipId>, at: filmcraft_time::Tick, reason: &str) {
    let seconds = at.seconds().max(0.);
    let timecode = format!("{:02}:{:06.3}", (seconds / 60.).floor() as u64, seconds % 60.);
    let jump = ui.link(format!("{line}  ·  {timecode}"));
    app.auto.add_response(&format!("studio.edit.fit.review.{line}"), &jump, "Seek to dialogue that needs review");
    if jump.clicked() {
        let selected = clip.or_else(|| app.session.active_sequence()?.audio_tracks.iter().flat_map(|track| &track.items)
            .find(|clip| sequence::line_for(&app.session, &app.studio.slug, clip.item).as_deref() == Some(line)).map(|clip| clip.id));
        let _ = app.session.execute("timeline.select", json!({"clips": selected.map(|id| id.0).into_iter().collect::<Vec<_>>(), "linked":false}));
        app.session.set_playhead(at);
        crate::panels::timeline::reveal_playhead(app, ui.ctx());
    }
    ui.weak(reason);
}
