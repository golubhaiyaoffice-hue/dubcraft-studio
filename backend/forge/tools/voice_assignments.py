"""Revisioned project casting over existing approved Final IDs, not a second registry."""
from __future__ import annotations
from collections import Counter
import time
from ..atomicio import read_json, atomic_write_json
from ..project import load_project, save_project, require_project, ProjectError
from . import dubbing_workflow as workflow, voice_library as library, tts_engines, tts_config

FISH_ENGINE = "fish_drama3"


def cast(slug, project=None):
    project = project or load_project(slug)
    status = workflow.status(slug, project)
    if not status.get("managed") or not status.get("ready"):
        return [], status.get("reason") or "Publish final dialogue before assigning voices."
    final = read_json(require_project(slug) / workflow.FINAL, {})
    script = read_json(require_project(slug) / workflow.SCRIPT, {})
    texts = {r["line_id"]: r.get("target_text", "") for r in script.get("lines", [])}
    rows = final["lines"]
    if project.get("dubbing_workflow") == "single":
        registry = {"NARRATOR": {"id": "NARRATOR", "name": "Narrator", "color": "#cdb783"}}
    else:
        from . import speakers
        state = speakers.state(slug, final["meta"].get("mapping_mode", "ai"))
        registry = {s["id"]: s for s in state.get("speakers", [])}
    counted = Counter("NARRATOR" if project["dubbing_workflow"] == "single" else r.get("speaker_ref") for r in rows if r.get("included", True))
    result = []
    for sid, count in counted.items():
        if not sid: continue
        meta = registry.get(sid, {})
        lines = [r for r in rows if r.get("included", True) and (sid == "NARRATOR" or r.get("speaker_ref") == sid)]
        result.append({"id": sid, "key": sid, "name": meta.get("name"), "color": meta.get("color", "#88aaca"),
                       "portrait_url": meta.get("portrait_url"), "count": count,
                       "lines": [{"id": r["line_id"], "text": texts.get(r["line_id"], ""), "start": r["start"], "end": r["end"]} for r in lines]})
    return sorted(result, key=lambda s: (-s["count"], s["id"])), None


def line_binding(project, line):
    """Resolve one saved assignment to the managed reference profile for this line."""
    engine = project.get("tts_engine")
    if project.get("dubbing_workflow") != "multi" or (engine != FISH_ENGINE and not tts_engines.is_cloud(engine)):
        return None
    mapping = project.get("voice_assignments") or {}
    speaker_ref = line.get("speaker_ref")
    speaker_key = line.get("speaker_voice_key")
    candidates = [speaker_ref, speaker_key, f"human:{speaker_ref}" if speaker_ref else None]
    profile_id = next((mapping[candidate] for candidate in candidates if candidate and candidate in mapping), None)
    if not profile_id:
        raise ProjectError("VOICE_ASSIGNMENTS_INCOMPLETE", "A saved speaker assignment is missing for a generation line.")
    binding = library.binding(profile_id, require_transcript=tts_config.requires_reference_text(engine))
    binding["mode"] = "clone"
    binding["builtin"] = None
    binding["profile_id"] = profile_id
    binding["speaker_ref"] = speaker_ref
    binding["speaker_key"] = speaker_key or (f"human:{speaker_ref}" if speaker_ref else None)
    return binding


