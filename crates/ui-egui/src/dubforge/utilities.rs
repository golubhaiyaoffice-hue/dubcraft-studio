use super::{Api, FilmcraftApp, Pending, Studio, json, rows, val, valid_slug};
use serde_json::Value;
use std::time::{Duration, Instant};

#[derive(Default)]
pub(super) struct State {
    pub(super) project_filter: String,
    pub(super) voices: super::voices::State,
    catalog: Value,
    catalog_query: Option<Pending<Value>>,
    model_category: String,
    setup: Value,
    setup_query: Option<Pending<Value>>,
    setup_profile: String,
    recommendations: Value,
    recommendations_query: Option<Pending<Value>>,
    jobs_query: Option<Pending<Value>>,
    jobs_at: Option<Instant>,
    job_action: Option<Pending<Value>>,
    job_notice: String,
    setup_error: String,
    catalog_error: String,
}

impl State {
    pub(super) fn refresh_setup(&mut self, ctx: &egui::Context, api: Option<&Api>) {
        if self.setup_query.is_none()
            && let Some(api) = api.cloned()
        {
            self.setup_query = Some(Pending::spawn(ctx, move || api.get("/api/system/setup")));
        }
    }

    pub(super) fn poll(&mut self, ctx: &egui::Context, api: Option<&Api>, overlay: Option<&str>, jobs: &mut Value) {
        if let Some(result) = self.recommendations_query.as_ref().and_then(Pending::poll) {
            self.recommendations_query = None;
            match result {
                Ok(value) => self.recommendations = value,
                Err(error) => self.setup_error = error,
            }
        }
        if let Some(result) = self.setup_query.as_ref().and_then(Pending::poll) {
            self.setup_query = None;
            match result {
                Ok(value) => {
                    self.setup = value;
                    self.setup_error.clear();
                }
                Err(error) => self.setup_error = error,
            }
        }
        if let Some(result) = self.catalog_query.as_ref().and_then(Pending::poll) {
            self.catalog_query = None;
            match result {
                Ok(value) => {
                    self.catalog = value;
                    self.catalog_error.clear();
                }
                Err(error) => self.catalog_error = error,
            }
        }
        if let Some(result) = self.job_action.as_ref().and_then(Pending::poll) {
            self.job_action = None;
            self.job_notice = match result {
                Ok(value) if value["job_id"].is_string() => "Job started. Its status will update here.".into(),
                Ok(_) => "Request received. Waiting for the job to respond.".into(),
                Err(error) => error,
            };
            self.jobs_at = None;
        }
        if let Some(result) = self.jobs_query.as_ref().and_then(Pending::poll) {
            self.jobs_query = None;
            match result {
                Ok(value) => *jobs = value,
                Err(error) => self.job_notice = error,
            }
        }
        if overlay == Some("Jobs")
            && let Some(api) = api.cloned()
        {
            ctx.request_repaint_after(Duration::from_secs(1));
            if self.jobs_query.is_none() && self.jobs_at.is_none_or(|at| at.elapsed() >= Duration::from_secs(2)) {
                self.jobs_at = Some(Instant::now());
                self.jobs_query = Some(Pending::spawn(ctx, move || api.get("/api/jobs")));
            }
        }
    }
}

pub(super) fn refresh_models(studio: &mut Studio, ctx: &egui::Context) {
    if let Some(api) = studio.api.clone() {
        if studio.utilities.catalog_query.is_none() {
            let catalog_api = api.clone();
            studio.utilities.catalog_query = Some(Pending::spawn(ctx, move || catalog_api.get("/api/models")));
        }
        if studio.model_query.is_none() {
            studio.model_query = Some(Pending::spawn(ctx, move || api.get("/api/models/runtime")));
        }
    }
}

