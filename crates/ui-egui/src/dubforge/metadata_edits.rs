use super::{Data, FilmcraftApp, Pending, Studio, Update, json, prepare_history, rows, val, valid_slug};
use serde_json::Value;
use std::collections::{BTreeSet, VecDeque};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone)]
pub(super) enum Edit {
    Dialogue { mode: String, lines: BTreeSet<String>, speaker: Option<String> },
    CreateSpeaker,
    Voice { speaker: String, profile: Option<String> },
}

#[derive(Clone)]
struct Request {
    route: String,
    body: Value,
}

struct Entry {
    edit: Edit,
    request: Option<Request>,
    submitted: bool,
}
#[derive(Default)]
pub(super) struct Queue {
    entries: VecDeque<Entry>,
    work: Option<Pending<(bool, Option<String>, Result<Data, String>)>>,
    pub(super) error: Option<String>,
    pub(super) review_failure: bool,
    overlay: Option<(Value, Value)>,
    pub(super) deferred_command: Option<(String, Value)>,
}

impl Queue {
    pub(super) fn active(&self) -> bool {
        !self.entries.is_empty()
    }
}

impl Studio {
    pub(super) fn speakers(&self) -> &Value {
        self.edits.overlay.as_ref().map_or(&self.data.speakers, |(speakers, _)| speakers)
    }

    pub(super) fn cast(&self) -> &Value {
        self.edits.overlay.as_ref().map_or(&self.data.cast, |(_, cast)| cast)
    }

    pub(super) fn redraw_edits(&mut self) {
        if !self.edits.active() {
            self.edits.overlay = None;
            return;
        }
        let mut speakers = self.data.speakers.clone();
        let mut cast = self.data.cast.clone();
        for entry in &self.edits.entries {
            match &entry.edit {
                Edit::Dialogue { mode, lines, speaker } if mode == &self.mapping_mode => {
                    preview_mapping(&mut speakers, lines, speaker.as_deref());
                }
                Edit::Voice { speaker, profile } => {
                    patch_voice(&mut cast["assignments"], speaker, profile.as_deref());
                    let name =
                        profile.as_ref().and_then(|id| rows(&self.data.voices["profiles"]).iter().find(|row| val(row, "id") == id)).map(|row| val(row, "name"));
                    patch_voice(&mut cast["assignment_names"], speaker, name);
                }
                _ => {}
            }
        }
        self.edits.overlay = Some((speakers, cast));
    }

    pub(super) fn mapping_edit_pending(&self) -> bool {
        self.edits.entries.iter().any(|entry| matches!(&entry.edit, Edit::Dialogue { .. } | Edit::CreateSpeaker))
    }

    pub(super) fn enqueue_edit(&mut self, ctx: &egui::Context, edit: Edit) {
        if !valid_slug(&self.slug) || self.api.is_none() || self.project_switch.is_some() || self.edits.deferred_command.is_some() {
            return;
        }
        if self.edits.error.is_some() || self.edits.entries.len() >= 128 {
            self.message = "Pending assignments must be saved before adding more.".into();
            return;
        }
        if rows(&self.data.jobs["jobs"]).iter().any(|job| job["slug"] == self.slug && matches!(job["status"].as_str(), Some("queued" | "running"))) {
            self.message = "Wait for project processing to finish before assigning.".into();
            return;
        }
        // Media edits and processing use the existing serial request lane. Prevent
        // enqueuing against a registry that one of those operations is replacing.
        if self.pending.is_some() && self.publishing_mapping {
            self.message = "Wait for dialogue publication to finish before assigning.".into();
            return;
        }
        self.edits.entries.push_back(Entry { edit, request: None, submitted: false });
        self.impact_report = Value::Null;
        self.redraw_edits();
        ctx.request_repaint();
    }
}

fn patch_voice(map: &mut Value, speaker: &str, profile: Option<&str>) {
    if let Some(profile) = profile {
        map[speaker] = json!(profile);
    } else if let Some(map) = map.as_object_mut() {
        map.remove(speaker);
    }
}