def capabilities(project, mapping, speakers, missing, problem=None):
    """Separate the four independent axes of the casting state.

    A. assignment   - every approved speaker with dialogue has a voice, the profile
                      id exists, and nothing is stale.
    B. readiness    - the assigned reference profiles can actually be used for
                      generation (transcript reviewed / engine compatible).
    C. audio        - generated / missing / failed  (owned by the takes layer).
    D. workflow     - stage completion (derived from A, and reported by validate()).

    Assignment and readiness are deliberately NOT the same flag: an assigned voice
    stays assigned even when its reference still needs review.
    """
    engine = project.get("tts_engine") or "voxcpm2"
    spec = tts_engines.get(engine) or {}
    single = project.get("dubbing_workflow") == "single"
    clone = bool(spec.get("cloning"))
    cast_supported = clone and (engine == FISH_ENGINE or tts_engines.is_cloud(engine))
    assigned = {s["key"] for s in speakers}
    mapped = set(mapping)
    missing_speakers = sorted(assigned - mapped)
    stale_speakers = sorted(mapped - assigned)
    profiles = {p["id"]: p for p in library.list_all()}
    needing_review = []
    for sid, pid in sorted(mapping.items()):
        prof = profiles.get(pid)
        if prof is None:
            continue  # reported as an invalid profile reference
        if tts_config.requires_reference_text(engine) and prof.get("transcript_status") != "completed":
            needing_review.append({"speaker_id": sid, "profile_id": pid,
                                    "name": prof.get("name") or pid})
    missing_profiles = list(missing)
    assignment_complete = bool(speakers) and not missing_speakers and not stale_speakers and not missing_profiles
    profiles_ready = not needing_review and not missing_profiles
    engine_ready = clone if single else cast_supported
    generation_ready = bool(assignment_complete and profiles_ready and engine_ready and not problem)

    def _names(keys):
        return [next((s["id"] for s in speakers if s["key"] == k), k) for k in keys]

    if missing_speakers:
        assignment_reason = ("No voice assigned yet for: " + ", ".join(_names(missing_speakers)) + ".")
    elif stale_speakers:
        assignment_reason = ("Stale assignment for unknown speaker(s): " + ", ".join(stale_speakers) + ".")
    elif missing_profiles:
        assignment_reason = ("Assigned profile(s) no longer exist: " + ", ".join(missing_profiles) + ".")
    else:
        assignment_reason = None
    if needing_review:
        readiness_reason = (f"{len(needing_review)} assigned reference(s) still need review before generation: "
                            + ", ".join(f'{r["speaker_id"]} \u2192 {r["name"]}' for r in needing_review)
                            + ". The assignments are saved; generation waits for the review.")
    elif missing_profiles:
        readiness_reason = "An assigned voice profile is missing from the library."
    elif not engine_ready:
        readiness_reason = (f'{spec.get("display", engine)} cannot consume a per-character cast. '
                            "Character assignments are saved; individual character tests are available.")
    else:
        readiness_reason = None
    reason = problem or assignment_reason or readiness_reason
    if reason is None:
        reason = ("Narrator reference is bound for generation." if single
                  else "Character voice assignments will be resolved per line when Drama 3 generation starts.")
    per_speaker = False if single else cast_supported
    return {"per_speaker_supported": per_speaker, "single_clone_supported": clone,
            "narrator_binding_supported": clone,
            "test_supported": clone and not problem and not library.import_status()["running"],
            "generation_ready": bool(generation_ready),
            "assignment_complete": bool(assignment_complete),
            "assignment_missing_speakers": _names(missing_speakers),
            "assignment_stale_speakers": stale_speakers,
            "assignment_invalid_profiles": missing_profiles,
            "profiles_needing_review": needing_review,
            "profiles_ready": bool(profiles_ready),
            "assigned_count": len(mapped),
            "speaker_count": len(speakers),
            "reason": reason,
            "assignment_reason": assignment_reason,
            "readiness_reason": readiness_reason,
            "test_reason": "MOSS is importing English references. Testing becomes available when it finishes." if library.import_status()["running"] else None}


def validate(slug):
    """Backend-authoritative validation of the saved assignment map.

    This is what the Voice Casting "Continue" action calls: the frontend never
    decides that casting is complete on its own. Every check reads the persisted
    project file, so the answer is identical after a reload or a backend restart.
    """
    with workflow._lock(slug):
        project = load_project(slug)
        mapping = project.get("voice_assignments") or {}
        check = library.validate_assignments(mapping)
        speakers, problem = cast(slug, project)
        caps = capabilities(project, mapping, speakers, check["missing"], problem)
        return {
            "ok": bool(caps["assignment_complete"]),
            "persisted": True,
            "revision": project["revision"],
            "engine": project.get("tts_engine") or "voxcpm2",
            "workflow_mode": project.get("dubbing_workflow"),
            "assignments": dict(mapping),
            "missing_profiles": check["missing"],
            "speakers": speakers,
            "capabilities": caps,
        }


