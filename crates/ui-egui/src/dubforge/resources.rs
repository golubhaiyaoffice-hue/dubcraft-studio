use std::time::{Duration, Instant};

use egui::{Align2, Rect, Sense, Ui};
use serde_json::Value;

use super::{FilmcraftApp, Pending, json, rows, val};

#[derive(Default)]
pub(super) struct State {
    sample: Value,
    reading: Option<Pending<Value>>,
    action: Option<Pending<Value>>,
    sampled_at: Option<Instant>,
    confirm: bool,
    notice: String,
}

const REFRESH: Duration = Duration::from_secs(1);

fn percent(value: &Value) -> String {
    value.as_f64().map_or_else(|| "—".into(), |actual| format!("{actual:.0}%"))
}

fn gib(bytes: f64) -> String {
    format!("{:.1} GiB", bytes / (1024. * 1024. * 1024.))
}

fn size(value: Option<f64>) -> String {
    value.map_or_else(|| "Unavailable".into(), gib)
}

pub(super) const STRIP_WIDTH: f32 = 220.;

fn usage_color(value: f32) -> egui::Color32 {
    if value < 0.60 { egui::Color32::from_rgb(104, 185, 139) }
    else if value < 0.80 { egui::Color32::from_rgb(223, 200, 103) }
    else if value < 0.90 { egui::Color32::from_rgb(237, 154, 75) }
    else { egui::Color32::from_rgb(231, 105, 105) }
}

fn reading(ui: &mut Ui, label: &str, amount: &str, fraction: Option<f64>) {
    ui.horizontal(|ui| {
        ui.label(label);
        let width = ui.painter().layout_no_wrap(amount.into(), crate::theme::Tokens::ui(12.), ui.visuals().text_color()).size().x;
        ui.add_space((ui.available_width() - width - 10.).max(0.));
        ui.label(amount);
    });
    if let Some(fraction) = fraction.filter(|n| n.is_finite()) {
        let target = fraction.clamp(0., 1.) as f32;
        let id = ui.make_persistent_id(("resource-bar", label));
        let displayed = ui.ctx().animate_value_with_time(id, target, 0.28).clamp(0., 1.);
        ui.add(egui::ProgressBar::new(displayed).fill(usage_color(target))
            .desired_width(ui.available_width()).desired_height(4.));
    }
}