pub(super) fn model_catalog(app: &mut FilmcraftApp, ui: &mut egui::Ui) {
    let state = &mut app.studio.utilities;
    ui.separator();
    ui.strong("Model registry");
    if state.catalog_query.is_some() {
        ui.spinner();
    }
    if !state.catalog_error.is_empty() {
        ui.colored_label(ui.visuals().error_fg_color, &state.catalog_error);
    }
    let categories = [("", "All"), ("separation", "Separation"), ("asr", "Transcription"), ("tts", "Voice generation"), ("vision", "AI Visual")];
    ui.horizontal_wrapped(|ui| {
        for (id, label) in categories {
            let button = ui.selectable_value(&mut state.model_category, id.to_owned(), label);
            app.auto.add(&format!("studio.models.filter.{id}"), button.rect, label);
        }
    });
    for model in rows(&state.catalog["models"]) {
        if !state.model_category.is_empty() && state.model_category != val(model, "category") {
            continue;
        }
        let id = val(model, "id");
        let install = &model["installation"];
        let status = &model["state"];
        let title = format!("{} · {}", val(model, "display"), val(status, "status"));
        let row = egui::CollapsingHeader::new(&title).id_salt(("registry-model", id)).show(ui, |ui| {
            ui.monospace(id);
            if let Some(installed) = install["installed"].as_bool() {
                ui.label(if installed { "Installed" } else { "Model files not found" });
            }
            for (label, value) in [
                ("Capabilities", &model["capabilities"]),
                ("Languages", &model["languages"]),
                ("Devices", &model["hardware"]["device_types"]),
                ("Runtime", &model["runtime"]["adapter"]),
                ("License", &install["license"]),
                ("Source", &install["source"]),
                ("Location", &install["path"]),
                ("Compatibility", &model["evaluation"]["state"]),
                ("Requirements", &model["evaluation"]["blockers"]),
            ] {
                show_value(ui, label, value);
            }
            for message in [val(status, "reason"), val(status, "next_action"), val(&model["install"], "hint")] {
                if !message.is_empty() {
                    ui.weak(message);
                }
            }
        });
        app.auto.add(&format!("studio.models.catalog.{id}"), row.header_response.rect, &title);
    }
}

fn show_value(ui: &mut egui::Ui, label: &str, value: &Value) {
    let text = match value {
        Value::String(value) => value.clone(),
        Value::Array(values) => values.iter().filter_map(Value::as_str).collect::<Vec<_>>().join(", "),
        Value::Number(value) => value.to_string(),
        _ => return,
    };
    if !text.is_empty() {
        ui.label(format!("{label}: {text}"));
    }
}

/// The idle-unload policy in the words the Models panel shows.
pub(super) fn retention_label(seconds: u64) -> String {
    match seconds {
        0 => "Keep loaded".into(),
        1 => "Immediately after a job".into(),
        value if value % 60 == 0 => format!("After {} min", value / 60),
        value => format!("After {value} s"),
    }
}

/// One label for every lifecycle state, so the panel never shows raw adapter
/// words such as "batch-managed" without saying what they mean here.
pub(super) fn model_state(model: &Value, retention: u64, now: f64) -> String {
    match val(model, "state") {
        "unloaded" => "Unloaded".into(),
        "loading" => "Loading…".into(),
        "unloading" => "Unloading…".into(),
        "error" => "Failed".into(),
        "loaded" if model["active_jobs"].as_u64().unwrap_or(0) > 0 => "Processing".into(),
        "loaded" if retention == 0 => "Ready · stays loaded".into(),
        "loaded" if retention == 1 => "Idle · unloads after this job".into(),
        "loaded" => match model["last_used"].as_f64() {
            Some(used) if used > 0. => {
                let left = (retention as f64 - (now - used)).max(0.);
                format!("Idle · unloads in {}:{:02}", left as u64 / 60, left as u64 % 60)
            }
            _ => "Idle".into(),
        },
        "shared" => "Ready · shared server".into(),
        "batch-managed" => "Started per job · not kept".into(),
        "adapter-managed / not measured" => "Started per job · not measured".into(),
        "external runtime / not measured" => "External runtime · not measured".into(),
        "owned by another server" => "Ready · owned by another server".into(),
        "orphaned — previous session interrupted" => "Stopped · previous session ended".into(),
        other => other.into(),
    }
}

