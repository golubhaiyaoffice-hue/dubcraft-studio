"""Repair-time API surface: capabilities, system, models, jobs, events, voices.

These routes exist because the native UI called them (or needed them) while the
backend answered 404: ``/editor``, stage timing, job control, job history, SSE,
model/system discovery, voice-library CRUD and script revisions. Every route here
either does real work or answers with a structured capability refusal - none of
them fakes success.

Registration order matters: this module is registered *after* the domain routers
so a concrete path such as ``/api/models/runtime`` always wins over
``/api/models/{model_id}``.
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Literal

from fastapi import Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import (bootstrap, capabilities, events, hardware, install_jobs, install_state,
               installer, job_history, model_registry, prepare_history)
from .atomicio import atomic_write_json, read_json
from .hashing import sha256_file
from .manifest import iso_now, verify as verify_manifest
from .paths import managed_voice_library_root, model_storage, projects_root
from .project import ProjectError, load_project, load_state, require_project
from .tools import script, tts, voice_library

TAKE_READY = ("generated", "approved", "fitted", "placed")


# --------------------------------------------------------------------- bodies
class RecommendBody(BaseModel):
    task: str
    profile: str = "balanced"
    language: str | None = None


class ValidateBody(BaseModel):
    model_id: str
    values: dict = Field(default_factory=dict)


class ModelInstallBody(BaseModel):
    license_accepted: bool = False
    force: bool = False


class ModelImportBody(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    license_accepted: bool = False


class SetupCompleteBody(BaseModel):
    completed: bool = True


class JobControlBody(BaseModel):
    action: Literal["pause", "cancel"]
    job_id: str | None = Field(default=None, max_length=150)


class ReferenceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    language: str = Field(min_length=2, max_length=10)
    source_path: str
    transcript: str = Field(default="", max_length=4000)
    engine: str | None = None


class ReferenceUpdate(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    expected_revision: str


class FavoriteBody(BaseModel):
    enabled: bool = True


class ApprovalBody(BaseModel):
    approved: bool = True


class TakeMetadata(BaseModel):
    note: str = Field(default="", max_length=2000)


class ReviewBody(BaseModel):
    action: Literal["validate", "save", "approve"]
    token: str
    analysis: dict | None = None


class ScriptRestore(BaseModel):
    expected_revision: int | None = None


class SetupPreview(BaseModel):
    profile: str = "balanced"
    language: str | None = None


class ModelStorage(BaseModel):
    directory: str | None = Field(default=None, max_length=32767)


# ------------------------------------------------------------------- helpers
def _imports_root() -> Path:
    """Only files copied here are accepted as a new reference (no arbitrary read)."""
    return managed_voice_library_root().parent / "imports"


def _library_usage(profile_id: str) -> list[str]:
    used = []
    root = projects_root()
    if not root.is_dir():
        return used
    for project_file in root.glob("*/project.json"):
        project = read_json(project_file, default={}) or {}
        voice = project.get("voice")
        if isinstance(voice, dict) and profile_id in {voice.get("profile_id"), voice.get("profile")}:
            used.append(project_file.parent.name)
            continue
        assignments = project.get("voice_assignments") or {}
        speaker_voices = project.get("speaker_voices") or {}
        if profile_id in set(assignments.values()) or any(
                isinstance(binding, dict) and profile_id in {binding.get("profile_id"), binding.get("profile")}
                for binding in speaker_voices.values()):
            used.append(project_file.parent.name)
    return sorted(set(used))


def _takes(root: Path) -> list[dict]:
    return [read_json(path, default={}) or {} for path in sorted((root / "takes").glob("L*.json"))]


def _line_id(lid: str) -> str:
    """Dialogue ids are `L` + six digits everywhere; anything else is a bad request.

    This is also the path-traversal guard: the id becomes a filename.
    """
    if not re.fullmatch(r"L[0-9]{6}", lid):
        raise ProjectError("TAKE_ID_INVALID", f"{lid!r} is not a dialogue id (L000001).",
                           "Use the line_id from GET /api/projects/{slug}/script.",
                           http_status=422)
    return lid


def _qc(slug: str, *, include_source_hash: bool) -> dict:
    """Check what this build can actually check: artifacts, takes, state.

    Delivery checks (streams, loudness, cut accuracy) belong to the rendered file
    and are declared deferred rather than guessed.
    """
    root = require_project(slug)
    project = load_project(slug)
    state = load_state(slug)
    checks: list[dict] = []

    manifest = verify_manifest(root)
    checks.append({
        "id": "artifacts.manifest",
        "status": "pass" if not manifest["missing"] and not manifest["mismatched"] else "fail",
        "detail": f"{manifest['ok']} verified, {len(manifest['missing'])} missing, "
                  f"{len(manifest['mismatched'])} mismatched",
        "missing": manifest["missing"][:20],
        "mismatched": manifest["mismatched"][:20],
    })

    source = Path(project.get("source", {}).get("video_path") or "")
    source_ok = source.is_file()
    detail = str(source) if source_ok else f"missing: {source}"
    if source_ok and include_source_hash and project.get("source", {}).get("sha256"):
        matched = sha256_file(source) == project["source"]["sha256"]
        source_ok = matched
        detail = "hash matches project.json" if matched else "source hash changed"
    checks.append({"id": "source.video", "status": "pass" if source_ok else "fail", "detail": detail})

    rows = _takes(root)
    bad = []
    for take in rows:
        lid = take.get("line_id") or "?"
        wav = root / "takes" / "audio" / f"{lid}.wav"
        if not wav.is_file() or wav.stat().st_size == 0:
            bad.append(f"{lid}: audio missing or empty")
            continue
        try:
            import wave

            with wave.open(str(wav), "rb") as handle:
                if handle.getnframes() <= 0:
                    bad.append(f"{lid}: no frames")
        except Exception as exc:  # wave.Error and OSError
            bad.append(f"{lid}: unreadable ({exc})")
    checks.append({"id": "takes.audio", "status": "pass" if not bad else "fail",
                   "detail": f"{len(rows)} take(s), {len(bad)} problem(s)", "problems": bad[:20]})

    checks.append({
        "id": "state.job",
        "status": "warn" if state.get("status") == "running" else "pass",
        "detail": f"stage={state.get('stage')} status={state.get('status')}",
    })
    failures = [error for error in (state.get("errors") or []) if not error.get("resolved")]
    checks.append({"id": "state.errors", "status": "pass" if not failures else "warn",
                   "detail": f"{len(failures)} unresolved error record(s)"})

    return {
        "ok": all(check["status"] != "fail" for check in checks),
        "checked_at": iso_now(),
        "checks": checks,
        "deferred": capabilities.describe("qc.verify"),
        "note": "This verifies stored project artifacts. It does not verify a rendered "
                "deliverable; that is the Edit milestone and the FilmCraft render.",
    }


def _setup_report() -> dict:
    data_root = projects_root().parent
    hw = hardware.scan(data_root)
    packages = hw.get("python_packages") or {}
    binaries = hw.get("binaries") or {}
    core = bootstrap.status()
    install_counts: dict[str, int] = {}
    for entry in model_registry.manifest_models():
        try:
            status = str(install_state.state(entry).get("status") or "unknown")
        except Exception:
            status = "unknown"
        install_counts[status] = install_counts.get(status, 0) + 1
    checks = {
        "python": bool(core["python"].get("path")),
        "ffmpeg": bool(core["ffmpeg"].get("path") or (binaries.get("ffmpeg") or {}).get("found")),
        "ffprobe": bool(core["ffprobe"].get("path") or (binaries.get("ffprobe") or {}).get("found")),
        "vcruntime": core["vcruntime"].get("present") is not False,
        "python_packages": all(packages.get(name) for name in
                               ("fastapi", "uvicorn", "numpy", "soundfile", "pydantic")),
        "data_root_writable": False,
    }
    try:
        probe = data_root / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        checks["data_root_writable"] = True
    except OSError:
        pass
    blocking = [name for name, ok in checks.items() if not ok]
    first_run = not bool((read_json(data_root / "setup-state.json", default={}) or {}).get("completed"))
    return {
        "ready": not blocking,
        "blocking": blocking,
        "checks": checks,
        "core": core,
        "first_run": first_run,
        "hardware": hw,
        "profiles": hardware.profiles(),
        "data_root": str(data_root),
        "voice_library": str(managed_voice_library_root()),
        "model_storage": str(model_storage()),
        "recognized_models": model_registry.recognized_storage(),
        "models": {"count": len(model_registry.descriptors()),
                   "categories": model_registry.CATEGORIES},
        "installed_models": {state: count for state, count in sorted(install_counts.items())},
        "active_install": install_jobs.active(),
        "steps": ["welcome", "system-check", "storage", "models", "install", "ready"],
    }


def _plan(profile_id: str, language: str | None) -> dict:
    tasks = ("transcription_single", "transcription_multi", "tts", "tts_clone",
             "separation", "vision")
    return {
        "profile": profile_id,
        "language": language,
        "recommendations": {task: model_registry.recommend(
            task, profile_id=profile_id, language=language) for task in tasks},
        "note": "Recommendations only. Nothing is installed, downloaded or selected; "
                "apply by editing data/prepare.toml.",
    }


# ------------------------------------------------------------------- register
def register(app, *, idle, publish, control_job, save_model_storage):
    @app.get("/api/capabilities")
    def api_capabilities():
        return capabilities.manifest()

    @app.get("/api/health")
    def api_health():
        from . import __version__

        return {"ok": True, "service": "dubforge-studio", "version": __version__,
                "data_root": str(projects_root().parent)}

    # -- system ------------------------------------------------------------
    @app.get("/api/system/hardware")
    def api_hardware():
        return {"hardware": hardware.scan(projects_root().parent),
                "profiles": hardware.profiles()}

    @app.get("/api/system/profiles")
    def api_profiles():
        return {"profiles": hardware.profiles()}

    @app.get("/api/system/setup")
    def api_setup():
        return _setup_report()

    @app.post("/api/system/setup/preview")
    def api_setup_preview(body: SetupPreview):
        return _plan(body.profile, body.language)

    @app.post("/api/system/setup/complete")
    def api_setup_complete(body: SetupCompleteBody):
        atomic_write_json(projects_root().parent / "setup-state.json",
                          {"completed": bool(body.completed), "at": iso_now()})
        return {"first_run": not body.completed, "setup": _setup_report()}

    @app.put("/api/system/model-storage")
    def api_model_storage(body: ModelStorage):
        selected = None
        if body.directory is not None:
            candidate = Path(body.directory)
            if not candidate.is_absolute() or not candidate.is_dir():
                raise ProjectError("MODEL_STORAGE_INVALID", "Choose an existing absolute model directory.")
            try:
                selected = str(candidate.resolve(strict=True))
            except OSError as exc:
                raise ProjectError("MODEL_STORAGE_INVALID", f"Cannot read the model directory: {exc}") from exc
        save_model_storage(selected)
        return {"directory": str(model_storage()), "recognized_models": model_registry.recognized_storage()}

    # -- models ------------------------------------------------------------
    @app.get("/api/models")
    def api_models(category: str | None = None, capability: str | None = None):
        rows = model_registry.descriptors(category=category, capability=capability)
        hw = hardware.scan(projects_root().parent)
        return {"models": [{**row, "evaluation": model_registry.evaluate(row, hw)} for row in rows],
                "count": len(rows), "categories": model_registry.CATEGORIES}

    @app.get("/api/models/install/status")
    def api_model_install_status():
        rows = []
        counts: dict[str, int] = {}
        for entry in model_registry.manifest_models():
            state = install_state.state(entry)
            status = str(state.get("status") or "unknown")
            counts[status] = counts.get(status, 0) + 1
            rows.append({"id": entry["id"], "display": entry.get("display") or entry["id"],
                         "family": entry.get("family"), "status": entry.get("status"),
                         "install_status": status, "owned": bool(state.get("owned")),
                         "reason": state.get("reason"),
                         "download_bytes": entry.get("download_bytes"),
                         "installed_bytes": entry.get("installed_bytes"),
                         "vram_mb": entry.get("vram_mb"),
                         "license": entry.get("license"),
                         "license_acceptance": bool(entry.get("license_acceptance")),
                         "runtime": entry.get("runtime")})
        return {"models": rows, "counts": counts, "active": install_jobs.active(),
                "jobs": install_jobs.jobs()[:20], "storage": str(model_storage()),
                "manifest": {"schema": model_registry.manifest_document().get("schema"),
                             "count": len(model_registry.manifest_models()),
                             "path": str(model_registry.MANIFEST_PATH),
                             "error": model_registry.manifest_document().get("error")}}

    @app.get("/api/models/install/jobs")
    def api_model_install_jobs():
        return {"jobs": install_jobs.jobs()}

    @app.get("/api/models/install/jobs/{job_id}")
    def api_model_install_job(job_id: str):
        try:
            return {"job": install_jobs.job(job_id)}
        except install_jobs.JobError as exc:
            raise ProjectError(exc.code, exc.reason, http_status=exc.http_status) from exc

    def _job_action(job_id: str, action: str):
        try:
            return {"job": getattr(install_jobs, action)(job_id)}
        except install_jobs.JobError as exc:
            raise ProjectError(exc.code, exc.reason, http_status=exc.http_status) from exc

    @app.post("/api/models/install/jobs/{job_id}/pause")
    def api_model_install_pause(job_id: str):
        return _job_action(job_id, "pause")

    @app.post("/api/models/install/jobs/{job_id}/resume")
    def api_model_install_resume(job_id: str):
        return _job_action(job_id, "resume")

    @app.post("/api/models/install/jobs/{job_id}/cancel")
    def api_model_install_cancel(job_id: str):
        return _job_action(job_id, "cancel")

    @app.post("/api/models/install/jobs/{job_id}/retry")
    def api_model_install_retry(job_id: str):
        return _job_action(job_id, "retry")

    @app.post("/api/models/{model_id}/install")
    def api_model_install(model_id: str, body: ModelInstallBody):
        try:
            return {"job": install_jobs.start(model_id, license_accepted=body.license_accepted,
                                              force=body.force)}
        except install_jobs.JobError as exc:
            raise ProjectError(exc.code, exc.reason, http_status=exc.http_status) from exc

    @app.post("/api/models/{model_id}/import")
    def api_model_import(model_id: str, body: ModelImportBody):
        try:
            return {"job": install_jobs.import_folder(model_id, body.path,
                                                      license_accepted=body.license_accepted)}
        except install_jobs.JobError as exc:
            raise ProjectError(exc.code, exc.reason, http_status=exc.http_status) from exc

    @app.post("/api/models/{model_id}/verify")
    def api_model_verify(model_id: str):
        entry = model_registry.manifest_entry(model_id)
        if not entry:
            raise ProjectError("MODEL_UNKNOWN", f"Unknown model {model_id!r}.", http_status=404)
        if entry.get("status") == "catalog-only":
            raise ProjectError("MODEL_NOT_INTEGRATED", "This model has no adapter in this build.",
                               http_status=409)
        return {"verification": installer.verify(entry, deep=True)}

    @app.post("/api/models/{model_id}/test")
    def api_model_test(model_id: str):
        entry = model_registry.manifest_entry(model_id)
        if not entry:
            raise ProjectError("MODEL_UNKNOWN", f"Unknown model {model_id!r}.", http_status=404)
        from . import model_health
        result = model_health.check(entry, deep=True)
        if install_state.row(model_id):
            model_health.record(entry, result)
        return {"health": result}

    @app.delete("/api/models/{model_id}/install")
    def api_model_uninstall(model_id: str):
        entry = model_registry.manifest_entry(model_id)
        if not entry:
            raise ProjectError("MODEL_UNKNOWN", f"Unknown model {model_id!r}.", http_status=404)
        try:
            return {"result": installer.uninstall(entry)}
        except install_state.InstallStateError as exc:
            raise ProjectError(exc.code, exc.reason, exc.next_action, http_status=409) from exc

    @app.get("/api/models/{model_id}")
    def api_model(model_id: str):
        row = model_registry.find(model_id)
        if not row:
            raise ProjectError("MODEL_UNKNOWN", f"Unknown model {model_id!r}.",
                               "List models with GET /api/models.")
        return {"model": row, "evaluation": model_registry.evaluate(row)}

    @app.post("/api/models/recommend")
    def api_recommend(body: RecommendBody):
        return model_registry.recommend(body.task, profile_id=body.profile, language=body.language)

    @app.post("/api/models/validate")
    def api_validate(body: ValidateBody):
        return model_registry.validate_parameters(body.model_id, body.values)

    # -- editor projection -------------------------------------------------
    @app.get("/api/projects/{slug}/editor")
    def api_editor(slug: str):
        root = require_project(slug)
        state = load_state(slug)
        project = load_project(slug)
        doc = read_json(root / "work" / "script" / "dubbed.json", default={}) or {}
        lines = doc.get("lines") or []
        takes = _takes(root)
        ready = sum(1 for take in takes
                    if take.get("status") in TAKE_READY and take.get("audio_missing") is not True)
        sequence = root / "studio.fcproj"
        fit = capabilities.describe("fit.validate")
        return {
            "available": False,
            "owner": "FilmCraft",
            "reason": "Timeline, playback, retiming and render belong to FilmCraft's Edit "
                      "workspace. DubForge exposes dialogue, voices and takes.",
            "state": {"stage": state.get("stage"), "status": state.get("status")},
            "sequence": {"present": sequence.is_file(),
                         "project_path": str(sequence) if sequence.is_file() else None},
            "dialogues": {"total": len(lines),
                          "translated": sum(1 for line in lines if (line.get("target_text") or "").strip())},
            "takes": {"total": len(takes), "ready": ready,
                      "approved": sum(1 for take in takes if take.get("status") == "approved")},
            # No fit plan is invented: the capability is deferred and says so.
            "fit_stale": False,
            "fit": {"available": False, "deferred": True,
                    "capability": fit["capability"], "reason": fit.get("reason"),
                    "segments": []},
            "project_revision": project.get("revision"),
        }

    # -- jobs --------------------------------------------------------------
    @app.get("/api/jobs/history")
    def api_job_history(limit: int = 200):
        return job_history.snapshot(limit=max(1, min(limit, 1000)))

    @app.get("/api/projects/{slug}/jobs")
    def api_project_jobs(slug: str):
        require_project(slug)
        live = []
        for job in job_history.recent(limit=1000):
            if job.get("slug") == slug:
                live.append(job)
        return {"jobs": live[-50:], "total": len(live)}

    def control(slug: str, body: JobControlBody):
        result = control_job(slug, body.action, body.job_id)
        publish({"type": "job.control", "slug": slug, "action": body.action})
        return {"ok": True, **result,
                "continue_with": ("POST /api/projects/{slug}/tts/generate regenerates only "
                                  "missing lines") if body.action in ("pause", "cancel") else None}

    @app.post("/api/projects/{slug}/jobs/control")
    def api_job_control(slug: str, body: JobControlBody):
        return control(slug, body)

    @app.post("/api/projects/{slug}/tts/control")
    def api_tts_control(slug: str, body: JobControlBody):
        """Alias kept for the documented CLI/agent vocabulary."""
        return control(slug, body)

    # -- events ------------------------------------------------------------
    @app.get("/api/projects/{slug}/events")
    def api_events(slug: str, request: Request):
        require_project(slug)
        channel, replay = events.subscribe(slug, request.headers.get("last-event-id"))
        return StreamingResponse(
            events.stream(slug, channel, replay),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                     "Connection": "keep-alive"},
        )

    # -- deferred stages (structured 501, never a 404 or a fake result) -----
    @app.post("/api/projects/{slug}/stages/timing_validate/run")
    def api_timing_validate(slug: str):
        require_project(slug)
        raise capabilities.DeferredError("fit.validate")

    @app.post("/api/projects/{slug}/stages/timing_apply/run")
    def api_timing_apply(slug: str):
        require_project(slug)
        raise capabilities.DeferredError("fit.apply")

    @app.post("/api/projects/{slug}/render/settings")
    def api_render_settings(slug: str):
        require_project(slug)
        raise capabilities.DeferredError("mix.render")

    @app.get("/api/projects/{slug}/render/settings")
    def api_render_settings_get(slug: str):
        require_project(slug)
        raise capabilities.DeferredError("mix.render")

    @app.get("/api/projects/{slug}/export/settings")
    def api_export_settings(slug: str):
        require_project(slug)
        raise capabilities.DeferredError("export.srt")

    # -- QC ----------------------------------------------------------------
    @app.get("/api/projects/{slug}/qc")
    def api_qc(slug: str, hash_source: bool = False):
        return _qc(slug, include_source_hash=hash_source)

    @app.get("/api/projects/{slug}/integrity")
    def api_integrity(slug: str):
        """The same verifier as QC, always hashing the source.

        Separate path because "are my files intact" and "is this deliverable
        good" are different questions; this one never expresses an opinion about
        the rendered video.
        """
        report = _qc(slug, include_source_hash=True)
        report["scope"] = "stored-artifacts"
        return report

    @app.post("/api/projects/{slug}/qc/verify")
    def api_qc_verify(slug: str, hash_source: bool = False):
        report = _qc(slug, include_source_hash=hash_source)
        root = require_project(slug)
        report["path"] = str(root / "exports" / "qc.json")
        atomic_write_json(root / "exports" / "qc.json", report)
        return report

    # -- script revisions and clipboard export ----------------------------
    @app.get("/api/projects/{slug}/script/revisions")
    def api_script_revisions(slug: str):
        require_project(slug)
        return script.revisions(slug)

    @app.post("/api/projects/{slug}/script/revisions/{revision}/restore")
    def api_script_restore(slug: str, revision: int, body: ScriptRestore):
        idle(slug)
        return {"ok": True, **prepare_history_capture(
            slug, "Restore script revision",
            lambda: script.restore(slug, revision, body.expected_revision))}

    @app.get("/api/projects/{slug}/script/export")
    def api_script_export(slug: str):
        require_project(slug)
        return script.export_clipboard(slug)

    # -- takes -------------------------------------------------------------
    @app.get("/api/projects/{slug}/takes/{lid}")
    def api_take(slug: str, lid: str):
        lid = _line_id(lid)
        root = require_project(slug)
        take = read_json(root / "takes" / f"{lid}.json", default=None)
        if take is None:
            raise ProjectError("TAKE_MISSING", f"No take for {lid}.",
                               "Generate it first: POST /api/projects/{slug}/tts/generate.",
                               http_status=404)
        take["audio_missing"] = not (root / "takes" / "audio" / f"{lid}.wav").is_file()
        return {"take": take}

    @app.post("/api/projects/{slug}/takes/{lid}/approve")
    def api_take_approve(slug: str, lid: str, body: ApprovalBody):
        lid = _line_id(lid)
        idle(slug)
        result = tts.set_approval(slug, lid, body.approved)
        publish({"type": "take.approved", "slug": slug, "line_id": lid,
                 "approved": body.approved})
        return {"ok": True, **result}

    @app.put("/api/projects/{slug}/takes/{lid}/metadata")
    def api_take_metadata(slug: str, lid: str, body: TakeMetadata):
        lid = _line_id(lid)
        idle(slug)
        root = require_project(slug)
        path = root / "takes" / f"{lid}.json"
        take = read_json(path, default=None)
        if take is None:
            raise ProjectError("TAKE_MISSING", f"No take for {lid}.",
                               "Generate it first: POST /api/projects/{slug}/tts/generate.",
                               http_status=404)
        take["note"] = body.note.strip()
        take["note_updated_at"] = iso_now()
        atomic_write_json(path, take)
        return {"ok": True, "line_id": lid, "note": take["note"]}

    # -- AI Visual review --------------------------------------------------
    @app.get("/api/projects/{slug}/analysis/blocks/{block_id}")
    def api_analysis_block(slug: str, block_id: str):
        from .tools import ai_visual

        require_project(slug)
        return ai_visual.get_block(slug, block_id)

    @app.post("/api/projects/{slug}/analysis/blocks/{block_id}/review")
    def api_analysis_review(slug: str, block_id: str, body: ReviewBody):
        from .tools import ai_visual

        idle(slug)
        result = ai_visual.review_block(slug, block_id, body.action, body.token, body.analysis)
        publish({"type": "analysis.reviewed", "slug": slug, "block_id": block_id,
                 "action": body.action})
        return result

    # -- voice library -----------------------------------------------------
    def _profile_row(profile_id: str) -> dict:
        meta = voice_library.profile(profile_id)
        return {**meta, "id": profile_id,
                "audio_url": f"/api/voice-library/{profile_id}/audio",
                "reference_revision": voice_library.reference_revision(meta),
                "used_by": _library_usage(profile_id)}

    @app.get("/api/voice-library/{profile_id}")
    def api_voice(profile_id: str):
        return {"profile": _profile_row(profile_id)}

    @app.get("/api/voice-library/{profile_id}/usage")
    def api_voice_usage(profile_id: str):
        voice_library.profile(profile_id)
        return {"profile_id": profile_id, "projects": _library_usage(profile_id)}

    @app.post("/api/voice-library/reference")
    def api_voice_create(body: ReferenceCreate):
        imports = _imports_root()
        imports.mkdir(parents=True, exist_ok=True)
        source = Path(body.source_path).resolve()
        if not source.is_relative_to(imports.resolve()):
            raise ProjectError(
                "REFERENCE_PATH_INVALID",
                f"Copy the reference WAV into {imports} first; arbitrary paths are not read.",
                "Copy the file into the imports folder and submit its filename.")
        from .tools import tts_config, tts_engines
        engine = tts_engines.get(body.engine) if body.engine else None
        if body.engine and not (engine and engine["cloning"]):
            raise ProjectError("VOICE_MODE_UNSUPPORTED", "Choose a model that supports reference voices.")
        require_text = tts_config.requires_reference_text(body.engine)
        if require_text and len(body.transcript.strip()) < 5:
            raise ProjectError("REFERENCE_TEXT_REQUIRED", "Enter the exact words spoken in the reference.")
        allowed = (".wav", ".mp3", ".flac") if engine else (".wav",)
        if source.suffix.lower() not in allowed:
            raise ProjectError("REFERENCE_FORMAT_INVALID", "Choose a WAV, MP3 or FLAC reference." if engine else "Only WAV references are accepted.")
        if not source.is_file():
            raise ProjectError("REFERENCE_MISSING", f"Reference not found: {source}")
        import tempfile
        import wave
        from .voice_studio import _to_pcm
        original_digest = sha256_file(source)
        with tempfile.TemporaryDirectory(prefix="normalized-voice-", dir=imports) as temporary:
            wav = source
            try:
                voice_library.wav_info(source)
            except (ProjectError, ValueError, OSError, wave.Error, EOFError):
                wav = Path(temporary) / "reference.wav"
                _to_pcm(source, wav)
            meta = voice_library.create_reference(
                body.name, body.language, wav, body.transcript,
                {"sha256": sha256_file(wav), "source_sha256": original_digest, "name": source.name},
                require_transcript=require_text)
        publish({"type": "voice.created", "profile_id": meta["profile_id"]})
        return {"ok": True, "profile": _profile_row(meta["profile_id"])}

    @app.put("/api/voice-library/{profile_id}/reference")
    def api_voice_update(profile_id: str, body: ReferenceUpdate):
        voice_library.require_idle()
        meta = voice_library.update_reference_text(profile_id, body.text, body.expected_revision)
        return {"ok": True, "profile": {**meta, "id": profile_id,
                                         "reference_revision": voice_library.reference_revision(meta)}}

    @app.post("/api/voice-library/{profile_id}/favorite")
    def api_voice_favorite(profile_id: str, body: FavoriteBody):
        return voice_library.favorite(profile_id, body.enabled)

    @app.delete("/api/voice-library/{profile_id}")
    def api_voice_delete(profile_id: str):
        if profile_id.startswith("_"):
            raise ProjectError("VOICE_DELETE_REFUSED", "Internal library folders cannot be deleted.")
        meta = voice_library.profile(profile_id)
        used = _library_usage(profile_id)
        if used:
            raise ProjectError(
                "VOICE_IN_USE",
                f"{meta['name']} is assigned in: {', '.join(used)}.",
                "Reassign those speakers before deleting the reference.")
        trash = voice_library.library_root() / "_trash"
        trash.mkdir(parents=True, exist_ok=True)
        target = trash / f"{profile_id}-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.move(str(voice_library.profile_dir(profile_id)), str(target))
        return {"ok": True, "moved_to": str(target),
                "note": "Moved to the library trash; nothing was erased."}


def prepare_history_capture(slug: str, label: str, operation):
    """Run a revision-producing operation with the same history capture as edits."""
    prepare_history.capture(slug, "Existing script")
    result = operation()
    prepare_history.capture(slug, label)
    return result
