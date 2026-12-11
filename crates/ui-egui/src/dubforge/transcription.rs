use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
};
use std::time::{Duration, Instant};

use egui::{Align, Button, ComboBox, Frame, Layout, RichText, ScrollArea, TextEdit, vec2};
use filmcraft_engine::voiceover::{AudioInput, write_wav_f32};

use super::{FilmcraftApp, Pending, Ui, Value, json, rows, transcript_io, val};
use crate::automation::Registry;
use crate::theme::Tokens;

const MEDIA_EXTENSIONS: &[&str] = &["wav", "mp3", "m4a", "aac", "flac", "ogg", "opus", "wma", "mp4", "mov", "mkv", "webm", "avi", "m4v"];

#[derive(Default)]
pub(super) struct State {
    pub open: bool,
    live: bool,
    source: String,
    engine: String,
    language: String,
    device: String,
    devices: Vec<String>,
    engines: Value,
    starting: Option<Pending<Value>>,
    catalog: Option<Pending<Value>>,
    catalog_attempted: bool,
    control: Option<Pending<Value>>,
    reading: Option<Pending<Value>>,
    progress: Option<(u64, u64)>,
    received: usize,
    result_source: String,
    result_live: bool,
    export_error: String,
    route: String,
    next_read: Option<Instant>,
    active: bool,
    stopping: bool,
    label: String,
    error: String,
    warnings: Vec<String>,
    segments: Vec<Value>,
    result_language: String,
    stop: Option<Arc<AtomicBool>>,
    capture: Option<Pending<(Box<dyn AudioInput>, Result<(), String>)>>,
}

pub(super) fn open(app: &mut FilmcraftApp, _ctx: &egui::Context) {
    super::sequence::stop_audition(app);
    app.studio.home = false;
    app.studio.transcription.open = true;
    let state = &mut app.studio.transcription;
    if state.engine.is_empty() {
        state.engine = "sensevoice".into();
        state.language = "auto".into();
    }
    state.catalog_attempted = false;
    if let Some(input) = app.session.voiceover.input.as_mut() {
        input.configure_host(&app.session.prefs.audio_hardware.device_class);
        state.devices = input.devices();
    }
}

pub(super) fn leave(app: &mut FilmcraftApp) {
    let state = &mut app.studio.transcription;
    state.open = false;
    if state.live && (state.active || state.starting.is_some()) {
        state.stopping = true;
        if let Some(stop) = &state.stop {
            stop.store(true, Ordering::Release);
        }
    }
}

pub(super) fn source_drop(app: &mut FilmcraftApp, paths: &[String]) -> bool {
    let state = &mut app.studio.transcription;
    if !state.active
        && state.starting.is_none()
        && !state.live
        && let [path] = paths
    {
        state.source = path.clone();
        state.error.clear();
    }
    true
}

