"""Native production routes over the shared DubForge project and job services."""
from __future__ import annotations

import re
import hashlib
import shutil
import tempfile
from functools import lru_cache
import uuid
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from . import prepare_history
from .atomicio import FileLocked, atomic_write_json, read_json
from .project import ProjectError, load_project, require_project, save_project, set_stage
from .tools import ai_explain, ai_visual, dubbing_exchange, dubbing_workflow as workflow, media, narration
from .tools import visual_evidence, vision_models
from .tools.speaker_storage import WriteBatch
from .tools import cloud_tts, script, speakers, tts, tts_config, tts_engines, voice_assignments, voice_library


class ExchangeInput(BaseModel):
    line_ids: list[str] | None = None


class ExchangeOutput(BaseModel):
    context: dict
    output: str = Field(max_length=2_000_000)
    validation_token: str | None = None


class AnalysisAction(BaseModel):
    action: Literal["plan", "resume", "selected", "retry", "skip", "analyze"]
    block_id: str | None = None
    fingerprint: str | None = None


class AnalysisRange(BaseModel):
    fingerprint: str
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)


class ExplainAction(BaseModel):
    action: Literal["plan", "analyze", "resume", "selected", "retry", "reanalyze"]
    block_id: str | None = None
    fingerprint: str | None = None


class AnalysisMode(BaseModel):
    mode: Literal["dubbing", "explanation"]
    expected_revision: int | None = None


class ExplainReview(BaseModel):
    action: Literal["validate", "save", "approve"]
    token: str
    observations: dict | None = None


