use super::{Api, FilmcraftApp, Pending, json, rows, service, val, valid_slug};
use serde_json::Value;
use std::{io, path::PathBuf};

#[derive(Default)]
pub(super) struct State {
    search: String,
    selected: String,
    profile: Value,
    draft: String,
    request: Option<Pending<(Value, Value)>>,
    error: String,
    confirm_remove: bool,
    source: Option<PathBuf>,
    name: String,
    language: String,
    transcript: String,
}

impl State {
    pub(super) fn poll(&mut self, voices: &mut Value) {
        if let Some(result) = self.request.as_ref().and_then(Pending::poll) {
            self.request = None;
            match result {
                Ok((list, detail)) => {
                    *voices = list;
                    self.selected = val(&detail, "id").to_owned();
                    self.draft = val(&detail, "ref_text").to_owned();
                    self.profile = detail;
                    self.error.clear();
                }
                Err(error) => self.error = error,
            }
        }
    }

    fn run(&mut self, ui: &egui::Ui, api: &Api, work: impl FnOnce(&Api) -> Result<String, String> + Send + 'static) {
        if self.request.is_some() {
            return;
        }
        let api = api.clone();
        self.request = Some(Pending::spawn(ui.ctx(), move || {
            let selected = work(&api)?;
            let list = api.get("/api/voice-library")?;
            let detail = if valid_slug(&selected) { api.get(&format!("/api/voice-library/{selected}"))?["profile"].clone() } else { Value::Null };
            Ok((list, detail))
        }));
    }
}

pub(super) fn import_reference(api: &Api, source: PathBuf, name: String, language: String, transcript: String, engine: Option<String>) -> Result<String, String> {
    let imports = service::data_root().join("imports");
    let stage = || -> io::Result<_> {
        std::fs::create_dir_all(&imports)?;
        let temp = tempfile::Builder::new().prefix("voice-").tempdir_in(imports)?;
        let mut path = temp.path().join("reference");
        path.set_extension(source.extension().unwrap_or(std::ffi::OsStr::new("wav")));
        std::fs::copy(source, &path)?;
        Ok((temp, path))
    };
    let (_temp, path) = stage().map_err(|e| format!("Could not prepare reference audio: {e}"))?;
    let result = api.send(
        "POST",
        "/api/voice-library/reference",
        json!({
            "source_path": path, "name": name, "language": language, "transcript": transcript, "engine":engine,
        }),
    )?;
    Ok(val(&result["profile"], "id").to_owned())
}