pub(super) fn poll(app: &mut FilmcraftApp, ctx: &egui::Context) {
    let state = &mut app.studio.transcription;
    if state.open
        && !state.catalog_attempted
        && state.catalog.is_none()
        && let Some(api) = app.studio.api.clone()
    {
        state.catalog_attempted = true;
        state.catalog = Some(Pending::spawn(ctx, move || api.get("/api/transcription-studio/engines")));
    }
    if let Some(reply) = state.catalog.as_ref().and_then(Pending::poll) {
        state.catalog = None;
        match reply {
            Ok(data) if data["engines"].is_array() => state.engines = data["engines"].clone(),
            Ok(_) => state.error = "The backend returned an invalid model list. Restart DubCraft and retry.".into(),
            Err(error) => state.error = format!("Could not load transcription models. {error}"),
        }
    }
    if let Some(reply) = state.control.as_ref().and_then(Pending::poll) {
        state.control = None;
        if let Err(error) = reply {
            state.stopping = false;
            state.error = format!("Could not stop the job. {error}");
        }
    }
    if let Some(reply) = state.starting.as_ref().and_then(Pending::poll) {
        state.starting = None;
        match reply {
            Ok(data) if data["session_id"].is_string() && data["attempt"].is_string() => {
                state.route = format!("/api/transcription-studio/{}/{}", val(&data, "session_id"), val(&data, "attempt"));
                state.active = true;
                state.next_read = None;
                state.received = 0;
                state.progress = None;
                state.warnings.clear();
                state.label = if state.live { "Opening microphone…".into() } else { "Preparing source audio…".into() };
                if state.live {
                    let folder = PathBuf::from(val(&data, "chunks_path"));
                    let stop = Arc::new(AtomicBool::new(state.stopping));
                    state.stop = Some(stop.clone());
                    if let Some(mut input) = app.session.voiceover.input.take() {
                        let device = state.device.clone();
                        state.capture = Some(Pending::spawn(ctx, move || {
                            let result = capture_audio(&mut *input, &device, &folder, &stop);
                            input.stop();
                            let finished = std::fs::write(folder.join("finished"), []).map_err(|error| error.to_string());
                            Ok((input, result.and(finished)))
                        }));
                    } else {
                        state.error = "Microphone input is unavailable.".into();
                        let _ = std::fs::write(folder.join("finished"), []);
                    }
                }
            }
            Ok(_) => {
                state.stopping = false;
                state.label = "Start failed".into();
                state.error = "The backend returned no job ID. Restart DubCraft and retry.".into();
            }
            Err(error) => {
                state.stopping = false;
                state.label = "Start failed".into();
                state.error = error;
            }
        }
    }
    if let Some(result) = state.capture.as_ref().and_then(Pending::poll) {
        state.capture = None;
        state.stop = None;
        match result {
            Ok((input, result)) => {
                app.session.voiceover.input.get_or_insert(input);
                if let Err(error) = result {
                    state.error = error;
                }
            }
            Err(error) => state.error = error,
        }
    }
    if let Some(result) = state.reading.as_ref().and_then(Pending::poll) {
        state.reading = None;
        match result {
            Ok(data) if data["job"]["status"].is_string() => {
                let result = &data["result"];
                let segments = rows(&result["segments"]);
                if segments.len() > state.received {
                    if state.received == 0 {
                        state.segments.clear();
                        state.result_live = state.live;
                        state.result_source = val(result, "source").to_owned();
                        state.export_error.clear();
                    }
                    state.segments.extend_from_slice(&segments[state.received..]);
                    state.received = segments.len();
                }
                if state.received > 0 {
                    state.result_language = val(result, "language").to_owned();
                }
                state.warnings = rows(&result["warnings"]).iter().filter_map(Value::as_str).map(str::to_owned).collect();
                let job = &data["job"];
                let status = val(job, "status");
                let label = val(job, "label");
                state.active = matches!(status, "running" | "queued");
                state.progress = job["done"].as_u64().zip(job["total"].as_u64()).filter(|(_, total)| *total > 0);
                state.label = match (state.active, state.stopping, state.live) {
                    (true, true, true) => format!("Finishing recording · {label}"),
                    (true, true, false) => "Stopping transcription…".into(),
                    _ => label.to_owned(),
                };
                if status == "failed" || status == "interrupted" {
                    state.error = format!("{label} {}", val(job, "next_action")).trim().to_owned();
                } else if state.error.starts_with("Could not refresh transcription.") {
                    state.error.clear();
                }
                if status == "done" && state.received == 0 {
                    state.error = "The job completed without a timed transcript. Check the source audio and language, then retry.".into();
                }
                if !state.active {
                    state.stopping = false;
                    if let Some(stop) = &state.stop {
                        stop.store(true, Ordering::Release);
                    }
                }
            }
            Ok(_) => state.error = "Could not refresh transcription. The backend returned an invalid job status.".into(),
            Err(error) => {
                state.error = format!("Could not refresh transcription. Retrying automatically. {error}");
            }
        }
    }
    if state.active || state.capture.is_some() || state.starting.is_some() {
        ctx.request_repaint_after(Duration::from_millis(200));
    }
    if state.active
        && state.reading.is_none()
        && state.next_read.is_none_or(|at| at <= Instant::now())
        && let Some(api) = app.studio.api.clone()
    {
        let route = state.route.clone();
        state.reading = Some(Pending::spawn(ctx, move || api.get(&route)));
        state.next_read = Some(Instant::now() + Duration::from_millis(350));
    }
}

