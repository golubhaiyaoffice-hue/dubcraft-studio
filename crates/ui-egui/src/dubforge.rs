mod casting;
mod cloud_ui;
mod edit_foundation;
mod mixing_plan;
pub(crate) mod smart_fit;
mod metadata_edits;
mod prepare;
mod transcript_io;
mod transcription;
mod prepare_history;
mod production;
mod project_events;
mod project_switch;
mod sequence;
pub(crate) use sequence::edit_take_number;
pub(crate) mod service;
mod workflow_ui;
mod visual_ui;
mod utilities;
pub(crate) mod resources;
mod voice_studio;
mod voices;

use crate::{FilmcraftApp, PanelKind, dock, state::Mode};
use egui::{Rect, Ui, UiBuilder};
use serde_json::{Value, json};
use service::{Api, Pending, Server};
use project_events::Scope;
use std::path::PathBuf;

const PAGES: [&str; 5] = ["Prepare", "Casting", "AI Visual", "Script & Dub", "Edit"];
#[derive(Clone, Default)]
struct Data {
    projects: Value,
    jobs: Value,
    models: Value,
    voices: Value,
    project: Value,
    editor: Value,
    engines: Value,
    asr: Value,
    tts_settings: Value,
    segments: Value,
    /// The active mapping registry; see `speakers_ai` / `speakers_human`.
    speakers: Value,
    /// Both mapping registries are read every refresh so switching modes never
    /// re-runs diarization and never discards the other mapping.
    speakers_ai: Value,
    speakers_human: Value,
    cast: Value,
    visual: Value,
    explain: Value,
    script: Value,
    takes: Value,
}

/// Fetch one route into `slot`.
///
/// A failed request leaves the previous value untouched and records a notice.
/// The old behaviour replaced the payload with `{"error": …}`, which the panels
/// then rendered as data — an audit finding (B-06): a transient 500 or a 501 for
/// a deferred capability looked like an empty project.
fn fetch(api: &Api, route: &str, slot: &mut Value, problems: &mut Vec<String>) {
    match api.get(route) {
        Ok(value) => *slot = value,
        Err(error) => problems.push(format!("{route}: {error}")),
    }
}

fn read(api: &Api, slug: &str, previous: Data, mapping_mode: &str) -> (Data, Vec<String>) {
    let mut data = previous;
    let mut problems = Vec::new();
    fetch(api, "/api/projects", &mut data.projects, &mut problems);
    fetch(api, "/api/jobs", &mut data.jobs, &mut problems);
    fetch(api, "/api/voice-library", &mut data.voices, &mut problems);
    if !slug.is_empty() {
        let route = format!("/api/projects/{slug}");
        fetch(api, &route, &mut data.project, &mut problems);
        fetch(api, "/api/asr/engines", &mut data.asr, &mut problems);
        for (key, slot) in [
            ("editor", &mut data.editor),
            ("segments", &mut data.segments),
            ("speakers?mode=ai", &mut data.speakers_ai),
            ("speakers?mode=human", &mut data.speakers_human),
            ("voice-assignments", &mut data.cast),
            ("analysis/visual", &mut data.visual),
            ("script", &mut data.script),
            ("takes", &mut data.takes),
            ("tts/config", &mut data.tts_settings),
        ] {
            fetch(api, &format!("{route}/{key}"), slot, &mut problems);
        }
        if data.project["project"]["ai_visual_mode"] == "explanation" {
            fetch(api, &format!("{route}/analysis/explain"), &mut data.explain, &mut problems);
        }
        data.speakers = match mapping_mode {
            "ai" => data.speakers_ai.clone(),
            "human" => data.speakers_human.clone(),
            _ => Value::Null,
        };
    }
    (data, problems)
}

fn read_progress(api: &Api, slug: &str, mut data: Data) -> (Data, Vec<String>) {
    let mut problems = Vec::new();
    fetch(api, "/api/jobs", &mut data.jobs, &mut problems);
    if valid_slug(slug) {
        let route = format!("/api/projects/{slug}");
        fetch(api, &route, &mut data.project, &mut problems);
        if data.project["state"]["stage"] == "analyzing" {
            let (sub, slot) = if data.project["project"]["ai_visual_mode"] == "explanation" {
                ("explain", &mut data.explain)
            } else { ("visual", &mut data.visual) };
            fetch(api, &format!("{route}/analysis/{sub}"), slot, &mut problems);
        }
        if data.project["state"]["stage"] == "tts" {
            fetch(api, &format!("{route}/takes"), &mut data.takes, &mut problems);
        }
    }
    (data, problems)
}
struct Update {
    slug: String,
    data: Data,
    open: bool,
    stems: [Option<std::time::SystemTime>; 2],
    history_epoch: u64,
    problems: Vec<String>,
}
pub(super) struct Studio {
    pub(super) home: bool,
    /// The standalone Voice Studio workspace is open instead of a dubbing page.
    pub(super) voice_studio: bool,
    transcription: transcription::State,
    audition_query: Option<Pending<filmcraft_tts::Audio>>,
    visual_panel: visual_ui::Panel,
    audition_end: Option<std::time::Instant>,
    casting_audition: Option<casting::Audition>,
    pub(super) page: &'static str,
    /// The Voice Studio's own draft, job and audio state. Only used while
    /// `voice_studio` is true.
    pub(super) voice: voice_studio::State,
    pub(super) launched: bool,
    startup: Option<Pending<(Server, String)>>,
    server: Option<Server>,
    api: Option<Api>,
    history: Value,
    fit_open: bool,
    edit_gap_draft: Option<u32>,
    /// Last calculated Mixing Plan, shown in Timing & Fit until the project is reopened.
    mixing_plan: Option<mixing_plan::MixingPlan>,
    timing_sequence: Option<filmcraft_project::ItemId>,
    last_edit: Option<filmcraft_project::ItemId>,
    smart_settings_open: bool,
    smart_settings: smart_fit::Settings,
    fit_result: Option<smart_fit::Fit>,
    fit_applied: bool,
    fit_error: String,
    cut_message: String,
    /// The navigation row's inline editing menus are expanded (Edit workspace only).
    pub(super) menu_open: bool,
    exchange: workflow_ui::Exchange,
    detail_query: Option<Pending<(String, String, Value)>>,
    last_refresh: std::time::Instant,
    pub(super) new_input: bool,
    stems: [bool; 2],
    stem_modified: [Option<std::time::SystemTime>; 2],
    history_epoch: std::sync::Arc<std::sync::atomic::AtomicU64>,
    pending: Option<Pending<Update>>,
    edits: metadata_edits::Queue,
    tts_catalog: Option<Pending<Value>>,
    cloud: cloud_ui::CloudUi,
    pub(super) review_seek_epoch: u64,
    publishing_mapping: bool,
    events: Option<project_events::Subscription>,
    event_refresh: Option<Scope>,
    project_switch: Option<project_switch::ProjectSwitch>,
    data: Data,
    pub(super) slug: String,
    message: String,
    overlay: Option<&'static str>,
    selected: String,
    selected_dialogues: std::collections::BTreeSet<String>,
    impact: Option<Pending<(String, Value)>>,
    impact_report: Value,
    speaker: String,
    draft: String,
    original: String,
    draft_revision: Value,
    name: String,
    tab: usize,
    zoom: f32,
    query: String,
    speaker_query: String,
    separation_models: Value,
    separation_query: Option<Pending<Value>>,
    home_meta: Vec<HomeMeta>,
    home_meta_key: String,
    home_meta_at: Option<std::time::Instant>,
    model_query: Option<Pending<Value>>,
    /// Where the Dialogue timeline's settings menu is anchored, when the header
    /// icon (not a body row) opened it. `None` means the menu is closed.
    pub(super) strip_settings_at: Option<egui::Pos2>,
    utilities: utilities::State,
    resources: resources::State,
    home_lists: Option<Pending<(Value, Value)>>,
    home_lists_at: std::time::Instant,
    src_lang: String,
    dst_lang: String,
    import_multi_speaker: bool,
    /// "ai" (detected) or "human" (manual). Empty until a project loads, then
    /// the last choice for that project, or the mapping already in use.
    pub(super) mapping_mode: String,
}
impl Default for Studio {
    fn default() -> Self {
        Self {
            history: Value::Null,
            fit_open: true,
            edit_gap_draft: None,
            mixing_plan: None,
            timing_sequence: None,
            last_edit: None,
            smart_settings_open: true,
            smart_settings: Default::default(),
            fit_result: None,
            fit_applied: false,
            fit_error: String::new(),
            cut_message: String::new(),
            menu_open: false,
            exchange: Default::default(),
            detail_query: None,
            last_refresh: std::time::Instant::now(),
            new_input: false,
            stems: Default::default(),
            stem_modified: [None; 2],
            history_epoch: Default::default(),
            audition_query: None,
            visual_panel: Default::default(),
            audition_end: None,
            casting_audition: None,
            home: true,
            voice_studio: false,
            transcription: transcription::State::default(),
            page: "Edit",
            voice: Default::default(),
            launched: false,
            startup: None,
            server: None,
            api: None,
            pending: None,
            edits: Default::default(),
            tts_catalog: None,
            cloud: cloud_ui::CloudUi::default(),
            review_seek_epoch: 0,
            publishing_mapping: false,
            events: None,
            event_refresh: None,
            project_switch: None,
            data: Data::default(),
            slug: String::new(),
            message: String::new(),
            overlay: None,
            selected: String::new(),
            selected_dialogues: Default::default(),
            impact: None,
            impact_report: Value::Null,
            speaker: String::new(),
            draft: String::new(),
            original: String::new(),
            draft_revision: Value::Null,
            name: String::new(),
            tab: 0,
            zoom: 1.,
            query: String::new(),
            speaker_query: String::new(),
            separation_models: Value::Null,
            separation_query: None,
            home_meta: Vec::new(),
            home_meta_key: String::new(),
            home_meta_at: None,
            model_query: None,
            strip_settings_at: None,
            utilities: Default::default(),
            resources: Default::default(),
            home_lists: None,
            home_lists_at: std::time::Instant::now(),
            src_lang: "auto".into(),
            dst_lang: "hi".into(),
            import_multi_speaker: false,
            mapping_mode: String::new(),
        }
    }
}
fn rows(v: &Value) -> &[Value] {
    v.as_array().map(Vec::as_slice).unwrap_or(&[])
}
fn val<'a>(v: &'a Value, key: &str) -> &'a str {
    v[key].as_str().unwrap_or("")
}
fn folder(slug: &str) -> PathBuf {
    service::data_root().join("projects").join(slug)
}
fn valid_slug(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
}
fn mapping_mode_id(slug: &str) -> egui::Id {
    egui::Id::unique(("casting-mapping-mode", slug))
}
impl Studio {
    pub(super) fn can_add_speaker(&self) -> bool {
        self.mapping_mode == "human" && !self.slug.is_empty() && self.data.project["project"]["dubbing_workflow"] == "multi"
    }

    pub(super) fn add_speaker(&mut self, ctx: &egui::Context) {
        if self.can_add_speaker() {
            self.enqueue_edit(ctx, metadata_edits::Edit::CreateSpeaker);
        }
    }

    pub(super) fn request_pending(&self) -> bool {
        self.pending.is_some() || self.edits.active()
    }

    pub(crate) fn assignment_pending(&self) -> bool {
        self.edits.active()
    }

    pub(crate) fn defer_project_command(&mut self, id: &str, params: Value) -> bool {
        if !self.edits.active() { return false; }
        if self.edits.deferred_command.is_none() {
            self.edits.deferred_command = Some((id.to_owned(), params));
        }
        true
    }

    /// Show the mapping registry the toggle names without a request: both are
    /// read on every refresh, so switching is instant and loses nothing.
    fn sync_mapping(&mut self) {
        self.data.speakers = match self.mapping_mode.as_str() {
            "ai" => self.data.speakers_ai.clone(),
            "human" => self.data.speakers_human.clone(),
            _ => self.data.speakers.clone(),
        };
        self.redraw_edits();
    }

    pub(super) fn set_mapping_mode(&mut self, ctx: &egui::Context, mode: &str) {
        if mode != "ai" && mode != "human" || self.mapping_mode == mode {
            return;
        }
        self.mapping_mode = mode.to_owned();
        ctx.data_mut(|d| d.insert_persisted(mapping_mode_id(&self.slug), mode.to_owned()));
        self.speaker.clear();
        self.sync_mapping();
    }

    /// Called once per load: honour the project's last choice, else show the
    /// mapping that is actually in use (a manual map exists only once edited
    /// or published; otherwise the detected one is the truth).
    fn resolve_mapping_mode(&mut self, ctx: &egui::Context) {
        if !self.mapping_mode.is_empty() || self.slug.is_empty() {
            self.sync_mapping();
            return;
        }
        let saved = ctx.data_mut(|d| d.get_persisted::<String>(mapping_mode_id(&self.slug))).unwrap_or_default();
        let human = &self.data.speakers_human;
        let human_in_use = human["revision"].as_u64().unwrap_or(0) > 0
            || human["published_revision"].is_number()
            || !rows(&human["speakers"]).is_empty();
        self.mapping_mode = match saved.as_str() {
            "ai" | "human" => saved,
            _ if human_in_use => "human".into(),
            _ => "ai".into(),
        };
        self.sync_mapping();
    }

