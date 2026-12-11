
use super::{FilmcraftApp, Pending, Value, json, rows, sequence, val};
use egui::{Button, ComboBox, TextEdit, Ui};
use std::path::PathBuf;

const ROOT: &str = "/api/tts/cloud";
const OPENROUTER: &str = "https://openrouter.ai/api/v1";

struct ProviderDraft {
    id: String,
    name: String,
    kind: String,
    url: String,
    key: String,
    free_only: bool,
}

impl Default for ProviderDraft {
    fn default() -> Self {
        Self { id: String::new(), name: "OpenRouter".into(), kind: "openrouter".into(),
            url: OPENROUTER.into(), key: String::new(), free_only: true }
    }
}

#[derive(Default)]
pub(super) struct CloudUi {
    providers: Value,
    pending: Option<Pending<Value>>,
    preview: Option<(String, Pending<Value>)>,
    draft: ProviderDraft,
    message: String,
    manual_id: String,
    manual_voices: String,
    manual_languages: String,
    manual_format: String,
    test_model: String,
    test_text: String,
    confirm_remove: bool,
    open_registry: bool,
    open_manual: bool,
    voice: Option<VoiceDraft>,
    voice_import: Option<(String, Pending<String>)>,
}

struct VoiceDraft {
    name: String,
    source: Option<PathBuf>,
    transcript: String,
    slug: String,
    engine: String,
    language: String,
    speaker: String,
    target_narrator: bool,
    single: bool,
    assignments: Value,
    revision: Value,
}

pub(super) fn configure(app: &mut FilmcraftApp, provider: Option<&Value>, manual: bool) {
    app.studio.overlay = Some("Models");
    let state = &mut app.studio.cloud;
    state.open_registry = true;
    state.open_manual = manual;
    state.message.clear();
    if let Some(provider) = provider {
        edit_provider(&mut state.draft, provider);
    } else {
        state.draft = ProviderDraft { name: "Custom Provider".into(), kind: "compatible".into(),
            url: String::new(), free_only: false, ..ProviderDraft::default() };
    }
}

fn run(app: &mut FilmcraftApp, ui: &Ui, route: Option<(String, Value)>, remove: bool) {
    if let Some(api) = app.studio.api.clone() {
        app.studio.cloud.message.clear();
        app.studio.cloud.pending = Some(Pending::spawn(ui.ctx(), move || {
            let result = if let Some((path, body)) = route {
                if remove { api.delete(&path)? } else { api.send_long(&path, body)? }
            } else {
                Value::Null
            };
            Ok(json!({"catalog":api.get(ROOT)?,"result":result}))
        }));
    }
}

pub(super) fn poll(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if let Some(result) = app.studio.cloud.pending.as_ref().and_then(Pending::poll) {
        app.studio.cloud.pending = None;
        match result {
            Ok(result) => {
                app.studio.cloud.providers = result["catalog"]["providers"].clone();
                let response = &result["result"];
                if response["kind"].is_string() {
                    app.studio.cloud.draft.id = val(response, "id").into();
                }
                if let Some(audio) = response["audio"].as_str() {
                    app.studio.cloud.message = format!("Voice test · {:.2} s", response["duration_s"].as_f64().unwrap_or_default());
                    if let Err(error) = sequence::audition(app, ctx, audio) {
                        app.studio.cloud.message = error;
                    }
                } else {
                    app.studio.cloud.message = val(response, "message").to_owned();
                }
                if !response.is_null() && response["audio"].is_null() {
                    app.studio.tts_catalog = None;
                    app.studio.data.engines = Value::Null;
                }
            }
            Err(error) => {
                app.studio.cloud.message = error;
                if app.studio.cloud.providers.is_null() {
                    app.studio.cloud.providers = json!([]);
                }
            }
        }
    }
    if let Some((slug, result)) = app.studio.cloud.voice_import.as_ref()
        .and_then(|(slug, request)| request.poll().map(|result| (slug.clone(), result)))
    {
        app.studio.cloud.voice_import = None;
        if slug == app.studio.slug {
            match result {
                Ok(_) => {
                    app.studio.cloud.voice = None;
                    app.studio.event_refresh = Some(super::Scope::Full);
                }
                Err(error) => app.studio.message = error,
            }
        }
    }
    let preview = app.studio.cloud.preview.as_ref()
        .and_then(|(slug, task)| task.poll().map(|result| (slug.clone(), result)));
    if let Some((slug, result)) = preview {
        app.studio.cloud.preview = None;
        if slug == app.studio.slug && app.studio.page == "Script & Dub" {
            match result.and_then(|value| {
                let audio = value["audio"].as_str().ok_or("No voice preview was returned.")?;
                sequence::audition(app, ctx, audio)
            }) {
                Ok(()) => {}
                Err(error) => app.studio.message = error,
            }
        }
    }
}

