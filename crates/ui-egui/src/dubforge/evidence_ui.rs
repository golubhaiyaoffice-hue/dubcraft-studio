use std::time::{Duration, Instant};

use super::{FilmcraftApp, Pending, Ui, Value, button, conflicting_job, json, query_exchange, rows, val};
use egui::{Align, Button, DragValue, Frame, Layout, vec2};

#[derive(Default)]
pub(super) struct Evidence {
    route: String,
    interval: Option<f64>,
    status: Value,
    pending: Option<Pending<Value>>,
    refresh: Option<Instant>,
    save_after: Option<Instant>,
    starting: bool,
    job: String,
    error: String,
}

impl Evidence {
    fn poll(&mut self) {
        let Some(result) = self.pending.as_ref().and_then(Pending::poll) else {
            return;
        };
        self.pending = None;
        self.starting = false;
        self.refresh = Some(Instant::now() + Duration::from_secs(2));
        match result {
            Ok(reply) => {
                self.error.clear();
                if let Some(id) = reply["job_id"].as_str() {
                    self.job = id.to_owned();
                } else {
                    if let Some(job) = reply.get("job")
                        && !matches!(val(job, "status"), "" | "queued" | "running")
                    {
                        self.job.clear();
                        self.error = val(&job["error"], "reason").to_owned();
                    }
                    self.status = reply["status"].clone();
                    if self.interval.is_none() {
                        self.interval = self.status["settings"]["frame_interval_s"].as_f64();
                    }
                }
            }
            Err(error) => self.error = error,
        }
    }

    fn refresh(&mut self, app: &FilmcraftApp, ui: &Ui, settings: Option<Value>, rebuild: bool) {
        let Some(api) = app.studio.api.clone() else {
            return;
        };
        let route = self.route.clone();
        let job_id = self.job.clone();
        self.starting = rebuild;
        self.pending = Some(Pending::spawn(ui.ctx(), move || {
            if let Some(settings) = settings {
                if rebuild {
                    return api.send("POST", &format!("{route}?rebuild=true"), settings);
                }
                return Ok(json!({"status": api.send("POST", &route, settings)?}));
            }
            // Check the job first so its completion and the published status
            // come from the same or a later backend state.
            let job = if job_id.is_empty() {
                Value::Null
            } else {
                rows(&api.get("/api/jobs")?["jobs"]).iter().find(|entry| entry["job_id"] == job_id).cloned().unwrap_or_default()
            };
            Ok(json!({"status": api.get(&route)?, "job": job}))
        }));
    }
}