    fn draft_write(&self) -> Option<(String, Value)> {
        if !valid_slug(&self.slug) || !valid_slug(&self.selected) {
            return None;
        }
        let route = format!("/api/projects/{}/script/line/{}", self.slug, self.selected);
        Some((route, json!({"target_text":self.draft, "expected_revision":self.draft_revision})))
    }

    fn clear_project(&mut self) {
        self.slug.clear();
        self.mapping_mode.clear();
        self.new_input = false;
        self.stem_modified = [None; 2];
        self.mixing_plan = None;
        self.timing_sequence = None;
        self.last_edit = None;
        self.fit_result = None;
        self.fit_applied = false;
        self.fit_error.clear();
        self.cut_message.clear();
        self.history = Value::Null;
        self.exchange = Default::default();
        self.selected.clear();
        self.selected_dialogues.clear();
        self.impact_report = Value::Null;
        self.speaker.clear();
        self.draft.clear();
        self.original.clear();
        self.draft_revision = Value::Null;
        self.audition_query = None;
    }

    fn request(&mut self, ctx: &egui::Context, work: impl FnOnce(&Api) -> Result<(String, bool), String> + Send + 'static) {
        self.request_with_scope(ctx, Scope::Full, work);
    }

    fn request_with_scope(&mut self, ctx: &egui::Context, scope: Scope, work: impl FnOnce(&Api) -> Result<(String, bool), String> + Send + 'static) {
        if self.request_pending() {
            return;
        }
        if let Some(api) = self.api.clone() {
            let history_epoch = self.history_epoch.load(std::sync::atomic::Ordering::SeqCst);
            let current = self.slug.clone();
            let seed = self.data.clone();
            let mapping_mode = self.mapping_mode.clone();
            self.pending = Some(Pending::spawn(ctx, move || {
                let (slug, open) = work(&api)?;
                // Never seed a different project's documents into this read.
                let seed = if slug == current { seed } else { Data::default() };
                let (data, problems) = match scope {
                    Scope::Full => read(&api, &slug, seed, &mapping_mode),
                    Scope::Progress => read_progress(&api, &slug, seed),
                    Scope::Tts => {
                        let mut data = seed;
                        let mut problems = Vec::new();
                        let route = format!("/api/projects/{slug}");
                        fetch(&api, &route, &mut data.project, &mut problems);
                        fetch(&api, &format!("{route}/tts/config"), &mut data.tts_settings, &mut problems);
                        (data, problems)
                    }
                };
                let stems = ["vocals", "background"].map(|name| {
                    if !valid_slug(&slug) {
                        return None;
                    }
                    folder(&slug).join("work/separation").join(format!("{name}.wav"))
                        .metadata().ok().filter(|item| item.is_file() && item.len() > 44).and_then(|item| item.modified().ok())
                });
                Ok(Update { data, slug, open, stems, history_epoch, problems })
            }));
        }
    }
    fn refresh(&mut self, ctx: &egui::Context) {
        self.last_refresh = std::time::Instant::now();
        let slug = self.slug.clone();
        self.request(ctx, move |_| Ok((slug, false)))
    }
    fn act(&mut self, ctx: &egui::Context, method: &'static str, suffix: &str, body: Value) {
        let slug = self.slug.clone();
        if !valid_slug(&slug) {
            return;
        }
        if self.edits.active() {
            self.message = "Finish saving the pending assignments before changing project settings or starting processing.".into();
            return;
        }
        self.impact_report = Value::Null;
        self.publishing_mapping = suffix.starts_with("speakers/validate?") && self.pending.is_none();
        let route = format!("/api/projects/{slug}/{suffix}");
        let tts_only = suffix == "settings" && body.as_object().is_some_and(|values| {
            values.keys().all(|key| matches!(key.as_str(), "expected_revision" | "tts_engine" | "tts_options"))
        });
        self.request_with_scope(ctx, if tts_only { Scope::Tts } else { Scope::Full }, move |api| {
            api.send(method, &route, body)?;
            Ok((slug, false))
        })
    }
    fn poll(&mut self, ctx: &egui::Context) {
        self.utilities.poll(ctx, self.api.as_ref(), self.overlay, &mut self.data.jobs);
        self.utilities.voices.poll(&mut self.data.voices);
        if let Some(result) = self.home_lists.as_ref().and_then(Pending::poll) {
            self.home_lists = None;
            if self.home && self.pending.is_none() && let Ok((projects, jobs)) = result {
                self.data.projects = projects;
                self.data.jobs = jobs;
            }
        }
        if self.home && self.overlay != Some("Jobs") && self.pending.is_none() && self.project_switch.is_none() && let Some(api) = self.api.clone() {
            ctx.request_repaint_after(std::time::Duration::from_secs(2));
            if self.home_lists.is_none() && self.home_lists_at.elapsed().as_secs() >= 5 {
                self.home_lists_at = std::time::Instant::now();
                self.home_lists = Some(Pending::spawn(ctx, move || Ok((api.get("/api/projects")?, api.get("/api/jobs")?))));
            }
        }
        if let Some(result) = self.impact.as_ref().and_then(Pending::poll) {
            self.impact = None;
            match result {
                Ok((slug, report)) if self.slug == slug => self.impact_report = report,
                Err(e) => self.message = e,
                _ => {}
            }
        }
        if let Some(result) = self.detail_query.as_ref().and_then(Pending::poll) {
            self.detail_query = None;
            match result {
                Ok((project, line, v)) if self.slug == project && self.selected == line => self.history = v,
                Err(e) => self.message = e,
                _ => {}
            }
        }
        if let Some(result) = self.tts_catalog.as_ref().and_then(Pending::poll) {
            self.tts_catalog = None;
            match result {
                Ok(value) => self.data.engines = value,
                Err(error) => self.data.engines = json!({"error": error}),
            }
        }
        if self.page == "Script & Dub" && !self.home && self.tts_catalog.is_none() && self.data.engines.is_null()
            && let Some(api) = self.api.clone()
        {
            self.tts_catalog = Some(Pending::spawn(ctx, move || api.get("/api/tts/engines")));
        }
        self.poll_project_events(ctx);
        if !self.launched {
            self.launched = true;
            self.startup = Some(Pending::spawn(ctx, Server::start));
        }
        if let Some(result) = self.startup.as_ref().and_then(Pending::poll) {
            self.startup = None;
            match result {
                Ok((s, url)) => {
                    self.server = Some(s);
                    self.api = Some(Api::new(&url));
                    self.refresh(ctx);
                    let setup = egui::Id::unique("dubforge-alpha-setup-seen");
                    if service::root().join("dubforge-alpha.txt").is_file()
                        && !ctx.data_mut(|data| data.get_persisted::<bool>(setup)).unwrap_or(false)
                    {
                        self.overlay = Some("Settings");
                        self.utilities.refresh_setup(ctx, self.api.as_ref());
                        ctx.data_mut(|data| data.insert_persisted(setup, true));
                    }
                }
                Err(e) => self.message = e,
            }
        }
        if let Some(result) = self.separation_query.as_ref().and_then(Pending::poll) {
            self.separation_query = None;
            match result {
                Ok(v) => self.separation_models = v,
                Err(e) => self.separation_models = json!({"error":e}),
            }
        }
        if let Some(result) = self.model_query.as_ref().and_then(Pending::poll) {
            self.model_query = None;
            match result {
                Ok(v) => self.data.models = v,
                Err(e) => self.message = e,
            }
        }
    }

    fn poll_project_events(&mut self, ctx: &egui::Context) {
        use std::time::Duration;

        if self.home || self.voice_studio || self.transcription.open || !valid_slug(&self.slug) {
            self.events = None;
            self.event_refresh = None;
            return;
        }
        if self.events.as_ref().is_none_or(|event| event.slug != self.slug) && let Some(api) = self.api.clone() {
            self.events = Some(project_events::Subscription::start(api, ctx.clone(), self.slug.clone()));
            self.event_refresh = Some(Scope::Full);
        }
        if let Some(scope) = self.events.as_ref().and_then(project_events::Subscription::take) {
            self.event_refresh = self.event_refresh.max(Some(scope));
        }
        let active = rows(&self.data.jobs["jobs"]).iter().any(|job| {
            job["slug"] == self.slug && matches!(job["status"].as_str(), Some("running" | "queued"))
        });
        let elapsed = self.last_refresh.elapsed();
        let observing_analysis = active && self.page == "AI Visual";
        let full_fallback = if observing_analysis { Duration::from_millis(650) }
            else if active { Duration::from_secs(6) } else { Duration::from_secs(30) };
        ctx.request_repaint_after(full_fallback.saturating_sub(elapsed).max(Duration::from_millis(250)));
        if elapsed >= full_fallback {
            self.event_refresh = self.event_refresh.max(Some(if observing_analysis { Scope::Progress } else { Scope::Full }));
        }
        if !self.request_pending() && self.project_switch.is_none() && elapsed >= Duration::from_millis(550)
            && let Some(scope) = self.event_refresh.take()
        {
            self.last_refresh = std::time::Instant::now();
            let slug = self.slug.clone();
            self.request_with_scope(ctx, scope, move |_| Ok((slug, false)));
        } else if self.event_refresh.is_some() {
            ctx.request_repaint_after(Duration::from_millis(550));
        }
    }
}
pub(crate) fn script_history_blocked(studio: &Studio) -> bool {
    studio.draft != studio.original || workflow_ui::conflicting_job(studio)
}
/// Delete on the Script and Dub timeline archives the selected takes: the review lanes own
/// the selection on that page, so the Timeline's Clear means this there, never a FilmCraft clip.
pub(crate) fn remove_selected_takes(app: &mut FilmcraftApp) {
    workflow_ui::remove_selected(app);
}
/// Whether the Script and Dub review lanes hold a selection the delete shortcut acts on.
pub(crate) fn takes_selected(app: &FilmcraftApp) -> bool {
    !app.studio.selected_dialogues.is_empty()
}

pub(crate) fn review_take_lane(track: &filmcraft_project::Track, project: &filmcraft_project::Project, slug: &str) -> bool {
    sequence::review_take_lane(track, project, slug)
}

fn switch(app: &mut FilmcraftApp, page: &'static str) {
    switch_to(app, page, None);
}

fn enter_export(app: &mut FilmcraftApp) {
    if !app.studio.slug.is_empty() {
        let s = &app.session;
        let target = s.state.active_sequence.filter(|id| sequence::valid_edit(s, *id))
            .or(app.studio.last_edit.filter(|id| sequence::valid_edit(s, *id)))
            .or_else(|| sequence::working_edit(s, &app.studio.slug).filter(|id| sequence::valid_edit(s, *id)));
        let Some(target) = target else {
            switch(app, "Edit");
            app.studio.message = "Create an Edit sequence before exporting.".into();
            return;
        };
        app.studio.last_edit = Some(target);
        // Export reads the native sequence without adding a tab to the Timeline.
        app.stop_for_scrub();
        app.session.state.active_sequence = Some(target);
        app.session.fix_state();
        app.session.bump_view();
    }
    app.studio.home = false;
    app.ui.mode = crate::state::Mode::Export;
}

pub(super) fn fresh_working_edit(app: &mut FilmcraftApp) {
    let slug = &app.studio.slug;
    let source = val(&app.studio.data.project["project"]["source"], "video_path");
    let ready = workflow_ui::ready(&app.studio);
    let segments = if ready { &app.studio.data.segments } else { &Value::Null };
    let takes = if ready { &app.studio.data.takes } else { &Value::Null };
    match sequence::fresh_edit(&mut app.session, slug, source, segments, takes) {
        Ok((edit, cut_issue)) => {
            app.studio.message = if ready { cut_issue.unwrap_or_default() } else { String::new() };
            app.studio.last_edit = Some(edit);
            switch_to(app, "Edit", Some(edit));
        }
        Err(error) => app.studio.message = error,
    }
}