/// Retention applies to the models this app starts; shared servers are never
/// stopped, so the control says so rather than implying it owns them.
pub(super) fn runtime_settings(app: &mut FilmcraftApp, ui: &mut egui::Ui) {
    ui.strong("Runtime controls");
    let runtime = app.studio.data.models.clone();
    let saved = runtime["retention_seconds"].as_u64().unwrap_or(300);
    let mut choice = saved;
    let busy = app.studio.model_query.is_some();
    ui.horizontal_wrapped(|ui| {
        ui.label("Unload idle models");
        let combo = egui::ComboBox::from_id_salt("runtime-retention").selected_text(retention_label(saved)).show_ui(ui, |ui| {
            for seconds in [1u64, 60, 300, 600, 1800, 0] {
                let label = retention_label(seconds);
                let enabled = ui.selectable_value(&mut choice, seconds, &label);
                app.auto.add(&format!("studio.runtime.retention.{seconds}"), enabled.rect, &label);
            }
        });
        app.auto.add_response("studio.runtime.retention", &combo.response, "Unload idle models");
        if busy {
            ui.spinner();
        }
    });
    if choice != saved
        && !busy
        && let Some(api) = app.studio.api.clone()
    {
        app.studio.model_query = Some(Pending::spawn(ui.ctx(), move || {
            api.send("PUT", "/api/models/runtime/retention", json!({"seconds": choice}))?;
            api.get("/api/models/runtime")
        }));
    }
    ui.weak("Counted from the end of each job. Shared or externally managed servers are not stopped.");
}