pub(super) fn view(app: &mut FilmcraftApp, ui: &mut Ui) {
    let t = app.tokens;
    let state = &mut app.studio.transcription;
    let busy = state.starting.is_some() || state.active || state.capture.is_some();
    let api = app.studio.api.clone();
    let input = &app.session.voiceover.input;
    let recording = app.session.voiceover.recording();
    let auto = &mut app.auto;
    ui.spacing_mut().item_spacing = vec2(10., 9.);
    ui.horizontal(|ui| {
        ui.add_enabled_ui(!busy, |ui| {
            for (live, title, id) in [(false, "Audio / Video", "studio.transcription.file"), (true, "Live Voice Typing", "studio.transcription.live")] {
                let tab = ui.add(Button::selectable(state.live == live, title).min_size(vec2(132., 29.)));
                auto.add_response(id, &tab, title);
                if tab.clicked() {
                    state.live = live;
                    state.error.clear();
                    state.label.clear();
                }
            }
        });
    });
    panel(t).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        ui.add_enabled_ui(!busy, |ui| {
            if state.live {
                ui.label(RichText::new("Microphone").strong());
                ui.horizontal(|ui| {
                    let title = if state.device.is_empty() { "System default" } else { &state.device };
                    ComboBox::from_id_salt("studio-asr-microphone").selected_text(title).width((ui.available_width() - 98.).max(95.)).show_ui(ui, |ui| {
                        ui.selectable_value(&mut state.device, String::new(), "System default");
                        for name in &state.devices {
                            ui.selectable_value(&mut state.device, name.clone(), name);
                        }
                    });
                    if ui.button("Refresh").clicked()
                        && let Some(input) = input.as_ref()
                    {
                        state.devices = input.devices();
                    }
                });
            } else {
                ui.label(RichText::new("Source Media").strong());
                ui.horizontal(|ui| {
                    let width = (ui.available_width() - 104.).max(75.);
                    let source = ui.add_sized([width, 28.], TextEdit::singleline(&mut state.source).hint_text("Drop an audio or video file here"));
                    auto.add_response("studio.transcription.source", &source, "Source file");
                    let browse = ui.add_sized([94., 28.], Button::new("Browse…"));
                    auto.add_response("studio.transcription.browse", &browse, "Browse source media");
                    if browse.clicked()
                        && let Some(path) = rfd::FileDialog::new().add_filter("Audio and video", MEDIA_EXTENSIONS).pick_file()
                    {
                        state.source = path.to_string_lossy().into_owned();
                        state.error.clear();
                    }
                });
            }
            model_controls(state, auto, ui);
        });
        let model = rows(&state.engines).iter().find(|row| row["id"] == state.engine);
        let installed = model.is_some_and(|row| row["available"] == true);
        if let Some(model) = model.filter(|_| !installed) {
            ui.colored_label(ui.visuals().warn_fg_color, format!("{} {}", val(model, "reason"), val(model, "next_action")).trim());
        } else if state.catalog.is_some() {
            ui.weak("Checking installed models…");
        }
        if model.is_none() && state.catalog.is_none() {
            if let Some(api) = api.clone() {
                if ui.button("Refresh models").clicked() {
                    state.catalog = Some(Pending::spawn(ui.ctx(), move || api.get("/api/transcription-studio/engines")));
                }
            } else {
                ui.weak("The local backend is unavailable. Reopen this workspace after the service starts.");
            }
        }
        let valid_language = model.is_some_and(|row| rows(&row["languages"]).iter().any(|lang| lang == &state.language));
        ui.horizontal(|ui| {
            let can_start = !busy
                && installed
                && valid_language
                && api.is_some()
                && if state.live { input.is_some() && !recording } else { !state.source.trim().is_empty() };
            let title = if state.live { "Start Recording" } else { "Start Transcription" };
            let start = ui.add_enabled(can_start, Button::new(title).fill(t.accent).min_size(vec2((ui.available_width() - 112.).max(85.), 33.)));
            auto.add_response("studio.transcription.start", &start, title);
            if start.clicked()
                && let Some(api) = api.clone()
            {
                state.error.clear();
                state.label = "Starting…".into();
                state.progress = None;
                state.stopping = false;
                let body = json!({"mode":if state.live {"live"} else {"file"}, "source":state.source.trim(), "engine":state.engine, "language":state.language});
                state.starting = Some(Pending::spawn(ui.ctx(), move || api.send("POST", "/api/transcription-studio/start", body)));
            }
            let title = if state.live { "Stop & Finish" } else { "Stop" };
            let stop = ui.add_enabled(state.active && !state.stopping, Button::new(title).min_size(vec2(102., 33.)));
            auto.add_response("studio.transcription.stop", &stop, title);
            if stop.clicked() {
                state.stopping = true;
                if state.live {
                    if let Some(stop) = &state.stop {
                        stop.store(true, Ordering::Release);
                    }
                } else if let Some(api) = api.clone() {
                    state.control = Some(Pending::spawn(ui.ctx(), move || api.send("POST", "/api/transcription-studio/cancel", json!({}))));
                }
            }
        });
        ui.horizontal_wrapped(|ui| {
            if busy {
                ui.spinner();
            }
            let status = if state.label.is_empty() {
                if state.live {
                    "Ready to record"
                } else if state.source.is_empty() {
                    "Choose an audio or video file"
                } else {
                    "Ready to transcribe"
                }
            } else {
                &state.label
            };
            let response = ui.label(RichText::new(status).color(if busy { t.text } else { t.text_dim }));
            auto.add_response("studio.transcription.status", &response, status);
        });
        if busy && let Some((done, total)) = state.progress {
            ui.add(egui::ProgressBar::new((done as f32 / total as f32).clamp(0., 1.)).desired_height(4.));
        }
        if !state.error.is_empty() {
            let error = ui.colored_label(ui.visuals().error_fg_color, &state.error);
            auto.add_response("studio.transcription.error", &error, &state.error);
        }
    });
    show_results(state, auto, ui, t);
}

