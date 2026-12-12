//! Native Model Manager: overview, installable models, installed models, queue,
//! runtime, cloud providers and advanced diagnostics. Every control maps to a
//! real backend route; nothing here claims a model is ready without a record.
use super::{Api, FilmcraftApp, Pending, json, rows, val};
use egui::Ui;
use serde_json::Value;
use std::collections::HashMap;
use std::time::{Duration, Instant};

#[derive(Default)]
pub(super) struct State {
    tab: String,
    status: Value,
    status_query: Option<Pending<Value>>,
    status_at: Option<Instant>,
    action: Option<Pending<Value>>,
    notice: String,
    error: String,
    catalog: Value,
    catalog_query: Option<Pending<Value>>,
    setup: Value,
    setup_query: Option<Pending<Value>>,
    licenses: HashMap<String, bool>,
    confirm_uninstall: String,
    wizard_open: bool,
    wizard_step: u8,
}

impl State {
    pub(super) fn start_wizard(&mut self) {
        self.wizard_open = true;
        self.wizard_step = 0;
    }
}

fn bytes(value: &Value) -> Option<u64> {
    value.as_u64()
}

fn count(value: &Value, key: &str) -> u64 {
    value[key].as_u64().unwrap_or(0)
}

fn gib(value: Option<u64>) -> String {
    match value {
        Some(value) if value > 0 => format!("{:.1} GiB", value as f64 / 1_073_741_824.),
        _ => "size unknown".into(),
    }
}

fn status_label(value: &str) -> &str {
    match value {
        "not-installed" => "Not installed",
        "installed-untested" => "Installed · not tested",
        "runtime-required" => "Runtime required",
        "needs-repair" => "Needs repair",
        "detected" => "Files detected · not registered",
        "ready" => "Ready",
        "not-integrated" => "Catalog only",
        "import-only" => "Import only",
        other => other,
    }
}

fn poll(app: &mut FilmcraftApp, ui: &mut Ui) {
    let ctx = ui.ctx().clone();
    let api = app.studio.api.clone();
    let state = &mut app.studio.manager;
    if let Some(result) = state.status_query.as_ref().and_then(Pending::poll) {
        state.status_query = None;
        match result {
            Ok(value) => {
                state.status = value;
                state.error.clear();
            }
            Err(error) => state.error = error,
        }
    }
    if let Some(result) = state.catalog_query.as_ref().and_then(Pending::poll) {
        state.catalog_query = None;
        match result {
            Ok(value) => state.catalog = value,
            Err(error) => state.error = error,
        }
    }
    if let Some(result) = state.setup_query.as_ref().and_then(Pending::poll) {
        state.setup_query = None;
        match result {
            Ok(value) => state.setup = value,
            Err(error) => state.error = error,
        }
    }
    if let Some(result) = state.action.as_ref().and_then(Pending::poll) {
        state.action = None;
        match result {
            Ok(_) => {
                state.notice = "Request accepted. The list refreshes automatically.".into();
                state.status_at = None;
                state.setup = Value::Null;
            }
            Err(error) => state.error = error,
        }
    }
    if state.catalog.is_null() && state.catalog_query.is_none()
        && let Some(api) = api.clone()
    {
        state.catalog_query = Some(Pending::spawn(&ctx, move || api.get("/api/models")));
    }
    if state.setup.is_null() && state.setup_query.is_none()
        && let Some(api) = api.clone()
    {
        state.setup_query = Some(Pending::spawn(&ctx, move || api.get("/api/system/setup")));
    }
    if let Some(api) = api {
        let due = state.status_at.is_none_or(|at| at.elapsed() >= Duration::from_secs(2));
        if due && state.status_query.is_none() {
            state.status_at = Some(Instant::now());
            state.status_query = Some(Pending::spawn(&ctx, move || api.get("/api/models/install/status")));
        }
        ctx.request_repaint_after(Duration::from_secs(1));
    }
}

fn send(state: &mut State, ctx: &egui::Context, api: Option<&Api>, method: &'static str,
        route: String, body: Value, notice: &str) {
    if let Some(api) = api.cloned() {
        state.action = Some(Pending::spawn(ctx, move || api.send(method, &route, body)));
        state.notice = notice.into();
        state.error.clear();
    }
}

