//! Standalone Voice Studio: write the words, clone a voice, hear the take.
//!
//! This workspace is deliberately not a dubbing project. It reuses the same
//! Python service, TTS adapters, model registry and Voice Library as Casting, so
//! a take here is produced by the same inference path with the same VRAM rules.
//! Nothing in this module writes into a project, and opening or leaving it never
//! changes the open dubbing project.
//!
//! Automation ids: `studio.voice.model`, `studio.voice.load`,
//! `studio.voice.unload`, `studio.voice.tab.<n>`, `studio.voice.text`,
//! `studio.voice.generate`, `studio.voice.cancel`, `studio.voice.transcribe`,
//! `studio.voice.reference.choose`, `studio.voice.transcript.import`,
//! `studio.voice.library.search`, `studio.voice.library.<id>`,
//! `studio.voice.library.use`, `studio.voice.save`, `studio.voice.waveform`,
//! `studio.voice.play`, `studio.voice.export`, `studio.voice.take.<id>`,
//! `studio.voice.export-dir`.

use super::{Api, FilmcraftApp, Pending, json, rows, service, val, valid_slug};
use egui::{Align2, Sense, Stroke, StrokeKind, pos2, vec2};
use filmcraft_media::{MediaSource, reader::FileReader, wav::WavSource};
use serde_json::{Map, Value};
use std::{
    path::PathBuf,
    sync::Arc,
    time::{Duration, Instant},
};

/// The preview/waveform decodes to this rate, mono. It is a real decode of the
/// take WAV, not a schematic: the waveform is drawn from these samples.
const PREVIEW_RATE: u32 = 24_000;
/// Preview and waveform are limited to this long, and say so instead of lying.
const PREVIEW_LIMIT_S: f64 = 900.0;

#[derive(Default)]
pub(crate) struct State {
    // ---- server data
    pub(super) engines: Value,
    snapshot: Value,
    runtime: Value,
    jobs: Value,
    voices: Value,
    query: Option<Pending<Snapshot>>,
    query_at: Option<Instant>,
    runtime_query: Option<Pending<Value>>,
    runtime_at: Option<Instant>,
    engines_query: Option<Pending<Value>>,
    engines_at: Option<Instant>,
    action: Option<Pending<Reply>>,
    action_label: &'static str,
    notice: String,
    pub(super) error: String,

    // ---- the draft
    pub(super) engine: String,
    language: String,
    /// Engine settings exactly as the adapter's schema declares them.
    params: Map<String, Value>,
    params_engine: String,
    pub(super) text: String,

    // ---- voice
    tab: usize,
    reference: Value,
    /// A pasted path, for people who do not want the native file dialog.
    reference_path: String,
    pub(super) reference_text: String,
    builtin: String,
    library_search: String,
    library_selected: String,
    save_name: String,
    save_language: String,

    // ---- generation
    job_id: String,
    take_id: String,
    started: Option<Instant>,
    load_started: Option<Instant>,
    busy: bool,
    loaded_once: bool,

    // ---- audio
    audio: Option<Arc<filmcraft_tts::Audio>>,
    audio_take: String,
    /// Where Save WAV writes. Prefilled inside the configured output folder and
    /// editable, so the save path is explicit instead of hidden in a dialog.
    export_path: String,
    export_take: String,
    audio_query: Option<Pending<(String, Arc<filmcraft_tts::Audio>, f64)>>,
    length: f64,
    play_started: Option<Instant>,
    play_from: f64,
    pub(super) playhead: f64,
}

struct Snapshot {
    state: Value,
    jobs: Value,
    voices: Value,
}

enum Reply {
    Notice(String),
    Started { job_id: String, take_id: String },
    Reference(Value),
    Transcript(String),
    Exported(String),
    Saved(String),
}

impl State {
    fn engine_row(&self) -> Option<&Value> {
        rows(&self.engines["engines"]).iter().find(|row| val(row, "id") == self.engine)
    }

    fn runtime_row(&self) -> Option<&Value> {
        rows(&self.runtime["models"]).iter().find(|row| val(row, "id") == self.engine)
    }

    fn schema(&self) -> Map<String, Value> {
        self.engine_row()
            .and_then(|row| row["settings_schema"].as_object().cloned())
            .unwrap_or_default()
    }
}

fn defaults(schema: &Map<String, Value>) -> Map<String, Value> {
    schema
        .iter()
        .map(|(key, spec)| (key.clone(), spec["default"].clone()))
        .collect()
}

/// The engine's own languages, with a sensible current choice.
fn language_for(engine: &Value) -> String {
    let languages = rows(&engine["languages"]).iter().filter_map(Value::as_str).collect::<Vec<_>>();
    if languages.contains(&"hi") {
        "hi".into()
    } else {
        languages.first().copied().unwrap_or("hi").to_string()
    }
}

fn format_time(seconds: f64) -> String {
    let seconds = seconds.max(0.);
    let minutes = (seconds / 60.).floor() as u64;
    format!("{minutes}:{:04.1}", seconds - minutes as f64 * 60.)
}

fn gb(mb: Option<u64>) -> String {
    mb.map(|value| format!("{:.1} GB", value as f64 / 1024.)).unwrap_or_else(|| "unknown".into())
}

/// The take's WAV inside the configured Voice Studio output folder. Empty until
/// there is both a take and a folder, so Save WAV is never offered blind.
fn default_export_path(state: &State) -> String {
    let take = if state.audio_take.is_empty() { &state.take_id } else { &state.audio_take };
    let dir = state.snapshot["export_dir"].as_str().unwrap_or("");
    if dir.is_empty() || !valid_slug(take) {
        return String::new();
    }
    PathBuf::from(dir).join(format!("voice-{take}.wav")).to_string_lossy().into_owned()
}

// ------------------------------------------------------------------ polling