pub(super) fn show(app: &mut FilmcraftApp, ui: &mut Ui, explanation: bool, can_copy: bool, prompt: &str, custom: &str) {
    let mode = if explanation { "explanation" } else { "dubbing" };
    let route = format!("/api/projects/{}/script/evidence/{mode}", app.studio.slug);
    let mut evidence = std::mem::take(&mut app.studio.exchange.evidence);
    if route != evidence.route {
        evidence = Evidence { route, ..Evidence::default() };
    }
    evidence.poll();
    let now = Instant::now();
    let mut interval = evidence.interval.unwrap_or(2.5);
    let building = evidence.starting
        || !evidence.job.is_empty()
        || rows(&app.studio.data.jobs["jobs"]).iter().any(|job| {
            job["slug"] == app.studio.slug
                && job["status"] == "running"
                && matches!(val(job, "tool"), "stage.visual_evidence" | "stage.ai_visual" | "stage.ai_explain")
        });
    let mut rebuild = false;
    let current_blocks = evidence.status["current_blocks"].as_u64().unwrap_or_default();
    let total_blocks = evidence.status["total_blocks"].as_u64().unwrap_or_default();

    Frame::new().fill(app.tokens.control_surface).corner_radius(4.).inner_margin(8.).show(ui, |ui| {
        ui.set_min_width(ui.available_width());
        ui.horizontal(|ui| {
            ui.strong("Visual Evidence Pack");
            let state = if building {
                "Processing"
            } else if evidence.status.is_null() {
                "Checking…"
            } else if val(&evidence.status, "state") == "ready"
                && val(&evidence.status["settings"], "writing_prompt") == custom
                && evidence.status["settings"]["frame_interval_s"].as_f64() == Some(interval)
            {
                if total_blocks == 0 { "Source ready" } else if current_blocks == total_blocks { "Ready" } else { "Partial" }
            } else if evidence.status["zip_path"].is_string() {
                "Outdated"
            } else {
                "No ZIP yet"
            };
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                let status = ui.weak(state);
                app.auto.add_response("studio.evidence.status", &status, state);
            });
        });
        if evidence.status["zip_path"].is_string() {
            ui.label("Evidence_Pack.zip");
        }
        if total_blocks == 0 && evidence.status["can_rebuild"] == true && !building {
            ui.weak("Contact sheets cover the source. AI Visual analysis is optional.");
        } else if total_blocks > current_blocks && !building {
            ui.weak(format!("{current_blocks}/{total_blocks} blocks have current, complete analysis"));
        }
        ui.horizontal_wrapped(|ui| {
            ui.label("Frame interval");
            let response = ui.add_enabled(evidence.interval.is_some() && !building, DragValue::new(&mut interval).range(0.25..=60.).speed(0.1).suffix(" s"));
            app.auto.add_response("studio.evidence.interval", &response, "Frame interval");
            if response.changed() {
                evidence.interval = Some(interval);
                evidence.save_after = Some(now + Duration::from_millis(400));
            }
        });
        let can_rebuild =
            evidence.status["can_rebuild"] == true && evidence.pending.is_none() && !building && !conflicting_job(&app.studio) && !app.studio.request_pending();
        let width = ((ui.available_width() - ui.spacing().item_spacing.x) / 2.).max(1.);
        for row in [
            [("studio.exchange.copy", "Copy Data", can_copy), ("studio.evidence.show", "Show ZIP", !building && evidence.status["zip_path"].is_string())],
            [
                ("studio.evidence.index", "Open Index", !building && evidence.status["index_path"].is_string()),
                ("studio.evidence.rebuild", "Rebuild ZIP", can_rebuild),
            ],
        ] {
            ui.horizontal(|ui| {
                for (id, label, enabled) in row {
                    let response = ui.add_enabled(enabled, Button::new(label).min_size(vec2(width, 29.)));
                    app.auto.add_response(id, &response, label);
                    if response.clicked() {
                        match id {
                            "studio.exchange.copy" => query_exchange(app, ui, explanation, Some((false, prompt.to_owned()))),
                            "studio.evidence.rebuild" => rebuild = true,
                            _ => {
                                let reveal = id == "studio.evidence.show";
                                let path = val(&evidence.status, if reveal { "zip_path" } else { "index_path" });
                                if !std::path::Path::new(path).is_file() {
                                    evidence.refresh = None;
                                    evidence.error = "The evidence export changed. Refreshing its location.".into();
                                } else if let Err(error) = crate::panels::menu_dialogs::open_path(app, ui.ctx(), path, reveal) {
                                    evidence.error = error;
                                }
                            }
                        }
                    }
                }
            });
        }
        let message = if evidence.error.is_empty() { val(&evidence.status, "error") } else { &evidence.error };
        if !message.is_empty() {
            ui.weak(message);
        }
    });
    let settings_changed = evidence.interval.is_some()
        && (evidence.status["settings"]["frame_interval_s"].as_f64() != Some(interval) || val(&evidence.status["settings"], "writing_prompt") != custom);
    let save_due = settings_changed && !building && evidence.save_after.is_none_or(|time| now >= time);
    let refresh_due = evidence.refresh.is_none_or(|time| now >= time);
    if evidence.pending.is_none() && (rebuild || refresh_due || (save_due && evidence.error.is_empty())) {
        let settings = (rebuild || save_due).then(|| json!({"frame_interval_s":interval, "writing_prompt":custom}));
        evidence.refresh(app, ui, settings, rebuild);
    }
    ui.ctx().request_repaint_after(Duration::from_millis(400));
    app.studio.exchange.evidence = evidence;
    if button(app, ui, "studio.exchange.copy-prompt", "Copy Data + Prompt", can_copy, false) {
        query_exchange(app, ui, explanation, Some((true, prompt.to_owned())));
    }
}