pub(super) fn draw(app: &mut FilmcraftApp, ui: &mut Ui) {
    poll(app, ui);
    let busy = app.studio.manager.action.is_some();

    ui.horizontal(|ui| {
        ui.heading("Model Manager");
        if app.studio.api.is_none() {
            ui.colored_label(ui.visuals().error_fg_color, "Processing service offline");
        }
        if busy {
            ui.spinner();
        }
        if ui.add_enabled(!busy && app.studio.api.is_some(), egui::Button::new("Refresh")).clicked() {
            let state = &mut app.studio.manager;
            state.status_at = None;
            state.catalog = Value::Null;
            state.setup = Value::Null;
        }
    });
    {
        let state = &app.studio.manager;
        if let Some(storage) = state.status["storage"].as_str() {
            ui.weak(format!("Model folder · {storage}"));
        }
        if !state.notice.is_empty() {
            ui.label(&state.notice);
        }
        if !state.error.is_empty() {
            ui.colored_label(ui.visuals().error_fg_color, &state.error);
        }
    }
    ui.separator();

    let tabs = [
        ("overview", "Overview"), ("available", "Available"), ("installed", "Installed"),
        ("queue", "Queue"), ("runtime", "Runtime"), ("cloud", "Cloud"), ("advanced", "Advanced"),
    ];
    {
        let state = &mut app.studio.manager;
        if state.tab.is_empty() {
            state.tab = "overview".into();
        }
        ui.horizontal_wrapped(|ui| {
            for (id, label) in tabs {
                let button = ui.selectable_value(&mut state.tab, id.to_owned(), label);
                app.auto.add(&format!("studio.manager.tab.{id}"), button.rect, label);
            }
        });
    }
    if app.studio.manager.wizard_open {
        wizard(app, ui);
    }
    let tab = app.studio.manager.tab.clone();
    ui.separator();
    match tab.as_str() {
        "available" => available(app, ui),
        "installed" => installed(app, ui),
        "queue" => queue(app, ui),
        "runtime" => runtime(app, ui),
        "cloud" => super::cloud_ui::registry(app, ui),
        "advanced" => advanced(app, ui),
        _ => overview(app, ui),
    }
}

fn overview(app: &mut FilmcraftApp, ui: &mut Ui) {
    let state = &app.studio.manager;
    let counts = &state.status["counts"];
    ui.horizontal_wrapped(|ui| {
        for (key, label) in [
            ("ready", "Ready"), ("installed-untested", "Installed · untested"),
            ("detected", "Detected"), ("runtime-required", "Runtime required"),
            ("needs-repair", "Needs repair"), ("not-installed", "Not installed"),
            ("import-only", "Import only"), ("not-integrated", "Catalog only"),
        ] {
            ui.label(format!("{label}: {}", count(counts, key)));
        }
    });
    if let Some(job) = state.status["active"].as_object() {
        ui.separator();
        ui.strong("Active install");
        ui.label(format!("{} · {} · {}", val(&Value::Object(job.clone()), "display"),
                         val(&Value::Object(job.clone()), "stage"),
                         val(&Value::Object(job.clone()), "message")));
        let percent = job.get("percent").and_then(Value::as_f64).unwrap_or(0.);
        ui.add(egui::ProgressBar::new((percent / 100.).clamp(0., 1.) as f32).show_percentage());
    }
    ui.separator();
    ui.strong("Core installation");
    let setup = &state.setup;
    if setup.is_null() {
        ui.spinner();
    } else {
        for (key, label) in [
            ("python", "Private Python"), ("ffmpeg", "FFmpeg"), ("ffprobe", "FFprobe"),
            ("vcruntime", "Visual C++ runtime"), ("data_root_writable", "Writable data folder"),
        ] {
            let ok = setup["checks"][key] == true;
            ui.label(format!("{label}: {}", if ok { "Available" } else { "Missing" }));
        }
        if let Some(gpu) = rows(&setup["hardware"]["gpu"]).first() {
            ui.label(format!("GPU · {} {} · {}",
                             val(gpu, "vendor").to_uppercase(), val(gpu, "name"),
                             gpu["memory_total_mb"].as_u64()
                                 .map(|mb| format!("{:.1} GiB", mb as f64 / 1024.))
                                 .unwrap_or_else(|| "VRAM unknown".into())));
        }
        if setup["first_run"] == true {
            ui.weak("First-run setup has not been completed. The Welcome screens open on launch.");
        }
    }
    ui.separator();
    ui.weak("Model weights are never bundled and are downloaded only when you choose a model. A model is Ready only after it is installed and its runtime test is recorded.");
}