fn edit_provider(draft: &mut ProviderDraft, item: &Value) {
    *draft = ProviderDraft {
        id: val(item, "id").into(), name: val(item, "name").into(), kind: val(item, "kind").into(),
        url: val(item, "base_url").into(), key: String::new(), free_only: item["free_only"] == true,
    };
}

pub(super) fn registry(app: &mut FilmcraftApp, ui: &mut Ui) {
    let force_open = std::mem::take(&mut app.studio.cloud.open_registry);
    let header = egui::CollapsingHeader::new("Cloud API · Speech Providers")
        .open(force_open.then_some(true)).show(ui, |ui| {
        if app.studio.cloud.providers.is_null() && app.studio.cloud.pending.is_none() && app.studio.api.is_some() {
            run(app, ui, None, false);
        }
        let busy = app.studio.cloud.pending.is_some();
        if busy { ui.spinner(); }
        let list = app.studio.cloud.providers.clone();
        ui.add_enabled_ui(!busy, |ui| {
            let state = &mut app.studio.cloud;
            let chosen = rows(&list).iter().find(|p| p["id"] == state.draft.id);
            let drop = ComboBox::from_id_salt("cloud-provider-registry")
                .selected_text(chosen.map_or("New provider", |p| val(p, "name")))
                .show_ui(ui, |ui| {
                    let row = ui.selectable_label(state.draft.id.is_empty(), "Custom Provider");
                    app.auto.add_response("studio.cloud.new", &row, "New provider");
                    if row.clicked() {
                        state.draft = ProviderDraft { name: "Custom Provider".into(), kind: "compatible".into(),
                            url: String::new(), free_only: false, ..ProviderDraft::default() };
                        state.test_model.clear();
                    }
                    for provider in rows(&list) {
                        let id = val(provider, "id");
                        let response = ui.selectable_label(state.draft.id == id, val(provider, "name"));
                        app.auto.add_response(&format!("studio.cloud.provider.{id}"), &response, val(provider, "name"));
                        if response.clicked() {
                            edit_provider(&mut state.draft, provider);
                            state.test_model.clear();
                        }
                    }
                });
            app.auto.add_response("studio.cloud.provider", &drop.response, "Cloud provider");

            let draft = &mut state.draft;
            let kind = draft.kind.clone();
            ComboBox::from_id_salt("cloud-provider-type").selected_text(if kind == "openrouter" { "OpenRouter" } else { "OpenAI-compatible" })
                .show_ui(ui, |ui| {
                    ui.selectable_value(&mut draft.kind, "openrouter".into(), "OpenRouter");
                    ui.selectable_value(&mut draft.kind, "compatible".into(), "OpenAI-compatible");
                });
            if kind != draft.kind {
                draft.url = if draft.kind == "openrouter" { OPENROUTER.into() } else { String::new() };
            }
            for (key, label, value, secret) in [
                ("name", "Provider name", &mut draft.name, false),
                ("url", "API base URL", &mut draft.url, false),
                ("key", "API key", &mut draft.key, true),
            ] {
                ui.label(label);
                let field = ui.add(TextEdit::singleline(value).password(secret).char_limit(if secret { 4096 } else { 500 })
                    .hint_text(if secret && chosen.is_some_and(|p| p["has_credential"] == true) { "Credential saved" } else { "" }));
                app.auto.add_response(&format!("studio.cloud.{key}"), &field, label);
            }
            let free = ui.checkbox(&mut draft.free_only, "Free Models Only");
            app.auto.add_response("studio.cloud.free", &free, "Free Models Only");
            if draft.kind == "compatible" {
                ui.weak("Compatible APIs need verified pricing to qualify as free. Turn off this filter to use an explicitly configured model.");
            }
            let saved = ui.add_enabled(!draft.name.trim().is_empty() && !draft.url.trim().is_empty(), Button::new("Save Provider"));
            app.auto.add_response("studio.cloud.save", &saved, "Save Provider");
            let save = saved.clicked().then(|| {
                let mut body = json!({"name":draft.name, "kind":draft.kind, "base_url":draft.url, "free_only":draft.free_only, "discover":true});
                if !draft.id.is_empty() { body["id"] = json!(draft.id); }
                if !draft.key.is_empty() { body["api_key"] = json!(std::mem::take(&mut draft.key)); }
                (ROOT.to_owned(), body)
            });
            let provider_id = draft.id.clone();
            if let Some(action) = save {
                run(app, ui, Some(action), false);
                return;
            }
            if provider_id.is_empty() || chosen.is_some_and(|p| p["configured"] == false) {
                ui.weak("Save this provider to test its connection and discover models.");
                return;
            }
            let path = format!("{ROOT}/{provider_id}");
            ui.horizontal_wrapped(|ui| {
                for (suffix, title) in [("connection", "Test Connection"), ("refresh", "Refresh Models")] {
                    let response = ui.button(title);
                    app.auto.add_response(&format!("studio.cloud.{suffix}"), &response, title);
                    if response.clicked() {
                        run(app, ui, Some((format!("{path}/{suffix}"), json!({}))), false);
                    }
                }
                let remove = ui.button("Remove Provider");
                app.auto.add_response("studio.cloud.remove", &remove, "Remove Provider");
                if remove.clicked() { app.studio.cloud.confirm_remove = true; }
            });
            if app.studio.cloud.confirm_remove {
                ui.label("Remove this provider and its saved credential?");
                ui.horizontal(|ui| {
                    let remove = ui.button("Remove");
                    app.auto.add_response("studio.cloud.remove.confirm", &remove, "Remove provider and credential");
                    if remove.clicked() {
                        app.studio.cloud.confirm_remove = false;
                        app.studio.cloud.draft = ProviderDraft::default();
                        run(app, ui, Some((path.clone(), Value::Null)), true);
                    }
                    if ui.button("Cancel").clicked() { app.studio.cloud.confirm_remove = false; }
                });
            }
            let state = &mut app.studio.cloud;
            let manual_open = std::mem::take(&mut state.open_manual);
            let manual = egui::CollapsingHeader::new("+ Add Custom Model").open(manual_open.then_some(true)).show(ui, |ui| {
                for (label, value) in [("Model ID", &mut state.manual_id), ("Voice IDs (comma separated)", &mut state.manual_voices),
                    ("Languages (optional)", &mut state.manual_languages)] {
                    ui.label(label);
                    let field = ui.add(TextEdit::singleline(value).char_limit(500));
                    app.auto.add_response(&format!("studio.cloud.manual.{label}"), &field, label);
                }
                if state.manual_format.is_empty() { state.manual_format = "wav".into(); }
                ComboBox::from_id_salt("manual-cloud-format").selected_text(&state.manual_format).show_ui(ui, |ui| {
                    for fmt in ["wav", "mp3", "pcm"] { ui.selectable_value(&mut state.manual_format, fmt.to_owned(), fmt.to_uppercase()); }
                });
                let save = ui.button("Save Speech Model");
                app.auto.add_response("studio.cloud.manual", &save, "Save Speech Model");
                save.clicked().then(|| json!({"model":state.manual_id,"voices":state.manual_voices,
                    "format":state.manual_format,"languages":state.manual_languages}))
            }).body_returned.flatten();
            if let Some(body) = manual {
                run(app, ui, Some((format!("{path}/manual"), body)), false);
                return;
            }
            let Some(provider) = chosen else { return };
            if !rows(&provider["choices"]).is_empty() {
                let state = &mut app.studio.cloud;
                let current = rows(&provider["choices"]).iter().find(|model| model["id"] == state.test_model);
                ComboBox::from_id_salt("cloud-registry-test-model").selected_text(current.map_or("Choose a test model", |m| val(m, "display")))
                    .show_ui(ui, |ui| {
                        for model in rows(&provider["choices"]) {
                            let id = val(model, "id");
                            let label = val(model, "display");
                            let row = ui.selectable_value(&mut state.test_model, id.to_owned(), label);
                            app.auto.add_response(&format!("studio.cloud.preview-model.{id}"), &row, label);
                        }
                    });
                let text = ui.add(TextEdit::singleline(&mut state.test_text).hint_text("Voice test text (optional)").char_limit(500));
                app.auto.add_response("studio.cloud.preview-text", &text, "Voice test text");
                let test = ui.add_enabled(!state.test_model.is_empty(), Button::new("Test Voice"));
                app.auto.add_response("studio.cloud.preview", &test, "Test Voice");
                if test.clicked() {
                    let body = json!({"engine": state.test_model, "text":state.test_text});
                    run(app, ui, Some((format!("{ROOT}/test-voice"), body)), false);
                }
            }
        });
        if !app.studio.cloud.message.is_empty() {
            ui.label(&app.studio.cloud.message);
        }
    });
    app.auto.add_response("studio.models.cloud", &header.header_response, "Cloud API · Speech Providers");
}