fn switch_to(app: &mut FilmcraftApp, page: &'static str, selected_edit: Option<filmcraft_project::ItemId>) {
    sequence::stop_audition(app);
    app.studio.strip_settings_at = None;
    if app.studio.voice_studio {
        // Leaving the standalone workspace must never leave its preview playing
        // over the dubbing timeline, and the project it re-opens gets a fresh read.
        voice_studio::leave(app);
        app.studio.voice_studio = false;
        app.studio.event_refresh = Some(Scope::Full);
    }
    if (app.studio.page == "Script & Dub") != (page == "Script & Dub") {
        app.stop_for_scrub();
    }
    let old = app.ui.workspace.clone();
    if let Ok(saved) = dock::SavedWorkspace::new(&old, &app.ui.dock) {
        let mut prefs = app.workspaces.clone();
        prefs.saved.retain(|s| s.name != old);
        prefs.saved.push(saved);
        if let Err(e) = app.set_workspaces(prefs) {
            app.studio.message = e;
            return;
        }
    }
    if app.studio.page == "Edit" && app.ui.mode != Mode::Export
        && let Some(id) = app.session.state.active_sequence.filter(|id| sequence::valid_edit(&app.session, *id))
        && app.session.state.open_sequences.contains(&id)
    {
        app.studio.last_edit = Some(id);
    }
    if !(page == "Prepare" && app.studio.new_input)
        && let Some((_, review, edit)) = app.session.project.dubbing_sequences.as_ref()
    {
        let playhead = app.session.playhead();
        let s = &app.session;
        let target = if page == "Edit" {
            let open = |id: &filmcraft_project::ItemId| s.state.open_sequences.contains(id) && sequence::valid_edit(s, *id);
            selected_edit.filter(open)
                .or(s.state.active_sequence.filter(open))
                .or(app.studio.last_edit.filter(open))
                .or(Some(*edit).filter(open))
                .or_else(|| s.state.open_sequences.iter().rev().copied().find(open))
        } else {
            Some(*review).filter(|id| s.project.sequence(*id).is_some())
        };
        if app.session.state.active_sequence != target {
            if let Some(target) = target {
                if let Err(error) = app.session.execute("sequence.open", json!({"item":target.0})) {
                    app.studio.message = error.to_string();
                }
                app.session.set_playhead(playhead);
            } else {
                app.session.state.active_sequence = None;
                app.session.fix_state();
                app.session.bump_view();
            }
        }
    }
    app.studio.home = false;
    if page != "Prepare" {
        app.studio.new_input = false;
    }
    app.studio.page = page;
    if !app.studio.slug.is_empty() && !app.studio.new_input && saved_page(app, &app.studio.slug) != Some(page) {
        let mut prefs = app.session.prefs.clone();
        prefs.general.dubforge_project_pages.insert(app.studio.slug.clone(), page.into());
        if let Err(error) = app.session.set_prefs(prefs) {
            app.studio.message = format!("Could not remember the project workspace: {error}");
        }
    }
    app.studio.tab = 0;
    app.ui.mode = Mode::Edit;
    app.set_workspace(if page == "Edit" { "Editing" } else { page });
    if page == "Edit" && !app.studio.slug.is_empty() {
        app.show_panel(PanelKind::DubDialogue);

    }
}

/// Show the Home screen from any workspace. Voice Studio stops its preview and
/// is left closed; its draft and generated takes stay on disk.
pub(super) fn show_home(app: &mut FilmcraftApp) {
    transcription::leave(app);
    if app.studio.voice_studio {
        voice_studio::leave(app);
        app.studio.voice_studio = false;
    }
    sequence::stop_audition(app);
    app.studio.home = true;
}