pub(super) fn poll(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if !app.studio.voice_studio {
        return;
    }
    let Some(api) = app.studio.api.clone() else { return };
    let busy_or_action = {
        let state = &app.studio.voice;
        state.busy || state.action.is_some()
    };
    ctx.request_repaint_after(if busy_or_action {
        Duration::from_millis(250)
    } else {
        Duration::from_secs(1)
    });

    // ---- one bundle of cheap reads: workspace state, jobs, library
    if let Some(result) = app.studio.voice.query.as_ref().and_then(Pending::poll) {
        let state = &mut app.studio.voice;
        state.query = None;
        match result {
            Ok(snapshot) => {
                state.snapshot = snapshot.state;
                state.voices = snapshot.voices;
                state.jobs = snapshot.jobs;
                state.loaded_once = true;
            }
            Err(error) => state.error = error,
        }
        settle(state);
        ensure_audio(state, ctx);
    }
    let due = app.studio.voice.query_at.is_none_or(|at| {
        at.elapsed() >= if app.studio.voice.busy { Duration::from_millis(1200) } else { Duration::from_secs(3) }
    });
    if due && app.studio.api.is_some() {
        app.studio.voice.query_at = Some(Instant::now());
        app.studio.voice.query = Some(Pending::spawn(ctx, move || {
            Ok(Snapshot {
                state: api.get("/api/voice-studio/state")?,
                jobs: api.get("/api/voice-studio/jobs?limit=30")?,
                voices: api.get("/api/voice-library")?,
            })
        }));
    }

    // ---- engine catalogue (only real, installed engines; VRAM is advisory)
    if app.studio.voice.engines.is_null() {
        app.studio.voice.engines_at = None;
    }
    let engines_due = app.studio.voice.engines_query.is_none()
        && app.studio.voice.engines_at.is_none_or(|at| at.elapsed() >= Duration::from_secs(60));
    if engines_due
        && let Some(api) = app.studio.api.clone()
    {
        app.studio.voice.engines_at = Some(Instant::now());
        app.studio.voice.engines_query = Some(Pending::spawn(ctx, move || api.get("/api/voice-studio/engines")));
    }
    if let Some(result) = app.studio.voice.engines_query.as_ref().and_then(Pending::poll) {
        let state = &mut app.studio.voice;
        state.engines_query = None;
        match result {
            Ok(value) => adopt_engines(state, value),
            Err(error) => state.error = error,
        }
    }

    // ---- runtime state: frequent only while a load/unload is really happening
    let load_poll = app.studio.voice.load_started.is_some();
    let runtime_due = app.studio.voice.runtime_query.is_none()
        && app.studio.voice.runtime_at.is_none_or(|at| {
            at.elapsed() >= if load_poll { Duration::from_millis(1500) } else { Duration::from_secs(10) }
        });
    if runtime_due
        && let Some(api) = app.studio.api.clone()
    {
        app.studio.voice.runtime_at = Some(Instant::now());
        app.studio.voice.runtime_query = Some(Pending::spawn(ctx, move || api.get("/api/models/runtime")));
    }
    if let Some(result) = app.studio.voice.runtime_query.as_ref().and_then(Pending::poll) {
        let state = &mut app.studio.voice;
        state.runtime_query = None;
        match result {
            Ok(value) => state.runtime = value,
            Err(error) => state.error = error,
        }
        let status = state.runtime_row().map(|row| val(row, "state").to_owned()).unwrap_or_default();
        if state.load_started.is_some() && !matches!(status.as_str(), "loading" | "unloading") {
            state.load_started = None;
            state.runtime_at = None;
        }
    }

    // ---- action result
    if let Some(result) = app.studio.voice.action.as_ref().and_then(Pending::poll) {
        let state = &mut app.studio.voice;
        state.action = None;
        state.action_label = "";
        match result {
            Ok(Reply::Notice(text)) => state.notice = text,
            Ok(Reply::Started { job_id, take_id }) => {
                state.job_id = job_id;
                state.take_id = take_id;
                state.busy = true;
                state.started = Some(Instant::now());
                state.notice.clear();
                state.error.clear();
                state.audio_take.clear();
                state.play_started = None;
                state.query_at = None;
            }
            Ok(Reply::Reference(value)) => {
                state.save_name = value["name"].as_str().unwrap_or("voice").to_owned();
                state.reference = value;
                state.error.clear();
                state.notice = "Reference copied into the Voice Studio workspace. Review the transcript before generating.".into();
            }
            Ok(Reply::Transcript(text)) => {
                state.reference_text = text;
                state.error.clear();
                state.notice = "Transcript ready. Edit it if the words differ before generating.".into();
            }
            Ok(Reply::Exported(path)) => state.notice = format!("Saved WAV: {path}"),
            Ok(Reply::Saved(id)) => {
                state.library_selected = id;
                state.tab = 1;
                state.notice = "Voice saved to the library. It is available to Casting for compatible models.".into();
                state.query_at = None;
            }
            Err(error) => state.error = error,
        }
    }

    // ---- decoded audio
    if let Some(result) = app.studio.voice.audio_query.as_ref().and_then(Pending::poll) {
        let state = &mut app.studio.voice;
        state.audio_query = None;
        match result {
            Ok((id, audio, seconds)) => {
                state.length = seconds;
                state.audio = Some(audio);
                state.audio_take = id;
                state.playhead = 0.;
                state.play_started = None;
                state.error.clear();
            }
            Err(error) => state.error = error,
        }
    }

    // ---- playback clock (the real audio is the clock: stop when it ends)
    let clock = {
        let state = &app.studio.voice;
        state.play_started.map(|started| (started, state.play_from, state.length))
    };
    if let Some((started, from, length)) = clock {
        let elapsed = started.elapsed().as_secs_f64();
        if !app.playback.tts_preview && !app.playback.playing {
            app.studio.voice.play_started = None;
        } else if elapsed >= (length - from).max(0.) {
            app.stop();
            let state = &mut app.studio.voice;
            state.play_started = None;
            state.playhead = length;
        } else {
            app.studio.voice.playhead = from + elapsed;
            ctx.request_repaint_after(Duration::from_millis(33));
        }
    }
}

/// Move a finished generation out of `running` and into what really happened.
fn settle(state: &mut State) {
    let takes = rows(&state.snapshot["takes"]);
    if state.take_id.is_empty()
        && let Some(take) = takes.iter().find(|take| matches!(val(take, "status"), "generated" | "approved"))
    {
        state.take_id = val(take, "id").to_owned();
    }
    if !state.job_id.is_empty() {
        let job = rows(&state.jobs["jobs"]).iter().rev().find(|job| val(job, "job_id") == state.job_id).cloned();
        if let Some(job) = job
            && val(&job, "status") != "running"
        {
            match val(&job, "status") {
                "done" => {
                    state.busy = false;
                    state.started = None;
                    state.job_id.clear();
                    if let Some(take) = takes.iter().find(|take| val(take, "id") == state.take_id) {
                        state.notice = format!(
                            "Take ready · {:.2} s · {}",
                            take["duration_s"].as_f64().unwrap_or(0.),
                            take["engine_display"].as_str().unwrap_or(""),
                        );
                    }
                }
                "cancelled" => {
                    state.busy = false;
                    state.started = None;
                    state.job_id.clear();
                    state.notice = "Generation cancelled. The partial audio was removed; earlier takes are untouched.".into();
                }
                "failed" => {
                    state.busy = false;
                    state.started = None;
                    state.job_id.clear();
                    let error = &job["error"];
                    let reason = val(error, "reason");
                    let hint = val(error, "next_action");
                    state.error = if reason.is_empty() {
                        "The generation job failed. See the Jobs panel for its report.".into()
                    } else if hint.is_empty() {
                        reason.to_owned()
                    } else {
                        format!("{reason} {hint}")
                    };
                }
                _ => {
                    state.busy = false;
                    state.started = None;
                    state.job_id.clear();
                }
            }
        }
    }
}

fn adopt_engines(state: &mut State, value: Value) {
    if !value["engines"].is_array() {
        state.engines = json!({"engines": []});
        state.error = "The engine catalogue is unavailable. Check the backend log.".into();
        return;
    }
    state.engines = value;
    let known = rows(&state.engines["engines"]).iter().any(|row| val(row, "id") == state.engine);
    if !known {
        let first = rows(&state.engines["engines"]).first().map(|row| val(row, "id").to_owned());
        state.engine = first.unwrap_or_default();
        state.params.clear();
        state.params_engine.clear();
        state.builtin.clear();
    }
    let info = state.engine_row().map(|row| {
        (
            language_for(row),
            rows(&row["builtin_voices"]).iter().filter_map(Value::as_str).map(str::to_owned).collect::<Vec<_>>(),
        )
    });
    if state.language.is_empty()
        && let Some((language, _)) = &info
    {
        state.language = language.clone();
    }
    if !state.engine.is_empty() && state.params_engine != state.engine {
        let schema = state.schema();
        state.params = defaults(&schema);
        state.params_engine = state.engine.clone();
        if let Some((language, builtins)) = info {
            state.language = language;
            state.builtin = builtins.first().cloned().unwrap_or_default();
        }
    }
}

fn ensure_audio(state: &mut State, ctx: &egui::Context) {
    let id = state.take_id.clone();
    if !valid_slug(&id) || state.audio_take == id || state.audio_query.is_some() {
        return;
    }
    let path = service::data_root().join("voice-studio").join("takes").join(&id).join("take.wav");
    if !path.is_file() {
        return;
    }
    state.audio_query = Some(Pending::spawn(ctx, move || {
        let (audio, seconds) = decode(&path)?;
        Ok((id, audio, seconds))
    }));
}