pub(super) fn project_preview(app: &mut FilmcraftApp, ui: &mut Ui, enabled: bool) {
    let pending = app.studio.cloud.preview.is_some();
    let line = super::workflow_ui::current(app).map(super::production::key).unwrap_or("").to_owned();
    let control = ui.add_enabled(enabled && !line.is_empty() && !pending, Button::new(if pending { "Testing voice…" } else { "Test Voice" }));
    app.auto.add_response("studio.tts.cloud-preview", &control, "Test Voice");
    if control.clicked() && let Some(api) = app.studio.api.clone() {
        let slug = app.studio.slug.clone();
        let path = format!("/api/projects/{slug}/tts/cloud-preview");
        app.studio.cloud.preview = Some((slug, Pending::spawn(ui.ctx(), move || api.send_long(&path, json!({"line_id":line})))));
    }
}


pub(super) fn custom_voice(
    app: &mut FilmcraftApp, ui: &mut Ui, speaker: &str, narration: bool, enabled: bool,
) {
    let control = ui.add_enabled(enabled && !speaker.is_empty(), Button::new("+ Custom Voice").small());
    app.auto.add_response("studio.tts.custom-voice", &control, "Custom Voice");
    if control.clicked() {
        super::sequence::stop_audition(app);
        let project = &app.studio.data.project["project"];
        app.studio.cloud.voice = Some(VoiceDraft {
            name: String::new(), source: None, transcript: String::new(),
            slug: app.studio.slug.clone(),
            engine: val(project, "tts_engine").into(),
            language: val(&project["languages"], "target").into(),
            speaker: speaker.into(),
            target_narrator: narration,
            single: project["dubbing_workflow"] == "single",
            assignments: app.studio.data.cast["assignments"].clone(),
            revision: project["revision"].clone(),
        });
    }
}