fn saved_page(app: &FilmcraftApp, slug: &str) -> Option<&'static str> {
    let saved = app.session.prefs.general.dubforge_project_pages.get(slug)?;
    PAGES.into_iter().find(|page| *page == saved)
}
fn bind(app: &mut FilmcraftApp, u: &Update) -> Result<(), String> {
    if !valid_slug(&u.slug) {
        return Err("Invalid dubbing project identifier.".into());
    }
    let path = folder(&u.slug).join("studio.fcproj");
    let run = |session: &mut filmcraft_engine::Session, id: &str, params: Value| session.execute(id, params).map_err(|e| e.to_string());
    let created = !path.exists();
    if created {
        // Use the normal engine commands to prepare the new file before replacing the open document.
        let pj = &u.data.project["project"];
        let media = val(&pj["source"], "video_path");
        if !std::path::Path::new(media).is_file() {
            return Err("The primary video is missing.".into());
        }
        let mut next = filmcraft_engine::Session::new(app.session.services.clone());
        run(&mut next, "file.newProject", json!({"name":val(pj,"name")}))?;
        let import = run(&mut next, "file.import", json!({"paths":[media]}))?;
        let id = import["items"][0].as_u64().ok_or_else(|| format!("Media import failed: {}", import["errors"]))?;
        run(&mut next, "file.newSequenceFromClip", json!({"items":[id]}))?;
        let edit = next.state.active_sequence.ok_or("Project has no edit sequence.")?;
        let name = sequence::next_edit_name(&next);
        run(&mut next, "file.newSequenceFromClip", json!({"items":[id]}))?;
        let review = next.state.active_sequence.ok_or("Could not create the review sequence.")?;
        next.edit("Link dubbing project", |p, _| {
            if let Some(i) = p.item_mut(review) {
                i.name = "Source review".into();
            }
            if let Some(i) = p.item_mut(edit) {
                i.name = name;
            }
            p.dubbing_sequences = Some((u.slug.clone(), review, edit));
            Ok(())
        }).map_err(|e| e.to_string())?;
        sequence::add_stems(&mut next, &u.slug)?;
        edit_foundation::init(&mut next, &u.slug, Some(filmcraft_project::ItemId(id))).map_err(|e| e.to_string())?;
        edit_foundation::sync_sources(&mut next, &u.slug).map_err(|e| e.to_string())?;
        run(&mut next, "file.saveAs", json!({"path":path}))?;
    }
    run(&mut app.session, "file.open", json!({"path":path}))?;
    let selected_edit = app.session.state.active_sequence.filter(|id| app.session.project.dubbed_edit_for(*id).is_some());
    let default_page = match app.session.project.dubbing_sequences.as_ref() {
        Some(_) if !created && selected_edit.is_some() => "Edit",
        Some(_) => "Prepare",
        None => "Edit",
    };
    let page = saved_page(app, &u.slug).unwrap_or(default_page);
    sequence::stop_audition(app);
    app.studio.clear_project();
    app.studio.slug.clone_from(&u.slug);
    app.studio.overlay = None;
    if page == "Edit" && let Some(selected) = selected_edit {
        switch_to(app, page, Some(selected));
    } else {
        switch(app, page);
    }
    Ok(())
}
pub(super) fn navigation(app: &mut FilmcraftApp, ui: &mut Ui, body: Rect) -> Rect {
    let t = app.tokens;
    let ctx = ui.ctx().clone();
    if app.studio.home {
        update_home_focus_source(&ctx);
    }
    app.studio.poll(&ctx);
    sequence::poll_audition(app, &ctx);
    cloud_ui::poll(app, &ctx);
    voice_studio::poll(app, &ctx);
    transcription::poll(app, &ctx);
    prepare_history::poll(app, &ctx);
    if let Some(result) = app.studio.pending.as_ref().and_then(Pending::poll) {
        app.studio.pending = None;
        app.studio.publishing_mapping = false;
        app.studio.message.clear();
        match result {
            Ok(u) if u.history_epoch != app.studio.history_epoch.load(std::sync::atomic::Ordering::SeqCst) => {
                app.studio.refresh(&ctx);
            }
            Ok(u) if !u.open || project_switch::finish_open(app).and_then(|()| bind(app, &u)).map_err(|e| app.studio.message = e).is_ok() => {
                // A failed sub-request is a notice, never a fabricated payload.
                if let Some(problem) = u.problems.first()
                    && app.studio.message != *problem
                {
                    app.studio.message = problem.clone();
                }
                if app
                        .session
                        .project
                        .dubbing_sequences
                        .as_ref()
                        .is_some_and(|(id, _, _)| id == &u.slug)
                    && let Err(error) = prepare_history::apply(app, &u)
                {
                    app.studio.message = error;
                }
                let current_history = u.history_epoch == app.studio.history_epoch.load(std::sync::atomic::Ordering::SeqCst);
                if !current_history {
                    app.studio.event_refresh = Some(Scope::Full);
                }
                if current_history
                    && sequence::working_edit(&app.session, &u.slug).is_some()
                    && u.data.takes["takes"].is_array()
                    && !u.data.segments.is_null()
                {
                    let workflow = &u.data.segments["workflow"];
                    let explanation = u.data.project["project"]["ai_visual_mode"] == "explanation";
                    let ready = workflow["ready"] == true && (workflow["narration"] == true) == explanation;
                    let take_rows = if ready { rows(&u.data.takes["takes"]) } else { &[] };
                    if let Err(error) = sequence::sync_raw_review(&mut app.session, &u.slug, take_rows) {
                        app.studio.message = error;
                    }
                    if ready {
                        match sequence::sync_edit_takes(&mut app.session, &u.slug, rows(&u.data.segments["lines"]), take_rows, rows(&u.data.takes["retired"])) {
                            Ok(review) if !review.is_empty() => {
                                app.studio.message = format!("{}: take changes need review in Edit. Existing clips were kept.", review.join(", "));
                            }
                            Err(error) => app.studio.message = error,
                            _ => {}
                        }
                    }
                }
                app.studio.slug = u.slug;
                app.studio.stems = u.stems.map(|stamp| stamp.is_some());
                let models = std::mem::take(&mut app.studio.data.models);
                let engines = std::mem::take(&mut app.studio.data.engines);
                app.studio.data = u.data;
                app.studio.data.models = models;
                app.studio.data.engines = engines;
                app.studio.resolve_mapping_mode(&ctx);
                let script = &app.studio.data.script["script"];
                if let Some(row) = rows(&script["lines"]).iter().find(|r| val(r, "line_id") == app.studio.selected) {
                    let saved = row["target_tagged_text"].as_str().or(row["target_text"].as_str()).unwrap_or("");
                    if saved == app.studio.draft || app.studio.draft == app.studio.original {
                        app.studio.draft = saved.into();
                        app.studio.original = saved.into();
                        app.studio.draft_revision = script["revision"].clone();
                    }
                }
            }
            Ok(_) => {}
            Err(e) => {
                project_switch::request_failed(app);
                app.studio.message = e;
            }
        }
    }
    metadata_edits::poll(app, &ctx);
    project_switch::poll(app, &ctx);
    production::casting_key(app, &ctx);
    if !app.studio.slug.is_empty() && app.session.path.as_ref().map(PathBuf::from) != Some(folder(&app.studio.slug).join("studio.fcproj")) {
        sequence::stop_audition(app);
        app.studio.clear_project();
        app.studio.data = Data::default();
        app.studio.refresh(&ctx);
    }
    let bar_h = if app.studio.home { 52. } else { 48. };
    let bar = Rect::from_min_max(body.min, egui::pos2(body.right(), body.top() + bar_h));
    ui.painter().rect_filled(
        bar,
        0.,
        t.header_bg,
    );
    if app.studio.home {
        ui.painter().line_segment(
            [bar.left_bottom(), bar.right_bottom()],
            egui::Stroke::new(1., t.control_border),
        );
    }
    let mut nav = ui.new_child(UiBuilder::new().id_salt("studio-nav").max_rect(bar.shrink2(egui::vec2(16., 0.))));
    // Where the page row ends: the document title is centred between it and the workspace name.
    let mut left_end = bar.left();
    let mut menus_visible = false;
    nav.set_clip_rect(nav.clip_rect().intersect(bar));
    nav.horizontal_centered(|ui| {
        if app.studio.home {
            let (r, response) = ui.allocate_exact_size(egui::vec2(190., 34.), egui::Sense::click());
            let badge = Rect::from_center_size(egui::pos2(r.left() + 15., r.center().y), egui::vec2(30., 30.));
            ui.painter().rect_filled(badge, 8., egui::Color32::from_rgb(63, 107, 240));
            crate::icons::paint(ui.painter(), badge.shrink(7.), crate::icons::Icon::Play, egui::Color32::WHITE);
            ui.painter().text(
                egui::pos2(badge.right() + 9., r.center().y),
                egui::Align2::LEFT_CENTER,
                "DubCraft Studio",
                home_semibold(16.5),
                t.text,
            );
            app.auto.add("studio.Home", r, "Home");
            if response.on_hover_text("Studio home").clicked() {
                show_home(app);
            }
        } else {
            // One Home control, in the slot the brand button used to fill. The FilmCraft strip's
            // Home icon is the same destination, so the copy that only existed to duplicate it is
            // no longer drawn.
            let (hit, home) = ui.allocate_exact_size(egui::vec2(32., 30.), egui::Sense::click());
            let home = home.on_hover_text("Studio home");
            if home.hovered() {
                ui.painter().rect_filled(hit, 4., app.tokens.hover);
            }
            let icon = Rect::from_center_size(hit.center(), egui::vec2(18., 18.));
            crate::icons::paint(ui.painter(), icon, crate::icons::Icon::Home, if home.hovered() { app.tokens.text } else { app.tokens.icon });
            app.auto.add("studio.Home", hit, "Home");
            if home.clicked() {
                show_home(app);
            }
        }
        let standalone = app.studio.voice_studio || app.studio.transcription.open;
        if !app.studio.home && standalone {
            ui.separator();
            let title = if app.studio.transcription.open { "Transcription Studio" } else { "Voice Studio" };
            ui.label(egui::RichText::new(title).strong().size(15.));
        } else if !app.studio.home {
            ui.separator();
            let details = &app.studio.data.project["project"];
            let name = val(details, "name");
            let project = ui
                .add_sized([144., 28.], egui::Button::new(if name.is_empty() || app.studio.new_input { "Projects…" } else { name }).truncate())
                .on_hover_ui(|ui| {
                    if app.studio.new_input || name.is_empty() {
                        ui.label("Switch project");
                        return;
                    }
                    ui.strong(name);
                    let source = &details["source"];
                    let path = std::path::Path::new(val(source, "video_path"));
                    if let Some(filename) = path.file_name() {
                        ui.label(filename.to_string_lossy());
                    }
                    let review = app.session.project.dubbing_sequences.as_ref()
                        .filter(|(slug, _, _)| slug == &app.studio.slug)
                        .and_then(|(_, review, _)| app.session.project.sequences().find(|item| item.id == *review))
                        .and_then(|item| item.as_sequence());
                    if let Some((width, height, fps, duration)) = source["width"].as_u64()
                        .zip(source["height"].as_u64()).zip(source["fps"].as_f64()).zip(source["duration_s"].as_f64())
                        .map(|(((width, height), fps), duration)| (width, height, fps, duration))
                        .or_else(|| review.map(|seq| (u64::from(seq.settings.width), u64::from(seq.settings.height),
                            seq.settings.frame_rate.as_f64(), seq.duration().seconds())))
                    {
                        ui.weak(format!("{width} × {height} · {fps:.2} fps · {duration:.1} s"));
                    }
                });
            app.auto.add_response("studio.project.header", &project, "Switch project");
            if project.clicked() {
                app.studio.overlay = Some("Projects");
            }
            ui.separator();
            let exporting = app.ui.mode == crate::state::Mode::Export;
            for page in PAGES {
                let r = ui.add(egui::Button::selectable(!exporting && app.studio.page == page, page).min_size(egui::vec2(62., 29.)));
                app.auto.add(&format!("studio.{page}"), r.rect, page);
                if r.clicked() {
                    switch(app, page);
                }
            }
            // Export follows the workflow pages and opens the existing native Export screen.
            let export = ui.add(egui::Button::selectable(exporting, "Export").min_size(egui::vec2(70., 29.)));
            app.auto.add("studio.Export", export.rect, "Export");
            if export.clicked() { enter_export(app); }
            // Inline editing menus: the Edit workspace only, and only where FilmCraft's strip would
            // have drawn them. The chevron reveals the existing menus inside this same row.
            if !app.studio.home && app.studio.page == "Edit" && app.ui.mode != Mode::Export && app.ui.show_menu_bar {
                let (hit, toggle) = ui.allocate_exact_size(egui::vec2(24., 29.), egui::Sense::click());
                let toggle = toggle.on_hover_text("Editing menus");
                let menus = crate::header::inline_menus(app, ui, &toggle);
                menus_visible = menus.width() > 0.0;
                if toggle.hovered() {
                    ui.painter().rect_filled(hit, 4., app.tokens.hover);
                }
                crate::icons::paint(
                    ui.painter(),
                    Rect::from_center_size(hit.center(), egui::vec2(13., 13.)),
                    if app.studio.menu_open { crate::icons::Icon::ChevronLeft } else { crate::icons::Icon::ChevronRight },
                    if toggle.hovered() { app.tokens.text } else { app.tokens.icon },
                );
                app.auto.add("studio.menu.toggle", hit, "Editing menus");
                left_end = menus.right().max(hit.right());
            }
        }
        if !menus_visible && (app.studio.home || standalone || app.studio.page != "Edit" || app.ui.mode == Mode::Export) {
            app.studio.menu_open = false;
        }
        let left_end = left_end.max(ui.min_rect().right());
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            if app.studio.home {
                ui.spacing_mut().item_spacing.x = 8.;
            }
            // With the editing menus open the row belongs to them; the dubbing utilities and the
            // workspace controls return as soon as there is room for both.
            if menus_visible && ui.available_width() < 700. {
                return;
            }
            let labels = ["Jobs", "Settings", "Voice Library", "Models", "Projects"];
            let mut active_utility = None;
            let compact = !app.studio.home && ui.available_width() < 510.;
            if compact {
                let button = ui.menu_button("Studio ▾", |ui| {
                    for label in &labels[..4] {
                        let response = ui.button(*label);
                        app.auto.add_response(&format!("studio.utility.{label}"), &response, label);
                        if response.clicked() {
                            active_utility = Some(*label);
                            ui.close();
                        }
                    }
                });
                app.auto.add_response("studio.utility.menu", &button.response, "Studio utilities");
            }
            for label in labels.into_iter().filter(|_| !compact) {
                if label == "Projects" && !app.studio.home {
                    continue;
                }
                let clicked = if app.studio.home {
                    let (width, icon) = match label {
                        "Projects" => (96., crate::icons::Icon::Folder),
                        "Models" => (88., crate::icons::Icon::Grid),
                        "Voice Library" => (128., crate::icons::Icon::Mic),
                        "Settings" => (98., crate::icons::Icon::Gear),
                        _ => (74., crate::icons::Icon::ListView),
                    };
                    let (hit, response) = ui.allocate_exact_size(egui::vec2(width, 33.), egui::Sense::click());
                    let (hover, press, pull) = home_motion(&response, hit, response.hovered(), 1.3);
                    let r = hit.translate(egui::vec2(0., press - hover)).shrink(press * 0.6);
                    let selected = app.studio.overlay == Some(label);
                    home_button_surface(t, ui.painter(), r, 0., hover.max(if selected { 0.65 } else { 0. }), press);
                    let ink = mix(t.text_dim, t.text, 0.55 + 0.45 * hover);
                    let r = r.translate(pull);
                    crate::icons::paint(
                        ui.painter(),
                        Rect::from_center_size(egui::pos2(r.left() + 20., r.center().y), egui::vec2(16., 16.)),
                        icon,
                        ink,
                    );
                    ui.painter().text(
                        egui::pos2(r.left() + 34., r.center().y),
                        egui::Align2::LEFT_CENTER,
                        label,
                        home_medium(12.5),
                        ink,
                    );
                    app.auto.add(&format!("studio.utility.{label}"), hit, label);
                    response.on_hover_cursor(egui::CursorIcon::PointingHand).clicked()
                } else {
                    let r = ui.button(label);
                    app.auto.add(&format!("studio.utility.{label}"), r.rect, label);
                    r.clicked()
                };
                if clicked {
                    active_utility = Some(label);
                }
            }
            if let Some(label) = active_utility {
                app.studio.overlay = Some(label);
                if label == "Models" {
                    utilities::refresh_models(&mut app.studio, &ctx);
                } else if label == "Settings" {
                    app.studio.utilities.refresh_setup(&ctx, app.studio.api.as_ref());
                } else {
                    app.studio.refresh(&ctx);
                }
            }
            if !app.studio.home && !standalone {
                // FilmCraft's quick actions, appearance switch, workspaces menu and workspace
                // name are drawn against the row's remaining space, left of the utilities.
                let avail = ui.available_rect_before_wrap();
                let width = avail.width().min(560.);
                let monitor_width = if width >= 375. { resources::STRIP_WIDTH } else if width >= 142. { 24. } else { 0. };
                let cluster = Rect::from_min_max(egui::pos2(avail.right() - width, bar.top()), egui::pos2(avail.right(), bar.bottom()));
                let name = crate::header::right_cluster(app, ui, cluster, monitor_width);
                if !menus_visible {
                    crate::header::document_title(app, ui, bar, left_end, name.min.x);
                }
            } else {
                let width = if ui.available_width() >= resources::STRIP_WIDTH { resources::STRIP_WIDTH } else { 28. };
                let (slot, _) = ui.allocate_exact_size(egui::vec2(width, 28.), egui::Sense::hover());
                resources::show(app, ui, slot);
            }
        });
    });
    if app.studio.edits.error.is_some() || !app.studio.message.is_empty() {
        let warning = Rect::from_min_size(egui::pos2(body.left(), bar.bottom()), egui::vec2(body.width(), 26.));
        let mut banner = ui.new_child(UiBuilder::new().id_salt("studio-notice").max_rect(warning).layout(egui::Layout::left_to_right(egui::Align::Center)));
        let msg = if let Some(error) = &app.studio.edits.error {
            format!("Assignments are pending. {error}")
        } else {
            app.studio.message.clone()
        };
        if app.studio.edits.error.is_some() {
            let retry = banner.small_button("Retry save");
            app.auto.add_response("studio.assignment.retry", &retry, "Retry save");
            if retry.clicked() {
                app.studio.edits.error = None;
                ctx.request_repaint();
            }
            if banner.small_button("Review pending edits").clicked() {
                app.studio.edits.review_failure = true;
            }
        } else if banner.small_button("Dismiss").clicked() {
            app.studio.message.clear();
        }
        let notice = banner.add(egui::Label::new(msg.lines().next().unwrap_or("Processing failed")).truncate()).on_hover_text(&msg);
        app.auto.add("studio.notice", notice.rect, &msg);
    }
    metadata_edits::failure_dialog(app, &ctx);
    if let Some(title) = app.studio.overlay {
        let mut open = true;
        let mut window = egui::Window::new(title).open(&mut open).default_width(410.);
        if app.studio.home {
            window = window
                .id(egui::Id::unique(("home-utility", title)))
                .default_pos(egui::pos2((bar.right() - 450.).max(bar.left() + 16.), bar.bottom() + 10.))
                .collapsible(false)
                .frame(egui::Frame::window(ui.style()).fill(t.panel_bg).stroke(egui::Stroke::new(1., t.control_border)).corner_radius(12.));
        }
        let home_models = app.studio.home && title == "Models";
        if home_models {
            let bounds = body.shrink(8.);
            let maximum = bounds.size();
            let minimum = egui::vec2(310., 190.).min(maximum);
            let preferred = app.session.prefs.general.dubforge_models_size.unwrap_or([410., 420.]);
            let size = egui::vec2(preferred[0], preferred[1]).clamp(minimum, maximum);
            window = window.default_size(size).min_size(minimum).max_size(maximum).constrain_to(bounds).resizable(true).vscroll(true);
        }
        let shown = window.show(&ctx, |ui| {
            if app.studio.home {
                home_utility_style(t, ui);
            }
            if home_models {
                global_contents(app, ui, title);
            } else {
                global(app, ui, title);
            }
        });
        if home_models && let Some(shown) = shown {
            let rect = shown.response.rect;
            app.auto.add("studio.models.window", rect, "Models");
            let size = [rect.width().round(), rect.height().round()];
            if ctx.input(|input| input.pointer.any_released())
                && app.session.prefs.general.dubforge_models_size != Some(size)
            {
                let mut prefs = app.session.prefs.clone();
                prefs.general.dubforge_models_size = Some(size);
                if let Err(error) = app.session.set_prefs(prefs) {
                    app.studio.message = format!("Could not remember the Models window size: {error}");
                }
            }
        }
        if !open {
            if title == "Voice Library" { sequence::stop_audition(app); }
            app.studio.overlay = None
        }
    }
    project_switch::modal(app, &ctx);
    if !app.studio.message.is_empty() {
        app.ui.status = app.studio.message.clone();
    }
    Rect::from_min_max(
        egui::pos2(body.left(), bar.bottom() + if app.studio.edits.error.is_some() || !app.studio.message.is_empty() { 28. } else { 2. }),
        body.max,
    )
}
fn open_project(app: &mut FilmcraftApp, ctx: &egui::Context, slug: String) {
    if !valid_slug(&slug) {
        return;
    }
    if app.studio.slug == slug && app.studio.project_switch.is_none() {
        let page = saved_page(app, &slug).unwrap_or("Prepare");
        app.studio.overlay = None;
        app.studio.new_input = false;
        switch(app, page);
        return;
    }
    project_switch::begin(app, ctx, project_switch::Destination::Dubbing(slug));
}
fn projects(app: &mut FilmcraftApp, ui: &mut Ui, limit: usize) {
    let mut open = None;
    if limit == usize::MAX {
        ui.horizontal_wrapped(|ui| {
            let search = ui.add(egui::TextEdit::singleline(&mut app.studio.utilities.project_filter).hint_text("Search projects"));
            app.auto.add("studio.projects.search", search.rect, "Search projects");
            let create = ui.button("New Dubbing Project");
            app.auto.add("studio.projects.new", create.rect, "New Dubbing Project");
            if create.clicked() {
                app.studio.overlay = None;
                app.studio.new_input = true;
                switch(app, "Prepare");
            }
            let file = ui.button("Open project file…");
            app.auto.add("studio.projects.open-file", file.rect, "Open project file");
            if file.clicked() {
                project_switch::choose_file(app, ui.ctx(), false);
            }
        });
        ui.horizontal(|ui| {
            ui.label("Dub language for new projects");
            let language = ui.add(egui::TextEdit::singleline(&mut app.studio.dst_lang).desired_width(54.));
            app.auto.add_response("studio.projects.target_language", &language, "Dub language for new projects");
        });
    }
    let mut entries: Vec<_> = rows(&app.studio.data.projects["projects"]).iter().collect();
    if limit != usize::MAX {
        let recent = &app.session.prefs.general.recent_projects;
        entries.sort_by_key(|p| {
            let project = folder(val(p, "slug")).join("studio.fcproj");
            recent.iter().position(|s| std::path::Path::new(s) == project).unwrap_or(usize::MAX)
        });
    }
    let filter = app.studio.utilities.project_filter.trim().to_lowercase();
    if limit == usize::MAX {
        entries.retain(|project| ["name", "slug", "video_path"].iter().any(|key| val(project, key).to_lowercase().contains(&filter)));
        if entries.is_empty() {
            ui.weak(if filter.is_empty() { "No dubbing projects yet" } else { "No matching projects" });
        }
    }
    for p in entries.into_iter().take(limit) {
        let name = val(p, "name");
        let file = std::path::Path::new(val(p, "video_path")).file_name().unwrap_or_default().to_string_lossy();
        let width = ui.available_width();
        let r = ui
            .horizontal(|ui| {
                let (icon, _) = ui.allocate_exact_size(egui::vec2(30., 36.), egui::Sense::hover());
                crate::icons::paint(ui.painter(), icon.shrink(5.), crate::icons::Icon::Film, app.tokens.icon);
                let r = ui
                    .add_sized([(width - 195.).max(88.), 36.], egui::Button::new(if name.is_empty() { file.as_ref() } else { name }).truncate())
                    .on_hover_text(file.as_ref());
                ui.label(val(p, "stage"));
                ui.weak(val(p, "target_lang").to_uppercase());
                r
            })
            .inner;
        app.auto.add(&format!("studio.project.{}", val(p, "slug")), r.rect, name);
        if r.clicked() {
            open = Some(val(p, "slug").to_string())
        }
    }
    if let Some(slug) = open {
        open_project(app, ui.ctx(), slug)
    }
}
fn global(app: &mut FilmcraftApp, ui: &mut Ui, title: &str) {
    egui::ScrollArea::vertical().max_height(440.).show(ui, |ui| global_contents(app, ui, title));
}