pub(super) fn settings(app: &mut FilmcraftApp, ui: &mut egui::Ui) {
    let preferences = ui.button("DubCraft Studio Preferences…");
    app.auto.add("studio.settings.preferences", preferences.rect, "DubCraft Studio Preferences");
    if preferences.clicked() {
        app.studio.overlay = None;
        app.dialog = Some(crate::Dialog::Preferences);
    }
    ui.separator();
    ui.heading("Local setup");
    let state = &mut app.studio.utilities;
    let refresh = ui.add_enabled(state.setup_query.is_none(), egui::Button::new("Check dependencies"));
    app.auto.add("studio.settings.check", refresh.rect, "Check dependencies");
    if refresh.clicked() {
        state.refresh_setup(ui.ctx(), app.studio.api.as_ref());
    }
    if state.setup_query.is_some() {
        ui.spinner();
    }
    if !state.setup_error.is_empty() {
        ui.colored_label(ui.visuals().error_fg_color, &state.setup_error);
    }
    let report = &state.setup;
    if report.is_null() {
        return;
    }
    ui.strong(if report["ready"] == true { "Core dependencies available" } else { "Setup needs attention" });
    show_value(ui, "Data folder", &report["data_root"]);
    show_value(ui, "Voice library", &report["voice_library"]);
    if let Some(folder) = report["model_storage"].as_str() {
        app.session.model_storage = Some(std::path::PathBuf::from(folder));
    }
    show_value(ui, "Model folder", &report["model_storage"]);
    let recognized = rows(&report["recognized_models"]).iter().filter_map(Value::as_str).collect::<Vec<_>>();
    if !recognized.is_empty() {
        ui.label(format!("Recognized in this folder · {}", recognized.join(", ")));
    }
    ui.weak("Models lists remaining runtime requirements. Explicit model paths keep their configured locations.");
    if report["checks"]["ffmpeg"] == false || report["checks"]["ffprobe"] == false {
        ui.weak("Put FFmpeg and FFprobe on PATH or configure FORGE_FFMPEG and FORGE_FFPROBE before relaunching.");
    }
    if report["checks"]["python_packages"] == false {
        ui.weak("Use the bundled backend runtime, or install the backend requirements in Python 3.11 or newer.");
    }
    ui.horizontal(|ui| {
        for (label, reset) in [("Choose model folder…", false), ("Use default", true)] {
            let button = ui.add_enabled(state.setup_query.is_none(), egui::Button::new(label));
            app.auto.add(&format!("studio.settings.model-folder.{reset}"), button.rect, label);
            if button.clicked()
                && let Some(api) = app.studio.api.clone()
            {
                let directory = if reset {
                    None
                } else {
                    let Some(folder) = rfd::FileDialog::new().pick_folder() else { continue };
                    Some(folder)
                };
                state.setup_query = Some(Pending::spawn(ui.ctx(), move || {
                    api.send("PUT", "/api/system/model-storage", json!({"directory": directory}))?;
                    api.get("/api/system/setup")
                }));
            }
        }
    });
    let hw = &report["hardware"];
    show_value(ui, "OS", &hw["os"]["name"]);
    show_value(ui, "OS release", &hw["os"]["release"]);
    show_value(ui, "CPU", &hw["cpu"]["model"]);
    show_value(ui, "Architecture", &hw["cpu"]["architecture"]);
    show_value(ui, "Logical cores", &hw["cpu"]["logical_cores"]);
    if let Some(ram) = hw["memory"]["total_bytes"].as_u64() {
        ui.label(format!("RAM: {:.1} GiB", ram as f64 / 1_073_741_824.));
    } else {
        ui.weak("RAM: Unavailable");
    }
    for gpu in rows(&hw["gpu"]) {
        ui.label([val(gpu, "vendor"), val(gpu, "name")].join(" ").trim());
        if let Some(vram) = gpu["memory_total_mb"].as_u64() {
            let prefix = if gpu["source"] == "win32_VideoController" { "≥ " } else { "" };
            ui.weak(format!("VRAM: {prefix}{:.1} GiB", vram as f64 / 1024.));
        } else {
            ui.weak("VRAM: Unavailable");
        }
        show_value(ui, "Driver", &gpu["driver"]);
    }
    for (key, label) in [("ffmpeg", "FFmpeg"), ("ffprobe", "FFprobe"), ("python_packages", "Python packages"), ("data_root_writable", "Writable data folder")] {
        ui.label(format!("{label}: {}", if report["checks"][key] == true { "Available" } else { "Missing or unavailable" }));
    }
    if let Some(free) = hw["disk"]["free_bytes"].as_u64() {
        ui.label(format!("Available disk space: {:.1} GiB", free as f64 / 1_073_741_824.));
    }
    ui.separator();
    ui.strong("Model recommendations");
    if state.setup_profile.is_empty() {
        state.setup_profile = "balanced".into();
    }
    egui::ComboBox::from_id_salt("setup-model-profile").selected_text(&state.setup_profile).show_ui(ui, |ui| {
        for profile in rows(&report["profiles"]) {
            let id = val(profile, "id");
            let label = profile["label"].as_str().filter(|v| !v.is_empty()).unwrap_or(id);
            ui.selectable_value(&mut state.setup_profile, id.to_owned(), label);
        }
    });
    let suggest = ui.add_enabled(state.recommendations_query.is_none(), egui::Button::new("Check compatible models"));
    app.auto.add("studio.settings.recommend", suggest.rect, "Check compatible models");
    if suggest.clicked()
        && let Some(api) = app.studio.api.clone()
    {
        let body = json!({"profile": state.setup_profile});
        state.recommendations_query = Some(Pending::spawn(ui.ctx(), move || api.send("POST", "/api/system/setup/preview", body)));
    }
    if state.recommendations_query.is_some() {
        ui.spinner();
    }
    if state.recommendations["profile"] == state.setup_profile {
        for (id, title) in [
            ("separation", "Separation"),
            ("transcription_single", "Single-speaker ASR"),
            ("transcription_multi", "Multi-speaker ASR"),
            ("tts", "Text to speech"),
            ("vision", "AI Visual"),
        ] {
            let choice = state.recommendations["recommendations"][id]["recommended"].as_str().unwrap_or("No available recommendation");
            ui.label(format!("{title}: {choice}"));
        }
    }
}