pub(super) fn voice_dialog(app: &mut FilmcraftApp, ui: &Ui) {
    let Some(mut draft) = app.studio.cloud.voice.take() else { return };
    if draft.slug != app.studio.slug || app.studio.page != "Script & Dub" { return; }
    let busy = app.studio.cloud.voice_import.is_some();
    let mut browse = false;
    let mut save = false;
    let mut close = false;
    let required_text = !draft.engine.starts_with("cloud-");
    egui::Modal::new(egui::Id::unique("custom-tts-voice")).show(ui.ctx(), |ui| {
        ui.heading("Custom Voice");
        ui.set_min_width(340.);
        let name = ui.add(TextEdit::singleline(&mut draft.name).hint_text("Voice name").char_limit(120));
        app.auto.add_response("studio.tts.custom-voice.name", &name, "Voice name");
        let reference = ui.add_enabled(!busy, Button::new("Choose reference audio…"));
        app.auto.add_response("studio.tts.custom-voice.browse", &reference, "Choose reference audio");
        browse = reference.clicked();
        if let Some(name) = draft.source.as_ref().and_then(|path| path.file_name()) {
            ui.label(name.to_string_lossy());
        }
        ui.label(if required_text { "Reference transcript" } else { "Reference transcript (optional)" });
        let transcript = ui.add(TextEdit::multiline(&mut draft.transcript).desired_rows(3).char_limit(4000));
        app.auto.add_response("studio.tts.custom-voice.transcript", &transcript, "Reference transcript");
        ui.horizontal(|ui| {
            let button = ui.add_enabled(!busy && !draft.name.trim().is_empty() && draft.source.is_some()
                && (!required_text || draft.transcript.trim().chars().count() >= 5), Button::new("Save and Assign"));
            app.auto.add_response("studio.tts.custom-voice.save", &button, "Save and Assign");
            save = button.clicked();
            close = ui.add_enabled(!busy, Button::new("Cancel")).clicked();
        });
        if busy { ui.spinner(); }
        if !app.studio.message.is_empty() && !busy { ui.weak(&app.studio.message); }
    });
    if close { return; }
    if save && let (Some(api), Some(source)) = (app.studio.api.clone(), draft.source.clone()) {
        let name = draft.name.trim().to_owned();
        let language = draft.language.clone();
        let transcript = draft.transcript.trim().to_owned();
        let engine = draft.engine.clone();
        let route = format!("/api/projects/{}/voice-assignments", draft.slug);
        let speaker = draft.speaker.clone();
        let revision = draft.revision.clone();
        let narration = draft.target_narrator;
        let single = draft.single;
        let mut assignments = draft.assignments.as_object().cloned().unwrap_or_default();
        app.studio.message.clear();
        app.studio.cloud.voice_import = Some((draft.slug.clone(), Pending::spawn(ui.ctx(), move || {
            let id = super::voices::import_reference(&api, source, name, language, transcript, Some(engine))?;
            if narration { assignments.clear(); }
            assignments.insert(speaker, json!(id));
            api.send("POST", &route, json!({"assignments":assignments, "expected_revision":revision, "bind_narrator":narration || single}))
                .map_err(|error| format!("Voice saved in the library. Assignment failed: {error}"))?;
            Ok(id)
        })));
    }
    app.studio.cloud.voice = Some(draft);
    if browse {
        app.pick_ui(crate::FileDialog::open_file("Reference audio", &["wav", "mp3", "flac"]), |app, paths| {
            if let Some(draft) = &mut app.studio.cloud.voice
                && let Some(path) = paths.first().map(PathBuf::from)
            {
                if draft.name.is_empty() {
                    draft.name = path.file_stem().unwrap_or_default().to_string_lossy().into_owned();
                }
                draft.source = Some(path);
            }
        });
    }
}