def view(slug):
    with workflow._lock(slug):
        project = load_project(slug)
        mapping = project.get("voice_assignments") or {}
        check = library.validate_assignments(mapping)
        speakers, problem = cast(slug, project)
        profiles = {p["id"]: p.get("name") for p in library.list_all()}
        return {"ok": True, "assignments": dict(mapping), "missing_profiles": check["missing"], "speakers": speakers,
                "assignment_names": {sid: profiles.get(pid) or pid for sid, pid in mapping.items()},
                "engine": project.get("tts_engine") or "voxcpm2", "workflow_mode": project.get("dubbing_workflow"),
                "revision": project["revision"], "capabilities": capabilities(project, mapping, speakers, check["missing"], problem)}


def _bind(project, profile_id):
    engine = project.get("tts_engine") or "voxcpm2"
    candidate = {**project, "voice": library.binding(profile_id, require_transcript=tts_config.requires_reference_text(engine))}
    candidate["tts_options"] = tts_config.update_options(engine, candidate,
        {"voice_mode": "clone", "builtin_voice": None, "reference_text": None})
    return candidate


def uses_narration(slug, project):
    return project.get("ai_visual_mode") == "explanation" and workflow.narration_current(
        read_json(require_project(slug) / workflow.FINAL, {}) or {})


def preset_scope(slug, project):
    return "explanation" if uses_narration(slug, project) else "dubbing"


def preset_key(project, scope, line):
    if scope == "explanation" or project.get("dubbing_workflow") == "single":
        return "NARRATOR"
    return line.get("speaker_ref")


def presets_for(project, engine, scope):
    return dict(((project.get("tts_options") or {}).get(engine) or {}).get("preset_bindings", {}).get(scope, {}))


def require_presets(project, engine, scope, lines):
    mapping = presets_for(project, engine, scope)
    roster = (tts_engines.get(engine) or {}).get("builtin_voices") or []
    missing = {preset_key(project, scope, line) for line in lines} - {sid for sid, voice in mapping.items() if voice in roster}
    if tts_engines.is_cloud(engine) and roster == ["Provider default"]:
        return {**mapping, **{sid: roster[0] for sid in missing}}
    if missing:
        names = ", ".join(sorted(sid or "Unmapped speaker" for sid in missing))
        raise ProjectError("PRESET_VOICES_REQUIRED", f"Choose a built-in voice for {names} before generating.", http_status=409)
    return mapping


def save_presets(slug, engine, assignments, expected_revision):
    project = load_project(slug)
    if project["revision"] != expected_revision:
        raise ProjectError("REVISION_CONFLICT", "Project changed. Refresh before assigning voices.")
    if engine != project.get("tts_engine") or not tts_engines.uses_presets(engine, project):
        raise ProjectError("VOICE_MODE_UNSUPPORTED", "Choose built-in voices for the active TTS model first.")
    scope = preset_scope(slug, project)
    required = {preset_key(project, scope, row) for row in workflow.final_lines(slug)} - {None}
    if assignments.keys() - required:
        raise ProjectError("VOICE_SPEAKER_INVALID", "A speaker is outside the active script.")
    roster = tts_engines.get(engine)["builtin_voices"]
    if any(voice not in roster for voice in assignments.values()):
        raise ProjectError("VOICE_UNKNOWN", "A selected voice is outside this model's built-in roster.")
    options = dict(project.get("tts_options") or {})
    saved = dict(options.get(engine) or {})
    saved["preset_bindings"] = {**saved.get("preset_bindings", {}), scope: dict(assignments)}
    options[engine] = saved
    save_project(slug, {**project, "tts_options": options}, expected_revision=expected_revision)
    return {"ok": True, "assignments": assignments}