fn supports_stop(tool: &str) -> bool {
    matches!(tool, "stage.separation" | "stage.transcribe_review" | "tts.generate" | "tts.regenerate")
}

pub(super) fn jobs(app: &mut FilmcraftApp, ui: &mut egui::Ui) {
    let mut open_project = None;
    let state = &mut app.studio.utilities;
    if !state.job_notice.is_empty() {
        ui.label(&state.job_notice);
    }
    if state.job_action.is_some() {
        ui.spinner();
    }
    let jobs = rows(&app.studio.data.jobs["jobs"]);
    if jobs.is_empty() {
        ui.weak("No recent jobs");
    }
    for job in jobs.iter().rev() {
        let slug = val(job, "slug");
        let tool = val(job, "tool");
        let status = val(job, "status");
        let id = val(job, "job_id");
        ui.push_id(id, |ui| {
            ui.strong(match tool {
                "stage.separation" => "Audio separation",
                "stage.transcribe_review" => "Transcription",
                "stage.ai_visual" => "Visual analysis",
                "stage.prepare_input" => "Prepare media",
                "tts.generate" => "Speech generation",
                "tts.regenerate" => "Regenerate dialogue",
                _ => tool,
            });
            let elapsed = job["elapsed_seconds"].as_u64().map(|seconds| format!(" · {seconds}s")).unwrap_or_default();
            ui.label(format!("{slug} · {status}{elapsed}"));
            show_value(ui, "Model", &job["model"]);
            show_value(ui, "Dialogue", &job["line_id"]);
            let error = &job["error"];
            if !error.is_null() {
                ui.colored_label(ui.visuals().error_fg_color, val(error, "reason"));
                if let Some(hint) = error["next_action"].as_str() {
                    ui.weak(hint);
                }
            }
            if status == "running" && slug == app.studio.slug {
                let progress = &app.studio.data.project["state"]["progress"];
                match (progress["done"].as_f64(), progress["total"].as_f64()) {
                    (Some(done), Some(total)) if total > 0. => {
                        ui.add(egui::ProgressBar::new((done / total).clamp(0., 1.) as f32).show_percentage());
                    }
                    _ => {
                        ui.spinner();
                    }
                }
            }
            if status == "running"
                && supports_stop(tool)
                && valid_slug(slug)
                && let Some(api) = app.studio.api.clone()
            {
                ui.horizontal(|ui| {
                    for (label, action) in [("Cancel", "cancel"), ("Pause", "pause")] {
                        if action == "pause" && !tool.starts_with("tts.") {
                            continue;
                        }
                        let button = ui.add_enabled(state.job_action.is_none(), egui::Button::new(label));
                        app.auto.add(&format!("studio.jobs.{id}.{action}"), button.rect, label);
                        if button.clicked() {
                            let route = format!("/api/projects/{slug}/jobs/control");
                            let body = json!({"action": action, "job_id": id});
                            let api = api.clone();
                            state.job_action = Some(Pending::spawn(ui.ctx(), move || api.send("POST", &route, body)));
                        }
                    }
                });
            }
            let can_restart = matches!(status, "interrupted" | "paused" | "cancelled") || status == "failed" && error["retryable"] == true;
            if can_restart && valid_slug(slug) {
                if tool == "tts.generate"
                    && let Some(api) = app.studio.api.clone()
                {
                    let button = ui.add_enabled(state.job_action.is_none(), egui::Button::new("Resume missing audio"));
                    app.auto.add(&format!("studio.jobs.{id}.resume"), button.rect, "Resume missing audio");
                    if button.clicked() {
                        let path = format!("/api/projects/{slug}/tts/generate");
                        let body = json!({"line_id": job["line_id"]});
                        state.job_action = Some(Pending::spawn(ui.ctx(), move || api.send("POST", &path, body)));
                    }
                } else if ui.button("Open project to retry").clicked() {
                    open_project = Some(slug.to_owned());
                }
            }
            ui.separator();
        });
    }
    if let Some(slug) = open_project {
        super::open_project(app, ui.ctx(), slug);
    }
}
