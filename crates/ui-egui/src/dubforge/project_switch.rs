use super::{FilmcraftApp, PathBuf, Pending, folder, json, switch, valid_slug};
use crate::FileDialog;

pub(super) enum Destination {
    Dubbing(String),
    Editor(PathBuf),
    Import(PathBuf),
}

enum Phase {
    Confirm,
    PickSavePath,
    SaveDraft(Pending<serde_json::Value>),
    Ready { discard: bool },
    Opening,
}

pub(super) struct ProjectSwitch {
    target: Destination,
    phase: Phase,
    error: String,
    version: Version,
}

struct Version {
    document: u64,
    revision: u64,
    draft: String,
}

impl Version {
    fn capture(app: &FilmcraftApp) -> Self {
        Self { document: app.session.document_epoch, revision: app.session.revision, draft: app.studio.draft.clone() }
    }

    fn matches(&self, app: &FilmcraftApp) -> bool {
        self.document == app.session.document_epoch && self.revision == app.session.revision && self.draft == app.studio.draft
    }
}

fn dirty(app: &FilmcraftApp) -> bool {
    app.session.is_dirty() || app.studio.draft != app.studio.original
}

pub(super) fn begin(app: &mut FilmcraftApp, ctx: &egui::Context, target: Destination) {
    if app.studio.project_switch.is_some() {
        return;
    }
    if app.studio.edits.active() {
        // The Projects popup can cover the retry controls while a switch
        // waits for a failed assignment to be saved.
        app.studio.overlay = None;
    }
    let phase = if !app.studio.edits.active() && dirty(app) { Phase::Confirm } else { Phase::Ready { discard: false } };
    app.studio.project_switch = Some(ProjectSwitch { target, phase, error: String::new(), version: Version::capture(app) });
    ctx.request_repaint();
}

pub(super) fn choose_file(app: &mut FilmcraftApp, ctx: &egui::Context, import: bool) {
    if app.studio.project_switch.is_some() {
        return;
    }
    let dialog = if import {
        FileDialog::open_file("Video", &["mp4", "mov", "mkv", "avi", "webm", "m4v"])
    } else {
        FileDialog::OpenProject
    };
    let callback_ctx = ctx.clone();
    if let Err(error) = app.pick(dialog, move |app, paths| {
        if let Some(path) = paths.into_iter().next().map(PathBuf::from) {
            if import {
                super::production::create_project(app, &callback_ctx, path);
            } else {
                let path = path.canonicalize().unwrap_or(path);
                let managed = path
                    .parent()
                    .and_then(|parent| parent.file_name())
                    .and_then(|name| name.to_str())
                    .filter(|slug| valid_slug(slug))
                    .filter(|slug| folder(slug).join("studio.fcproj").canonicalize().is_ok_and(|native| native == path));
                let target = managed.map_or_else(|| Destination::Editor(path.clone()), |slug| Destination::Dubbing(slug.to_owned()));
                begin(app, &callback_ctx, target);
            }
        }
        Ok(serde_json::Value::Null)
    }) {
        app.studio.message = error;
    }
}

fn save_failed(app: &mut FilmcraftApp, error: String) {
    if let Some(tx) = app.studio.project_switch.as_mut() {
        tx.error = error;
        tx.phase = Phase::Confirm;
    }
}

fn save_draft(app: &mut FilmcraftApp, ctx: &egui::Context) {
    let version = Version::capture(app);
    let phase = if app.studio.draft == app.studio.original {
        Phase::Ready { discard: false }
    } else if let Some(api) = app.studio.api.clone()
        && let Some((route, body)) = app.studio.draft_write()
    {
        Phase::SaveDraft(Pending::spawn(ctx, move || api.send("PUT", &route, body)))
    } else {
        return save_failed(app, "The translation draft could not be saved. Check that local processing is connected.".into());
    };
    if let Some(tx) = app.studio.project_switch.as_mut() {
        tx.version = version;
        tx.phase = phase;
    }
}

fn save_and_continue(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if !app.session.is_dirty() {
        return save_draft(app, ctx);
    }
    if app.session.path.is_some() {
        match app.session.execute("file.save", json!({})) {
            Ok(_) => save_draft(app, ctx),
            Err(error) => save_failed(app, error.to_string()),
        }
        return;
    }
    let version = Version::capture(app);
    if let Some(tx) = app.studio.project_switch.as_mut() {
        tx.phase = Phase::PickSavePath;
    }
    let name = format!("{}.fcproj", app.session.project.name);
    let callback_ctx = ctx.clone();
    if let Err(error) = app.pick(FileDialog::SaveProject { name }, move |app, paths| {
        if !version.matches(app) {
            save_failed(app, "The current project changed while the save dialog was open. Review your edits and try again.".into());
        } else if let Some(path) = paths.into_iter().next() {
            match app.session.execute("file.saveAs", json!({"path":path})) {
                Ok(_) => save_draft(app, &callback_ctx),
                Err(error) => save_failed(app, error.to_string()),
            }
        } else {
            save_failed(app, String::new());
        }
        callback_ctx.request_repaint();
        Ok(serde_json::Value::Null)
    }) {
        save_failed(app, error);
    }
}