fn available(app: &mut FilmcraftApp, ui: &mut Ui) {
    let ctx = ui.ctx().clone();
    let api = app.studio.api.clone();
    let state = &mut app.studio.manager;
    let busy = state.action.is_some();
    let models: Vec<Value> = rows(&state.status["models"]).to_vec();
    let mut shown = 0;
    for model in models {
        let install_status = val(&model, "install_status");
        if !matches!(install_status, "not-installed" | "needs-repair" | "detected") {
            continue;
        }
        let status = val(&model, "status");
        if !matches!(status, "installable" | "import-only") {
            continue;
        }
        shown += 1;
        let id = val(&model, "id").to_owned();
        ui.push_id(("available", &id), |ui| {
            ui.horizontal(|ui| {
                ui.strong(val(&model, "display"));
                ui.weak(status_label(&install_status));
            });
            ui.weak(format!("{} · {} · runtime {}",
                            gib(bytes(&model["download_bytes"])),
                            model["vram_mb"].as_u64().map(|mb| format!("{mb} MB VRAM"))
                                .unwrap_or_else(|| "VRAM requirement unknown".into()),
                            val(&model["runtime"], "kind")));
            if let Some(reason) = model["reason"].as_str() {
                ui.weak(reason);
            }
            let license = if model["license_acceptance"] == true {
                let accepted = state.licenses.entry(id.clone()).or_insert(false);
                let changed = ui.checkbox(accepted, format!("I accept the {} licence", val(&model, "license")));
                app.auto.add(&format!("studio.manager.license.{id}"), changed.rect, "Accept licence");
                *accepted
            } else {
                true
            };
            ui.label(format!("Licence · {}", val(&model, "license")));
            ui.horizontal(|ui| {
                if status == "installable" {
                    let button = ui.add_enabled(!busy && license && app.studio.api.is_some(),
                                                egui::Button::new(if install_status == "needs-repair" {
                                                    "Repair / reinstall"
                                                } else { "Install" }));
                    app.auto.add(&format!("studio.manager.install.{id}"), button.rect, "Install model");
                    if button.clicked() {
                        send(state, &ctx, api.as_ref(), "POST",
                             format!("/api/models/{id}/install"),
                             json!({"license_accepted": license}), "Install started.");
                    }
                }
                let import = ui.add_enabled(!busy && license && app.studio.api.is_some(),
                                            egui::Button::new("Import existing…"));
                app.auto.add(&format!("studio.manager.import.{id}"), import.rect, "Import existing model");
                if import.clicked()
                    && let Some(folder) = rfd::FileDialog::new().pick_folder()
                {
                    let source = folder.to_string_lossy().to_string();
                    send(state, &ctx, api.as_ref(), "POST",
                         format!("/api/models/{id}/import"),
                         json!({"path": source, "license_accepted": license}), "Import started.");
                }
            });
            ui.separator();
        });
    }
    if shown == 0 {
        ui.weak("No installable models are waiting. Installed models are under Installed.");
    }
}