fn panel(t: Tokens) -> Frame {
    Frame::new().fill(t.control_surface).stroke(egui::Stroke::new(1., t.control_border)).corner_radius(7.).inner_margin(14.)
}

fn model_controls(state: &mut State, auto: &mut Registry, ui: &mut Ui) {
    let width = (ui.available_width() - ui.spacing().item_spacing.x) * 0.5;
    let engines = rows(&state.engines);
    ui.horizontal_top(|ui| {
        ui.vertical(|ui| {
            ui.set_width(width);
            ui.label("Transcription model");
            let current = engines.iter().find(|row| row["id"] == state.engine);
            let title = current.map_or("Choose a model", |row| val(row, "label"));
            let response = ComboBox::from_id_salt("studio-asr-model").selected_text(title).width((width - 10.).max(48.)).show_ui(ui, |ui| {
                for row in engines {
                    let key = val(row, "id");
                    let availability = if row["available"] == true {
                        "Installed · Ready"
                    } else if row["installed"] == true {
                        "Installed · Runtime unavailable"
                    } else {
                        "Unavailable"
                    };
                    let label = format!("{} · {availability}", val(row, "label"));
                    let option = ui.selectable_label(key == state.engine, &label);
                    auto.add_response(&format!("studio.transcription.model.{key}"), &option, &label);
                    if option.clicked() {
                        state.engine = key.to_owned();
                        if !rows(&row["languages"]).iter().any(|language| language == &state.language) {
                            state.language = "auto".into();
                        }
                        state.error.clear();
                    }
                }
            });
            auto.add_response("studio.transcription.model", &response.response, title);
        });
        ui.vertical(|ui| {
            ui.set_width(width);
            ui.label("Source language");
            let model = engines.iter().find(|row| row["id"] == state.engine);
            let title = language_name(&state.language).to_owned();
            let response = ComboBox::from_id_salt("studio-asr-language").selected_text(&title).width((width - 10.).max(48.)).show_ui(ui, |ui| {
                if let Some(model) = model {
                    for code in rows(&model["languages"]).iter().filter_map(Value::as_str) {
                        let label = language_name(code);
                        let row = ui.selectable_label(code == state.language, label);
                        auto.add_response(&format!("studio.transcription.language.{code}"), &row, label);
                        if row.clicked() {
                            state.language = code.to_owned();
                            state.error.clear();
                        }
                    }
                }
            });
            auto.add_response("studio.transcription.language", &response.response, &title);
        });
    });
    if let Some(model) = engines.iter().find(|row| row["id"] == state.engine) {
        ui.weak(val(model, "note"));
        if !rows(&model["languages"]).iter().any(|language| language == &state.language) {
            ui.colored_label(ui.visuals().warn_fg_color, "Select a source language supported by this model.");
        }
    }
}