fn decode(path: &PathBuf) -> Result<(Arc<filmcraft_tts::Audio>, f64), String> {
    let reader = FileReader::open(path).map_err(|error| format!("Cannot open the take WAV: {error}"))?;
    let source = WavSource::open("Voice Studio take", Arc::new(reader)).map_err(|error| error.to_string())?;
    let seconds = source.info().duration.seconds();
    if !(seconds > 0.) {
        return Err("This take contains no audio frames.".into());
    }
    if seconds > PREVIEW_LIMIT_S {
        return Err(format!(
            "This take is {:.0} s long. Playback and the waveform are limited to {:.0} s; export the WAV and play it elsewhere.",
            seconds, PREVIEW_LIMIT_S
        ));
    }
    let frames = (seconds * f64::from(PREVIEW_RATE)).ceil() as usize;
    let audio = source.audio(0, frames, PREVIEW_RATE).map_err(|error| error.to_string())?;
    let count = audio.channels.len().max(1);
    let mut samples = audio.channels.first().cloned().unwrap_or_default();
    for channel in audio.channels.iter().skip(1) {
        for (sample, other) in samples.iter_mut().zip(channel) {
            *sample += other;
        }
    }
    for sample in &mut samples {
        *sample /= count as f32;
    }
    Ok((Arc::new(filmcraft_tts::Audio { samples, sample_rate: PREVIEW_RATE }), seconds))
}

// ------------------------------------------------------------------ actions

enum Act {
    Generate,
    Cancel,
    Load,
    Unload,
    Refresh,
    ImportReference,
    PreviewReference,
    Transcribe,
    ImportTranscript,
    ImportReferencePath,
    PreviewLibrary(String),
    SaveLibrary,
    PickExportDir,
    PickExportTarget,
    Play,
    Pause,
    Seek(f64),
    SelectTake(String),
    Export,
}

fn fire(state: &mut State, ctx: &egui::Context, label: &'static str, work: impl FnOnce() -> Result<Reply, String> + Send + 'static) {
    if state.action.is_some() {
        return;
    }
    state.action_label = label;
    state.error.clear();
    state.action = Some(Pending::spawn(ctx, work));
}

pub(super) fn view(app: &mut FilmcraftApp, ui: &mut egui::Ui) {
    let t = app.tokens;
    let api = app.studio.api.clone();
    let mut acts: Vec<Act> = Vec::new();
    let state = &mut app.studio.voice;
    let auto = &mut app.auto;

    egui::Panel::left("voice-studio-left")
        .resizable(false)
        .exact_size(348.)
        .frame(egui::Frame::new().fill(t.panel_bg).inner_margin(egui::Margin::symmetric(12, 10)))
        .show(ui, |ui| {
            egui::ScrollArea::vertical().id_salt("voice-studio-left-scroll").show(ui, |ui| {
                model_panel(ui, &t, state, auto, &api, &mut acts);
                ui.add_space(10.);
                ui.separator();
                voice_panel(ui, &t, state, auto, &mut acts);
            });
        });

    // Bottom: the real take, its waveform, transport, export and recent takes.
    egui::Panel::bottom("voice-studio-bottom")
        .resizable(true)
        .default_size(238.)
        .min_size(190.)
        .frame(egui::Frame::new().fill(t.panel_bg).inner_margin(egui::Margin::symmetric(14, 8)))
        .show(ui, |ui| take_panel(ui, &t, state, auto, &mut acts));

    egui::CentralPanel::default_margins()
        .frame(egui::Frame::new().fill(t.app_bg).inner_margin(egui::Margin::symmetric(16, 10)))
        .show(ui, |ui| editor(ui, &t, state, auto, &mut acts));

    for act in acts {
        perform(app, ui.ctx(), act);
    }
}