fn preview_mapping(doc: &mut Value, lines: &BTreeSet<String>, speaker: Option<&str>) {
    let index = speaker.and_then(|id| rows(&doc["speakers"]).iter().position(|row| val(row, "id") == id));
    if speaker.is_some() && index.is_none() {
        return;
    }
    let color = index.map_or(Value::Null, |i| doc["speakers"][i]["color"].clone());
    for id in lines {
        let old = doc["line_speakers"][id]["speaker_ref"].as_str().map(str::to_owned);
        if old.as_deref() == speaker {
            continue;
        }
        if let Some(previous) = old.and_then(|id| rows(&doc["speakers"]).iter().position(|row| val(row, "id") == id)) {
            let count = doc["speakers"][previous]["count"].as_u64().unwrap_or(0);
            doc["speakers"][previous]["count"] = json!(count.saturating_sub(1));
        }
        if let Some(i) = index {
            let count = doc["speakers"][i]["count"].as_u64().unwrap_or(0);
            doc["speakers"][i]["count"] = json!(count + 1);
        }
        doc["line_speakers"][id]["speaker_ref"] = json!(speaker);
        doc["line_speakers"][id]["resolved_speaker_ref"] = json!(speaker);
        doc["line_speakers"][id]["speaker_color"] = color.clone();
    }
}

fn request(slug: &str, data: &Data, edit: &Edit) -> Request {
    let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos();
    let operation_id = format!("native-{}-{id}", std::process::id());
    let (suffix, body) = match edit {
        Edit::CreateSpeaker => (
            "speakers/create?mode=human".into(),
            json!({"payload":{"next_display_name":true},"operation_id":operation_id,
                "expected_revision":data.speakers_human["revision"],"expected_script_revision":data.speakers_human["script_revision"]}),
        ),
        Edit::Dialogue { mode, lines, speaker } => {
            let doc = if mode == "human" { &data.speakers_human } else { &data.speakers_ai };
            // Keep the same receipt ID and expected revisions on a retry after an ambiguous response.
            (
                format!("speakers/assign?mode={mode}"),
                json!({
                    "payload":{"line_ids":lines,"speaker_id":speaker}, "operation_id":operation_id,
                    "expected_revision":doc["revision"], "expected_script_revision":doc["script_revision"],
                }),
            )
        }
        Edit::Voice { speaker, profile } => {
            let mut assignments = data.cast["assignments"].clone();
            patch_voice(&mut assignments, speaker, profile.as_deref());
            (
                "voice-assignments".into(),
                json!({"assignments":assignments,
                "expected_revision":data.cast["revision"], "bind_narrator":speaker == "NARRATOR"}),
            )
        }
    };
    Request { route: format!("/api/projects/{slug}/{suffix}"), body }
}