fn installed(app: &mut FilmcraftApp, ui: &mut Ui) {
    let ctx = ui.ctx().clone();
    let api = app.studio.api.clone();
    let state = &mut app.studio.manager;
    let busy = state.action.is_some();
    let models: Vec<Value> = rows(&state.status["models"]).to_vec();
    let mut shown = 0;
    for model in models {
        let install_status = val(&model, "install_status");
        if !matches!(install_status, "ready" | "installed-untested" | "runtime-required" | "needs-repair") {
            continue;
        }
        shown += 1;
        let id = val(&model, "id").to_owned();
        ui.push_id(("installed", &id), |ui| {
            ui.horizontal(|ui| {
                ui.strong(val(&model, "display"));
                ui.weak(status_label(&install_status));
                if model["owned"] == true {
                    ui.weak("app-managed");
                }
            });
            if let Some(reason) = model["reason"].as_str() {
                ui.weak(reason);
            }
            ui.horizontal(|ui| {
                let test = ui.add_enabled(!busy && app.studio.api.is_some(),
                                          egui::Button::new("Verify files & runtime"));
                app.auto.add(&format!("studio.manager.test.{id}"), test.rect, "Test model");
                if test.clicked() {
                    send(state, &ctx, api.as_ref(), "POST", format!("/api/models/{id}/test"),
                         json!({}), "Testing the model files and runtime…");
                }
                let verify = ui.add_enabled(!busy && app.studio.api.is_some(),
                                            egui::Button::new("Deep verify"));
                app.auto.add(&format!("studio.manager.verify.{id}"), verify.rect, "Verify files");
                if verify.clicked() {
                    send(state, &ctx, api.as_ref(), "POST", format!("/api/models/{id}/verify"),
                         json!({}), "Verifying SHA-256 for every installed file…");
                }
                if model["owned"] == true {
                    if state.confirm_uninstall == id {
                        if ui.add_enabled(!busy, egui::Button::new("Confirm removal")).clicked() {
                            send(state, &ctx, api.as_ref(), "DELETE",
                                 format!("/api/models/{id}/install"), json!({}), "Removing…");
                            state.confirm_uninstall.clear();
                        }
                        if ui.button("Keep").clicked() {
                            state.confirm_uninstall.clear();
                        }
                    } else {
                        let remove = ui.add_enabled(!busy, egui::Button::new("Uninstall…"));
                        app.auto.add(&format!("studio.manager.uninstall.{id}"), remove.rect, "Uninstall model");
                        if remove.clicked() {
                            state.confirm_uninstall = id.clone();
                        }
                    }
                }
            });
            if install_status == "installed-untested" {
                ui.weak("Files were verified. No inference test has passed, so this model is not marked Ready.");
            }
            if install_status == "runtime-required" {
                ui.weak("The model files are installed, but the provider runtime still has to be supplied. See Runtime and the model's install notes.");
            }
            ui.separator();
        });
    }
    if shown == 0 {
        ui.weak("No model is installed yet. Choose one under Available.");
    }
}

fn queue(app: &mut FilmcraftApp, ui: &mut Ui) {
    let ctx = ui.ctx().clone();
    let api = app.studio.api.clone();
    let state = &mut app.studio.manager;
    let busy = state.action.is_some();
    let jobs: Vec<Value> = rows(&state.status["jobs"]).to_vec();
    if jobs.is_empty() {
        ui.weak("The install queue is empty.");
        return;
    }
    for job in jobs {
        let id = val(&job, "id").to_owned();
        ui.push_id(("install-job", &id), |ui| {
            ui.horizontal(|ui| {
                ui.strong(val(&job, "display"));
                ui.weak(format!("{} · {}", val(&job, "kind"), val(&job, "status")));
            });
            ui.label(val(&job, "message"));
            let percent = job["percent"].as_f64().unwrap_or(0.);
            ui.add(egui::ProgressBar::new((percent / 100.).clamp(0., 1.) as f32).show_percentage());
            let mut facts = Vec::new();
            if let Some(total) = job["total_bytes"].as_u64() {
                facts.push(format!("{} of {}", gib(job["bytes"].as_u64()), gib(Some(total))));
            }
            if let Some(speed) = job["speed_bps"].as_f64().filter(|speed| *speed > 0.) {
                facts.push(format!("{:.1} MiB/s", speed / 1_048_576.));
            }
            if let Some(eta) = job["eta_s"].as_u64() {
                facts.push(format!("{}:{:02} left", eta / 60, eta % 60));
            }
            if !facts.is_empty() {
                ui.weak(facts.join(" · "));
            }
            if let Some(error) = job["error"].as_object() {
                let value = Value::Object(error.clone());
                ui.colored_label(ui.visuals().error_fg_color, val(&value, "reason"));
                if let Some(next) = value["next_action"].as_str().filter(|value| !value.is_empty()) {
                    ui.weak(next);
                }
            }
            let status = val(&job, "status");
            ui.horizontal(|ui| {
                for (action, label) in [("pause", "Pause"), ("resume", "Resume"),
                                        ("cancel", "Cancel"), ("retry", "Retry")] {
                    let enabled = !busy && app.studio.api.is_some()
                        && match action {
                            "pause" => matches!(status, "queued" | "running"),
                            "resume" => status == "paused",
                            "cancel" => matches!(status, "queued" | "running" | "paused"),
                            "retry" => matches!(status, "failed" | "cancelled" | "interrupted"),
                            _ => false,
                        };
                    let button = ui.add_enabled(enabled, egui::Button::new(label).small());
                    app.auto.add(&format!("studio.manager.job.{id}.{action}"), button.rect, label);
                    if button.clicked() {
                        send(state, &ctx, api.as_ref(), "POST",
                             format!("/api/models/install/jobs/{id}/{action}"), json!({}),
                             &format!("{label} requested."));
                    }
                }
            });
            ui.separator();
        });
    }
}