fn model_panel(
    ui: &mut egui::Ui,
    t: &crate::theme::Tokens,
    state: &mut State,
    auto: &mut crate::automation::Registry,
    api: &Option<Api>,
    acts: &mut Vec<Act>,
) {
    ui.label(egui::RichText::new("MODEL").size(10.5).color(t.text_faint));
    let engines = rows(&state.engines["engines"]);
    if engines.is_empty() {
        ui.weak(if state.engines_query.is_some() { "Reading the engine catalogue…" } else { "No TTS engine is installed." });
    }
    let mut chosen = state.engine.clone();
    let display = state
        .engine_row()
        .map(|row| val(row, "display").to_owned())
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| if state.engine.is_empty() { "Choose a model".into() } else { state.engine.clone() });
    let combo = egui::ComboBox::from_id_salt("voice-studio-engine").selected_text(display).width(ui.available_width()).show_ui(ui, |ui| {
        for row in engines {
            let id = val(row, "id");
            let tested = row["tested"] == true;
            let label = if tested { format!("{} · tested", val(row, "display")) } else { format!("{} (registered)", val(row, "display")) };
            ui.selectable_value(&mut chosen, id.to_owned(), label);
        }
    });
    auto.add("studio.voice.model", combo.response.rect, "TTS model");
    if chosen != state.engine {
        state.engine = chosen;
        state.params.clear();
        state.params_engine.clear();
        state.error.clear();
        let info = state.engine_row().map(|row| {
            (
                language_for(row),
                rows(&row["builtin_voices"]).iter().filter_map(Value::as_str).map(str::to_owned).collect::<Vec<_>>(),
            )
        });
        if let Some((language, builtins)) = info {
            state.language = language;
            state.builtin = builtins.first().cloned().unwrap_or_default();
        }
    }

    // ---- real runtime state, never an estimate presented as one
    let retention = state.runtime["retention_seconds"].as_u64().unwrap_or(300);
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|value| value.as_secs_f64())
        .unwrap_or(0.);
    if let Some(row) = state.runtime_row() {
        let status = super::utilities::model_state(row, retention, now);
        let colour = match val(row, "state") {
            "loaded" | "shared" => egui::Color32::from_rgb(60, 211, 149),
            "error" => ui.visuals().error_fg_color,
            "loading" | "unloading" => egui::Color32::from_rgb(230, 174, 92),
            _ => t.text_dim,
        };
        ui.add_space(4.);
        ui.horizontal_wrapped(|ui| {
            ui.label(egui::RichText::new(status).color(colour).size(12.));
            if let Some(started) = state.load_started {
                ui.weak(format!("{:.0}s", started.elapsed().as_secs_f64()));
            }
        });
        if let Some(error) = row["error"].as_str().filter(|value| !value.is_empty()) {
            ui.colored_label(ui.visuals().error_fg_color, error);
        }
    } else if state.engine == "fish_drama3" {
        if let Some(fish) = state.runtime["fish"].as_object() {
            ui.weak(format!("Fish server: {}", fish.get("state").and_then(Value::as_str).unwrap_or("unknown")));
        }
    }

    // ---- explicit lifecycle, only where the adapter really has one
    let manual = state.engine_row().map(|row| row["capability"]["manual_lifecycle"] == true).unwrap_or(false);
    let runtime_state = state.runtime_row().map(|row| val(row, "state").to_owned()).unwrap_or_default();
    let loading = matches!(runtime_state.as_str(), "loading" | "unloading");
    let api_ready = api.is_some() && !state.engine.is_empty();
    ui.horizontal(|ui| {
        if manual {
            let loadable = !matches!(runtime_state.as_str(), "loaded" | "shared" | "loading" | "unloading");
            let load = ui.add_enabled(api_ready && loadable && state.action.is_none(), egui::Button::new("Load model"));
            auto.add("studio.voice.load", load.rect, "Load model");
            if load.clicked() {
                acts.push(Act::Load);
            }
            let unload = ui.add_enabled(
                api_ready && matches!(runtime_state.as_str(), "loaded" | "error" | "shared") && !loading && state.action.is_none(),
                egui::Button::new("Unload"),
            );
            auto.add("studio.voice.unload", unload.rect, "Unload");
            if unload.clicked() {
                acts.push(Act::Unload);
            }
        } else {
            ui.weak("Starts with Generate and stops with the worker.");
        }
        if ui.add_enabled(state.engines_query.is_none(), egui::Button::new("Refresh")).clicked() {
            acts.push(Act::Refresh);
        }
    });
    if loading {
        ui.spinner();
    }

    // ---- VRAM: advisory, never a refusal
    if let Some(row) = state.engine_row() {
        let free = row["vram_free_mb"].as_u64();
        let needed = row["vram_required_mb"].as_u64().or_else(|| row["vram_mb"].as_u64());
        ui.add_space(4.);
        ui.weak(format!(
            "Estimated need {} · {} free",
            gb(needed),
            match free {
                Some(mb) => gb(Some(mb)),
                None => "VRAM unavailable".into(),
            }
        ));
        if let Some(warning) = row["warning"].as_str().filter(|value| !value.is_empty()) {
            ui.colored_label(egui::Color32::from_rgb(230, 174, 92), format!("Estimate only: {warning}"));
        } else if row["vram_ok"] == false {
            ui.colored_label(
                egui::Color32::from_rgb(230, 174, 92),
                "Free VRAM is below the estimate. Load still attempts the real load and reports the real error.",
            );
        }
        if let Some(reason) = row["reason"].as_str().filter(|value| !value.is_empty()) {
            ui.colored_label(ui.visuals().error_fg_color, reason);
        }
        let languages = rows(&row["languages"]).iter().filter_map(Value::as_str).collect::<Vec<_>>().join(", ");
        if !languages.is_empty() {
            ui.weak(format!("Languages: {languages}"));
        }
    }

    ui.add_space(8.);
    let languages = state
        .engine_row()
        .map(|row| rows(&row["languages"]).iter().filter_map(Value::as_str).map(str::to_owned).collect::<Vec<_>>())
        .unwrap_or_default();
    if languages.len() > 1 {
        ui.horizontal(|ui| {
            ui.label("Language");
            egui::ComboBox::from_id_salt("voice-studio-language")
                .selected_text(state.language.clone())
                .show_ui(ui, |ui| {
                    for language in languages {
                        ui.selectable_value(&mut state.language, language.clone(), language);
                    }
                });
        });
    }

    // ---- the selected engine's real settings
    let schema = state.schema();
    let header = format!("Model settings ({} fields)", schema.len());
    egui::CollapsingHeader::new(header)
        .id_salt("voice-studio-settings")
        .default_open(true)
        .show(ui, |ui| {
            if schema.is_empty() {
                ui.weak("This engine declares no adjustable settings.");
                return;
            }
            for (key, spec) in &schema {
                let label = spec["label"].as_str().unwrap_or(key);
                match val(spec, "type") {
                    "boolean" => {
                        let mut value = state.params.get(key).and_then(Value::as_bool).unwrap_or(spec["default"] == true);
                        if ui.checkbox(&mut value, label).changed() {
                            state.params.insert(key.clone(), json!(value));
                        }
                    }
                    "select" => {
                        let options = rows(&spec["options"]).iter().filter_map(Value::as_str).map(str::to_owned).collect::<Vec<_>>();
                        let current = state.params.get(key).and_then(Value::as_str).map(str::to_owned)
                            .unwrap_or_else(|| spec["default"].as_str().unwrap_or("").to_owned());
                        ui.horizontal(|ui| {
                            ui.label(label);
                            egui::ComboBox::from_id_salt(("voice-studio-param", key))
                                .selected_text(current.clone())
                                .show_ui(ui, |ui| {
                                    for option in options {
                                        if ui.selectable_label(current == option, &option).clicked() {
                                            state.params.insert(key.clone(), json!(option));
                                        }
                                    }
                                });
                        });
                    }
                    "integer" | "number" => {
                        let integer = val(spec, "type") == "integer";
                        let mut value = state.params.get(key).and_then(Value::as_f64).unwrap_or(0.);
                        let low = spec["min"].as_f64().unwrap_or(0.);
                        let high = spec["max"].as_f64().unwrap_or(1.);
                        let step = spec["step"].as_f64().unwrap_or(1.).max(0.0001);
                        ui.horizontal(|ui| {
                            ui.label(label);
                            let drag = egui::DragValue::new(&mut value).range(low..=high).speed(step);
                            let drag = if integer { drag.max_decimals(0) } else { drag.max_decimals(2) };
                            if ui.add(drag).changed() {
                                let stored = if integer { json!(value.round() as i64) } else { json!((value * 1000.).round() / 1000.) };
                                state.params.insert(key.clone(), stored);
                            }
                        });
                    }
                    _ => {
                        let limit = spec["max_length"].as_u64().unwrap_or(200) as usize;
                        let mut value = state.params.get(key).and_then(Value::as_str).unwrap_or("").to_owned();
                        ui.label(label);
                        if ui.add(egui::TextEdit::singleline(&mut value).char_limit(limit).desired_width(f32::INFINITY)).changed() {
                            state.params.insert(key.clone(), json!(value));
                        }
                    }
                }
            }
        });
}

fn voice_panel(
    ui: &mut egui::Ui,
    t: &crate::theme::Tokens,
    state: &mut State,
    auto: &mut crate::automation::Registry,
    acts: &mut Vec<Act>,
) {
    ui.horizontal(|ui| {
        for (index, label) in ["Voice Cloning", "Voice Library"].into_iter().enumerate() {
            let button = ui.selectable_label(state.tab == index, label);
            auto.add(&format!("studio.voice.tab.{index}"), button.rect, label);
            if button.clicked() {
                state.tab = index;
            }
        }
    });
    ui.add_space(6.);
    if state.tab == 0 {
        cloning_tab(ui, t, state, auto, acts);
    } else {
        library_tab(ui, t, state, auto, acts);
    }
}