fn global_contents(app: &mut FilmcraftApp, ui: &mut Ui, title: &str) {
    let t = app.tokens;
    match title {
        "Projects" => projects(app, ui, usize::MAX),
        "Settings" => utilities::settings(app, ui),
        "Models" => {
            cloud_ui::registry(app, ui);
            if ui.add_enabled(app.studio.model_query.is_none(), egui::Button::new("Refresh models")).clicked()
            {
                utilities::refresh_models(&mut app.studio, ui.ctx());
                app.studio.separation_models = Value::Null;
            }
            if app.studio.model_query.is_some() {
                ui.spinner();
            }
            utilities::runtime_settings(app, ui);
            let diagnostics = egui::CollapsingHeader::new("Separation model diagnostics").show(ui, |ui| {
                prepare::request_model_catalog(&mut app.studio, ui.ctx());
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
            app.auto.add_response("studio.models.separation_diagnostics", &diagnostics.header_response, "Separation model diagnostics");
            let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.);
            let retention = app.studio.data.models["retention_seconds"].as_u64().unwrap_or(300);
            for m in rows(&app.studio.data.models["models"]).to_vec() {
                let id = val(&m, "id");
                let state = utilities::model_state(&m, retention, now);
                if app.studio.home {
                    ui.add_space(3.);
                    let label = ui.label(egui::RichText::new(val(&m, "name")).font(home_semibold(14.)).color(t.text));
                    if ui.is_rect_visible(label.rect) {
                        app.auto.add(&format!("studio.models.entry.{id}"), label.rect, val(&m, "name"));
                    }
                    ui.label(egui::RichText::new(state).size(12.).color(t.text_dim));
                } else {
                    let row = ui.label(format!("{}    {}", val(&m, "name"), state));
                    if ui.is_rect_visible(row.rect) {
                        app.auto.add(&format!("studio.models.entry.{id}"), row.rect, &format!("{}: {state}", val(&m, "name")));
                    }
                }
                if let Some(note) = m["availability_note"].as_str().filter(|s| !s.is_empty()) {
                    ui.weak(note);
                }
                if let Some(free) = m["vram_free_mb"].as_u64() {
                    ui.weak(format!("{free} MiB free"));
                }
                if m["manual_supported"] == true {
                    // A server another process started cannot be stopped from here.
                    let shared = matches!(m["state"].as_str(), Some("shared" | "owned by another server"));
                    let action = if shared {
                        Some(("Unload", "unload"))
                    } else if m["resident"] == true && m["active_jobs"].as_u64().unwrap_or(0) == 0 {
                        Some(("Unload", "unload"))
                    } else if m["resident"] != true && m["available"] == true {
                        Some(("Load", "load"))
                    } else {
                        None
                    };
                    if let Some((label, action)) = action {
                        let enabled = !shared && app.studio.model_query.is_none() && app.studio.api.is_some();
                        let button = ui.add_enabled(enabled, egui::Button::new(label).small());
                        app.auto.add_response(&format!("studio.models.action.{id}.{action}"), &button, label);
                        let button = if shared {
                            button.on_hover_text("Started by another server. Unload it there, or wait for its retention.")
                        } else {
                            button
                        };
                        if let (true, Some(api)) = (button.clicked(), app.studio.api.clone()) {
                            let url = format!("/api/models/runtime/{id}/{action}");
                            app.studio.model_query = Some(Pending::spawn(ui.ctx(), move || {
                                api.send("POST", &url, json!({}))?;
                                api.get("/api/models/runtime")
                            }));
                        }
                    }
                }
                ui.separator();
            }
            utilities::model_catalog(app, ui);
        }
        "Voice Library" => voices::draw(app, ui),
        "Jobs" => utilities::jobs(app, ui),
        _ => {}
    }
    if app.studio.api.is_none() {
        ui.label("Processing service offline");
    }
}
fn home_ellipsized(painter: &egui::Painter, text: &str, font: egui::FontId, color: egui::Color32, width: f32) -> std::sync::Arc<egui::Galley> {
    let full = painter.layout_no_wrap(text.to_owned(), font.clone(), color);
    if full.size().x <= width.max(0.) {
        return full;
    }
    let chars = text.chars().collect::<Vec<_>>();
    let mut low = 0usize;
    let mut high = chars.len();
    while low < high {
        let mid = (low + high).div_ceil(2);
        let prefix = chars[..mid].iter().collect::<String>();
        let candidate = painter.layout_no_wrap(format!("{prefix}…"), font.clone(), color);
        if candidate.size().x <= width {
            low = mid;
        } else {
            high = mid - 1;
        }
    }
    painter.layout_no_wrap(format!("{}…", chars[..low].iter().collect::<String>()), font, color)
}

// ---------------------------------------------------------------------------
// Home dashboard
// ---------------------------------------------------------------------------


/// File facts for one recent project, read once from its `project.json`.
#[derive(Clone, Default)]
struct HomeMeta {
    slug: String,
    duration: f64,
    width: u32,
    height: u32,
    fps: f64,
    edited: Option<std::time::SystemTime>,
    verified_render: bool,
}

fn mix(a: egui::Color32, b: egui::Color32, t: f32) -> egui::Color32 {
    let t = t.clamp(0., 1.);
    let ch = |a: u8, b: u8| (a as f32 + (b as f32 - a as f32) * t).round() as u8;
    egui::Color32::from_rgba_premultiplied(ch(a.r(), b.r()), ch(a.g(), b.g()), ch(a.b(), b.b()), ch(a.a(), b.a()))
}

fn home_keyboard_focus_id() -> egui::Id {
    egui::Id::unique("home-keyboard-navigation")
}

fn update_home_focus_source(ctx: &egui::Context) {
    let latest = ctx.input(|input| {
        input.events.iter().rev().find_map(|event| match event {
            egui::Event::PointerButton { pressed: true, .. } => Some(false),
            egui::Event::Key { key: egui::Key::Tab, pressed: true, .. } => Some(true),
            _ => None,
        })
    });
    if let Some(is_keyboard) = latest {
        ctx.data_mut(|data| data.insert_temp(home_keyboard_focus_id(), is_keyboard));
    }
}

fn home_motion(response: &egui::Response, hit: Rect, hovered: bool, pull_points: f32) -> (f32, f32, egui::Vec2) {
    let ctx = &response.ctx;
    let keyboard = ctx.data(|data| data.get_temp::<bool>(home_keyboard_focus_id())).unwrap_or(false);
    let active = hovered || (keyboard && response.has_focus());
    let hover = ctx.animate_bool_with_time_and_easing(response.id.with("hover"), active, 0.15, egui::emath::easing::quadratic_out);
    let press = ctx.animate_bool_with_time(response.id.with("press"), response.is_pointer_button_down_on(), 0.065);
    let target = ctx.pointer_hover_pos().filter(|_| hovered).map_or(egui::Vec2::ZERO, |pointer| {
        let delta = pointer - hit.center();
        let x = (delta.x / hit.width().max(1.) * 2.).clamp(-1., 1.);
        let y = (delta.y / hit.height().max(1.) * 2.).clamp(-1., 1.);
        egui::vec2(x, y) * pull_points
    });
    let pull = egui::vec2(
        ctx.animate_value_with_time(response.id.with("pull-x"), target.x, 0.12),
        ctx.animate_value_with_time(response.id.with("pull-y"), target.y, 0.12),
    );
    (hover, press, pull)
}

fn home_utility_style(t: crate::theme::Tokens, ui: &mut Ui) {
    ui.spacing_mut().item_spacing.y = 7.;
    ui.spacing_mut().button_padding = egui::vec2(9., 4.);
    let visuals = ui.visuals_mut();
    visuals.override_text_color = Some(t.text);
    visuals.widgets.inactive.weak_bg_fill = t.control_surface;
    visuals.widgets.inactive.bg_stroke = egui::Stroke::new(1., t.control_border);
    visuals.widgets.hovered.weak_bg_fill = t.hover;
    visuals.widgets.active.weak_bg_fill = t.pressed;
    visuals.widgets.noninteractive.bg_stroke = egui::Stroke::new(1., t.control_border);
}

/// Darken a hue while keeping it opaque, for card tints and glows.
fn shade(color: egui::Color32, k: f32) -> egui::Color32 {
    let k = k.clamp(0., 1.);
    egui::Color32::from_rgb(
        (color.r() as f32 * k) as u8,
        (color.g() as f32 * k) as u8,
        (color.b() as f32 * k) as u8,
    )
}

fn home_semibold(size: f32) -> egui::FontId {
    crate::theme::Tokens::semibold(size)
}

fn home_medium(size: f32) -> egui::FontId {
    egui::FontId::new(size, egui::FontFamily::Name("medium".into()))
}

fn home_project_meta(slug: &str) -> HomeMeta {
    if !valid_slug(slug) {
        return HomeMeta::default();
    }
    let dir = folder(slug);
    let doc = std::fs::read_to_string(dir.join("project.json"))
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .unwrap_or(Value::Null);
    let src = &doc["source"];
    let state = std::fs::read_to_string(dir.join("state.json"))
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .unwrap_or(Value::Null);
    let output = std::path::Path::new(val(&state["render"], "output"));
    let verified_render = val(&state, "stage") == "done"
        && val(&state, "status") == "done"
        && state["render"]["validation"].is_object()
        && std::fs::metadata(output).is_ok_and(|meta| meta.is_file() && meta.len() > 0);
    let edited = ["project.json", "state.json"]
        .iter()
        .filter_map(|name| std::fs::metadata(dir.join(name)).ok()?.modified().ok())
        .max();
    HomeMeta {
        slug: slug.to_owned(),
        duration: src["duration_s"].as_f64().unwrap_or(0.),
        width: src["width"].as_u64().unwrap_or(0) as u32,
        height: src["height"].as_u64().unwrap_or(0) as u32,
        fps: src["fps"].as_f64().unwrap_or(0.),
        edited,
        verified_render,
    }
}

fn home_edited(t: Option<std::time::SystemTime>) -> String {
    let Some(t) = t else { return String::new() };
    let secs = std::time::SystemTime::now().duration_since(t).map(|d| d.as_secs()).unwrap_or(0);
    match secs {
        0..=59 => "just now".to_owned(),
        60..=3599 => format!("{} min ago", (secs / 60).max(1)),
        3600..=86_399 => format!("{} hr ago", secs / 3600),
        86_400..=172_799 => "Yesterday".to_owned(),
        _ => format!("{} days ago", secs / 86_400),
    }
}

fn home_duration(seconds: f64) -> String {
    let total = seconds.round().max(0.) as u64;
    if total >= 3600 {
        format!("{:02}:{:02}:{:02}", total / 3600, (total % 3600) / 60, total % 60)
    } else {
        format!("{:02}:{:02}", total / 60, total % 60)
    }
}

fn home_fps(fps: f64) -> String {
    format!("{fps:.2} fps")
}

fn home_status(t: crate::theme::Tokens, project: &Value, jobs: &[Value], verified_render: bool) -> Option<(&'static str, egui::Color32)> {
    let slug = val(project, "slug");
    let related = || jobs.iter().filter(|job| !slug.is_empty() && val(job, "slug") == slug);
    if related().any(|job| val(job, "status") == "running") {
        return Some(("Processing", t.accent));
    }
    let status = val(project, "status");
    if status == "failed" {
        return Some(("Failed", egui::Color32::from_rgb(230, 125, 126)));
    }
    match (val(project, "stage"), status) {
        ("done", "done") if verified_render => Some(("Completed", t.text_faint)),
        ("done", _) | ("", _) => None,
        (_, "idle" | "done" | "cancelled" | "paused") => Some(("In Progress", egui::Color32::from_rgb(60, 211, 149))),
        _ => None,
    }
}
/// A restrained cool light over the charcoal workspace.
fn home_backdrop(t: crate::theme::Tokens, painter: &egui::Painter, rect: Rect) {
    const COLS: usize = 24;
    const ROWS: usize = 16;
    let mut mesh = egui::Mesh::default();
    for y in 0..=ROWS {
        let fy = y as f32 / ROWS as f32;
        for x in 0..=COLS {
            let fx = x as f32 / COLS as f32;
            let pos = rect.min + egui::vec2(rect.width() * fx, rect.height() * fy);
            let charcoal = mix(t.panel_bg, t.app_bg, fy);
            let dx = (fx - 0.43) * 1.4;
            let dy = (fy - 0.16) * 1.9;
            let light = (1. - (dx * dx + dy * dy).sqrt()).max(0.).powi(2);
            mesh.colored_vertex(pos, mix(charcoal, t.control_surface, light));
        }
    }
    home_mesh_grid(&mut mesh, COLS, ROWS);
    painter.add(egui::Shape::mesh(mesh));
}

fn home_mesh_grid(mesh: &mut egui::Mesh, cols: usize, rows: usize) {
    for y in 0..rows {
        for x in 0..cols {
            let i = (y * (cols + 1) + x) as u32;
            let right = i + 1;
            let down = i + cols as u32 + 1;
            mesh.add_triangle(i, right, down);
            mesh.add_triangle(right, down + 1, down);
        }
    }
}

/// Inset the mesh to the corner arcs so the gradient cannot paint past the rim.
fn home_surface(painter: &egui::Painter, rect: Rect, radius: f32, color: impl Fn(f32, f32) -> egui::Color32) {
    if rect.width() <= 0. || rect.height() <= 0. {
        return;
    }
    let radius = radius.min(rect.width() * 0.5).min(rect.height() * 0.5);
    let height = rect.height();
    let rows = [0., radius * 0.16, radius * 0.43, radius, height * 0.5, height - radius, height - radius * 0.43, height - radius * 0.16, height];
    const COLS: usize = 8;
    let mut mesh = egui::Mesh::default();
    for y in rows {
        let corner = (radius - y.min(height - y)).max(0.);
        let inset = radius - (radius * radius - corner * corner).max(0.).sqrt();
        for col in 0..=COLS {
            let x = inset + (rect.width() - 2. * inset) * (col as f32 / COLS as f32);
            mesh.colored_vertex(rect.min + egui::vec2(x, y), color(x / rect.width(), y / height));
        }
    }
    home_mesh_grid(&mut mesh, COLS, rows.len() - 1);
    painter.add(egui::Shape::mesh(mesh));
}

fn home_button_surface(t: crate::theme::Tokens, painter: &egui::Painter, rect: Rect, accent: f32, hover: f32, press: f32) {
    let top = mix(t.control_surface, t.accent_hover, accent);
    let bottom = mix(t.panel_bg, t.accent, accent);
    let rim = mix(t.button_border, t.accent_hover, accent);
    let highlight = mix(t.button_hover, t.accent, accent);
    home_surface(painter, rect, 8., |_, y| {
        let fill = mix(top, bottom, y);
        let lit = mix(fill, highlight, hover * 0.36);
        mix(lit, bottom, press * 0.5)
    });
    let border = mix(rim, t.text_dim, hover * 0.30);
    painter.rect_stroke(rect, 8., egui::Stroke::new(1., border), egui::StrokeKind::Inside);
}

fn home_rot(pos: egui::Pos2, center: egui::Pos2, angle: f32) -> egui::Pos2 {
    let (sin, cos) = angle.sin_cos();
    let d = pos - center;
    egui::pos2(center.x + d.x * cos - d.y * sin, center.y + d.x * sin + d.y * cos)
}

fn home_quad(rect: Rect, center: egui::Pos2, angle: f32) -> Vec<egui::Pos2> {
    [rect.left_top(), rect.right_top(), rect.right_bottom(), rect.left_bottom()]
        .into_iter()
        .map(|p| home_rot(p, center, angle))
        .collect()
}

fn home_panel(t: crate::theme::Tokens, painter: &egui::Painter, rect: Rect) {
    let top = t.control_surface;
    let bottom = t.panel_bg;
    home_surface(painter, rect, 12., |_, y| mix(top, bottom, y));
    painter.rect_stroke(rect, 12., egui::Stroke::new(1., t.control_border), egui::StrokeKind::Inside);
}

fn home_card_fill(t: crate::theme::Tokens, painter: &egui::Painter, rect: Rect, accent: egui::Color32, hover: f32) {
    let surface = t.panel_bg;
    home_surface(painter, rect, 12., |x, y| {
        let neutral = mix(t.control_surface, surface, y);
        let light = (1. - ((x - 0.94).powi(2) * 2.0 + (y - 0.57).powi(2) * 1.5).sqrt()).max(0.);
        let wash = mix(neutral, shade(accent, 0.37), light.powi(2) * (0.52 + 0.22 * hover));
        mix(wash, t.text_dim, (1. - y).powi(5) * (0.04 + 0.04 * hover))
    });
}

fn home_thumbnail(painter: &egui::Painter, rect: Rect, accent: egui::Color32, duration: &str) {
    let clip = painter.with_clip_rect(rect);
    clip.rect_filled(rect, 7., egui::Color32::from_rgb(24, 32, 45));
    clip.add(egui::Shape::convex_polygon(
        vec![
            rect.left_top() + egui::vec2(rect.width() * 0.52, 0.),
            rect.right_top(),
            rect.right_bottom(),
            rect.left_bottom() + egui::vec2(rect.width() * 0.22, 0.),
        ],
        accent.gamma_multiply(0.10),
        egui::Stroke::NONE,
    ));
    clip.circle_filled(rect.center() + egui::vec2(0., 2.), rect.height() * 0.36, accent.gamma_multiply(0.10));
    crate::icons::paint(
        &clip,
        Rect::from_center_size(rect.center(), egui::vec2(22., 22.)),
        crate::icons::Icon::Film,
        accent.gamma_multiply(0.85),
    );
    clip.rect_stroke(rect, 7., egui::Stroke::new(1., accent.gamma_multiply(0.18)), egui::StrokeKind::Inside);
    if !duration.is_empty() {
        let galley = clip.layout_no_wrap(duration.to_owned(), home_semibold(10.), egui::Color32::WHITE);
        let badge = Rect::from_min_size(
            egui::pos2(rect.right() - galley.size().x - 10., rect.bottom() - 16.),
            egui::vec2(galley.size().x + 7., 13.),
        );
        clip.rect_filled(badge, 3., egui::Color32::from_rgba_unmultiplied(0, 0, 0, 200));
        clip.galley(badge.min + egui::vec2(3.5, 1.5), galley, egui::Color32::WHITE);
    }
}

fn home_status_pill(painter: &egui::Painter, rect: Rect, label: &str, color: egui::Color32) {
    painter.rect_filled(rect, rect.height() * 0.5, color.gamma_multiply(0.11));
    painter.rect_stroke(
        rect,
        rect.height() * 0.5,
        egui::Stroke::new(1., color.gamma_multiply(0.34)),
        egui::StrokeKind::Inside,
    );
    painter.circle_filled(egui::pos2(rect.left() + 11., rect.center().y), 3.2, color);
    painter.text(
        egui::pos2(rect.left() + 19., rect.center().y),
        egui::Align2::LEFT_CENTER,
        label,
        home_medium(11.5),
        color,
    );
}

/// Small lightning bolt for the Quick Actions header (outlined, so it stays crisp).
fn home_bolt(painter: &egui::Painter, center: egui::Pos2, size: f32, color: egui::Color32) {
    let pt = |x: f32, y: f32| center + egui::vec2(x * size, y * size);
    painter.add(egui::Shape::Path(egui::epaint::PathShape::closed_line(
        vec![
            pt(-0.28, -0.5),
            pt(0.24, -0.5),
            pt(0.00, -0.05),
            pt(0.30, -0.05),
            pt(-0.22, 0.5),
            pt(-0.02, 0.02),
            pt(-0.30, 0.02),
        ],
        egui::Stroke::new(1.4, color),
    )));
}

fn home_card_art(t: crate::theme::Tokens, painter: &egui::Painter, clip: Rect, deco: Rect, index: usize, accent: egui::Color32, hover: f32) {
    let p = painter.with_clip_rect(clip);
    let center = deco.center();
    let glow = 0.85 + 0.15 * hover;
    // Fade the small reflection at both ends instead of drawing an edge-to-edge stripe.
    let streak = |t: f32| egui::pos2(
        deco.left() + deco.width() * t,
        deco.bottom() + 4. - 48. * t * t,
    );
    for i in 0..18 {
        let t = i as f32 / 18.;
        let intensity = (std::f32::consts::PI * t).sin().powi(2);
        p.line_segment([streak(t), streak(t + 1. / 18.)], egui::Stroke::new(1.3, accent.gamma_multiply(0.38 * intensity)));
    }
    match index {
        0 => {
            p.add(egui::Shape::Rect(
                egui::epaint::RectShape::filled(
                    Rect::from_center_size(center + egui::vec2(10., 6.), egui::vec2(190., 190.)),
                    95,
                    accent.gamma_multiply(0.13 * glow),
                )
                .with_blur_width(46.),
            ));
            let angle = -0.32;
            let strip_center = center + egui::vec2(16., -4.);
            let strip = Rect::from_center_size(strip_center, egui::vec2(102., 132.));
            p.add(egui::Shape::convex_polygon(
                home_quad(strip, strip_center, angle),
                accent.gamma_multiply(0.19),
                egui::Stroke::new(1.5, mix(accent, t.text, 0.20).gamma_multiply(0.76)),
            ));
            for n in 0..5 {
                let y = strip.top() + 12. + n as f32 * 24.;
                for x in [strip.left() + 8., strip.right() - 15.] {
                    let hole = Rect::from_min_size(egui::pos2(x, y), egui::vec2(7., 12.));
                    p.add(egui::Shape::convex_polygon(
                        home_quad(hole, strip_center, angle),
                        accent.gamma_multiply(0.50),
                        egui::Stroke::NONE,
                    ));
                }
            }
            p.circle_filled(strip_center, 28., egui::Color32::from_rgba_unmultiplied(8, 13, 22, 205));
            p.circle_stroke(strip_center, 28., egui::Stroke::new(1.6, accent.gamma_multiply(0.82)));
            let c = strip_center + egui::vec2(3., 0.);
            p.add(egui::Shape::convex_polygon(
                vec![c + egui::vec2(-8., -13.), c + egui::vec2(-8., 13.), c + egui::vec2(14., 0.)],
                egui::Color32::from_rgb(240, 245, 255),
                egui::Stroke::NONE,
            ));
        }
        1 => {
            p.add(egui::Shape::Rect(
                egui::epaint::RectShape::filled(
                    Rect::from_center_size(center, egui::vec2(210., 140.)),
                    70,
                    accent.gamma_multiply(0.12 * glow),
                )
                .with_blur_width(42.),
            ));
            let heights = [14., 22., 34., 54., 75., 95., 76., 58., 36., 24., 14.];
            let step = 11.5;
            let wave_center = center + egui::vec2(6., 0.);
            let x0 = wave_center.x - (heights.len() as f32 - 1.) * step * 0.5;
            for (n, h) in heights.iter().enumerate() {
                let bar = Rect::from_center_size(
                    egui::pos2(x0 + n as f32 * step, wave_center.y),
                    egui::vec2(5.5, *h),
                );
                let strength = 1. - (n as f32 - 5.).abs() / 5.;
                p.rect_filled(bar, 2.75, mix(accent, t.text, 0.27 * strength).gamma_multiply(0.28 + 0.64 * strength));
            }
        }
        _ => {
            p.add(egui::Shape::Rect(
                egui::epaint::RectShape::filled(
                    Rect::from_center_size(center + egui::vec2(6., 4.), egui::vec2(200., 140.)),
                    70,
                    accent.gamma_multiply(0.12 * glow),
                )
                .with_blur_width(40.),
            ));
            let back = Rect::from_center_size(center + egui::vec2(32., 23.), egui::vec2(92., 100.));
            let front = Rect::from_center_size(center + egui::vec2(13., -5.), egui::vec2(106., 108.));
            p.rect_filled(back, 9., mix(t.control_surface, accent, 0.13));
            p.rect_stroke(back, 9., egui::Stroke::new(1., accent.gamma_multiply(0.30)), egui::StrokeKind::Inside);
            home_surface(&p, front, 9., |x, y| mix(t.control_surface, shade(accent, 0.48), 0.16 + x * y * 0.67));
            p.rect_stroke(front, 9., egui::Stroke::new(1.4, accent.gamma_multiply(0.72)), egui::StrokeKind::Inside);
            p.text(
                front.left_top() + egui::vec2(14., 12.),
                egui::Align2::LEFT_TOP,
                "Aa",
                home_medium(23.),
                accent,
            );
            for n in 0..4 {
                let y = front.top() + 56. + n as f32 * 10.;
                p.line_segment(
                    [
                        egui::pos2(front.left() + 14., y),
                        egui::pos2(front.right() - 14. - n as f32 * 10., y),
                    ],
                    egui::Stroke::new(2.2, accent.gamma_multiply(0.44)),
                );
            }
        }
    }
}

pub(super) fn home(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect) {
    let t = app.tokens;
    use crate::icons::{Icon, paint};
    let ctx = ui.ctx().clone();
    let colors = [t.accent, egui::Color32::from_rgb(60, 211, 149), ui.visuals().warn_fg_color];
    home_backdrop(t, ui.painter(), rect);

    // Recent-project facts live in project.json; cache them instead of re-reading every frame.
    let projects = rows(&app.studio.data.projects["projects"]).to_vec();
    let key = projects.iter().map(|p| val(p, "slug")).collect::<Vec<_>>().join("|");
    if key != app.studio.home_meta_key
        || app.studio.home_meta_at.map(|at| at.elapsed().as_secs_f32() > 4.).unwrap_or(true)
    {
        app.studio.home_meta = projects.iter().map(|p| home_project_meta(val(p, "slug"))).collect();
        app.studio.home_meta_key = key;
        app.studio.home_meta_at = Some(std::time::Instant::now());
    }

    let width = (rect.width() * 0.8).clamp(1000., 1338.).min(rect.width() - 40.);
    let left = rect.center().x - width * 0.5;
    let content = Rect::from_min_max(egui::pos2(left, rect.top()), egui::pos2(left + width, rect.bottom()));
    let mut page = ui.new_child(UiBuilder::new().id_salt("studio-home").max_rect(content));
    let compact = rect.height() < 750.;
    egui::ScrollArea::vertical().show(&mut page, |ui| {
        ui.add_space(if compact { 22. } else { 30. });
        ui.vertical_centered(|ui| {
            ui.label(egui::RichText::new("Open a studio").font(home_semibold(40.)).color(t.text));
            ui.add_space(2.);
            ui.label(
                egui::RichText::new("Choose a studio to start dubbing, creating voice, or transcribing media.")
                    .size(15.)
                    .color(t.text_dim),
            );
        });
        ui.add_space(if compact { 24. } else { 30. });

        // --- Studio cards ---------------------------------------------------
        let gap = 16.;
        let card_w = (width - 2. * gap) / 3.;
        let card_h = if compact { 224. } else { 240. };
        ui.spacing_mut().item_spacing.x = 0.;
        ui.horizontal(|ui| {
            for (i, (name, desc, action, icon)) in [
                ("Video Dubbing", "Translate, cast and edit a video on one timeline.", "Open Dubbing Studio", Icon::Film),
                ("Voice Studio", "Write the words, clone a voice, hear the take.", "Open Voice Studio", Icon::Mic),
                ("Transcription", "Transcribe audio and video or type by voice.", "Open Transcription Studio", Icon::Captions),
            ]
            .into_iter()
            .enumerate()
            {
                let accent = colors[i];
                let interactive = true;
                let sense = if interactive { egui::Sense::click() } else { egui::Sense::hover() };
                let (base, response) = ui.allocate_exact_size(egui::vec2(card_w, card_h), sense);
                let cta = Rect::from_min_size(base.min + egui::vec2(32., card_h - 61.), egui::vec2(if i == 0 { 204. } else { 184. }, 40.));
                let btn = ui.interact(cta, response.id.with("cta"), sense);
                btn.widget_info(|| egui::WidgetInfo::labeled(egui::Role::Button, interactive, action));
                let hovered = interactive && (response.hovered() || btn.hovered());
                let (hover, _, drift) = home_motion(&response, base, hovered, 3.0);
                let (b_hover, b_press, button_pull) = home_motion(&btn, cta, interactive && btn.hovered(), 2.0);
                let press = ctx.animate_bool_with_time(
                    response.id.with("card-press"),
                    response.is_pointer_button_down_on() || btn.is_pointer_button_down_on(),
                    0.075,
                );

                let card = base.translate(egui::vec2(0., -3. * hover + 1.5 * press)).shrink(press * 1.5);
                if hovered {
                    ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
                }
                ui.painter().add(egui::Shape::Rect(
                    egui::epaint::RectShape::filled(
                        card.expand(1.),
                        13,
                        accent.gamma_multiply(0.09 + 0.15 * hover),
                    )
                    .with_blur_width(26.),
                ));
                home_card_fill(t, ui.painter(), card, accent, hover);
                let p = ui.painter().with_clip_rect(card.shrink(3.));
                if card_w >= 330. {
                    let deco_w = (card_w * 0.46).min(205.);
                    let deco = Rect::from_min_size(
                        card.right_bottom() - egui::vec2(deco_w - 6., 198.),
                        egui::vec2(deco_w, 176.),
                    )
                    .translate(drift);
                    home_card_art(t, &p, card.shrink(4.), deco, i, accent, hover);
                }
                ui.painter().rect_stroke(
                    card,
                    12.,
                    egui::Stroke::new(1., mix(mix(t.control_border, accent, if interactive { 0.72 } else { 0.26 }), accent, 0.58 * hover)),
                    egui::StrokeKind::Inside,
                );
                ui.painter().line_segment(
                    [card.left_top() + egui::vec2(16., 1.), card.right_top() + egui::vec2(-16., 1.)],
                    egui::Stroke::new(1., egui::Color32::from_rgba_unmultiplied(255, 255, 255, 14)),
                );

                let badge = Rect::from_min_size(card.min + egui::vec2(32., 21.), egui::vec2(48., 48.));
                let badge = badge.translate(drift * 0.25);
                p.rect_filled(badge, 11., accent.gamma_multiply(0.17));
                p.rect_stroke(badge, 11., egui::Stroke::new(1., accent.gamma_multiply(0.30)), egui::StrokeKind::Inside);
                paint(&p, badge.shrink(12.5), icon, accent);
                p.text(
                    egui::pos2(card.left() + 32., card.top() + 96.),
                    egui::Align2::LEFT_CENTER,
                    name,
                    home_semibold(25.),
                    t.text,
                );
                let desc_rect = Rect::from_min_size(
                    egui::pos2(card.left() + 32., card.top() + 121.),
                    egui::vec2(if card_w < 330. { card_w - 64. } else { card_w * 0.54 }, 40.),
                );
                let desc_galley = p.layout(desc.to_owned(), egui::FontId::proportional(13.5), t.text_dim, desc_rect.width());
                p.with_clip_rect(desc_rect).galley(desc_rect.min, desc_galley, t.text_dim);

                let brect = cta.translate(egui::vec2(0., -2. * hover + 1.5 * b_press)).shrink(b_press * 0.9);
                home_button_surface(t, &p, brect, if interactive { b_hover } else { 0. }, b_hover, b_press);
                let brect = brect.translate(button_pull);
                p.text(
                    brect.left_center() + egui::vec2(20., 0.),
                    egui::Align2::LEFT_CENTER,
                    action,
                    home_medium(13.),
                    if interactive { egui::Color32::WHITE } else { t.text_dim },
                );
                if interactive {
                    p.text(
                    brect.right_center() - egui::vec2(18. - b_hover * 2.5, 0.),
                    egui::Align2::CENTER_CENTER,
                    "→",
                    egui::FontId::proportional(16.),
                    egui::Color32::WHITE,
                    );
                    app.auto.add(["studio.launch.0", "studio.launch.voice", "studio.launch.transcription"][i], cta, action);
                }
                if (btn.clicked() || response.clicked()) && interactive {
                    if i == 0 {
                        let page = saved_page(app, &app.studio.slug).unwrap_or("Prepare");
                        app.studio.new_input = false;
                        switch(app, page);
                    } else if i == 1 {
                        voice_studio::open(app);
                    } else {
                        transcription::open(app, &ctx);
                    }
                }
                if i < 2 {
                    ui.add_space(gap);
                }
            }
        });

        // --- Recent projects and quick actions ------------------------------
        ui.add_space(26.);
        let recent = {
            let mut list = projects.iter().cloned().collect::<Vec<_>>();
            list.sort_by(|a, b| {
                let stamp = |p: &Value| {
                    app.studio
                        .home_meta
                        .iter()
                        .find(|m| m.slug == val(p, "slug"))
                        .and_then(|m| m.edited)
                };
                stamp(b).cmp(&stamp(a))
            });
            list.truncate(8);
            list
        };
        let recent_count = recent.len();
        let panel_gap = 16.;
        let projects_w = (width - panel_gap) * 0.671;
        let actions_w = width - projects_w - panel_gap;
        let row_step = 64.;
        let row_height = 60.;
        let recent_height = 76. + recent_count.max(1) as f32 * row_step;
        let action_step = if compact { 81. } else { 91. };
        let action_height = if compact { 70. } else { 79. };
        let actions_height = 80. + 2. * action_step + action_height;
        let bottom_h = recent_height.max(actions_height);
        let (bottom_rect, _) = ui.allocate_exact_size(egui::vec2(width, bottom_h), egui::Sense::hover());
        let projects_rect = Rect::from_min_size(bottom_rect.min, egui::vec2(projects_w, recent_height));
        let actions_rect = Rect::from_min_size(
            egui::pos2(projects_rect.right() + panel_gap, bottom_rect.top()),
            egui::vec2(actions_w, bottom_h),
        );
        let painter = ui.painter();
        home_panel(t, painter, projects_rect);
        home_panel(t, painter, actions_rect);
        for panel in [projects_rect, actions_rect] {
            let y = panel.top() + 49.;
            painter.hline(panel.left() + 22. ..=panel.right() - 22., y, egui::Stroke::new(1., t.control_border.gamma_multiply(0.66)));
        }

        // Recent Projects header
        let title_galley = painter.layout_no_wrap("Recent Projects".into(), home_semibold(17.5), t.text);
        let title_x = projects_rect.left() + 54.;
        paint(
            painter,
            Rect::from_center_size(egui::pos2(projects_rect.left() + 26., projects_rect.top() + 27.), egui::vec2(18., 18.)),
            Icon::Clock,
            t.text_dim,
        );
        painter.galley(
            egui::pos2(title_x, projects_rect.top() + 27. - title_galley.size().y * 0.5),
            title_galley.clone(),
            t.text,
        );
        let count_text = format!("{recent_count} recent");
        let count_galley = painter.layout_no_wrap(count_text, home_medium(11.), t.text_dim);
        let count_pill = Rect::from_min_size(
            egui::pos2(title_x + title_galley.size().x + 12., projects_rect.top() + 16.),
            egui::vec2(count_galley.size().x + 18., 22.),
        );
        painter.rect_filled(count_pill, 11., egui::Color32::from_rgb(23, 31, 43));
        painter.rect_stroke(count_pill, 11., egui::Stroke::new(1., t.control_border), egui::StrokeKind::Inside);
        painter.galley(
            egui::pos2(count_pill.left() + 9., count_pill.center().y - count_galley.size().y * 0.5),
            count_galley,
            t.text_dim,
        );

        let browse = Rect::from_min_size(
                egui::pos2(projects_rect.right() - 128., projects_rect.top() + 15.),
            egui::vec2(108., 24.),
        );
        let bresp = ui.interact(browse, ui.scope_id().with("home-browse-all"), egui::Sense::click());
        let bhover = ctx.animate_bool_with_time(bresp.id.with("hover"), bresp.hovered(), 0.12);
        let browse_color = mix(t.text_dim, t.text, bhover);
        if bresp.hovered() {
            ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
        }
        painter.text(
            egui::pos2(browse.right() - 24., browse.center().y),
            egui::Align2::RIGHT_CENTER,
            "Browse All…",
            home_medium(12.5),
            browse_color,
        );
        painter.text(
            egui::pos2(browse.right() - 6., browse.center().y),
            egui::Align2::RIGHT_CENTER,
            "→",
            egui::FontId::proportional(14.),
            browse_color,
        );
        app.auto.add("studio.home.browse", browse, "Browse All");
        if bresp.clicked() {
            app.studio.overlay = Some("Projects");
        }

        // Recent project rows
        let rows_top = projects_rect.top() + 58.;
        let mut open_slug: Option<String> = None;
        let mut menu_action: Option<(String, u8)> = None;
        for (index, p) in recent.iter().enumerate() {
            let slug = val(p, "slug").to_owned();
            let meta = app.studio.home_meta.iter().find(|m| m.slug == slug).cloned().unwrap_or_default();
            let row = Rect::from_min_size(
                egui::pos2(projects_rect.left() + 22., rows_top + index as f32 * row_step),
                egui::vec2(projects_rect.width() - 44., row_height),
            );
            let resp = ui.interact(row, ui.scope_id().with(("home-project", slug.as_str())), egui::Sense::click());
            let hover = ctx.animate_bool_with_time(resp.id.with("hover"), resp.hovered(), 0.12);
            painter.rect_filled(
                row,
                8.,
                mix(egui::Color32::from_rgb(23, 30, 42), egui::Color32::from_rgb(31, 40, 55), hover),
            );
            painter.rect_stroke(
                row,
                8.,
                egui::Stroke::new(
                    1.,
                    mix(
                        egui::Color32::from_rgba_unmultiplied(255, 255, 255, 12),
                        egui::Color32::from_rgba_unmultiplied(255, 255, 255, 24),
                        hover,
                    ),
                ),
                egui::StrokeKind::Inside,
            );

            let dots = Rect::from_center_size(egui::pos2(row.right() - 24., row.center().y), egui::vec2(26., 26.));
            let dresp = ui.interact(dots, ui.scope_id().with(("home-dots", slug.as_str())), egui::Sense::click());
            let dhover = ctx.animate_bool_with_time(dresp.id.with("hover"), dresp.hovered(), 0.12);
            if dhover > 0.001 {
                painter.rect_filled(
                    dots,
                    6.,
                    mix(egui::Color32::TRANSPARENT, egui::Color32::from_rgb(34, 45, 60), dhover),
                );
            }
            for dx in [-6., 0., 6.] {
                painter.circle_filled(
                    egui::pos2(dots.center().x + dx, dots.center().y),
                    1.7,
                    mix(t.text_faint, t.text, dhover),
                );
            }
            app.auto.add(&format!("studio.home.project-menu.{slug}"), dots, "Project actions");
            egui::Popup::menu(&dresp).show(|ui| {
                if ui.button("Open project").clicked() {
                    menu_action = Some((slug.clone(), 0));
                    ui.close();
                }
                if ui.button("Show project folder").clicked() {
                    menu_action = Some((slug.clone(), 1));
                    ui.close();
                }
                if ui.button("Refresh").clicked() {
                    menu_action = Some((slug.clone(), 2));
                    ui.close();
                }
            });

            let status_x = row.right() - 166.;
            let mut edited_right = dots.left() - 16.;
            if let Some((label, status_color)) = home_status(t, p, rows(&app.studio.data.jobs["jobs"]), meta.verified_render) {
                let pill_w = painter.layout_no_wrap(label.into(), home_medium(11.5), status_color).size().x + 30.;
                let pill = Rect::from_min_size(egui::pos2(status_x, row.center().y - 11.), egui::vec2(pill_w, 22.));
                home_status_pill(painter, pill, label, status_color);
                edited_right = status_x - 31.;
            }

            let edited = home_edited(meta.edited);
            let edited_text = if edited.is_empty() { String::new() } else { format!("Edited {edited}") };
            let edited_galley = painter.layout_no_wrap(edited_text, egui::FontId::proportional(12.), t.text_faint);
            painter.galley(
                egui::pos2(edited_right - edited_galley.size().x, row.center().y - edited_galley.size().y * 0.5),
                edited_galley.clone(),
                t.text_faint,
            );

            let thumb = Rect::from_min_size(egui::pos2(row.left() + 10., row.center().y - 24.), egui::vec2(100., 48.));
            home_thumbnail(painter, thumb, colors[index % colors.len()], &home_duration(meta.duration));

            let filename = std::path::Path::new(val(p, "video_path"))
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            let title = if filename.is_empty() { val(p, "name") } else { filename.as_str() };
            let text_x = thumb.right() + 22.;
            let text_right = edited_right - edited_galley.size().x - 14.;
            let title_galley = home_ellipsized(
                painter,
                title,
                home_semibold(15.),
                t.text,
                (text_right - text_x).max(0.),
            );
            painter.galley(egui::pos2(text_x, row.top() + 8.), title_galley, t.text);

            let mut meta_text = String::from("Video Dubbing");
            if meta.width > 0 && meta.height > 0 {
                meta_text.push_str(&format!("  ·  {} × {}", meta.width, meta.height));
            }
            if meta.fps > 0. {
                meta_text.push_str(&format!("  ·  {}", home_fps(meta.fps)));
            }
            paint(
                painter,
                Rect::from_center_size(egui::pos2(text_x + 5.5, row.top() + 42.), egui::vec2(11., 11.)),
                Icon::Film,
                t.text_faint,
            );
            let meta_galley = home_ellipsized(
                painter,
                &meta_text,
                egui::FontId::proportional(12.),
                t.text_faint,
                (text_right - text_x - 18.).max(0.),
            );
            painter.galley(
                egui::pos2(text_x + 15., row.top() + 42. - meta_galley.size().y * 0.5),
                meta_galley,
                t.text_faint,
            );

            app.auto.add(&format!("studio.project.{slug}"), row, title);
            if resp.on_hover_text(title).on_hover_cursor(egui::CursorIcon::PointingHand).clicked() && !dresp.hovered() {
                open_slug = Some(slug.clone());
            }
        }
        if recent.is_empty() {
            painter.text(
                projects_rect.center() + egui::vec2(0., 18.),
                egui::Align2::CENTER_CENTER,
                "Your dubbing projects will appear here.",
                home_medium(13.),
                t.text_faint,
            );
        }

        // Quick Actions header
        home_bolt(
            painter,
            egui::pos2(actions_rect.left() + 42., actions_rect.top() + 27.),
            19.,
            t.text,
        );
        painter.text(
            egui::pos2(actions_rect.left() + 70., actions_rect.top() + 27.),
            egui::Align2::LEFT_CENTER,
            "Quick Actions",
            home_semibold(17.5),
            t.text,
        );

        let cards_top = actions_rect.top() + 58.;
        for (i, (title, desc, icon)) in [
            ("New Dubbing Project", "Create a new video dubbing project.", Icon::Plus),
            ("Open Project", "Open an existing DubForge project.", Icon::Folder),
            ("Import Media", "Add a video to a new project.", Icon::Import),
        ]
        .into_iter()
        .enumerate()
        {
            let c = Rect::from_min_size(
                egui::pos2(actions_rect.left() + 22., cards_top + i as f32 * action_step),
                egui::vec2(actions_rect.width() - 44., action_height),
            );
            let resp = ui.interact(c, ui.scope_id().with(("home-quick", i)), egui::Sense::click());
            let (hover, press, pull) = home_motion(&resp, c, resp.hovered(), 2.0);
            let card = c.translate(egui::vec2(0., -1.5 * hover + press)).shrink(press * 1.2);
            if resp.hovered() {
                ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
            }
            if hover > 0.01 {
                painter.add(egui::Shape::Rect(
                    egui::epaint::RectShape::filled(card.expand(1.), 10, t.accent.gamma_multiply(0.14 * hover))
                        .with_blur_width(18.),
                ));
            }
            let rest = egui::Color32::from_rgb(32, 36, 43);
            let hot = egui::Color32::from_rgb(42, 55, 76);
            let fill = mix(mix(rest, hot, hover), t.panel_bg, press * 0.30);
            painter.rect_filled(card, 9., fill);
            let border = mix(t.control_border, t.accent, hover * 0.78);
            painter.rect_stroke(card, 9., egui::Stroke::new(1. + hover * 0.6, border), egui::StrokeKind::Inside);
            let card = card.translate(pull);
            let badge = Rect::from_center_size(egui::pos2(card.left() + 38., card.center().y), egui::vec2(46., 46.));
            painter.rect_filled(badge, 10., mix(egui::Color32::from_rgb(36, 45, 59), t.accent.gamma_multiply(0.25), hover));
            paint(painter, badge.shrink(12.), icon, mix(t.text_dim, t.accent, hover));
            let copy_x = card.left() + if actions_w < 310. { 66. } else { 74. };
            let copy_width = (card.right() - 27. - copy_x).max(0.);
            let heading = home_ellipsized(painter, title, home_semibold(15.5), t.text, copy_width);
            painter.galley(
                egui::pos2(copy_x, card.center().y - 10. - heading.size().y * 0.5),
                heading,
                t.text,
            );
            let desc_galley = home_ellipsized(
                painter,
                desc,
                egui::FontId::proportional(12.),
                t.text_dim,
                copy_width,
            );
            painter.galley(
                egui::pos2(copy_x, card.center().y + 11. - desc_galley.size().y * 0.5),
                desc_galley,
                t.text_dim,
            );
            painter.text(
                egui::pos2(card.right() - 18. + hover * 2.5, card.center().y),
                egui::Align2::CENTER_CENTER,
                "→",
                egui::FontId::proportional(16.),
                mix(t.text_dim, t.text, hover),
            );
            app.auto.add(&format!("studio.quick.{i}"), c, title);
            if resp.clicked() {
                match i {
                    0 => {
                        app.studio.new_input = true;
                        switch(app, "Prepare");
                    }
                    1 => {
                        project_switch::choose_file(app, ui.ctx(), false);
                    }
                    _ => project_switch::choose_file(app, ui.ctx(), true),
                }
            }
        }

        if let Some((slug, kind)) = menu_action {
            match kind {
                0 => open_project(app, &ctx, slug),
                1 => {
                    let path = folder(&slug).to_string_lossy().to_string();
                    let _ = crate::panels::menu_dialogs::open_path(app, &ctx, &path, false);
                }
                _ => app.studio.refresh(&ctx),
            }
        }
        if let Some(slug) = open_slug {
            open_project(app, &ctx, slug);
        }

        if app.studio.api.is_none() {
            ui.add_space(14.);
            ui.vertical_centered(|ui| {
                ui.label(
                    egui::RichText::new(if app.studio.startup.is_some() {
                        "Connecting to local processing…"
                    } else {
                        "Local processing offline"
                    })
                    .size(12.)
                    .color(t.text_faint),
                );
                if app.studio.startup.is_none() && ui.small_button("Reconnect").clicked() {
                    app.studio.launched = false;
                }
            });
        }
    });
}

pub(super) fn panel(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect, kind: PanelKind) {
    let mut child = ui.new_child(UiBuilder::new().id_salt(kind.id()).max_rect(rect.shrink(12.)));
    child.set_clip_rect(rect);
    production::draw(app, &mut child, kind);
}

pub(super) fn source_drop(app: &mut FilmcraftApp, ctx: &egui::Context, paths: &[String]) -> bool {
    if app.studio.voice_studio {
        return voice_studio::source_drop(app, ctx, paths);
    }
    if app.studio.transcription.open {
        return transcription::source_drop(app, paths);
    }
    if !app.studio.home && app.studio.page == "Edit" {
        return false;
    }
    if !app.studio.home && app.studio.page != "Prepare" {
        app.studio.message = "Open Prepare to import a source video.".into();
        return true;
    }
    if paths.len() != 1 || (!app.studio.home && !app.studio.slug.is_empty() && !app.studio.new_input) {
        app.studio.message = "Use New dubbing project to import one primary video.".into();
        return true;
    }
    production::create_project(app, ctx, PathBuf::from(&paths[0]));
    true
}

pub(super) use production::empty_monitor;

/// Draw the Voice Studio into `rect`. Called from the frame's body dispatch so
/// the dubbing dock, its workspace and the open project are never involved.
pub(super) fn voice_studio_view(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect) {
    let mut child = ui.new_child(UiBuilder::new().max_rect(rect));
    voice_studio::view(app, &mut child);
}


pub(super) fn transcription_studio_open(app: &FilmcraftApp) -> bool {
    app.studio.transcription.open
}

pub(super) fn transcription_studio_view(app: &mut FilmcraftApp, ui: &mut Ui, rect: Rect) {
    ui.painter().rect_filled(rect, 0., app.tokens.panel_bg);
    let content = rect.shrink2(egui::vec2(20., 12.));
    let mut child = ui.new_child(UiBuilder::new().max_rect(content));
    child.set_clip_rect(rect.intersect(child.clip_rect()));
    transcription::view(app, &mut child);
}