fn runtime(app: &mut FilmcraftApp, ui: &mut Ui) {
    let state = &app.studio.manager;
    ui.strong("Provider runtimes");
    let models: Vec<Value> = rows(&state.status["models"]).to_vec();
    for model in models {
        let kind = val(&model["runtime"], "kind");
        if kind.is_empty() || kind == "none" {
            continue;
        }
        let name = val(&model["runtime"], "name");
        ui.label(format!("{} · {} {}{}", val(&model, "display"), kind,
                         if name.is_empty() { "" } else { "· " }, name));
    }
    ui.separator();
    super::utilities::runtime_settings(app, ui);
    ui.separator();
    ui.weak("Each provider gets its own isolated environment under the data folder. Nothing is installed into the system Python.");
}

fn advanced(app: &mut FilmcraftApp, ui: &mut Ui) {
    let state = &app.studio.manager;
    if let Some(manifest) = state.status.get("manifest") {
        ui.label(format!("Manifest schema {} · {} models", val(manifest, "schema"), val(manifest, "count")));
        if let Some(path) = manifest["path"].as_str() {
            ui.monospace(path);
        }
    }
    if let Some(storage) = state.status["storage"].as_str() {
        ui.monospace(storage);
    }
    ui.separator();
    let diagnostics = egui::CollapsingHeader::new("Separation model diagnostics").show(ui, |ui| {
        super::prepare::request_model_catalog(&mut app.studio, ui.ctx());
        let catalog = &app.studio.separation_models;
        if let Some(error) = catalog["error"].as_str() {
            ui.label(error);
        } else if catalog.is_null() {
            ui.spinner();
        } else if rows(&catalog["skipped"]).is_empty() {
            ui.weak("All discovered separation models are supported.");
        } else {
            for model in rows(&catalog["skipped"]) {
                ui.label(format!("{} — {}", val(model, "filename"), val(model, "reason")));
            }
        }
    });
    app.auto.add_response("studio.models.separation_diagnostics",
                          &diagnostics.header_response, "Separation model diagnostics");
    egui::CollapsingHeader::new("Declarative catalog").show(ui, |ui| {
        super::utilities::model_catalog(app, ui);
    });
}