fn show_results(state: &mut State, auto: &mut Registry, ui: &mut Ui, t: Tokens) {
    let visible = !state.segments.is_empty() && state.result_live == state.live;
    panel(t).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        ui.horizontal(|ui| {
            ui.label(RichText::new("Transcript").strong());
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if visible {
                    ui.weak(format!("{} editable segments", state.segments.len()));
                }
            });
        });
        if visible && !state.result_source.is_empty() {
            let name = Path::new(&state.result_source).file_name().and_then(|value| value.to_str()).unwrap_or(&state.result_source);
            ui.add(egui::Label::new(RichText::new(name).color(t.text_dim)).truncate()).on_hover_text(&state.result_source);
        }
        ui.separator();
        let height = (ui.available_height() - 56.).max(90.);
        ScrollArea::vertical().id_salt("studio-transcript-results").max_height(height).min_scrolled_height(height).auto_shrink([false, false]).show(ui, |ui| {
            if !visible {
                ui.add_space(13.);
                if state.live {
                    ui.weak("Recognized phrases appear here after about 3.5 seconds of silence. Stop & Finish processes the final phrase.");
                } else {
                    ui.weak("Run transcription to review and edit the timed text here.");
                }
            }
            for warning in &state.warnings {
                ui.colored_label(ui.visuals().warn_fg_color, warning);
            }
            for (i, row) in state.segments.iter_mut().enumerate().filter(|_| visible) {
                ui.push_id((state.result_live, i), |ui| {
                    ui.horizontal_top(|ui| {
                        ui.vertical(|ui| {
                            ui.set_width(99.);
                            let time = |key: &str| row[key].as_f64().map(|s| transcript_io::stamp(s, '.')).unwrap_or_else(|| "—".into());
                            ui.label(RichText::new(time("start")).monospace().color(t.hot_text));
                            ui.label(RichText::new(time("end")).monospace().color(t.text_dim));
                            if let Some(speaker) = row["speaker_id"].as_str().or(row["speaker"].as_str()).filter(|s| !s.is_empty()) {
                                ui.weak(speaker);
                            }
                        });
                        let mut text = val(row, "text").to_owned();
                        let input = ui.add(TextEdit::multiline(&mut text).frame(Frame::NONE).desired_rows(2).desired_width(ui.available_width()));
                        auto.add_response(&format!("studio.transcription.segment.{i}"), &input, "Transcript text");
                        if input.changed() {
                            row["text"] = json!(text);
                        }
                    });
                    ui.separator();
                });
            }
        });
        ui.separator();
        ui.horizontal(|ui| {
            let enabled = visible && state.segments.iter().any(|row| !val(row, "text").trim().is_empty());
            ui.add_enabled_ui(enabled, |ui| {
                let menu = ui.menu_button("Copy", |ui| {
                    for (id, label, format, _) in transcript_io::ACTIONS.into_iter().filter(|action| action.3) {
                        let response = ui.button(label);
                        auto.add_response(&format!("studio.transcription.{id}"), &response, label);
                        if response.clicked() {
                            ui.ctx().copy_text(transcript_text(state, format));
                            ui.close();
                        }
                    }
                });
                auto.add_response("studio.transcription.actions", &menu.response, "Copy transcript");
            });
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                for (extension, format) in [("JSON", transcript_io::Format::Json), ("SRT", transcript_io::Format::Srt), ("TXT", transcript_io::Format::Plain)] {
                    let response = ui.add_enabled(enabled, Button::new(extension).min_size(vec2(53., 28.)));
                    auto.add_response(&format!("studio.transcription.export-{}", extension.to_ascii_lowercase()), &response, extension);
                    if response.clicked() {
                        state.export_error = transcript_io::save("transcript", format, &transcript_text(state, format)).err().unwrap_or_default();
                    }
                }
            });
        });
        if !state.export_error.is_empty() {
            ui.colored_label(ui.visuals().error_fg_color, &state.export_error);
        }
    });
}

fn transcript_text(state: &State, format: transcript_io::Format) -> String {
    let language = (!state.result_language.is_empty()).then_some(state.result_language.as_str());
    transcript_io::render(&state.segments, language, format)
}

fn language_name(key: &str) -> &str {
    match key {
        "auto" => "Auto Detect",
        "hi" => "Hindi",
        "en" => "English",
        "zh" => "Chinese",
        "yue" => "Cantonese",
        "fr" => "French",
        "de" => "German",
        "it" => "Italian",
        "pt" => "Portuguese",
        "es" => "Spanish",
        "ja" => "Japanese",
        "ko" => "Korean",
        "ru" => "Russian",
        "th" => "Thai",
        "vi" => "Vietnamese",
        "tl" => "Tagalog",
        "ur" => "Urdu",
        "tr" => "Turkish",
        _ => key,
    }
}