fn cloning_tab(
    ui: &mut egui::Ui,
    t: &crate::theme::Tokens,
    state: &mut State,
    auto: &mut crate::automation::Registry,
    acts: &mut Vec<Act>,
) {
    let builtins = state
        .engine_row()
        .map(|row| rows(&row["builtin_voices"]).iter().filter_map(Value::as_str).map(str::to_owned).collect::<Vec<_>>())
        .unwrap_or_default();
    if !builtins.is_empty() {
        ui.horizontal(|ui| {
            ui.label("Voice source");
            egui::ComboBox::from_id_salt("voice-studio-builtin")
                .selected_text(if state.builtin.is_empty() { "Reference recording" } else { state.builtin.as_str() })
                .show_ui(ui, |ui| {
                    if ui.selectable_label(state.builtin.is_empty(), "Reference recording").clicked() {
                        state.builtin.clear();
                    }
                    for voice in builtins {
                        if ui.selectable_label(state.builtin == voice, &voice).clicked() {
                            state.builtin = voice;
                        }
                    }
                });
        });
        if !state.builtin.is_empty() {
            ui.weak("This model speaks with its built-in voice; no reference recording or transcript is used.");
            return;
        }
    }

    if state.engine_row().map(|row| row["cloning"] == true).unwrap_or(false) {
        ui.label(egui::RichText::new("Reference recording").color(t.text).strong());
        let choose = ui.button("Choose WAV…");
        auto.add("studio.voice.reference.choose", choose.rect, "Choose reference WAV");
        if choose.clicked() {
            acts.push(Act::ImportReference);
        }
        ui.horizontal(|ui| {
            let edit = ui.add(
                egui::TextEdit::singleline(&mut state.reference_path)
                    .hint_text("or paste a WAV path")
                    .desired_width((ui.available_width() - 96.).max(120.)),
            );
            auto.add("studio.voice.reference.path", edit.rect, "Reference WAV path");
            let use_path = ui.add_enabled(
                !state.reference_path.trim().is_empty() && state.action.is_none(),
                egui::Button::new("Use path"),
            );
            auto.add("studio.voice.reference.use-path", use_path.rect, "Use this reference path");
            if use_path.clicked() {
                acts.push(Act::ImportReferencePath);
            }
        });
        let path = state.reference["path"].as_str().unwrap_or("").to_owned();
        if !path.is_empty() {
            ui.label(egui::RichText::new(state.reference["name"].as_str().unwrap_or("reference")).color(t.text));
            let seconds = state.reference["duration_s"].as_f64().unwrap_or(0.);
            let rate = state.reference["sample_rate"].as_u64().unwrap_or(0);
            let channels = state.reference["channels"].as_u64().unwrap_or(0);
            ui.weak(format!("{seconds:.2} s · {rate} Hz · {channels} ch"));
            if ui.button("Listen to reference").clicked() {
                acts.push(Act::PreviewReference);
            }
        } else {
            ui.weak("Choose a short, clean recording of the voice to clone.");
        }

        ui.add_space(8.);
        ui.label(egui::RichText::new("Reference transcript").color(t.text).strong());
        ui.weak("Required by this model: it must say exactly what the recording says.");
        ui.add(
            egui::TextEdit::multiline(&mut state.reference_text)
                .desired_rows(4)
                .desired_width(f32::INFINITY)
                .char_limit(4000)
                .hint_text("The words spoken in the reference recording"),
        );
        ui.horizontal_wrapped(|ui| {
            let auto_button = ui.add_enabled(!path.is_empty() && state.action.is_none(), egui::Button::new("Auto Transcribe"));
            auto.add("studio.voice.transcribe", auto_button.rect, "Auto Transcribe");
            if auto_button.clicked() {
                acts.push(Act::Transcribe);
            }
            let import = ui.add_enabled(state.action.is_none(), egui::Button::new("Import .txt…"));
            auto.add("studio.voice.transcript.import", import.rect, "Import transcript");
            if import.clicked() {
                acts.push(Act::ImportTranscript);
            }
        });
        if state.action_label == "Transcribing" {
            ui.horizontal(|ui| {
                ui.spinner();
                ui.label(format!("Transcribing… {}", progress_text(state)));
            });
        }

        ui.add_space(10.);
        egui::CollapsingHeader::new("Save this voice to the library")
            .id_salt("voice-studio-save-library")
            .show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.label("Name");
                    ui.add(egui::TextEdit::singleline(&mut state.save_name).desired_width(f32::INFINITY));
                });
                ui.horizontal(|ui| {
                    ui.label("Language code");
                    ui.add(egui::TextEdit::singleline(&mut state.save_language).char_limit(10).desired_width(80.));
                });
                let ready = !path.is_empty()
                    && !state.save_name.trim().is_empty()
                    && state.save_language.trim().len() >= 2
                    && state.reference_text.trim().chars().count() >= 5
                    && state.action.is_none();
                if ui.add_enabled(ready, egui::Button::new("Save voice")).clicked() {
                    acts.push(Act::SaveLibrary);
                }
                if !ready && !path.is_empty() {
                    ui.weak("A name, a language code and a reviewed transcript are required.");
                }
            });
    } else {
        ui.weak("This model does not clone from a reference recording.");
    }
}

fn library_tab(
    ui: &mut egui::Ui,
    t: &crate::theme::Tokens,
    state: &mut State,
    auto: &mut crate::automation::Registry,
    acts: &mut Vec<Act>,
) {
    let search = ui.add(egui::TextEdit::singleline(&mut state.library_search).hint_text("Search saved voices"));
    auto.add("studio.voice.library.search", search.rect, "Search saved voices");
    let query = state.library_search.trim().to_lowercase();
    let library = state.voices["profiles"].clone();
    let profiles = rows(&library);
    if profiles.is_empty() {
        ui.weak("The voice library is empty. Save a reference in Voice Cloning first.");
    }
    egui::ScrollArea::vertical().id_salt("voice-studio-library").max_height(180.).show(ui, |ui| {
        for profile in profiles {
            let id = val(profile, "id");
            let name = val(profile, "name");
            let language = val(profile, "language");
            if !valid_slug(id) || (!name.to_lowercase().contains(&query) && !language.to_lowercase().contains(&query)) {
                continue;
            }
            ui.horizontal(|ui| {
                let pick = ui.selectable_label(state.library_selected == id && state.builtin.is_empty(), name);
                auto.add(&format!("studio.voice.library.{id}"), pick.rect, name);
                if pick.clicked() {
                    state.library_selected = id.to_owned();
                    state.builtin.clear();
                }
                ui.weak(format!("· {language}"));
                if ui.small_button("Listen").clicked() {
                    acts.push(Act::PreviewLibrary(id.to_owned()));
                }
            });
        }
    });
    if valid_slug(&state.library_selected) {
        if let Some(profile) = profiles.iter().find(|profile| val(profile, "id") == state.library_selected) {
            ui.weak(format!(
                "{} · {} · {:.1} s",
                val(profile, "name"),
                val(profile, "language"),
                profile["duration_s"].as_f64().unwrap_or(0.)
            ));
            let compatible = rows(&profile["model_compatibility"]).iter().filter_map(Value::as_str).collect::<Vec<_>>().join(", ");
            if !compatible.is_empty() {
                ui.weak(format!("Compatible with {compatible}"));
            }
            let text = profile["ref_text"].as_str().unwrap_or("");
            if !text.is_empty() {
                ui.label(egui::RichText::new(text).size(11.5).color(t.text_dim));
            }
        }
        let use_button = ui.add_enabled(state.builtin.is_empty(), egui::Button::new("Use this voice"));
        auto.add("studio.voice.library.use", use_button.rect, "Use this voice");
        if use_button.clicked() {
            state.builtin.clear();
            state.notice = "This saved voice will be used for the next take.".into();
        }
    }
}

fn progress_text(state: &State) -> String {
    let progress = &state.snapshot["progress"];
    let label = progress["label"].as_str().filter(|value| !value.is_empty());
    match (label, progress["done"].as_u64(), progress["total"].as_u64()) {
        (Some(label), Some(done), Some(total)) if total > 0 => format!("{label} {done}/{total}"),
        (Some(label), _, _) => label.to_owned(),
        _ => "working…".into(),
    }
}