def save_narrator(slug, profile_id, expected_revision):
    project = load_project(slug)
    if project["revision"] != expected_revision:
        raise ProjectError("REVISION_CONFLICT", "Refresh the project before assigning its narrator.")
    if not uses_narration(slug, project):
        raise ProjectError("SCRIPT_WORKFLOW_MISMATCH", "Import Explanation narration before choosing its voice.")
    _bind(project, profile_id)
    save_project(slug, {**project, "narration_voice_profile": profile_id}, expected_revision=expected_revision)
    return {"ok": True, "profile_id": profile_id}


def save(slug, assignments, expected_revision, bind_narrator=False):
    with workflow._lock(slug):
        project = load_project(slug)
        if project["revision"] != expected_revision:
            raise ProjectError("REVISION_CONFLICT", "Project changed. Refresh assignments before saving.")
        saved_assignments = project.get("voice_assignments") or {}
        changed = {speaker: profile for speaker, profile in assignments.items() if saved_assignments.get(speaker) != profile}
        if changed:
            speakers, problem = cast(slug, project)
            allowed = {row["key"] for row in speakers}
            if project.get("dubbing_workflow") == "multi":
                from . import speakers as registry
                allowed.update(row["id"] for row in registry.state(slug, "human")["speakers"])
            unknown = changed.keys() - allowed
            if unknown:
                if problem and not allowed:
                    raise ProjectError("FINAL_SEGMENTS_STALE", problem)
                raise ProjectError("VOICE_SPEAKER_INVALID", "Unknown speaker IDs: " + ", ".join(sorted(unknown)))
            check = library.validate_assignments(changed)
            if check["missing"]:
                raise ProjectError("VOICE_PROFILE_MISSING", "Unknown profiles: " + ", ".join(check["missing"]))
        single = project.get("dubbing_workflow") == "single"
        if single and (len(assignments) > 1 or set(assignments) - {"NARRATOR"}):
            raise ProjectError("VOICE_ASSIGNMENTS_INVALID", "Single Voice accepts one narrator assignment.")
        if bind_narrator and not single: raise ProjectError("VOICE_ASSIGNMENTS_INVALID", "A character project cannot bind one narrator implicitly.")
        before = {"revision": project["revision"], "assignments": project.get("voice_assignments", {}), "voice": project.get("voice")}
        candidate = dict(project)
        candidate["voice_assignments"] = dict(assignments)
        if single and assignments:
            try:
                candidate = _bind(candidate, next(iter(assignments.values())))
            except ProjectError as exc:
                if exc.code != "REFERENCE_REVIEW_REQUIRED":
                    raise
                # Assignment is persisted; generation refuses until the reference is reviewed.
                candidate["voice"] = None
        elif single and (candidate.get("voice") or {}).get("profile_id") in set(before["assignments"].values()):
            candidate["voice"] = None
        history = require_project(slug) / "work/voices/history"
        atomic_write_json(history / f'{expected_revision:08d}-{time.time_ns()}.json', before)
        save_project(slug, candidate, expected_revision=expected_revision)
        return view(slug)