fn wizard(app: &mut FilmcraftApp, ui: &mut Ui) {
    let ctx = ui.ctx().clone();
    let api = app.studio.api.clone();
    let mut open = true;
    let mut close = false;
    egui::Window::new("DubCraft Studio Setup")
        .id(egui::Id::unique("dubcraft-first-run"))
        .collapsible(false)
        .resizable(false)
        .default_width(520.)
        .anchor(egui::Align2::CENTER_CENTER, egui::Vec2::ZERO)
        .open(&mut open)
        .show(&ctx, |ui| {
            let state = &mut app.studio.manager;
            if state.setup["first_run"] == false && state.wizard_step == 0 && state.setup.is_object() {
                close = true;
            }
            let step = state.wizard_step;
            let labels = ["Welcome", "System", "Storage", "Models", "Ready"];
            ui.horizontal_wrapped(|ui| {
                for (index, label) in labels.iter().enumerate() {
                    let text = if index as u8 == step {
                        egui::RichText::new(*label).strong()
                    } else {
                        egui::RichText::new(*label).weak()
                    };
                    ui.label(text);
                    if index + 1 < labels.len() {
                        ui.weak("›");
                    }
                }
            });
            ui.separator();
            match step {
                0 => {
                    ui.heading("Welcome to DubCraft Studio");
                    ui.label("This wizard checks the machine, chooses where models live and opens the Model Manager. Nothing is downloaded until you choose a model.");
                    ui.weak("This experimental build still requires Python 3.11+ and FFmpeg on the PC. See INSTALL.md; it is not a clean-PC installer yet.");
                }
                1 => {
                    ui.heading("System check");
                    let setup = &state.setup;
                    if setup.is_null() {
                        ui.spinner();
                    } else {
                        for (key, label, optional) in [
                            ("python", "Private Python", false),
                            ("ffmpeg", "FFmpeg", false), ("ffprobe", "FFprobe", false),
                            ("vcruntime", "Visual C++ runtime", false),
                            ("data_root_writable", "Writable data folder", false),
                            ("python_packages", "Backend packages", false),
                        ] {
                            let ok = setup["checks"][key] == true;
                            ui.label(format!("{label}: {}", if ok { "Available" } else if optional { "Optional" } else { "Missing" }));
                        }
                        for gpu in rows(&setup["hardware"]["gpu"]) {
                            ui.label(format!("GPU · {} {}", val(gpu, "vendor").to_uppercase(), val(gpu, "name")));
                        }
                        if setup["ready"] != true {
                            ui.weak("A missing core dependency blocks model installation. The packaged build carries Python and FFmpeg; source checkouts must provide them.");
                        }
                    }
                }
                2 => {
                    ui.heading("Model storage");
                    if let Some(storage) = state.status["storage"].as_str() {
                        ui.monospace(storage);
                    }
                    ui.label("Models are large. Choose a drive with free space for the models you intend to use.");
                    if ui.add_enabled(state.action.is_none(), egui::Button::new("Choose folder…")).clicked()
                        && let Some(folder) = rfd::FileDialog::new().pick_folder()
                    {
                        let directory = folder.to_string_lossy().to_string();
                        send(state, &ctx, api.as_ref(), "PUT", "/api/system/model-storage".into(),
                             json!({"directory": directory}), "Model folder updated.");
                    }
                    if let Some(free) = state.setup["hardware"]["disk"]["free_bytes"].as_u64() {
                        ui.weak(format!("Free space: {:.1} GiB", free as f64 / 1_073_741_824.));
                    }
                }
                3 => {
                    ui.heading("Choose models");
                    ui.label("The Model Manager lists every supported model with its size, licence and runtime. Open Available to install one, or Import existing to reuse files you already have.");
                    ui.weak("No model is downloaded automatically, and no model is marked Ready until it is installed and tested.");
                }
                _ => {
                    ui.heading("You are ready");
                    ui.label("The Model Manager stays under Models. Prepare → Casting → AI Visual → Script & Dub → Edit work as soon as their models are installed and tested.");
                }
            }
            ui.separator();
            ui.horizontal(|ui| {
                if step > 0 && ui.button("Back").clicked() {
                    state.wizard_step -= 1;
                }
                let next = match step {
                    0 => "Continue",
                    1 => "Continue",
                    2 => "Continue",
                    3 => "Open Model Manager",
                    _ => "Finish",
                };
                let enabled = state.action.is_none() || step >= 4;
                if ui.add_enabled(enabled, egui::Button::new(next)).clicked() {
                    match step {
                        3 => {
                            state.tab = "available".into();
                            state.wizard_step += 1;
                        }
                        4 => {
                            send(state, &ctx, api.as_ref(), "POST", "/api/system/setup/complete".into(),
                                 json!({"completed": true}), "Setup completed.");
                            close = true;
                        }
                        _ => state.wizard_step += 1,
                    }
                }
                if ui.button("Close").clicked() {
                    close = true;
                }
            });
        });
    let state = &mut app.studio.manager;
    if close || !open {
        state.wizard_open = false;
    }
}