fn editor(
    ui: &mut egui::Ui,
    t: &crate::theme::Tokens,
    state: &mut State,
    auto: &mut crate::automation::Registry,
    acts: &mut Vec<Act>,
) {
    ui.horizontal(|ui| {
        ui.label(egui::RichText::new("Text").size(15.).strong().color(t.text));
        ui.weak(format!("{} characters", state.text.chars().count()));
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            if ui.add_enabled(state.action.is_none(), egui::Button::new("Clear")).clicked() {
                state.text.clear();
            }
        });
    });
    ui.weak("Sent exactly as typed: paragraphs, line breaks, Unicode, punctuation and any [tags] the model understands.");
    ui.add_space(4.);
    let footer = 108.;
    let height = (ui.available_height() - footer).max(140.);
    let edit = ui.add_sized(
        [ui.available_width(), height],
        egui::TextEdit::multiline(&mut state.text)
            .desired_width(f32::INFINITY)
            .hint_text("Type or paste what the voice should say. Nothing is translated, shortened or reworded."),
    );
    auto.add("studio.voice.text", edit.rect, "Text to speak");

    ui.add_space(8.);
    ui.horizontal(|ui| {
        let can_generate = !state.text.trim().is_empty() && !state.busy && state.action.is_none() && !state.engine.is_empty();
        let label = if state.busy { "Generating…" } else if !state.error.is_empty() { "Retry" } else { "Generate Audio" };
        let generate = ui.add_enabled(can_generate, egui::Button::new(egui::RichText::new(label).size(15.)).min_size(vec2(180., 34.)));
        auto.add("studio.voice.generate", generate.rect, "Generate audio");
        if generate.clicked() {
            acts.push(Act::Generate);
        }
        if state.busy {
            ui.spinner();
            let elapsed = state.started.map(|started| started.elapsed().as_secs_f64()).unwrap_or(0.);
            ui.label(format!("{:.0}s", elapsed));
            ui.weak(progress_text(state));
            let cancel = ui.add_enabled(state.action.is_none(), egui::Button::new("Cancel"));
            auto.add("studio.voice.cancel", cancel.rect, "Cancel generation");
            if cancel.clicked() {
                acts.push(Act::Cancel);
            }
        } else if !state.audio_take.is_empty() {
            ui.weak(format!("Ready · {} · {}", state.audio_take, format_time(state.length)));
        }
    });
    if state.action_label == "Loading" || state.action_label == "Unloading" {
        ui.horizontal(|ui| {
            ui.spinner();
            ui.label(format!("{} model…", state.action_label));
        });
    }
    if !state.error.is_empty() {
        ui.add_space(4.);
        ui.colored_label(ui.visuals().error_fg_color, &state.error);
    } else if !state.notice.is_empty() {
        ui.add_space(4.);
        ui.label(egui::RichText::new(&state.notice).color(t.text_dim));
    }
}

fn take_panel(
    ui: &mut egui::Ui,
    t: &crate::theme::Tokens,
    state: &mut State,
    auto: &mut crate::automation::Registry,
    acts: &mut Vec<Act>,
) {
    ui.horizontal(|ui| {
        ui.label(egui::RichText::new("Take").size(13.5).strong().color(t.text));
        if state.audio.is_some() {
            ui.weak(format!("{} · {}", state.audio_take, format_time(state.length)));
        } else {
            ui.weak("No audio yet");
        }
    });
    let playing = state.play_started.is_some();
    let take_now = if state.audio_take.is_empty() { state.take_id.clone() } else { state.audio_take.clone() };
    if state.export_take != take_now {
        state.export_take = take_now.clone();
        state.export_path = default_export_path(state);
    }
    ui.horizontal(|ui| {
        let play = ui.add_enabled(state.audio.is_some(), egui::Button::new(if playing { "Pause" } else { "Play" }).min_size(vec2(72., 26.)));
        auto.add("studio.voice.play", play.rect, if playing { "Pause" } else { "Play" });
        if play.clicked() {
            acts.push(if playing { Act::Pause } else { Act::Play });
        }
        ui.label(format!("{} / {}", format_time(state.playhead), format_time(state.length)));
        ui.add_space(12.);
        let edit = ui.add(
            egui::TextEdit::singleline(&mut state.export_path)
                .hint_text("Save WAV to this path")
                .desired_width(400.),
        );
        auto.add("studio.voice.export.path", edit.rect, "Save WAV path");
        let save = ui.add_enabled(
            !take_now.is_empty() && valid_slug(&take_now) && !state.export_path.trim().is_empty(),
            egui::Button::new("Save WAV"),
        );
        auto.add("studio.voice.export", save.rect, "Save WAV");
        if save.clicked() {
            acts.push(Act::Export);
        }
        if ui.small_button("Choose…").clicked() {
            acts.push(Act::PickExportTarget);
        }
        if ui.small_button("Output folder…").clicked() {
            acts.push(Act::PickExportDir);
        }
    });
    ui.add_space(2.);
    if let Some(audio) = state.audio.clone() {
        let (response, seek) = waveform(ui, t, &audio.samples, state.playhead, state.length);
        auto.add("studio.voice.waveform", response.rect, "Audio waveform");
        if let Some(seconds) = seek {
            acts.push(Act::Seek(seconds));
        }
    } else {
        let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), 62.), Sense::hover());
        ui.painter().rect_filled(rect, 6., t.field_bg);
        ui.painter().text(
            rect.center(),
            Align2::CENTER_CENTER,
            if state.busy { "Generating audio…" } else { "Generate a take to see its real waveform." },
            crate::theme::Tokens::ui(12.),
            t.text_faint,
        );
    }
    ui.add_space(6.);
    ui.horizontal(|ui| {
        ui.label(egui::RichText::new("Recent takes").size(12.).strong().color(t.text));
        ui.weak(format!("{} kept in the Voice Studio workspace", rows(&state.snapshot["takes"]).len()));
    });
    let takes = rows(&state.snapshot["takes"]).to_vec();
    egui::ScrollArea::horizontal().id_salt("voice-studio-takes").show(ui, |ui| {
        ui.horizontal(|ui| {
            if takes.is_empty() {
                ui.weak("No takes yet.");
            }
            for take in &takes {
                let id = val(take, "id");
                let status = val(take, "status");
                let label = match status {
                    "generated" | "approved" => format!(
                        "{:.1}s · {}",
                        take["duration_s"].as_f64().unwrap_or(0.),
                        take["engine_display"].as_str().unwrap_or("take")
                    ),
                    "failed" => "failed".into(),
                    "cancelled" => "cancelled".into(),
                    _ => "running…".into(),
                };
                let selected = state.audio_take == id || state.take_id == id;
                let button = ui.add_enabled(
                    matches!(status, "generated" | "approved"),
                    egui::Button::selectable(selected, label),
                );
                auto.add(&format!("studio.voice.take.{id}"), button.rect, id);
                if button.clicked() {
                    acts.push(Act::SelectTake(id.to_owned()));
                }
                if status == "failed"
                    && let Some(reason) = take["error"]["reason"].as_str()
                {
                    button.on_hover_text(reason);
                }
            }
        });
    });
}

/// Draw the decoded samples and return a seek target when the user clicks or
/// drags. Every column is a real min/max of the samples under it.
fn waveform(ui: &mut egui::Ui, t: &crate::theme::Tokens, samples: &[f32], playhead: f64, length: f64) -> (egui::Response, Option<f64>) {
    let (rect, response) = ui.allocate_exact_size(vec2(ui.available_width(), 64.), Sense::click_and_drag());
    let painter = ui.painter();
    painter.rect_filled(rect, 6., t.field_bg);
    painter.rect_stroke(rect, 6., Stroke::new(1., t.field_border), StrokeKind::Inside);
    let mid = rect.center().y;
    painter.line_segment([pos2(rect.left() + 4., mid), pos2(rect.right() - 4., mid)], Stroke::new(1., t.text_faint.gamma_multiply(0.35)));
    let columns = rect.width().max(1.) as usize;
    if !samples.is_empty() {
        let amplitude = (rect.height() / 2. - 3.).max(1.);
        for column in 0..columns {
            let start = column * samples.len() / columns;
            let end = ((column + 1) * samples.len() / columns).max(start + 1).min(samples.len());
            let mut low = 0.0f32;
            let mut high = 0.0f32;
            for sample in &samples[start..end] {
                low = low.min(*sample);
                high = high.max(*sample);
            }
            let x = rect.left() + column as f32 + 0.5;
            painter.line_segment(
                [pos2(x, mid - high * amplitude), pos2(x, mid - low * amplitude)],
                Stroke::new(1., t.accent.gamma_multiply(0.9)),
            );
        }
    }
    if length > 0. {
        let x = rect.left() + rect.width() * (playhead / length).clamp(0., 1.) as f32;
        painter.line_segment([pos2(x, rect.top() + 2.), pos2(x, rect.bottom() - 2.)], Stroke::new(1.5, t.accent_hover));
    }
    if response.clicked() || response.dragged() {
        let seconds = response.interact_pointer_pos().map(|position| {
            let fraction = ((position.x - rect.left()) / rect.width()).clamp(0., 1.);
            fraction as f64 * length
        });
        return (response, seconds);
    }
    (response, None)
}