def generation_project(slug, project):
    """Resolve the generation-time voice state, with precise per-axis refusals.

    A missing assignment is refused as VOICE_ASSIGNMENTS_INCOMPLETE (naming the
    speakers). An assignment whose reference still needs review is refused as
    VOICE_REFERENCE_REVIEW_REQUIRED — never as "no voice selected".
    """
    if tts_engines.uses_presets(project.get("tts_engine"), project):
        return {**project, "voice": None, "voice_assignments": {}, "speaker_voices": {}}
    if uses_narration(slug, project):
        narrator = {**project, "dubbing_workflow": "single", "voice_assignments": {}, "speaker_voices": {}}
        profile = project.get("narration_voice_profile")
        return _bind(narrator, profile) if profile else narrator
    mapping = project.get("voice_assignments") or {}
    if not mapping:
        return project
    current = view(slug)
    if current["missing_profiles"]:
        raise ProjectError("VOICE_PROFILE_MISSING", "A saved voice profile is unavailable; review Voices.")
    caps = current["capabilities"]
    if project.get("dubbing_workflow") != "single":
        if project.get("tts_engine") != FISH_ENGINE and not tts_engines.is_cloud(project.get("tts_engine")):
            raise ProjectError("VOICE_ASSIGNMENTS_UNSUPPORTED", current["capabilities"]["reason"],
                               "Use individual tests in Voices; no cast flattening or silent fallback is allowed.")
        if not caps["assignment_complete"]:
            raise ProjectError("VOICE_ASSIGNMENTS_INCOMPLETE",
                               caps["assignment_reason"] or "Not every approved speaker has a voice.",
                               "Assign a voice to every speaker in Voices; assignments already saved are kept.")
        if not caps["profiles_ready"]:
            raise ProjectError("VOICE_REFERENCE_REVIEW_REQUIRED",
                               caps["readiness_reason"] or "Assigned references still need review.",
                               "The assignments are saved. Review the reference transcripts, then generate.")
        return project
    if not caps["assignment_complete"]:
        raise ProjectError("VOICE_ASSIGNMENTS_INCOMPLETE",
                           caps["assignment_reason"] or "No narrator voice is assigned.",
                           "Assign the narrator voice in Voices.")
    if not caps["profiles_ready"]:
        raise ProjectError("VOICE_REFERENCE_REVIEW_REQUIRED",
                           caps["readiness_reason"] or "The assigned reference still needs review.",
                           "The assignment is saved. Review the reference transcript, then generate.")
    return _bind(project, mapping["NARRATOR"])


def preview_snapshot(slug, speaker_id, profile_id, line_ids, expected_revision):
    project = load_project(slug)
    if project["revision"] != expected_revision: raise ProjectError("REVISION_CONFLICT", "Project changed. Refresh Voices before testing.")
    library.require_idle()
    speakers, problem = cast(slug, project)
    if problem: raise ProjectError("FINAL_SEGMENTS_STALE", problem)
    speaker = next((s for s in speakers if s["key"] == speaker_id), None)
    if not speaker: raise ProjectError("VOICE_SPEAKER_INVALID", "Choose an approved project speaker.")
    if not isinstance(line_ids, list) or not 1 <= len(line_ids) <= 2 or len(set(line_ids)) != len(line_ids):
        raise ProjectError("VOICE_TEST_LINES_INVALID", "Choose one or two unique target dialogue lines.")
    known = {r["id"]: r for r in speaker["lines"]}
    if set(line_ids) - known.keys() or any(not known[lid]["text"].strip() for lid in line_ids):
        raise ProjectError("VOICE_TEST_LINES_INVALID", "Test lines must have target text and belong to this speaker.")
    text = " ".join(known[lid]["text"].strip() for lid in line_ids)
    if not 2 <= len(text) <= 500: raise ProjectError("VOICE_TEST_TOO_LONG", "Choose shorter dialogue lines (up to 500 characters total).")
    candidate = _bind(project, profile_id)
    candidate["speaker_voices"] = {}  # isolated candidate test, not the existing batch cast
    duration = candidate["voice"]["audio_s"]
    maximum = 10 if project.get("tts_engine") == "maya2" else 30
    if not 3 <= duration <= maximum:
        raise ProjectError("VOICE_REFERENCE_DURATION", f'This {project.get("tts_engine")} preview requires a 3–{maximum} second reference; selected sample is {duration:.1f}s.')
    return candidate, text, {"speaker_id": speaker_id, "profile_id": profile_id, "line_ids": line_ids, "project_revision": expected_revision}