class ProjectSettings(BaseModel):
    expected_revision: int
    target_language: str | None = Field(None, pattern=r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
    tts_engine: str | None = None
    tts_options: dict | None = None
    ai_visual_options: dict | None = None
    ai_explain_options: dict | None = None
    ai_visual_prompt_preset: str | None = Field(None, max_length=64)
    ai_explain_prompt_preset: str | None = Field(None, max_length=64)


class VoiceAssignment(BaseModel):
    assignments: dict[str, str]
    expected_revision: int
    bind_narrator: bool = False
    preset_engine: str | None = None
    confirm_existing: bool = False


class Generate(BaseModel):
    line_id: str | None = Field(default=None, pattern=r"^L[0-9]{6}$")
    line_ids: list[str] | None = Field(default=None, min_length=1)
    force: bool = False
    only_failed: bool = False


class TakeScope(BaseModel):
    """The dialogue lines a timeline action applies to (one or many)."""

    line_ids: list[str] = Field(min_length=1, max_length=500)


def edit(slug, label, idle, operation, *, settings_only=False):
    with workflow._lock(slug):
        idle(slug)
        try:
            prepare_history.capture(slug, "Existing project resources", settings_only=settings_only)
            result = operation()
            prepare_history.capture(slug, label, settings_only=settings_only)
            return result
        except FileLocked as error:
            name = Path(error.path).name
            raise ProjectError("PROJECT_WRITE_LOCKED", f"Could not replace {name}. Close any program holding the project file, then retry.") from error


@lru_cache(maxsize=2048)
def _take_digest(path, _mtime, _size):
    from .hashing import sha256_file
    return sha256_file(path)


def _usable_take(entry, script_hash):
    meta, path = entry["meta"], entry["audio"]
    if meta.get("status") not in ("generated", "approved", "fitted", "placed") or meta.get("text_sha256") != script_hash:
        return False
    try:
        stat = path.stat()
        return stat.st_size > 44 and meta.get("wav_sha256") == _take_digest(path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return False


def take_rows(slug):
    root = require_project(slug)
    project = load_project(slug)
    assignments = project.get("voice_assignments") or {}
    bindings = {}
    final = read_json(root / workflow.FINAL, {})
    narration_active = ai_explain.mode(project) == "explanation" and workflow.narration_current(final)
    engine = project.get("tts_engine") or "voxcpm2"
    preset_only = tts_engines.uses_presets(engine, project)
    scope = "explanation" if narration_active else "dubbing"
    preset_bindings = voice_assignments.presets_for(project, engine, scope) if preset_only else {}
    slots = {row["line_id"]: row for row in final.get("lines", [])}
    targets = {row["line_id"]: row for row in read_json(root / workflow.SCRIPT, {}).get("lines", [])}
    result = []
    archived = []
    retired = read_json(root / tts.RETIRED, default={}) or {}
    for path in sorted((root / "takes").glob("L*.json")):
        lid = path.stem
        if not re.fullmatch(r"L[0-9]{6}", lid):
            continue
        take = read_json(path, {})
        if not tts.active_take(take, retired):
            start = slots.get(lid, {}).get("start", retired.get("_removed_narration_slots", {}).get(lid))
            if take and lid in retired and start is not None:
                archived.append({"line_id": lid, "start": start, "wav_sha256": take.get("wav_sha256")})
            continue
        if lid not in slots:
            continue
        wave = root / "takes/audio" / f"{lid}.wav"
        missing = not wave.is_file()
        row = slots[lid]
        current = targets.get(lid, {})
        text_hash = hashlib.sha256((current.get("target_text") or "").encode("utf-8")).hexdigest()
        stale = bool(take.get("text_sha256") and take["text_sha256"] != text_hash)
        speaker = row.get("speaker_ref")
        if preset_only:
            profile = None
        elif narration_active:
            profile = project.get("narration_voice_profile") or (project.get("voice") or {}).get("profile_id")
        elif project.get("dubbing_workflow") == "single":
            profile = assignments.get("NARRATOR") or (project.get("voice") or {}).get("profile_id")
        else:
            profile = assignments.get(speaker) or assignments.get(f"human:{speaker}")
        if profile and profile not in bindings:
            try:
                bindings[profile] = voice_library.binding(profile)
            except ProjectError:
                bindings[profile] = {}
        actual_voice = take.get("voice") or {}
        expected_voice = bindings.get(profile, {})
        # A TTS engine, voice or generation setting is only there to make the *next* take.
        # A take that already has valid audio stays usable until its own dialogue text or
        # audio changes, or the user regenerates or deletes it. `voice_mismatch` only
        # reports that the current selection differs, so the UI can say where the audio
        # came from; it never takes the take out of the timeline, count or Edit handoff.
        voice_mismatch = bool(take.get("provider") and take["provider"] != engine)
        if preset_only:
            selected = preset_bindings.get(voice_assignments.preset_key(project, scope, row))
            voice_mismatch |= bool(selected) and actual_voice.get("builtin_voice") != selected
        if profile:
            voice_mismatch |= bool(expected_voice) and actual_voice.get("ref_sha256") != expected_voice.get("ref_sha256")
            voice_mismatch |= bool(actual_voice.get("profile_id") and actual_voice["profile_id"] != profile)
        catalog = tts.take_catalog(root, lid, take)
        active = next((entry for entry in catalog if entry["restore_id"] is None), {})
        choices = [{"take_identity": entry["take_identity"], "take_number": entry["take_number"],
                    "restore_id": entry["restore_id"], "active": entry["restore_id"] is None,
                    "wav_sha256": entry["meta"]["wav_sha256"]}
                   for entry in catalog if _usable_take(entry, text_hash)]
        result.append({**take, "line_id": lid, "start": row["start"], "end": row["end"],
                       "take_identity": active.get("take_identity"), "take_number": active.get("take_number"),
                       "available_takes": choices,
                       "slot_duration_s": row["end"] - row["start"], "audio_missing": missing,
                       "translation_stale": stale, "voice_mismatch": voice_mismatch,
                       "url": None if missing else f"/api/projects/{slug}/takes/{lid}/audio"})
    return {"takes": result, "retired": archived}


def require_no_edit_references(root):
    saved = read_json(root / "studio.fcproj", default={}) or {}
    project = saved.get("project", {})
    items = project.get("items", {})
    sequences = project.get("dubbing_sequences") or []
    review = str(sequences[1]) if len(sequences) == 3 else ""
    for key, item in items.items():
        if key == review:
            continue
        sequence = item.get("kind", {}).get("Sequence") or {}
        for track in sequence.get("audio_tracks", []) + sequence.get("video_tracks", []):
            for clip in track.get("items", []):
                media = items.get(str(clip.get("item")), {}).get("kind", {}).get("Media", {}).get("media", {})
                source = (media.get("File") or {}).get("path", "").replace(chr(92), "/").lower()
                if str(clip.get("item")) == review or "filmcraft-takes/" in source or "takes/audio/" in source:
                    raise ProjectError("SCRIPT_USED_IN_EDIT", "Generated dialogue is in a saved Edit sequence. Use a separate project for a replacement script.", http_status=409)


def remove_script(slug, expected_revision, line_ids=None):
    root = require_project(slug)
    project = load_project(slug)
    final = read_json(root / workflow.FINAL, default={}) or {}
    previous = read_json(root / workflow.SCRIPT, default={}) or {}
    explaining = ai_explain.mode(project) == "explanation"
    if not explaining:
        require_no_edit_references(root)
    if workflow.narration_current(final) != explaining or not any(
        (line.get("target_text") or "").strip() for line in previous.get("lines", [])
    ):
        raise ProjectError("SCRIPT_NOT_IMPORTED", "There is no imported script for this workflow.")
    if previous.get("revision") != expected_revision:
        raise ProjectError("REVISION_CONFLICT", "The script changed. Review it before deleting.")
    slots = {line["line_id"]: line["start"] for line in final.get("lines", [])}
    selected = slots
    if line_ids is not None:
        if (not explaining or not isinstance(line_ids, list) or not line_ids
                or any(not isinstance(lid, str) or lid not in slots for lid in line_ids)):
            raise ProjectError("SCRIPT_SELECTION_INVALID", "Select existing Explanation narration segments before deleting.")
        selected = {lid: slots[lid] for lid in line_ids}
    revisions = root / "work/script/revisions"
    revision = max([expected_revision, *(int(path.stem) for path in revisions.glob("*.json") if path.stem.isdecimal())]) + 1
    batch = WriteBatch(root)
    if explaining:
        narration.unpublish(root, final, previous, batch, revision, selected)
    if explaining and len(selected) < len(slots):
        updated = {**previous, "revision": revision,
                   "lines": [row for row in previous["lines"] if row["line_id"] not in selected]}
    else:
        updated = script.empty_document(project, {"lines": [] if explaining else final.get("lines", [])}, revision=revision)
    batch.write(root / workflow.SCRIPT, updated)
    batch.write(revisions / f"{revision}.json", updated)
    tts.retire_takes(root, selected, batch, removed_slots=selected if explaining else None)
    batch.commit("delete-script", revision)
    return {"ok": True, "revision": revision, "removed": list(selected)}


def register(app, *, idle, run_job, range_response):
    @app.get("/api/projects/{slug}/speakers")
    def casting(slug: str, mode: Literal["ai", "human"] = "human"):
        return speakers.state(slug, mode)

    @app.post("/api/projects/{slug}/speakers/{action}")
    def speaker_edit(slug: str, action: Literal["create", "create_assign", "rename", "assign", "delete", "validate", "overlap", "use_detected"], body: dict,
                     mode: Literal["ai", "human"] = "human"):
        def apply():
            result = speakers.mutate(slug, action, body.get("payload") or {}, body.get("expected_revision"),
                                     body.get("expected_script_revision"), operation_id=body.get("operation_id"), mode=mode)
            if action == "validate" and result["validated"] and load_project(slug).get("dubbing_workflow") == "multi":
                result["final_segments"] = workflow.build(slug)
            return result
        return edit(slug, {"assign": "Assign dialogue", "validate": "Publish speaker mapping"}.get(action, f"{action.capitalize()} speaker"), idle, apply)

    @app.get("/api/projects/{slug}/workflow/impact")
    def mapping_impact(slug: str, mode: Literal["ai", "human"] = "human"):
        return workflow.impact(slug, mode)

    @app.get("/api/projects/{slug}/voice-assignments")
    def cast(slug: str):
        return voice_assignments.view(slug)

    @app.post("/api/projects/{slug}/voice-assignments")
    def assign_voices(slug: str, body: VoiceAssignment):
        def apply():
            if body.preset_engine:
                return voice_assignments.save_presets(slug, body.preset_engine, body.assignments, body.expected_revision)
            if body.bind_narrator and set(body.assignments) == {"NARRATOR"} and voice_assignments.uses_narration(slug, load_project(slug)):
                return voice_assignments.save_narrator(slug, body.assignments["NARRATOR"], body.expected_revision)
            if body.confirm_existing:
                # Confirm an ambiguous response without resubmitting the write.
                # The enclosing history capture must succeed before reporting success.
                project = load_project(slug)
                if (project["revision"] != body.expected_revision + 1
                        or (project.get("voice_assignments") or {}) != body.assignments):
                    raise ProjectError("REVISION_CONFLICT", "The project no longer matches the pending voice assignment.")
                return voice_assignments.view(slug)
            return voice_assignments.save(slug, body.assignments, body.expected_revision, body.bind_narrator)
        return edit(slug, "Assign voices", idle, apply)

    @app.get("/api/voice-library/{profile_id}/audio")
    def voice_preview(profile_id: str, request: Request):
        voice_library.profile(profile_id)
        return range_response(voice_library.profile_dir(profile_id) / "audio.wav", request, "audio/wav")

    @app.get("/api/projects/{slug}/analysis/visual")
    def analysis(slug: str):
        status = ai_visual.get_status(slug, include_scenes=True)
        return {**status, "model": vision_models.model_name(vision_models.Options.model_validate(status["options"]))}

    @app.get("/api/projects/{slug}/analysis/runtime")
    def vision_runtime(slug: str):
        require_project(slug)
        lfm3 = ai_visual.runtime_status()
        return {**lfm3, "models": [{**lfm3, "id": vision_models.LFM3, "label": vision_models.LFM3_MODEL},
                                   vision_models.status()]}

    @app.post("/api/projects/{slug}/analysis/visual")
    def start_analysis(slug: str, body: AnalysisAction):
        def process(project, action, block_id, fingerprint):
            set_stage(project, "analyzing", "running", done=0, total=0, label="Analyzing source")
            if not load_project(project)["source"].get("duration_s"):
                media.inspect(project)
            result = ai_visual.run(project, action, block_id, fingerprint)
            visual_evidence.after_analysis(project, "dubbing", action, result)
            set_stage(project, "analyzed", "idle", label="Visual analysis finished")
            if result.get("state") == "failed":
                raise ProjectError("ANALYSIS_FAILED", "Analysis failed. Open the block result or retry failed blocks.")
            return result
        with workflow._lock(slug):
            idle(slug)
            return {"job_id": run_job(slug, "stage.ai_visual", process, slug, body.action, body.block_id, body.fingerprint)}

    @app.put("/api/projects/{slug}/analysis/visual/{block_id}/range")
    def update_range(slug: str, block_id: str, body: AnalysisRange):
        return edit(slug, "Adjust visual range", idle, lambda: ai_visual.adjust_range(
            slug, block_id, body.fingerprint, body.start, body.end))

    @app.post("/api/projects/{slug}/analysis/cancel")
    def cancel_analysis(slug: str):
        return ai_visual.cancel(slug)

    # -- AI Visual mode and Explanation workflow ----------------------------
    @app.get("/api/projects/{slug}/analysis/visual/mode")
    def get_visual_mode(slug: str):
        project = load_project(slug)
        return {"mode": ai_explain.mode(project), "available": list(ai_explain.MODES),
                "revision": project["revision"]}

    @app.post("/api/projects/{slug}/analysis/visual/mode")
    def set_visual_mode(slug: str, body: AnalysisMode):
        return edit(slug, "Change AI Visual mode", idle,
                    lambda: ai_explain.set_mode(slug, body.mode, body.expected_revision))

    @app.get("/api/projects/{slug}/analysis/explain")
    def explain_status(slug: str):
        status = ai_explain.get_status(slug)
        return {**status, "model": vision_models.model_name(vision_models.Options.model_validate(status["options"]))}

    @app.post("/api/projects/{slug}/analysis/explain")
    def start_explanation(slug: str, body: ExplainAction):
        def process(project, action, block_id, fingerprint):
            set_stage(project, "analyzing", "running", done=0, total=0, label="Analysing source blocks")
            if not load_project(project)["source"].get("duration_s"):
                media.inspect(project)
            result = ai_explain.run(project, action, block_id, fingerprint)
            visual_evidence.after_analysis(project, "explanation", action, result)
            set_stage(project, "analyzed", "idle", label="Visual explanation finished")
            if result.get("state") == "failed":
                raise ProjectError("ANALYSIS_FAILED",
                                   "Explanation analysis failed. Open the block result or retry failed blocks.")
            return result
        with workflow._lock(slug):
            idle(slug)
            return {"job_id": run_job(slug, "stage.ai_explain", process, slug,
                                      body.action, body.block_id, body.fingerprint)}

    @app.get("/api/projects/{slug}/analysis/explain/blocks/{block_id}")
    def explain_block(slug: str, block_id: str):
        return ai_explain.get_block(slug, block_id)

    @app.put("/api/projects/{slug}/analysis/explain/blocks/{block_id}/range")
    def explain_range(slug: str, block_id: str, body: AnalysisRange):
        return edit(slug, "Adjust explanation range", idle, lambda: ai_explain.adjust_range(
            slug, block_id, body.fingerprint, body.start, body.end))

    @app.post("/api/projects/{slug}/analysis/explain/blocks/{block_id}/review")
    def explain_review(slug: str, block_id: str, body: ExplainReview):
        return edit(slug, "Review explanation block", idle, lambda: ai_explain.review_block(
            slug, block_id, body.action, body.token, body.observations))

    @app.post("/api/projects/{slug}/analysis/explain/export")
    def explain_export(slug: str):
        return edit(slug, "Export narration contract", idle, lambda: ai_explain.export_contract(slug))

    @app.post("/api/projects/{slug}/analysis/explain/cancel")
    def explain_cancel(slug: str):
        return ai_explain.cancel(slug)

    @app.post("/api/projects/{slug}/analysis/{mode}/blocks/{block_id}/reset")
    def reset_analysis(slug: str, mode: Literal["visual", "explain"], block_id: str, body: dict):
        tool = ai_explain if mode == "explain" else ai_visual
        return edit(slug, "Reset analysis result", idle,
                    lambda: tool.reset_block(slug, block_id, body.get("fingerprint")))

    @app.post("/api/projects/{slug}/analysis/{mode}/reset")
    def reset_analysis_track(slug: str, mode: Literal["visual", "explain"], body: dict):
        tool = ai_explain if mode == "explain" else ai_visual
        return edit(slug, "Reset analysis track", idle,
                    lambda: tool.reset_block(slug, None, body.get("fingerprint")))

    @app.get("/api/projects/{slug}/analysis/narration")
    def narration_status(slug: str):
        return narration.status(slug)

    @app.post("/api/projects/{slug}/analysis/narration")
    def narration_import(slug: str, body: dict, expected_revision: int | None = None):
        return edit(slug, "Import narration", idle, lambda: narration.publish_narration(slug, body, expected_revision))

    @app.post("/api/projects/{slug}/stages/final_segments/run")
    def publish_segments(slug: str):
        return edit(slug, "Publish dialogue", idle, lambda: workflow.build(slug))

    @app.get("/api/projects/{slug}/script/evidence/{mode}")
    def evidence_status(slug: str, mode: Literal["dubbing", "explanation"]):
        return visual_evidence.status(slug, mode)

    @app.post("/api/projects/{slug}/script/evidence/{mode}")
    def evidence_export(slug: str, mode: Literal["dubbing", "explanation"],
                        settings: visual_evidence.Settings, rebuild: bool = False):
        with workflow._lock(slug):
            if rebuild:
                idle(slug)
            visual_evidence.configure(slug, mode, settings)
            if rebuild:
                return {"job_id": run_job(slug, "stage.visual_evidence", visual_evidence.build, slug, mode)}
        return visual_evidence.status(slug, mode)

    @app.post("/api/projects/{slug}/script/exchange/export")
    def export_exchange(slug: str, body: ExchangeInput):
        return dubbing_exchange.export(slug, body.line_ids)

    @app.post("/api/projects/{slug}/script/exchange/validate")
    def validate_exchange(slug: str, body: ExchangeOutput):
        result = dubbing_exchange.validate(slug, body.context, body.output)
        result.pop("prepared", None)
        return result

    @app.post("/api/projects/{slug}/script/exchange/save")
    def apply_exchange(slug: str, body: ExchangeOutput):
        return edit(slug, "Apply translated script", idle, lambda: dubbing_exchange.save(
            slug, body.context, body.output, body.validation_token))

    @app.post("/api/projects/{slug}/script/remove")
    def delete_script(slug: str, body: dict):
        return edit(slug, "Delete script", idle, lambda: remove_script(slug, body.get("expected_revision"), body.get("line_ids")))

    @app.get("/api/tts/engines")
    def engines():
        return {"engines": tts_engines.engine_info(), "providers": cloud_tts.providers()}

    @app.get("/api/tts/cloud")
    def cloud_providers():
        return {"providers": cloud_tts.providers()}

    @app.post("/api/tts/cloud")
    def save_cloud_provider(body: dict):
        provider = cloud_tts.save_provider(body)
        if body.get("discover") and (provider["kind"] == "compatible" or provider["has_credential"]):
            try:
                provider["message"] = cloud_tts.refresh(provider["id"])["message"]
            except ProjectError as exc:
                provider["message"] = f"Provider saved. {exc.reason} Add a custom model or refresh again."
        return provider

    @app.delete("/api/tts/cloud/{provider_id}")
    def remove_cloud_provider(provider_id: str):
        return cloud_tts.remove_provider(provider_id)

    @app.post("/api/tts/cloud/{provider_id}/refresh")
    def refresh_cloud_models(provider_id: str):
        return cloud_tts.refresh(provider_id)

    @app.post("/api/tts/cloud/{provider_id}/connection")
    def test_cloud_connection(provider_id: str):
        return cloud_tts.test_connection(provider_id)

    @app.post("/api/tts/cloud/{provider_id}/manual")
    def save_cloud_model(provider_id: str, body: dict):
        return cloud_tts.manual_model(provider_id, body)

    @app.post("/api/tts/cloud/test-voice")
    def test_cloud_voice(body: dict):
        engine = body.get("engine")
        model = cloud_tts.spec(engine) if tts_engines.is_cloud(engine) else None
        text = body.get("text") or "This is a short voice test."
        if not model or not isinstance(text, str) or len(text) > 500:
            raise ProjectError("CLOUD_PREVIEW_INVALID", "Choose a cloud model and up to 500 preview characters.")
        voice = {"mode": "builtin", "builtin": body.get("voice") or next(iter(model["builtin_voices"]), None)}
        return cloud_tts.preview(engine, text, voice, {})

    @app.post("/api/projects/{slug}/tts/cloud-preview")
    def test_project_cloud_voice(slug: str, body: dict):
        idle(slug)
        project = load_project(slug)
        engine = project.get("tts_engine")
        spec = tts_engines.get(engine) or {}
        if not spec.get("cloud") and not spec.get("cloning"):
            raise ProjectError("VOICE_PREVIEW_INVALID", "Choose a supported speech model first.")
        line = next((row for row in tts._load_lines(require_project(slug), body.get("line_id"), None)), None)
        if not line or not body.get("line_id") or len(line["text"]) > 500:
            raise ProjectError("CLOUD_PREVIEW_INVALID", "Select a dialogue with up to 500 characters to test.")
        if not spec.get("cloud"):
            if not voice_assignments.uses_narration(slug, project) and (binding := voice_assignments.line_binding(project, line)):
                resolved = {**project, "voice": binding}
            else:
                resolved = voice_assignments.generation_project(slug, project)
            preview = tts.test_engine(slug, engine, line["text"], None, project_override=resolved)
            return {"audio": f"/api/projects/{slug}/tts/preview/{preview['test_id']}"}
        if tts_engines.uses_presets(engine, project):
            scope = voice_assignments.preset_scope(slug, project)
            bindings = voice_assignments.require_presets(project, engine, scope, [line])
            voice = {"mode": "builtin", "builtin": bindings[voice_assignments.preset_key(project, scope, line)]}
        else:
            if not voice_assignments.uses_narration(slug, project) and (binding := voice_assignments.line_binding(project, line)):
                voice = binding
            else:
                voice = tts_engines.voice_for(engine, voice_assignments.generation_project(slug, project))
        return cloud_tts.preview(engine, line["text"], voice, tts_engines.params_for(engine, project))

    @app.get("/api/projects/{slug}/tts/config")
    def synthesis_settings(slug: str):
        project = load_project(slug)
        engine = project.get("tts_engine") or "voxcpm2"
        preset_only = tts_engines.uses_presets(engine, project)
        scope = voice_assignments.preset_scope(slug, project) if preset_only else None
        options = tts_config.options_for(engine, project)
        return {"engine": engine, "options": options,
                "validation_error": tts_config.combination_error(engine, options["params"]),
                "schema": tts_config.schema_for(engine), "revision": project["revision"],
                "preset_voices": (tts_engines.get(engine) or {}).get("builtin_voices") if preset_only else None,
                "preset_assignments": voice_assignments.presets_for(project, engine, scope) if scope else {}}

    @app.post("/api/projects/{slug}/settings")
    def save_settings(slug: str, body: ProjectSettings):
        def apply():
            project = load_project(slug)
            if project["revision"] != body.expected_revision:
                raise ProjectError("REVISION_CONFLICT", "Refresh the project before saving settings.")
            if body.target_language and body.target_language != project["languages"]["target"]:
                root = require_project(slug)
                script = read_json(root / workflow.SCRIPT, {}) or {}
                if any(row.get("target_text", "").strip() for row in script.get("lines", [])):
                    raise ProjectError("SCRIPT_LANGUAGE_LOCKED", "The imported script uses the saved target language.")
                project["languages"] = {**project["languages"], "target": body.target_language}
            engine = body.tts_engine or project.get("tts_engine") or "voxcpm2"
            if body.tts_engine is not None:
                spec = tts_engines.get(engine) or {}
                language = project.get("languages", {}).get("target")
                if not spec or spec.get("available") is False or not ({"auto", language} & set(spec.get("languages") or [])):
                    raise ProjectError("TTS_ENGINE_UNAVAILABLE", "Select a configured model compatible with the target language.")
                project["tts_engine"] = engine
            if body.tts_options is not None:
                project["tts_options"] = tts_config.update_options(engine, project, body.tts_options)
            if body.ai_visual_options is not None:
                try:
                    project["ai_visual_options"] = ai_visual.Options.model_validate(body.ai_visual_options).model_dump()
                except ValidationError as exc:
                    raise ProjectError("ANALYSIS_OPTIONS_INVALID", str(exc)) from exc
            if body.ai_explain_options is not None:
                try:
                    project["ai_explain_options"] = ai_explain.Options.model_validate(
                        body.ai_explain_options).model_dump()
                except ValidationError as exc:
                    raise ProjectError("ANALYSIS_OPTIONS_INVALID", str(exc)) from exc
            for key in ("ai_visual_prompt_preset", "ai_explain_prompt_preset"):
                if (preset := getattr(body, key)) is not None:
                    project[key] = preset
            return save_project(slug, project, expected_revision=body.expected_revision)
        return edit(slug, "Update production settings", idle, apply,
                    settings_only=bool(body.model_fields_set & {"tts_engine", "tts_options"}))

    def synthesis(project, **params):
        result = tts.generate(project, **params)
        if result.get("failed") or result.get("rc"):
            raise ProjectError("TTS_FAILED", "One or more dialogue takes failed. Inspect the take status and retry.")
        return result

    def start_synthesis(slug, body, force=False):
        with workflow._lock(slug):
            idle(slug)
            readiness = workflow.require_current(slug)
            narration_active = bool(readiness.get("narration"))
            project = load_project(slug)
            if (ai_explain.mode(project) == "explanation") != narration_active:
                raise ProjectError("SCRIPT_WORKFLOW_MISMATCH", "Import a script for the active workflow before generating audio.")
            if body.line_ids and (body.line_id or len(set(body.line_ids)) != len(body.line_ids) or
                                  set(body.line_ids) - {row["line_id"] for row in workflow.final_lines(slug)}):
                raise ProjectError("TTS_SCOPE_INVALID", "Choose current, unique dialogue IDs for this batch.")
            engine = project.get("tts_engine") or "voxcpm2"
            if tts_engines.uses_presets(engine, project):
                tts_engines.params_for(engine, project)
                lines = tts._load_lines(require_project(slug), body.line_id, body.line_ids)
                voice_assignments.require_presets(project, engine, voice_assignments.preset_scope(slug, project), lines)
            return {"job_id": run_job(slug, "tts.regenerate" if force else "tts.generate", synthesis, slug,
                                       line_id=body.line_id, line_ids=body.line_ids, force=force or body.force, only_failed=body.only_failed)}

    @app.post("/api/projects/{slug}/tts/generate")
    def generate(slug: str, body: Generate):
        return start_synthesis(slug, body)

    @app.post("/api/projects/{slug}/tts/regenerate")
    def regenerate(slug: str, body: Generate):
        if not body.line_id:
            raise HTTPException(422, "Choose a dialogue to regenerate.")
        return start_synthesis(slug, body, force=True)

    @app.get("/api/projects/{slug}/takes")
    def takes(slug: str):
        return take_rows(slug)

    @app.post("/api/projects/{slug}/takes/remove")
    def remove_takes(slug: str, body: TakeScope):
        """Archive the current take of several dialogues at once, as the timeline's Delete does."""
        ids = sorted(set(body.line_ids))
        if any(not re.fullmatch(r"L[0-9]{6}", lid) for lid in ids):
            raise HTTPException(422, "Invalid dialogue ID.")
        def apply():
            root = require_project(slug)
            batch = WriteBatch(root)
            tts.retire_takes(root, ids, batch)
            batch.commit("remove-takes", 0)
            return {"ok": True, "removed": ids}
        return edit(slug, "Archive generated audio", idle, apply)

    @app.post("/api/projects/{slug}/takes/{lid}/remove")
    def remove_take(slug: str, lid: str):
        if not re.fullmatch(r"L[0-9]{6}", lid):
            raise HTTPException(422, "Invalid dialogue ID.")
        def apply():
            root = require_project(slug)
            batch = WriteBatch(root)
            tts.retire_takes(root, [lid], batch)
            batch.commit("remove-take", 0)
            return {"ok": True}
        return edit(slug, "Archive generated audio", idle, apply)

    @app.get("/api/projects/{slug}/takes/{lid}/audio")
    def take_audio(slug: str, lid: str, request: Request):
        if not re.fullmatch(r"L[0-9]{6}", lid):
            raise HTTPException(422, "Invalid dialogue ID.")
        root = require_project(slug)
        if not tts.active_take(read_json(root / "takes" / f"{lid}.json", default={}),
                               read_json(root / tts.RETIRED, default={}) or {}):
            raise HTTPException(404, "No active audio for this dialogue.")
        return range_response(root / "takes/audio" / f"{lid}.wav", request, "audio/wav")

    @app.get("/api/projects/{slug}/takes/{lid}/history")
    def take_history(slug: str, lid: str):
        if not re.fullmatch(r"L[0-9]{6}", lid):
            raise HTTPException(422, "Invalid dialogue ID.")
        root = require_project(slug) / "takes/history" / lid
        return {"takes": [{"id": path.name, "url": f"/api/projects/{slug}/takes/{lid}/history/{path.name}"}
                          for path in sorted(root.glob("*"), reverse=True) if path.name.isdigit() and (path / "audio.wav").is_file()]}

    @app.get("/api/projects/{slug}/takes/{lid}/history/{take_id}")
    def historical_audio(slug: str, lid: str, take_id: str, request: Request):
        if not re.fullmatch(r"L[0-9]{6}", lid) or not re.fullmatch(r"[0-9]{1,22}", take_id):
            raise HTTPException(422, "Invalid take.")
        return range_response(require_project(slug) / "takes/history" / lid / take_id / "audio.wav", request, "audio/wav")


    @app.post("/api/projects/{slug}/takes/{lid}/history/{take_id}/restore")
    def restore_take(slug: str, lid: str, take_id: str):
        if not re.fullmatch(r"L[0-9]{6}", lid) or not re.fullmatch(r"[0-9]{1,22}", take_id):
            raise HTTPException(422, "Invalid take.")
        with workflow._lock(slug):
            idle(slug)
            root = require_project(slug)
            preserved = root / "takes/history" / lid / take_id
            metadata = read_json(preserved / "take.json", {})
            audio = preserved / "audio.wav"
            if metadata.get("line_id") != lid or not audio.is_file():
                raise HTTPException(404, "The archived take is unavailable.")
            from .hashing import sha256_file
            if metadata.get("wav_sha256") and metadata["wav_sha256"] != sha256_file(audio):
                raise ProjectError("TAKE_DAMAGED", "The archived take does not match its saved checksum.")
            catalog = tts.take_catalog(root, lid, read_json(root / "takes" / f"{lid}.json", {}))
            identity = tts.take_identity(metadata)
            entry = next((row for row in catalog if row["take_identity"] == identity), None)
            if entry and entry["restore_id"] is None and _usable_take(entry, metadata.get("text_sha256")):
                # A repeated selection of the active take changes no files.
                if tts.active_take(entry["meta"], read_json(root / tts.RETIRED, {}) or {}):
                    return {"ok": True}
            tts.archive_current(root, lid)
            current = root / "takes/audio" / f"{lid}.wav"
            current.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=current.parent, delete=False) as candidate:
                temporary = candidate.name
                try:
                    with audio.open("rb") as source:
                        shutil.copyfileobj(source, candidate)
                except OSError:
                    candidate.close()
                    Path(temporary).unlink(missing_ok=True)
                    raise
            staged = Path(temporary)
            try:
                staged.replace(current)
            finally:
                staged.unlink(missing_ok=True)
            metadata.pop("fit", None)
            metadata["wav_path"] = str(current)
            metadata["generation_id"] = uuid.uuid4().hex
            metadata["take_identity"] = identity
            if entry:
                metadata["take_number"] = entry["take_number"]
            atomic_write_json(root / "takes" / f"{lid}.json", metadata)
            return {"ok": True}