pub(super) fn poll(app: &mut FilmcraftApp, ctx: &egui::Context) {
    let Some(tx) = app.studio.project_switch.as_ref() else { return };
    if let Phase::SaveDraft(job) = &tx.phase {
        if let Some(result) = job.poll() {
            match result {
                Ok(saved) if tx.version.matches(app) => {
                    app.studio.original.clone_from(&app.studio.draft);
                    app.studio.draft_revision = saved["revision"].clone();
                    if let Some(tx) = app.studio.project_switch.as_mut() {
                        tx.phase = Phase::Ready { discard: false };
                    }
                    ctx.request_repaint();
                }
                Ok(_) => save_failed(app, "The project changed while saving. Review your edits before switching.".into()),
                Err(error) => save_failed(app, error),
            }
        }
        return;
    }
    let Phase::Ready { discard } = tx.phase else { return };
    if app.studio.request_pending() {
        return;
    }
    if (!discard || !tx.version.matches(app)) && dirty(app) {
        if let Some(tx) = app.studio.project_switch.as_mut() {
            tx.phase = Phase::Confirm;
        }
        return;
    }
    let version = Version::capture(app);
    let Some(mut tx) = app.studio.project_switch.take() else { return };
    if let Destination::Editor(path) = tx.target {
        match app.session.execute("file.open", json!({"path":path})) {
            Ok(_) => {
                app.studio.clear_project();
                app.studio.overlay = None;
                switch(app, "Edit");
                app.studio.refresh(ctx);
            }
            Err(error) => app.studio.message = error.to_string(),
        }
        return;
    }
    if app.studio.api.is_none() {
        app.studio.message = "Local processing is not connected. Try again when it is ready.".into();
        return;
    }
    match &tx.target {
        Destination::Dubbing(slug) => {
            let slug = slug.clone();
            app.studio.request(ctx, move |_| Ok((slug, true)));
        }
        Destination::Import(path) => {
            let name = path.file_stem().unwrap_or_default().to_string_lossy();
            let mode = if app.studio.import_multi_speaker { "multi" } else { "single" };
            let body = json!({
                "name": name, "video_path": path, "source_lang": app.studio.src_lang,
                "target_lang": app.studio.dst_lang, "dubbing_workflow": mode,
            });
            app.studio.request(ctx, move |api| {
                let response = api.send("POST", "/api/projects", body)?;
                let slug = super::val(&response["project"], "slug");
                if !valid_slug(slug) {
                    return Err("Project creation returned no valid ID.".into());
                }
                Ok((slug.to_owned(), true))
            });
        }
        Destination::Editor(_) => return,
    }
    tx.version = version;
    tx.phase = Phase::Opening;
    app.studio.project_switch = Some(tx);
}

pub(super) fn finish_open(app: &mut FilmcraftApp) -> Result<(), String> {
    let Some(tx) = app.studio.project_switch.take() else {
        return Err("The project switch is no longer active.".into());
    };
    if !matches!(tx.phase, Phase::Opening) || !tx.version.matches(app) {
        return Err("The current project changed while opening another project. Your edits are still open. Try switching again.".into());
    }
    Ok(())
}

pub(super) fn request_failed(app: &mut FilmcraftApp) {
    if app.studio.project_switch.as_ref().is_some_and(|tx| matches!(tx.phase, Phase::Opening)) {
        app.studio.project_switch = None;
    }
}

pub(super) fn modal(app: &mut FilmcraftApp, ctx: &egui::Context) {
    let Some(tx) = app.studio.project_switch.as_ref() else { return };
    if !matches!(tx.phase, Phase::Confirm | Phase::SaveDraft(_)) {
        return;
    }
    let saving = matches!(tx.phase, Phase::SaveDraft(_));
    let error = tx.error.clone();
    let mut choice = None;
    let response = egui::Modal::new(egui::Id::unique("dubforge-project-switch")).show(ctx, |ui| {
        ui.set_width(390.);
        ui.heading("Save changes before switching?");
        ui.label("The current project has unsaved changes.");
        if !error.is_empty() {
            ui.colored_label(ui.visuals().error_fg_color, &error);
        }
        ui.add_space(10.);
        if saving {
            ui.horizontal(|ui| {
                ui.spinner();
                ui.label("Saving translation…");
            });
        } else {
            ui.horizontal(|ui| {
                for (index, label) in ["Save & Switch", "Discard & Switch", "Cancel"].into_iter().enumerate() {
                    let button = ui.button(label);
                    app.auto.add(&format!("studio.switch.{index}"), button.rect, label);
                    if button.clicked() {
                        choice = Some(index);
                    }
                }
            });
        }
    });
    match choice {
        Some(0) => save_and_continue(app, ctx),
        Some(1) => {
            let version = Version::capture(app);
            if let Some(tx) = app.studio.project_switch.as_mut() {
                tx.version = version;
                tx.phase = Phase::Ready { discard: true };
            }
            ctx.request_repaint();
        }
        Some(2) => app.studio.project_switch = None,
        _ if !saving && response.should_close() => app.studio.project_switch = None,
        _ => {}
    }
}
