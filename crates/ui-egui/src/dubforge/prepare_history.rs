use super::{FilmcraftApp, Update, json, rows, sequence, val};

pub(super) fn poll(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if app.session.resource_restore.is_none()
        && let Some(api) = app.studio.api.clone()
    {
        let repaint = ctx.clone();
        let epoch = app.studio.history_epoch.clone();
        app.session.resource_restore = Some(std::sync::Arc::new(move |current, target| {
            let Some(version) = &target.prepare_version else { return Ok(()) };
            let Some((slug, _, _)) = &target.dubbing_sequences else {
                return Err(filmcraft_engine::EngineError::Other("Prepare history has no linked dubbing project.".into()));
            };
            if !super::valid_slug(slug) {
                return Err(filmcraft_engine::EngineError::Other("Invalid linked project.".into()));
            }
            let route = format!("/api/projects/{slug}");
            let backend = api.get(&route).map_err(filmcraft_engine::EngineError::Other)?;
            let active = &backend["prepare"]["history"]["version"];
            if active.as_str() != Some(version) {
                let same = current.dubbing_sequences.as_ref().is_some_and(|(id, _, _)| id == slug);
                let expected = if same { current.prepare_version.as_deref().or(active.as_str()) } else { active.as_str() };
                api.send("POST", &format!("{route}/prepare/history/checkout"), json!({"version":version,"expected_version":expected}))
                    .map_err(filmcraft_engine::EngineError::Other)?;
            }
            if current.prepare_version != target.prepare_version || current.dubbing_sequences != target.dubbing_sequences {
                epoch.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            }
            repaint.request_repaint();
            Ok(())
        }));
    }
    let native = app.session.project.prepare_version.as_deref();
    let observed = app.studio.data.project["prepare"]["history"]["version"].as_str();
    if native != observed
        && !app.studio.home
        && app.studio.page != "Edit"
        && !app.studio.slug.is_empty()
        && !app.studio.request_pending()
        && app.studio.project_switch.is_none()
    {
        app.session.media.clear();
        app.tl.peaks.lock().unwrap_or_else(|error| error.into_inner()).clear();
        app.studio.refresh(ctx);
    }
}

pub(super) fn apply(app: &mut FilmcraftApp, update: &Update) -> Result<(), String> {
    let doc = &update.data.project["prepare"]["history"];
    let running = rows(&update.data.jobs["jobs"]).iter().any(|job| val(job, "slug") == update.slug && matches!(val(job, "status"), "running" | "queued"));
    let Some(version) = doc["version"].as_str() else {
        return if running { Ok(()) } else { sequence::sync_review_stems(app, &update.slug, update.stems) };
    };
    if update.open
        && let Some(saved) = app.session.project.prepare_version.as_deref()
        && saved != version
    {
        // FilmCraft restores the project file, not the external artifact files. Reconcile the
        // repository-local DubForge store to the version recorded in that project before any
        // subsequent edit can enter the native undo stack.
        let api = app.studio.api.as_ref().ok_or("The local dubbing service is unavailable to restore this project.")?;
        api.send(
            "POST",
            &format!("/api/projects/{}/prepare/history/checkout", update.slug),
            json!({"version":saved,"expected_version":version}),
        )?;
        app.studio.history_epoch.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        return Ok(());
    }
    if app.session.project.prepare_version.as_deref() == Some(version) {
        return if running || (!update.open && update.stems == app.studio.stem_modified) {
            Ok(())
        } else {
            sequence::sync_review_stems(app, &update.slug, update.stems)
        };
    }
    if app.session.project.prepare_version.is_none() {
        let baseline = doc["parent"].as_str().unwrap_or(version).to_owned();
        std::sync::Arc::make_mut(&mut app.session.project).prepare_version = Some(baseline);
        app.session.bump_view();
        if doc["parent"].is_null() && !running {
            return sequence::sync_review_stems(app, &update.slug, update.stems);
        }
    }
    if running {
        return Ok(());
    }
    let label = doc["label"].as_str().unwrap_or("Prepare operation");
    sequence::sync_review_version(app, &update.slug, update.stems, Some((version, label)))
}