pub(super) fn draw(app: &mut FilmcraftApp, ui: &mut egui::Ui) {
    let mut audition = None;
    let state = &mut app.studio.utilities.voices;
    let Some(api) = app.studio.api.as_ref() else { return };
    let busy = state.request.is_some();
    if busy {
        ui.spinner();
    }
    if !state.error.is_empty() {
        ui.colored_label(ui.visuals().error_fg_color, &state.error);
    }
    let search = ui.add(egui::TextEdit::singleline(&mut state.search).hint_text("Search saved voices"));
    app.auto.add("studio.voices.search", search.rect, "Search saved voices");
    let query = state.search.trim().to_lowercase();
    egui::ScrollArea::vertical().id_salt("voice-results").max_height(150.).show(ui, |ui| {
        for voice in rows(&app.studio.data.voices["profiles"]) {
            let id = val(voice, "id");
            let name = val(voice, "name");
            let language = val(voice, "language");
            if !valid_slug(id) || (!name.to_lowercase().contains(&query) && !language.to_lowercase().contains(&query)) {
                continue;
            }
            let favorite = if voice["favorite"] == true { "★ " } else { "" };
            let button = ui.add_enabled(!busy, egui::Button::selectable(state.selected == id, format!("{favorite}{name} · {language}")));
            app.auto.add(&format!("studio.voices.select.{id}"), button.rect, name);
            if button.clicked() {
                let id = id.to_owned();
                state.confirm_remove = false;
                state.run(ui, api, move |_| Ok(id));
            }
        }
    });
    if valid_slug(&state.selected) {
        let id = state.selected.clone();
        let favorite = state.profile["favorite"] == true;
        ui.separator();
        ui.strong(val(&state.profile, "name"));
        ui.horizontal_wrapped(|ui| {
            if ui.button("Listen").clicked() {
                audition = Some(val(&state.profile, "audio_url").to_owned());
            }
            if ui.add_enabled(!busy, egui::Button::new(if favorite { "Unfavorite" } else { "Favorite" })).clicked() {
                let id = id.clone();
                state.run(ui, api, move |api| {
                    api.send("POST", &format!("/api/voice-library/{id}/favorite"), json!({"enabled": !favorite}))?;
                    Ok(id)
                });
            }
        });
        let compatible = rows(&state.profile["model_compatibility"]).iter().filter_map(Value::as_str).collect::<Vec<_>>().join(", ");
        if !compatible.is_empty() {
            ui.weak(format!("Compatible with {compatible}"));
        }
        ui.label("Reference transcript");
        ui.add(egui::TextEdit::multiline(&mut state.draft).desired_rows(3).char_limit(4000));
        let revision = val(&state.profile, "reference_revision").to_owned();
        if ui
            .add_enabled(
                !busy && !revision.is_empty() && !state.draft.trim().is_empty() && state.draft != val(&state.profile, "ref_text"),
                egui::Button::new("Save reference transcript"),
            )
            .clicked()
        {
            let id = id.clone();
            let text = state.draft.clone();
            state.run(ui, api, move |api| {
                api.send("PUT", &format!("/api/voice-library/{id}/reference"), json!({"expected_revision": revision, "text": text}))?;
                Ok(id)
            });
        }
        let used = rows(&state.profile["used_by"]).iter().filter_map(Value::as_str).collect::<Vec<_>>();
        if !used.is_empty() {
            ui.weak(format!("Assigned in {}. Reassign those speakers before removing this voice.", used.join(", ")));
        } else if ui.add_enabled(!busy, egui::Button::new("Remove voice…")).clicked() {
            state.confirm_remove = true;
        }
        if state.confirm_remove {
            ui.label("Move this voice profile to the library trash?");
            ui.horizontal(|ui| {
                if ui.add_enabled(!busy, egui::Button::new("Move to trash")).clicked() {
                    state.confirm_remove = false;
                    state.run(ui, api, move |api| {
                        api.delete(&format!("/api/voice-library/{id}"))?;
                        Ok(String::new())
                    });
                }
                if ui.button("Keep voice").clicked() {
                    state.confirm_remove = false;
                }
            });
        }
    }
    ui.separator();
    ui.collapsing("Add a voice reference", |ui| {
        if ui.add_enabled(!busy, egui::Button::new("Choose WAV…")).clicked()
            && let Some(path) = rfd::FileDialog::new().add_filter("WAV audio", &["wav"]).pick_file()
        {
            state.name = path.file_stem().unwrap_or_default().to_string_lossy().into_owned();
            state.source = Some(path);
        }
        ui.horizontal(|ui| {
            ui.label("Name");
            ui.text_edit_singleline(&mut state.name);
        });
        ui.horizontal(|ui| {
            ui.label("Language code");
            ui.add(egui::TextEdit::singleline(&mut state.language).char_limit(10));
        });
        ui.label("Reference transcript");
        ui.add(egui::TextEdit::multiline(&mut state.transcript).desired_rows(3).char_limit(4000));
        if ui
            .add_enabled(
                !busy
                    && state.source.is_some()
                    && !state.name.trim().is_empty()
                    && state.language.trim().len() >= 2
                    && state.transcript.trim().chars().count() >= 5,
                egui::Button::new("Save voice"),
            )
            .clicked()
            && let Some(source) = state.source.clone()
        {
            let (name, language, transcript) = (state.name.trim().to_owned(), state.language.trim().to_owned(), state.transcript.trim().to_owned());
            state.run(ui, api, move |api| import_reference(api, source, name, language, transcript, None));
        }
    });
    if let Some(route) = audition
        && let Err(error) = super::sequence::audition(app, ui.ctx(), &route)
    {
        app.studio.utilities.voices.error = error;
    }
}