// ------------------------------------------------------------------ perform

/// Play the decoded take from `from` seconds. The app's own preview transport
/// is used, so the audio device, sample rate and stop behaviour are the same as
/// every other WAV preview in the application.
fn play(app: &mut FilmcraftApp, ctx: &egui::Context, from: f64) {
    let Some(audio) = app.studio.voice.audio.clone() else {
        app.studio.voice.error = "Generate or select a take with audio first.".into();
        return;
    };
    let rate = f64::from(audio.sample_rate.max(1));
    let start = (from.max(0.) * rate).floor() as usize;
    let start = if start >= audio.samples.len() { 0 } else { start };
    let slice = filmcraft_tts::Audio {
        samples: audio.samples[start..].to_vec(),
        sample_rate: audio.sample_rate,
    };
    app.stop();
    let previous = app.session.tts_preview.replace(Arc::new(slice));
    let result = app.play_tts_preview();
    app.session.tts_preview = previous;
    let state = &mut app.studio.voice;
    match result {
        Ok(_) => {
            state.play_from = start as f64 / rate;
            state.playhead = state.play_from;
            state.play_started = Some(Instant::now());
            state.error.clear();
            ctx.request_repaint();
        }
        Err(error) => state.error = format!("Playback failed: {error}"),
    }
}

/// Copy a chosen recording into the Voice Studio workspace and adopt it as the
/// current reference. The original file is never modified.
fn import_reference(app: &mut FilmcraftApp, ctx: &egui::Context, path: PathBuf) {
    let Some(api) = app.studio.api.clone() else {
        app.studio.voice.error = "The local service is not running yet. Try again in a moment.".into();
        return;
    };
    let name = path.file_stem().unwrap_or_default().to_string_lossy().into_owned();
    let state = &mut app.studio.voice;
    fire(state, ctx, "Reading reference", move || {
        let value = api.send("POST", "/api/voice-studio/reference", json!({"source_path": path, "name": name}))?;
        Ok(Reply::Reference(value))
    });
}

fn perform(app: &mut FilmcraftApp, ctx: &egui::Context, act: Act) {
    match act {
        Act::Refresh => {
            app.studio.voice.engines_at = None;
            app.studio.voice.runtime_at = None;
            app.studio.voice.query_at = None;
        }
        Act::Load | Act::Unload => {
            let load = matches!(act, Act::Load);
            let Some(api) = app.studio.api.clone() else { return };
            let engine = app.studio.voice.engine.clone();
            if engine.is_empty() {
                return;
            }
            let route = format!("/api/voice-studio/models/{}", if load { "load" } else { "unload" });
            let state = &mut app.studio.voice;
            if load {
                state.load_started = Some(Instant::now());
            }
            let body = json!({"engine": engine});
            fire(state, ctx, if load { "Loading" } else { "Unloading" }, move || {
                api.send("POST", &route, body)?;
                Ok(Reply::Notice(if load {
                    "The model is loading. Its real status is shown above.".into()
                } else {
                    "The model is unloading. Its real status is shown above.".into()
                }))
            });
        }
        Act::ImportReference => {
            let Some(path) = rfd::FileDialog::new().add_filter("WAV audio", &["wav"]).pick_file() else { return };
            import_reference(app, ctx, path);
        }
        Act::ImportReferencePath => {
            let path = app.studio.voice.reference_path.trim().to_owned();
            if path.is_empty() {
                return;
            }
            import_reference(app, ctx, PathBuf::from(path));
        }
        Act::PreviewReference => {
            let Some(path) = app.studio.voice.reference["path"].as_str().map(PathBuf::from) else { return };
            super::sequence::audition_path(app, ctx, path);
        }
        Act::PreviewLibrary(id) => {
            if let Err(error) = super::sequence::audition(app, ctx, &format!("/api/voice-library/{id}/audio")) {
                app.studio.voice.error = error;
            }
        }
        Act::Transcribe => {
            let Some(api) = app.studio.api.clone() else { return };
            let state = &mut app.studio.voice;
            let path = state.reference["path"].as_str().unwrap_or("").to_owned();
            if path.is_empty() {
                state.error = "Choose a reference recording first.".into();
                return;
            }
            let language = state.language.clone();
            fire(state, ctx, "Transcribing", move || {
                let value = api.send_long("/api/voice-studio/transcribe", json!({"path": path, "language": language}))?;
                let text = value["text"].as_str().unwrap_or("").trim().to_owned();
                if text.is_empty() {
                    return Err("The transcription returned no text. Check the recording, or type the transcript.".into());
                }
                Ok(Reply::Transcript(text))
            });
        }
        Act::ImportTranscript => {
            let Some(path) = rfd::FileDialog::new().add_filter("Text", &["txt"]).pick_file() else { return };
            match std::fs::read_to_string(&path) {
                Ok(text) if !text.trim().is_empty() => {
                    let state = &mut app.studio.voice;
                    state.reference_text = text;
                    state.notice = "Transcript imported. Review it before generating.".into();
                }
                Ok(_) => app.studio.voice.error = "That text file is empty.".into(),
                Err(error) => app.studio.voice.error = format!("Could not read {}: {error}", path.display()),
            }
        }
        Act::SaveLibrary => {
            let Some(api) = app.studio.api.clone() else { return };
            let state = &mut app.studio.voice;
            let body = json!({
                "source_path": state.reference["path"],
                "name": state.save_name.trim(),
                "language": state.save_language.trim(),
                "transcript": state.reference_text.trim(),
            });
            fire(state, ctx, "Saving voice", move || {
                let value = api.send("POST", "/api/voice-studio/library", body)?;
                let id = value["profile"]["id"].as_str().unwrap_or("").to_owned();
                if id.is_empty() {
                    return Err("The library accepted the voice but returned no profile. Refresh the library.".into());
                }
                Ok(Reply::Saved(id))
            });
        }
        Act::Generate => {
            let Some(api) = app.studio.api.clone() else { return };
            let state = &mut app.studio.voice;
            if state.text.trim().is_empty() {
                state.error = "Enter the text to speak.".into();
                return;
            }
            if state.engine.is_empty() {
                state.error = "Choose an installed TTS model.".into();
                return;
            }
            let body = generate_body(state);
            fire(state, ctx, "Starting generation", move || {
                let value = api.send("POST", "/api/voice-studio/generate", body)?;
                let job_id = value["job_id"].as_str().unwrap_or("").to_owned();
                let take_id = value["take_id"].as_str().unwrap_or("").to_owned();
                if job_id.is_empty() || take_id.is_empty() {
                    return Err("The backend accepted the take but started no job. Check the Jobs panel.".into());
                }
                Ok(Reply::Started { job_id, take_id })
            });
        }
        Act::Cancel => {
            let Some(api) = app.studio.api.clone() else { return };
            let state = &mut app.studio.voice;
            let job = state.job_id.clone();
            fire(state, ctx, "Cancelling", move || {
                api.send("POST", "/api/voice-studio/cancel", json!({"job_id": if job.is_empty() { Value::Null } else { json!(job) }}))?;
                Ok(Reply::Notice("Cancel requested. The worker stops and its partial audio is removed.".into()))
            });
        }
        Act::Play => {
            let from = app.studio.voice.playhead;
            play(app, ctx, from);
        }
        Act::Pause => {
            app.stop();
            app.studio.voice.play_started = None;
        }
        Act::Seek(seconds) => {
            let playing = app.studio.voice.play_started.is_some();
            app.studio.voice.playhead = seconds;
            if playing {
                play(app, ctx, seconds);
            }
        }
        Act::SelectTake(id) => {
            app.stop();
            let state = &mut app.studio.voice;
            state.take_id = id;
            state.audio_take.clear();
            state.audio = None;
            state.length = 0.;
            state.playhead = 0.;
            state.play_started = None;
            state.error.clear();
            ensure_audio(state, ctx);
        }
        Act::Export => {
            let Some(api) = app.studio.api.clone() else { return };
            let state = &mut app.studio.voice;
            let take = if state.audio_take.is_empty() { state.take_id.clone() } else { state.audio_take.clone() };
            if !valid_slug(&take) {
                state.error = "Generate a take before saving a WAV.".into();
                return;
            }
            let path = state.export_path.trim().to_owned();
            if path.is_empty() {
                state.error = "Choose where to save the WAV file.".into();
                return;
            }
            fire(state, ctx, "Saving WAV", move || {
                let value = api.send("POST", &format!("/api/voice-studio/takes/{take}/export"), json!({"path": path}))?;
                Ok(Reply::Exported(value["path"].as_str().unwrap_or("").to_owned()))
            });
        }
        Act::PickExportTarget => {
            let state = &mut app.studio.voice;
            let export_dir = state.snapshot["export_dir"].as_str().unwrap_or("").to_owned();
            let take = if state.audio_take.is_empty() { state.take_id.clone() } else { state.audio_take.clone() };
            let mut dialog = rfd::FileDialog::new().add_filter("WAV audio", &["wav"]).set_file_name(format!("voice-{take}.wav"));
            if !export_dir.is_empty() {
                dialog = dialog.set_directory(export_dir);
            }
            let Some(path) = dialog.save_file() else { return };
            state.export_path = path.to_string_lossy().into_owned();
        }
        Act::PickExportDir => {
            let Some(folder) = rfd::FileDialog::new().pick_folder() else { return };
            let Some(api) = app.studio.api.clone() else { return };
            let state = &mut app.studio.voice;
            state.query_at = None;
            fire(state, ctx, "Setting output folder", move || {
                api.send("PUT", "/api/voice-studio/settings", json!({"export_dir": folder}))?;
                Ok(Reply::Notice("Output folder updated.".into()))
            });
        }
    }
}