pub(crate) fn show(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect) {
    let state = &mut app.studio.resources;
    if let Some(result) = state.reading.as_ref().and_then(Pending::poll) {
        state.reading = None;
        match result {
            Ok(data) => state.sample = data,
            Err(error) => {
                state.sample = Value::Null;
                if state.action.is_none() { state.notice = error; }
            }
        }
    }
    if let Some(result) = state.action.as_ref().and_then(Pending::poll) {
        state.action = None;
        state.sampled_at = None;
        state.notice = match result {
            Ok(report) if report.get("cancel_requested").is_some() => {
                let gpu = report["usage"]["gpu"]["used_mib"].as_f64().map(|mib| mib * 1024. * 1024.);
                let pending = rows(&report["jobs_remaining"]).len();
                let models = rows(&report["models_remaining"]).len();
                let released = rows(&report["released"]).iter().filter_map(Value::as_str).collect::<Vec<_>>().join(", ");
                let errors = rows(&report["errors"]).iter().filter_map(Value::as_str).collect::<Vec<_>>().join("\n");
                format!("{} cancellation requests · {} jobs still active · {} retained models remaining\nReleased {}\nDedicated VRAM now {}{}",
                    report["cancel_requested"].as_u64().unwrap_or(0), pending, models,
                    if released.is_empty() { "none" } else { &released }, size(gpu),
                    if errors.is_empty() { String::new() } else { format!("\n{errors}") })
            }
            Ok(_) => "Unload requested. Check the runtime status below.".into(),
            Err(error) => error,
        };
    }
    if state.reading.is_none() && state.sampled_at.is_none_or(|at| at.elapsed() >= REFRESH)
        && let Some(api) = app.studio.api.clone() {
        state.sampled_at = Some(Instant::now());
        state.reading = Some(Pending::spawn(ui.ctx(), move || api.get("/api/system/resources")));
    }
    ui.ctx().request_repaint_after(REFRESH);
    let sample = &state.sample;
    let gpu = &sample["gpu"];
    let mib = gpu["used_mib"].as_f64();
    let total_mib = gpu["total_mib"].as_f64().filter(|n| *n > 0.);
    let tooltip = if app.studio.api.is_none() {
        "Resource Monitor · backend unavailable"
    } else {
        "Resource Monitor"
    };
    let response = ui.interact(rect, egui::Id::unique("studio-resource-monitor"), Sense::click()).on_hover_text(tooltip);
    app.auto.add_response("studio.resources", &response, "Resource Monitor");
    ui.painter().rect_filled(rect, 4., if response.hovered() { app.tokens.hover } else { app.tokens.control_surface });
    if rect.width() < 40. {
        crate::icons::paint(ui.painter(), rect.shrink(6.), crate::icons::Icon::Monitor, app.tokens.text);
    } else {
        let readings = [
            ("CPU", percent(&sample["cpu"]), sample["cpu"].as_f64().map(|n| n / 100.)),
            ("GPU", percent(&gpu["utilization"]), gpu["utilization"].as_f64().map(|n| n / 100.)),
            ("VRAM", match (mib, total_mib) {
                (Some(used), Some(total)) => format!("{:.1}/{:.0} GiB", used / 1024., total / 1024.),
                (Some(used), None) => format!("{:.1} GiB", used / 1024.),
                (None, _) => "—".into(),
            }, mib.zip(total_mib).map(|(used, total)| used / total)),
        ];
        let widths = [57., 57., rect.width() - 114.];
        let mut left = rect.left();
        for ((label, value, fraction), width) in readings.into_iter().zip(widths) {
            let font = crate::theme::Tokens::ui(10.5);
            let cell = Rect::from_min_max(egui::pos2(left, rect.top()), egui::pos2(left + width, rect.bottom()));
            let painter = ui.painter().with_clip_rect(cell);
            painter.text(egui::pos2(left + 4., rect.center().y), Align2::LEFT_CENTER, label, font.clone(), app.tokens.text_dim);
            let color = fraction.filter(|n| n.is_finite()).map_or(app.tokens.text, |n| usage_color(n as f32));
            painter.text(egui::pos2(left + width - 5., rect.center().y), Align2::RIGHT_CENTER, value, font, color);
            left += width;
        }

    }

    egui::Popup::menu(&response).close_behavior(egui::PopupCloseBehavior::CloseOnClickOutside).show(|ui| {
        ui.set_width(342.);
        ui.horizontal(|ui| {
            ui.strong("Resource Monitor");
            ui.add_space((ui.available_width() - 26.).max(0.));
            let close = ui.small_button("✕").on_hover_text("Close Resource Monitor");
            app.auto.add_response("studio.resources.close", &close, "Close Resource Monitor");
            if close.clicked() { ui.close(); }
        });
        if let Some(name) = gpu["name"].as_str() { ui.weak(name); }
        if sample.is_null() { ui.weak("Waiting for system readings"); }
        let total = sample["memory"]["total_bytes"].as_f64();
        let ram = total.zip(sample["memory"]["available_bytes"].as_f64()).map(|(total, available)| total - available);
        let vram_total = gpu["total_mib"].as_f64().map(|mib| mib * 1024. * 1024.);
        let vram = mib.map(|mib| mib * 1024. * 1024.);
        reading(ui, "CPU", &percent(&sample["cpu"]), sample["cpu"].as_f64().map(|n| n / 100.));
        reading(ui, "GPU", &percent(&gpu["utilization"]), gpu["utilization"].as_f64().map(|n| n / 100.));
        reading(ui, "RAM", &format!("{} / {}", size(ram), size(total)), ram.zip(total).filter(|(_, n)| *n > 0.).map(|(a, b)| a / b));
        reading(ui, "Dedicated VRAM", &format!("{} / {}", size(vram), size(vram_total)), vram.zip(vram_total).filter(|(_, n)| *n > 0.).map(|(a, b)| a / b));
        ui.label(format!("Shared GPU memory (system) · {}", size(sample["shared_gpu_bytes"].as_f64())));
        ui.separator();
        ui.strong("Application-owned runtimes");
        let models = rows(&sample["models"]);
        if models.is_empty() { ui.weak("No retained or analysis runtime detected"); }
        for model in models {
            ui.horizontal(|ui| {
                ui.vertical(|ui| {
                    ui.label(val(model, "name"));
                    ui.weak(format!("{} · PID {}", val(model, "status"), model["pid"].as_u64().unwrap_or(0)));
                });
                let engine = val(model, "id");
                let vision = engine == "lfm3_omni";
                let job = model["job_id"].as_str();
                let busy = model["busy"] == true;
                let response = ui.add_enabled(state.action.is_none() && (vision || job.is_some() || !busy), egui::Button::new("Unload"))
                    .on_disabled_hover_text("Wait for generation to finish, or use Force Cleanup.");
                app.auto.add_response(&format!("studio.resources.unload.{engine}"), &response, "Unload runtime");
                if response.clicked() && let Some(api) = app.studio.api.clone() {
                    let slug = val(model, "slug");
                    let (route, body) = if vision {
                        let explain = rows(&sample["jobs"]).iter().any(|job| job["slug"] == slug && job["tool"] == "stage.ai_explain");
                        (format!("/api/projects/{slug}/analysis/{}/cancel", if explain { "explain" } else { "visual" }), json!({}))
                    } else if let Some(job) = job {
                        (format!("/api/projects/{slug}/jobs/control"), json!({"job_id":job, "action":"cancel"}))
                    } else {
                        (format!("/api/models/runtime/{engine}/unload"), json!({}))
                    };
                    state.notice.clear();
                    state.action = Some(Pending::spawn(ui.ctx(), move || api.send_long(&route, body)));
                }
            });
        }
        for job in rows(&sample["jobs"]) {
            let progress = &job["progress"];
            let label = progress["label"].as_str().unwrap_or_else(|| val(job, "tool"));
            let count = progress["done"].as_u64().zip(progress["total"].as_u64()).filter(|(_, total)| *total > 0);
            ui.label(count.map_or_else(|| label.to_owned(), |(done, total)| format!("{label} · {done}/{total}")));
        }
        ui.separator();
        if state.confirm {
            ui.label("Cancel AI jobs and unload application-owned models?");
            ui.horizontal(|ui| {
                let confirm = ui.button("Stop jobs and unload");
                app.auto.add_response("studio.resources.confirm", &confirm, "Confirm Force Cleanup");
                if confirm.clicked() && let Some(api) = app.studio.api.clone() {
                    state.confirm = false;
                    state.notice.clear();
                    state.action = Some(Pending::spawn(ui.ctx(), move || api.send_long("/api/system/resources/cleanup", json!({}))));
                }
                if ui.button("Back").clicked() { state.confirm = false; }
            });
        } else {
            let request = ui.add_enabled(state.action.is_none() && app.studio.api.is_some(), egui::Button::new("Force Cleanup"));
            app.auto.add_response("studio.resources.cleanup", &request, "Force Cleanup");
            if request.clicked() { state.confirm = true; }
        }
        if state.action.is_some() { ui.weak("Releasing resources…"); }
        if !state.notice.is_empty() { ui.label(&state.notice); }
    });
}