pub(super) fn poll(app: &mut FilmcraftApp, ctx: &egui::Context) {
    let studio = &mut app.studio;
    if let Some(result) = studio.edits.work.as_ref().and_then(Pending::poll) {
        studio.edits.work = None;
        match result {
            Ok((true, created, Ok(data))) => {
                let update = Update { slug: studio.slug.clone(), data, open: false, stems: studio.stem_modified, history_epoch: 0, problems: Vec::new() };
                if let Some(entry) = studio.edits.entries.front_mut() {
                    entry.submitted = true;
                }
                if let Err(error) = prepare_history::apply(app, &update) {
                    app.studio.edits.error = Some(error);
                    return;
                }
                let studio = &mut app.studio;
                studio.edits.entries.pop_front();
                let data = update.data;
                studio.data.project = data.project;
                studio.data.speakers_ai = data.speakers_ai;
                studio.data.speakers_human = data.speakers_human;
                studio.data.cast = data.cast;
                studio.data.segments = data.segments;
                studio.data.script = data.script;
                studio.data.takes = data.takes;
                studio.data.tts_settings = data.tts_settings;
                studio.sync_mapping();
                if let Some(id) = created && studio.mapping_mode == "human" {
                    studio.speaker = id;
                }
            }
            Ok((submitted, _, Err(error))) => {
                if let Some(entry) = studio.edits.entries.front_mut() {
                    entry.submitted |= submitted;
                }
                studio.edits.error = Some(error);
            }
            Ok((false, _, Ok(_))) => studio.edits.error = Some("Assignment was not confirmed.".into()),
            Err(error) => studio.edits.error = Some(error),
        }
    }

    let studio = &mut app.studio;
    if studio.pending.is_some() || studio.edits.error.is_some() || studio.edits.work.is_some() {
        return;
    }
    if let (Some(entry), Some(api)) = (studio.edits.entries.front_mut(), studio.api.clone()) {
        let slug = studio.slug.clone();
        let mut data = studio.data.clone();
        let writing = entry.request.get_or_insert_with(|| request(&slug, &data, &entry.edit)).clone();
        let submitted = entry.submitted;
        studio.edits.work = Some(Pending::spawn(ctx, move || {
            let route = format!("/api/projects/{slug}");
            let mut created = None;
            // Replaying a creation returns its original ID, including after a failed refresh.
            if !submitted || writing.route.ends_with("/speakers/create?mode=human") {
                match api.send("POST", &writing.route, writing.body.clone()) {
                    Ok(response) => created = response["created_speaker_id"].as_str().map(str::to_owned),
                    Err(error) if writing.route.ends_with("/voice-assignments") => {
                        let mut receipt = writing.body;
                        receipt["confirm_existing"] = json!(true);
                        if api.send("POST", &writing.route, receipt).is_err() {
                            return Ok((false, None, Err(error)));
                        }
                    }
                    Err(error) => return Ok((false, None, Err(error))),
                }
            }
            let updated = (|| {
                data.project = api.get(&route)?;
                data.speakers_ai = api.get(&format!("{route}/speakers?mode=ai"))?;
                data.speakers_human = api.get(&format!("{route}/speakers?mode=human"))?;
                data.cast = api.get(&format!("{route}/voice-assignments"))?;
                data.segments = api.get(&format!("{route}/segments"))?;
                data.script = api.get(&format!("{route}/script"))?;
                data.takes = api.get(&format!("{route}/takes"))?;
                data.tts_settings = api.get(&format!("{route}/tts/config"))?;
                Ok(data)
            })();
            Ok((true, created, updated))
        }));
    } else if let Some((id, params)) = studio.edits.deferred_command.take()
        && let Err(error) = crate::menus::invoke_command(app, ctx, &id, params)
    {
        app.studio.message = error;
    }
}

pub(super) fn failure_dialog(app: &mut FilmcraftApp, ctx: &egui::Context) {
    if !app.studio.edits.review_failure {
        return;
    }
    let mut discard = false;
    let mut close = false;
    let response = egui::Modal::new(egui::Id::unique("assignment-save-recovery")).show(ctx, |ui| {
        ui.set_width(390.);
        ui.heading("Pending assignments");
        if let Some(error) = &app.studio.edits.error {
            ui.label(error);
        }
        ui.label(format!("{} assignment edit(s) still need confirmation.", app.studio.edits.entries.len()));
        ui.label("Keep the edits and retry after resolving the error, or reload the backend project and discard the pending changes.");
        ui.horizontal(|ui| {
            discard = ui.button("Discard pending & reload").clicked();
            close = ui.button("Keep pending").clicked();
        });
    });
    if discard {
        app.studio.edits = Queue::default();
        app.studio.refresh(ctx);
    } else if close || response.should_close() {
        app.studio.edits.review_failure = false;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn optimistic_mapping_keeps_timing_and_counts_across_repeated_edits() {
        let mut doc = json!({"speakers":[{"id":"S01","count":1,"color":"#aaaaaa"},{"id":"S02","count":0,"color":"#bbbbbb"}],
            "line_speakers":{"L1":{"speaker_ref":"S01","start":17.25}}});
        let lines = BTreeSet::from(["L1".to_owned()]);
        for index in 0..20 {
            let speaker = if index % 2 == 0 { "S02" } else { "S01" };
            preview_mapping(&mut doc, &lines, Some(speaker));
            preview_mapping(&mut doc, &lines, Some(speaker));
            assert_eq!(doc["line_speakers"]["L1"]["speaker_ref"], speaker);
            assert_eq!(doc["line_speakers"]["L1"]["start"], 17.25);
            assert_eq!(doc["speakers"][usize::from(speaker == "S02")]["count"], 1);
            assert_eq!(doc["speakers"][usize::from(speaker == "S01")]["count"], 0);
        }
    }
}