fn generate_body(state: &State) -> Value {
    let mut voice = Map::new();
    if !state.builtin.is_empty() {
        voice.insert("mode".into(), json!("builtin"));
        voice.insert("builtin".into(), json!(state.builtin));
    } else if valid_slug(&state.library_selected) {
        voice.insert("mode".into(), json!("clone"));
        voice.insert("profile_id".into(), json!(state.library_selected));
    } else if let Some(path) = state.reference["path"].as_str().filter(|value| !value.is_empty()) {
        voice.insert("mode".into(), json!("clone"));
        voice.insert("reference_path".into(), json!(path));
        voice.insert("reference_text".into(), json!(state.reference_text.trim()));
    } else {
        voice.insert("mode".into(), json!("clone"));
    }
    json!({
        "engine": state.engine,
        "text": state.text,
        "language": state.language,
        "voice": voice,
        "params": Value::Object(state.params.clone()),
    })
}

/// Called when the workspace is left: the take's preview must not play under
/// the dubbing workspace. Generated takes and the draft stay.
pub(super) fn leave(app: &mut FilmcraftApp) {
    let playing = app.studio.voice.play_started.is_some();
    app.studio.voice.play_started = None;
    if playing || app.playback.tts_preview {
        app.stop();
    }
}

/// A WAV dropped on the workspace becomes the reference recording; anything
/// else is refused with the reason, never imported into a dubbing project.
pub(super) fn source_drop(app: &mut FilmcraftApp, ctx: &egui::Context, paths: &[String]) -> bool {
    if paths.len() != 1 {
        app.studio.voice.error = "Drop one WAV file to use as the reference recording.".into();
        return true;
    }
    let path = PathBuf::from(&paths[0]);
    if path.extension().and_then(|value| value.to_str()).is_none_or(|value| !value.eq_ignore_ascii_case("wav")) {
        app.studio.voice.error = "Voice Studio imports WAV reference audio. Drop a .wav file.".into();
        return true;
    }
    import_reference(app, ctx, path);
    true
}

/// The Home card and the header use this: open the workspace without creating a
/// dubbing page or touching the open project.
pub(super) fn open(app: &mut FilmcraftApp) {
    super::sequence::stop_audition(app);
    app.studio.strip_settings_at = None;
    app.studio.home = false;
    app.studio.voice_studio = true;
    app.studio.page = "Voice Studio";
    app.studio.overlay = None;
    app.ui.mode = crate::state::Mode::Edit;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spec(kind: &str, default: Value) -> Value {
        json!({"type": kind, "default": default, "label": "x"})
    }

    #[test]
    fn defaults_come_from_the_engine_schema() {
        let mut schema = Map::new();
        schema.insert("seed".into(), spec("integer", json!(123)));
        schema.insert("normalize".into(), spec("boolean", json!(true)));
        let values = defaults(&schema);
        assert_eq!(values["seed"], json!(123));
        assert_eq!(values["normalize"], json!(true));
    }

    #[test]
    fn the_body_prefers_a_saved_voice_then_the_workspace_reference() {
        let mut state = State::default();
        state.engine = "voxcpm2".into();
        state.text = "नमस्ते".into();
        let body = generate_body(&state);
        assert_eq!(body["text"], json!("नमस्ते"), "text must be sent exactly as typed");
        assert_eq!(body["voice"]["mode"], json!("clone"));
        assert!(body["voice"]["profile_id"].is_null());

        state.library_selected = "studio-abc".into();
        state.reference = json!({"path": "C:/refs/x.wav"});
        state.reference_text = "hello".into();
        let body = generate_body(&state);
        assert_eq!(body["voice"]["profile_id"], json!("studio-abc"));
        assert!(body["voice"]["reference_path"].is_null(), "a saved profile wins over the reference");

        state.library_selected.clear();
        state.builtin = "Hindi Female".into();
        let body = generate_body(&state);
        assert_eq!(body["voice"]["builtin"], json!("Hindi Female"));
        assert_eq!(body["voice"]["mode"], json!("builtin"));
    }

    #[test]
    fn the_language_follows_the_engine() {
        assert_eq!(language_for(&json!({"languages": ["zh", "hi", "en"]})), "hi");
        assert_eq!(language_for(&json!({"languages": ["auto"]})), "auto");
        assert_eq!(language_for(&json!({})), "hi");
    }

    #[test]
    fn time_labels_are_m_s() {
        assert_eq!(format_time(0.), "0:00.0");
        assert_eq!(format_time(65.4), "1:05.4");
    }
}