// Capture and chunking run outside the UI and ASR worker. Completed WAVs are
// queued on disk in recording order, even if inference is busy.
fn capture_audio(input: &mut dyn AudioInput, device: &str, folder: &Path, stop: &AtomicBool) -> Result<(), String> {
    if stop.load(Ordering::Acquire) {
        return Ok(());
    }
    let format = input.start(device, 16_000)?;
    let rate = format.sample_rate;
    let hop = (rate / 50).max(1) as usize;
    let mut buffer = VecDeque::new();
    let mut segmenter = Chunker::new(rate);
    let mut index = 0;
    let mut publish = |(start, audio): (u64, Vec<f32>)| -> Result<(), String> {
        let milliseconds = start * 1000 / u64::from(rate);
        let path = folder.join(format!("{index:08}-{milliseconds:012}.wav"));
        let temporary = path.with_extension("tmp");
        std::fs::write(&temporary, write_wav_f32(&audio, rate)).map_err(|error| format!("Could not queue microphone audio. {error}"))?;
        std::fs::rename(temporary, path).map_err(|error| format!("Could not publish microphone chunk. {error}"))?;
        index += 1;
        Ok(())
    };
    let read_limit = (rate as usize / 4).max(1);
    loop {
        let stopping = stop.load(Ordering::Acquire);
        if stopping {
            input.stop();
        }
        let planes = input.read(read_limit);
        let len = planes.iter().map(Vec::len).min().unwrap_or_default();
        for i in 0..len {
            buffer.push_back(planes.iter().map(|channel| channel[i]).sum::<f32>() / planes.len() as f32);
        }
        while buffer.len() >= hop {
            let frame: Vec<f32> = buffer.drain(..hop).collect();
            if let Some(chunk) = segmenter.push(&frame) {
                publish(chunk)?;
            }
        }
        if stopping {
            if len == read_limit {
                continue;
            }
            let rest = buffer.make_contiguous();
            if let Some(chunk) = segmenter.push(rest) {
                publish(chunk)?;
            }
            if let Some(chunk) = segmenter.flush() {
                publish(chunk)?;
            }
            return Ok(());
        }
        if let Some(error) = input.error() {
            if let Some(chunk) = segmenter.flush() {
                publish(chunk)?;
            }
            return Err(format!("Microphone disconnected. {error}"));
        }
        std::thread::sleep(Duration::from_millis(12));
    }
}

struct Chunker {
    rate: usize,
    offset: u64,
    leading: VecDeque<f32>,
    recording: Vec<f32>,
    silence: usize,
    voiced: bool,
}

impl Chunker {
    fn new(rate: u32) -> Self {
        Self { rate: rate as usize, offset: 0, leading: VecDeque::new(), recording: Vec::new(), silence: 0, voiced: false }
    }

    fn push(&mut self, samples: &[f32]) -> Option<(u64, Vec<f32>)> {
        let active = !samples.is_empty() && samples.iter().map(|s| s * s).sum::<f32>() >= samples.len() as f32 * 0.008_f32.powi(2);
        self.offset += samples.len() as u64;
        if !self.voiced && !active {
            self.leading.extend(samples);
            let excess = self.leading.len().saturating_sub(self.rate / 4);
            self.leading.drain(..excess);
            return None;
        }
        if !self.voiced {
            self.recording.extend(self.leading.drain(..));
            self.voiced = true;
        }
        self.recording.extend_from_slice(samples);
        self.silence = if active { 0 } else { self.silence + samples.len() };
        if self.silence >= self.rate * 7 / 2 || self.recording.len() >= self.rate * 25 {
            return self.flush();
        }
        None
    }

    fn flush(&mut self) -> Option<(u64, Vec<f32>)> {
        if !self.voiced {
            return None;
        }
        let start = self.offset - self.recording.len() as u64;
        let excess_silence = self.silence.saturating_sub(self.rate / 3);
        self.recording.truncate(self.recording.len() - excess_silence);
        self.voiced = false;
        self.silence = 0;
        Some((start, std::mem::take(&mut self.recording)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn live_chunks_keep_short_pauses_and_flush_in_order_without_overlap() {
        let mut c = Chunker::new(1000);
        assert!(c.push(&[0.; 400]).is_none());
        assert!(c.push(&[0.1; 500]).is_none());
        assert!(c.push(&[0.; 800]).is_none());
        assert!(c.push(&[0.1; 500]).is_none());
        let (start, first) = c.push(&[0.; 3500]).unwrap();
        assert_eq!(start, 150);
        assert_eq!(first.len(), 2383);
        assert!(c.push(&[0.1; 600]).is_none());
        let (next, second) = c.flush().unwrap();
        assert_eq!(next, 5700);
        assert_eq!(second.len(), 600);
        assert!(c.flush().is_none());
        for _ in 0..24 {
            assert!(c.push(&[0.1; 1000]).is_none());
        }
        assert_eq!(c.push(&[0.1; 1000]).unwrap().1.len(), 25_000);
    }
}
