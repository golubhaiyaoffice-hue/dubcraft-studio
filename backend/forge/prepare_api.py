"""Repository-local Prepare API; the optional legacy mount serves the other studios."""
from __future__ import annotations

import os
import json
import tempfile
import subprocess
import uuid
import threading
import time
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from pydantic import BaseModel, Field

from . import job_control, job_history, prepare_history, events
from .atomicio import atomic_write_json, read_json
from .manifest import iso_now
from .paths import projects_root, ffmpeg_bin
from .project import (create_project, list_projects, load_project, load_state, save_project,
                      save_state, require_project, ProjectError, mutate_state, set_stage)
from .tools import asr_engines, dubbing_workflow as workflow, media, segment, separation, speakers, script, source_pauses
from .tools.speaker_storage import recover, WriteBatch

_legacy = None
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_cleaning_resources = False

@asynccontextmanager
async def lifespan(_app):
    job_history.reconcile_interrupted()
    for state in projects_root().glob("*/state.json"):
        job_control.reconcile(state.parent)
        prepare_history.recover(state.parent.name)
    if _legacy:
        async with _legacy.app.router.lifespan_context(_legacy.app):
            yield
    else:
        from . import model_runtime
        model_runtime.service()
        try:
            yield
        finally:
            if model_runtime.proc and not model_runtime.busy:
                model_runtime.unload()


app = FastAPI(title="DubForge Studio", lifespan=lifespan)

@app.exception_handler(ProjectError)
async def project_error(request: Request, exc: ProjectError):
    status = getattr(exc, "http_status", None) or (409 if exc.code == "REVISION_CONFLICT" else 400)
    return JSONResponse(exc.as_dict(), status_code=status)

@app.exception_handler(FileNotFoundError)
async def not_found(request: Request, exc: FileNotFoundError):
    return JSONResponse({"detail": str(exc)}, status_code=404)

@app.middleware("http")
async def authenticate(request: Request, call_next):
    token = os.environ.get("FORGE_TOKEN")
    if token and request.headers.get("authorization") != f"Bearer {token}":
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)

def use_legacy(legacy):
    global _legacy
    _legacy = legacy
    app.mount("/", legacy.app)

def publish(event: dict) -> None:
    """Fan one event out to the project's SSE subscribers (and replay buffer)."""
    events.publish(event, slug=event.get("slug"))


def _job_update(slug: str, job_id: str, **kw) -> None:
    with _jobs_lock:
        row = _jobs.setdefault(job_id, {"job_id": job_id, "slug": slug})
        row.update(kw)
        snapshot = dict(row)
    # Persisted outside the lock: an append is I/O and must not stall the UI.
    job_history.record(snapshot)


def control_job(slug: str, action: str, job_id: str | None):
    from . import transcription_studio, voice_studio
    if slug in (voice_studio.SLUG, transcription_studio.SLUG):
        with _jobs_lock:
            row = (_jobs.get(job_id) if job_id else next(
                (job for job in _jobs.values()
                 if job.get("slug") == slug and job.get("status") == "running"), None))
            if not row or row.get("slug") != slug or row.get("status") != "running":
                raise ProjectError("JOB_NOT_RUNNING", "This job has ended. Refresh Jobs to see its final status.")
        return (transcription_studio if slug == transcription_studio.SLUG else voice_studio).request(action)
    if job_id is None:
        return job_control.request(slug, action)
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job or job["slug"] != slug or job["status"] != "running":
            raise ProjectError("JOB_NOT_RUNNING", "This job has ended. Refresh Jobs to see its final status.")
        if job["tool"] not in ("stage.separation", "stage.transcribe_review", "tts.generate", "tts.regenerate"):
            raise ProjectError("JOB_CONTROL_UNSUPPORTED", "This job does not support that control.")
        return job_control.request(slug, action)


def _running_jobs():
    with _jobs_lock:
        return [job.copy() for job in _jobs.values() if job.get("status") in ("queued", "running")]


def _cancel_owned(job):
    from . import transcription_studio, voice_studio
    from .tools import ai_visual, ai_explain
    slug, tool = job["slug"], job["tool"]
    if slug == voice_studio.SLUG:
        if tool.startswith("model."):
            return False
        voice_studio.request("cancel")
    elif slug == transcription_studio.SLUG:
        transcription_studio.request("cancel")
    elif tool == "stage.ai_visual":
        return ai_visual.cancel(slug)
    elif tool == "stage.ai_explain":
        return ai_explain.cancel(slug)
    else:
        run = read_json(require_project(slug) / "work/jobs/active-run.json", {}) or {}
        if (run.get("session") != job_control.SESSION or run.get("owner", {}).get("pid") != os.getpid()
                or run.get("owner", {}).get("token") != job_control.identity(os.getpid())):
            return False
        job_control.request(slug, "cancel")
    return True


def cancel_all() -> int:
    """Cooperatively cancel work registered by this service."""
    stopped = 0
    for job in _running_jobs():
        try:
            stopped += _cancel_owned(job)
        except ProjectError:
            pass
    return stopped


def save_model_storage(directory: str | None):
    with _jobs_lock:
        if any(job.get("status") in ("queued", "running") for job in _jobs.values()):
            raise ProjectError("GPU_BUSY", "Wait for processing to finish before changing the model folder.")
        atomic_write_json(projects_root().parent / "model-storage.json", {"directory": directory})


def _failure_label(code: str) -> str:
    return {
        "PAUSED": "Paused — Resume available",
        "CANCELLED": "Cancelled — Resume available",
    }.get(code, f"Failed: {code}")


def _record_failure(slug: str, job_id: str, tool: str, e) -> dict:
    """Authoritative terminal failure: failed state + durable error record."""
    from .project import push_job_error
    if isinstance(e, ProjectError):
        code, message = e.code, e.reason
        retryable, next_action = e.retryable, e.next_action
    else:
        code, message = "INTERNAL", str(e)[:300]
        retryable, next_action = False, "Inspect the job traceback, retry once, and report if it repeats."
    if code in ("CANCELLED", "PAUSED"):
        # A stop the user asked for is not a failure and must not leave an
        # unresolved error record in the project.
        try:
            st = load_state(slug)
            if st.get("status") == "running":
                mutate_state(slug, status="cancelled" if code == "CANCELLED" else "paused")
            st2 = load_state(slug)
            st2.setdefault("progress", {})["label"] = _failure_label(code)
            save_state(slug, st2)
        except Exception:
            pass
        return {"code": code, "message": message, "reason": message}
    try:
        st = load_state(slug)
        if st.get("status") == "running":
            mutate_state(slug, status="failed")
        prog = dict((st.get("progress") or {}))
        prog["label"] = _failure_label(code)
        st2 = load_state(slug)
        st2["progress"] = prog
        save_state(slug, st2)
    except Exception:
        pass
    push_job_error(slug, code, message,
                   stage=tool, engine=None, job_id=job_id,
                   retryable=retryable, next_action=next_action)
    return {"code": code, "message": message, "reason": message}


def run_job(slug: str, tool: str, fn, *args, **kwargs) -> str:
    if _legacy:
        return _legacy.run_job(slug, tool, fn, *args, **kwargs)
    job_control.reconcile(require_project(slug))
    job_id = f"{tool.replace('.', '-')}-{int(time.time()*1000)}"
    require_project(slug)
    with _jobs_lock:
        if _cleaning_resources:
            raise ProjectError("GPU_BUSY", "Force Cleanup is still releasing application resources.", retryable=True)
        if any(j.get("slug") == slug and j.get("status") == "running" for j in _jobs.values()):
            raise HTTPException(409, "Another project job is running; wait for completion.")
        if load_state(slug).get("status") == "running":
            raise HTTPException(409, "A CLI job is running. Wait or reconcile it with forge state resume.")
        job_control.begin(slug,tool)
        _jobs[job_id] = {"job_id": job_id, "slug": slug, "tool": tool, "status": "running", "started_at": iso_now(), "line_id": (args[1] if tool == "tts.regenerate" and len(args)>1 else kwargs.get("line_id"))}
        snapshot = dict(_jobs[job_id])
    job_history.record(snapshot)
    publish({"type": "job.started", "job_id": job_id, "tool": tool, "slug": slug})
    def runner():
        try:
            result = fn(*args, **kwargs)
            _job_update(slug, job_id, status="done", result=_safe_result(result), finished_at=iso_now())
            publish({"type": "job.done", "job_id": job_id, "tool": tool, "slug": slug})
        except ProjectError as e:
            info = _record_failure(slug, job_id, tool, e)
            stopped = {"CANCELLED": "cancelled", "PAUSED": "paused"}.get(e.code)
            _job_update(slug, job_id, status=stopped or "failed",
                        error=None if stopped else e.as_dict(), finished_at=iso_now())
            publish({"type": "job.control" if stopped else "job.failed", "job_id": job_id,
                     "tool": tool, "slug": slug,
                     "error": None if stopped else e.as_dict(), "recorded": info})
        except Exception as e:
            tb = traceback.format_exc()[-2000:]
            info = _record_failure(slug, job_id, tool, e)
            _job_update(slug, job_id, status="failed",
                        error={"code": "INTERNAL", "reason": str(e), "traceback": tb},
                        finished_at=iso_now())
            publish({"type": "job.failed", "job_id": job_id, "tool": tool,
                     "error": {"code": "INTERNAL", "reason": str(e)}, "slug": slug,
                     "recorded": info})
    original_runner=runner
    def durable_runner():
        try:original_runner()
        finally:
            control=job_control.control(slug)
            status={"pause":"paused","cancel":"cancelled"}.get(control)
            if status:
                mutate_state(slug,status=status)
                _job_update(slug,job_id,status=status)
                st=load_state(slug);st.setdefault("progress",{}).update(done=job_control.completed(require_project(slug)),label=status.capitalize()+" — Resume available");save_state(slug,st)
            job_control.finish(slug,status or load_state(slug).get("status","idle"))
            publish({"type":"job.control","slug":slug})
    threading.Thread(target=durable_runner, name=job_id, daemon=True).start()
    return job_id


def run_workspace_job(slug: str, tool: str, fn, meta: dict | None = None) -> str:
    """Run a job that belongs to no dubbing project (the Voice Studio workspace).

    It shares the same live ``_jobs`` registry, job history and SSE channel, so
    the Jobs panel and the UI see exactly one source of truth. Nothing touches a
    project's state.json - a workspace job can never mark a project busy, failed
    or cancelled.
    """
    if _legacy:
        raise ProjectError("JOB_UNSUPPORTED", "Workspace jobs require the native service.")
    job_id = f"{tool.replace('.', '-')}-{int(time.time() * 1000)}"
    with _jobs_lock:
        if _cleaning_resources:
            raise ProjectError("GPU_BUSY", "Force Cleanup is still releasing application resources.", retryable=True)
        if any(j.get("slug") == slug and j.get("status") == "running" for j in _jobs.values()):
            raise HTTPException(409, "Another job in this studio is running. Wait for it to finish.")
        _jobs[job_id] = {"job_id": job_id, "slug": slug, "tool": tool,
                         "status": "running", "started_at": iso_now(), **(meta or {})}
        snapshot = dict(_jobs[job_id])
    job_history.record(snapshot)
    publish({"type": "job.started", "job_id": job_id, "tool": tool, "slug": slug})

    def runner():
        try:
            result = fn()
            _job_update(slug, job_id, status="done", result=_safe_result(result),
                        finished_at=iso_now())
            publish({"type": "job.done", "job_id": job_id, "tool": tool, "slug": slug})
        except ProjectError as e:
            stopped = {"CANCELLED": "cancelled", "PAUSED": "paused"}.get(e.code)
            _job_update(slug, job_id, status=stopped or "failed",
                        error=None if stopped else e.as_dict(), finished_at=iso_now())
            publish({"type": "job.control" if stopped else "job.failed", "job_id": job_id,
                     "tool": tool, "slug": slug,
                     "error": None if stopped else e.as_dict()})
        except Exception as e:
            tb = traceback.format_exc()[-2000:]
            _job_update(slug, job_id, status="failed",
                        error={"code": "INTERNAL", "reason": str(e),
                               "next_action": "Inspect the job traceback and retry.",
                               "traceback": tb},
                        finished_at=iso_now())
            publish({"type": "job.failed", "job_id": job_id, "tool": tool, "slug": slug,
                     "error": {"code": "INTERNAL", "reason": str(e)}})
        finally:
            from . import voice_studio
            if slug == voice_studio.SLUG:
                voice_studio.clear_control()

    threading.Thread(target=runner, name=job_id, daemon=True).start()
    return job_id


def _safe_result(result: Any) -> Any:
    try:
        json.dumps(result, ensure_ascii=False)
        return result
    except Exception:
        return str(result)


class LineEdit(BaseModel):
    target_text: str
    expected_revision: int


class CreateProject(BaseModel):
    name: str
    video_path: str
    source_lang: str = "auto"
    target_lang: str = "hi"
    speaker_mode: str = "single"
    content_profile: str = "movie_recap"
    sync_mode: str = "smart_hybrid"
    asr_engine: str | None = None
    dubbing_workflow: Literal["single", "multi"] | None = None
    tts_engine: str = "voxcpm2"
    background: str = "keep"
    voice: str | None = None


@app.get("/api/projects")
def api_projects():
    return {"projects": list_projects()}


@app.post("/api/projects")
def api_create_project(body: CreateProject):
    try:
        mode = body.dubbing_workflow or body.speaker_mode
        engine = body.asr_engine or asr_engines.DEFAULTS.get(mode)
        asr_engines.compatible(engine, mode, body.source_lang)
        proj = create_project(body.name, Path(body.video_path),
                              languages={"source": body.source_lang, "target": body.target_lang},
                              speaker_mode=mode,
                              dubbing_workflow=mode,
                              content_profile=body.content_profile,
                              sync_mode=body.sync_mode,
                              asr_engine=engine,
                              tts_engine=body.tts_engine,
                              background=body.background)
        return {"ok": True, "project": proj}
    except ProjectError as e:
        return JSONResponse(e.as_dict(), status_code=400)


@app.get("/api/projects/{slug}")
def api_project(slug: str):
    root = require_project(slug)
    job_control.reconcile(root)
    source = read_json(root / "work/asr/input.json", default={}) or {}
    project = load_project(slug)
    return {"project": project, "state": load_state(slug),
            "prepare": {"transcription_source": source.get("audio_source"),
                        "stem_dependencies": stem_dependencies(root, project, source),
                        "history": prepare_history.version(root, prepare_history.active(root)) if prepare_history.active(root) else None}}


@app.get("/api/projects/{slug}/state")
def api_state(slug: str):
    job_control.reconcile(require_project(slug))
    return {"state": load_state(slug)}


@app.get("/api/separation/models")
def api_separation_models():
    return separation.discover_models()


def _range_response(path: Path, request: Request, media_type: str) -> Response:
    size = path.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        def full():
            with path.open("rb") as f:
                while True:
                    b = f.read(_CHUNK)
                    if not b:
                        break
                    yield b
        return StreamingResponse(full(), media_type=media_type,
                                 headers={"Content-Length": str(size),
                                          "Accept-Ranges": "bytes"})
    try:
        unit, rng = range_header.split("=", 1)
        start_s, end_s = rng.split("-", 1)
        if unit != "bytes" or "," in rng:
            raise ValueError("unsupported range")
        if not start_s:
            suffix = int(end_s)
            if suffix <= 0:
                raise ValueError("invalid suffix")
            start, end = max(0, size - suffix), size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else size - 1
    except Exception:
        raise HTTPException(416, "malformed range")
    start = max(0, start); end = min(size - 1, end)
    if start > end:
        raise HTTPException(416, "range not satisfiable")
    length = end - start + 1
    def partial():
        with path.open("rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                b = f.read(min(_CHUNK, remaining))
                if not b:
                    break
                remaining -= len(b)
                yield b
    return StreamingResponse(partial(), status_code=206, media_type=media_type,
                             headers={"Content-Range": f"bytes {start}-{end}/{size}",
                                      "Accept-Ranges": "bytes", "Content-Length": str(length)})


@app.get("/api/projects/{slug}/media")
def api_media(slug: str, request: Request):
    require_project(slug)
    proj = load_project(slug)
    src = Path(proj["source"]["video_path"])
    proxy = require_project(slug) / "work/preview/source.mp4"
    if proxy.is_file():
        src = proxy
    if not src.is_file():
        raise HTTPException(404, "source video missing")
    return _range_response(src, request, "video/mp4")


@app.get("/api/projects/{slug}/audio/{name}")
def api_audio(slug: str, name: str, request: Request):
    d = require_project(slug)
    if name not in ("source_48k.wav", "source_16k.wav", "vocals.wav", "background.wav"):
        raise HTTPException(404)
    p = d / "work" / ("audio" if name.startswith("source") else "separation") / name
    if not p.is_file():
        raise HTTPException(404, "not extracted yet")
    return _range_response(p, request, "audio/wav")


@app.get("/api/projects/{slug}/segments")
def api_segments(slug: str):
    d=require_project(slug)
    with workflow._lock(slug):
        readiness = workflow.status(slug)
        if readiness["managed"]:
            raw = speakers.enriched(slug, review=True)
            stored = read_json(d / workflow.FINAL, default={})
            return {"lines": stored.get("lines", []), "review_lines": raw, "workflow": readiness,
                    "read_only": not readiness["ready"]}
    doc=read_json(d/'work/segments/scene_001.json',default={})
    return {**doc,'lines':speakers.enriched(slug)}


@app.get("/api/asr/engines")
def api_asr_engines():
    return {"engines": asr_engines.engines()}


@app.get("/api/projects/{slug}/script")
def api_script(slug: str):
    d = require_project(slug)
    readiness = workflow.status(slug)
    seg = read_json(d / "work" / "segments" / "scene_001.json", default={"lines": []})
    evidence = source_pauses.Evidence(d)
    segments = [{**row, "script_source_text": source_pauses.render(row, evidence)} for row in seg.get("lines", [])]
    doc = read_json(d / "work" / "script" / "dubbed.json", default=None)
    if readiness["managed"] and not readiness["ready"]:
        # Preserved-work projection: a stale speaker mapping must never look like a
        # deleted script. Writes stay gated (script.load_dubbed -> require_current);
        # reads remain available with an explicit read_only marker and banner data.
        script_doc = doc or {"schema_version": "1.0", "revision": 0, "lines": []}
        lines = script_doc.get("lines", [])
        filled = sum(1 for line in lines if (line.get("target_text") or "").strip())
        takes = len(list((d / "takes").glob("L*.json")))
        return {"script": script_doc,
                "stats": {"revision": script_doc.get("revision", 0), "total": len(lines), "filled": filled,
                          "pending": len(lines) - filled, "complete": bool(lines) and filled == len(lines)},
                "segments": segments, "read_only": True, "workflow": readiness,
                "preserved": {"translations": filled, "segments": len(segments), "takes": takes,
                              "rebuild": workflow.latest_rebuild(slug)}}
    if doc is None and not (d / "work/segments/scene_001.json").is_file():
        return {"script": {"lines": [], "revision": 0}, "stats": {"total": 0, "filled": 0},
                "segments": [], "read_only": False, "workflow": readiness}
    if doc is None:
        doc = script.load_dubbed(slug)
    stats = script.stats(slug)
    return {"script": speakers.apply_published_to_script(slug, doc), "stats": stats, "segments": segments,
            "read_only": False, "workflow": readiness}


@app.put("/api/projects/{slug}/script/line/{line_id}")
def api_script_line(slug: str, line_id: str, body: LineEdit):
    def put_line():
        d = require_project(slug)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8", dir=d / "work" / "script") as f:
            json.dump({"lines": [{"line_id": line_id, "target_text": body.target_text}]}, f, ensure_ascii=False)
            tmp = Path(f.name)
        try:
            return script.put(slug, tmp, allow_partial=True, expected_revision=body.expected_revision)
        finally:
            tmp.unlink(missing_ok=True)

    result = production_api.edit(slug, "Correct translation", idle, put_line)
    publish({"type": "script.updated", "slug": slug, "line_id": line_id})
    return {"ok": True, **result}


def idle(slug: str):
    job_control.reconcile(require_project(slug))
    if _legacy:
        active = any(job.get("slug") == slug and job.get("status") in ("queued", "running")
                     for job in _legacy.jobs_list()["jobs"])
    else:
        with _jobs_lock:
            active = any(job.get("slug") == slug and job.get("status") == "running" for job in _jobs.values())
    if active or load_state(slug).get("status") == "running":
        raise ProjectError("PROJECT_BUSY", "Wait for the active processing job to finish.")


@app.get("/api/jobs")
def jobs():
    if _legacy:
        result = _legacy.jobs_list()
        result = {**result, "jobs": [job.copy() for job in result["jobs"]]}
    else:
        with _jobs_lock:
            live = [job.copy() for job in _jobs.values()]
        known = {job["job_id"] for job in live}
        stored = [job for job in job_history.recent(limit=200) if job.get("job_id") not in known]
        # A restart must not look like a lost history; live rows win on equal ids.
        result = {"jobs": (stored + live)[-50:]}
    now = datetime.now()
    for job in result["jobs"]:
        try:
            start = datetime.fromisoformat(job["started_at"])
            end = datetime.fromisoformat(job["finished_at"]) if job.get("finished_at") else now
            job["elapsed_seconds"] = max(0, int((end - start).total_seconds()))
        except (KeyError, TypeError, ValueError):
            continue
    return result


@app.get("/api/voice-library")
def voices():
    from .tools import voice_library
    return voice_library.search()


@app.get("/api/models/runtime")
def runtime_models():
    if _legacy:
        return _legacy.api_model_runtime()
    from . import model_runtime
    return model_runtime.snapshot()


@app.post("/api/models/runtime/{engine}/{action}")
def runtime_action(engine: Literal["voxcpm2", "fish_drama3"], action: Literal["load", "unload"]):
    from . import model_runtime, fish_runtime
    if any(row.get("status") in ("queued", "running") for row in jobs()["jobs"]):
        raise ProjectError("GPU_BUSY", "Wait for processing before changing model residency.")
    adapter = model_runtime if engine == "voxcpm2" else fish_runtime
    with model_runtime.TTS_BATCH:
        if _cleaning_resources:
            raise ProjectError("GPU_BUSY", "Force Cleanup is still releasing resources.", retryable=True)
        result = adapter.load() if action == "load" else adapter.unload()
    return result or {"ok": True}


@app.get("/api/system/resources")
def resources():
    from . import hardware, model_runtime
    from .tools import ai_visual, tts_engines
    usage = hardware.resource_usage()
    jobs = _running_jobs()
    models = [{"id": engine, "name": tts_engines.ENGINES[engine]["display"], **row}
              for engine, row in model_runtime.owned_tts().items()]
    for job in jobs:
        slug = job["slug"]
        if slug == "voice-studio":
            continue
        try:
            state = load_state(slug)
            job["progress"] = state.get("progress", {})
            if not job["tool"].startswith("tts."):
                continue
            run = read_json(require_project(slug) / "work/jobs/active-run.json", {}) or {}
            worker = run.get("worker") or {}
            pid = worker.get("pid")
            if run.get("session") != job_control.SESSION or not pid or not worker.get("token"):
                continue
            if any(row["pid"] == pid for row in models) or job_control.liveness(pid, worker["token"]) != "alive":
                continue
            engine = load_project(slug).get("tts_engine") or "voxcpm2"
            if engine in tts_engines.ENGINES and engine not in ("voxcpm2", "fish_drama3"):
                models.append({"id": engine, "name": tts_engines.ENGINES[engine]["display"], "pid": pid,
                               "status": "job worker running", "busy": True, "slug": slug, "job_id": job["job_id"]})
        except (ProjectError, OSError, ValueError):
            pass
    if vision := ai_visual.owned_runtime():
        models.append(vision)
    return {**usage, "models": models, "jobs": jobs}


@app.post("/api/system/resources/cleanup")
def force_cleanup():
    global _cleaning_resources
    from . import hardware, model_runtime, fish_runtime
    from .tools import ai_visual
    with _jobs_lock:
        if _cleaning_resources:
            raise ProjectError("GPU_BUSY", "Force Cleanup is already running.", retryable=True)
        _cleaning_resources = True
    def ai_jobs():
        return [job for job in _running_jobs() if job["tool"] != "stage.prepare_input"]

    try:
        requested, initial = set(), ai_jobs()
        errors = []
        before = list(model_runtime.owned_tts())
        if vision := ai_visual.owned_runtime():
            before.append(vision["id"])
        deadline = time.monotonic() + 8
        while True:
            running = ai_jobs()
            for job in running:
                if job["job_id"] not in requested:
                    try:
                        if _cancel_owned(job):
                            requested.add(job["job_id"])
                    except ProjectError:
                        pass
            if not running or time.monotonic() >= deadline:
                break
            time.sleep(.2)
        # Only interrupt the retained Vox worker after the owning generation was asked to stop.
        if model_runtime.busy and any(job["job_id"] in requested and job["tool"].startswith(("tts.", "voice.")) for job in running):
            try:
                model_runtime.abort()
            except (ProjectError, OSError, subprocess.TimeoutExpired) as exc:
                errors.append(str(exc))
        for engine in model_runtime.owned_tts():
            try:
                adapter = model_runtime if engine == "voxcpm2" else fish_runtime
                adapter.unload()
            except (ProjectError, OSError, TimeoutError) as exc:
                errors.append(f"{engine}: {getattr(exc, 'reason', str(exc))}")
            except subprocess.TimeoutExpired:
                errors.append(f"{engine}: the local runtime did not exit in time")
        if requested:
            deadline = time.monotonic() + 2
            while any(job["job_id"] in requested for job in ai_jobs()) and time.monotonic() < deadline:
                time.sleep(.1)
        remaining = ai_jobs()
        after = list(model_runtime.owned_tts())
        if vision := ai_visual.owned_runtime():
            after.append(vision["id"])
        return {"cancel_requested": len(requested), "jobs_finished": len(initial) - len(remaining),
                "jobs_remaining": [job["tool"] for job in remaining],
                "released": [engine for engine in before if engine not in after],
                "models_remaining": list(after), "errors": errors, "usage": hardware.resource_usage()}
    finally:
        with _jobs_lock:
            _cleaning_resources = False


class RuntimeRetention(BaseModel):
    seconds: int


@app.put("/api/models/runtime/retention")
def runtime_retention(body: RuntimeRetention):
    """Idle-unload policy shared by the VoxCPM2 worker and the Fish server."""
    from . import model_runtime
    model_runtime.configure(body.seconds)
    return {"retention_seconds": body.seconds}


class TranscriptionSettings(BaseModel):
    dubbing_workflow: Literal["single", "multi"] | None = None
    asr_engine: str | None = None
    asr_audio_source: Literal["auto", "original", "vocals"] | None = None
    asr_language: Literal["auto", "zh", "en", "yue", "ja", "ko"] | None = None
    asr_processing: Literal["full", "windows"] | None = None
    asr_window_seconds: int | None = Field(default=None, ge=60, le=900)


class PrepareSettings(TranscriptionSettings):
    expected_revision: int
    vocal_model: str | None = None
    background_model: str | None = None
    separation_allow_cpu: bool | None = None


def validate_asr_settings(project, patch):
    previous = project.get("dubbing_workflow") or project.get("speaker_mode") or "single"
    mode = patch.get("dubbing_workflow", previous)
    if mode != previous:
        patch.setdefault("asr_engine", asr_engines.DEFAULTS[mode])
        patch["speaker_mode"] = mode
    engine = patch.get("asr_engine") or project.get("asr_engine") or asr_engines.DEFAULTS[mode]
    language = asr_engines.source_language({**project, **patch})
    asr_engines.compatible(engine, mode, language, installed=True)
    return mode != previous


@app.post("/api/projects/{slug}/prepare/settings")
def settings(slug: str, body: PrepareSettings):
    with workflow._lock(slug):
        idle(slug)
        root = require_project(slug)
        project = load_project(slug)
        if body.expected_revision != project["revision"]:
            raise ProjectError("REVISION_CONFLICT", "Project settings changed. Refresh before applying changes.")
        patch = body.model_dump(exclude_none=True, exclude={"expected_revision"})
        asr_fields = TranscriptionSettings.model_fields.keys()
        if review_path(root, project).is_file() and any(project.get(key) != value for key, value in patch.items() if key in asr_fields):
            raise ProjectError("ASR_REVIEW_EXISTS", "Use Re-transcribe to change recognition settings for an existing transcript.")
        models = {key: patch.pop(key) for key in ("vocal_model", "background_model") if key in patch}
        if models:
            available = separation.discover_models()
            if not available.get("ok"):
                raise ProjectError("SEP_MODELS_UNAVAILABLE", available.get("error", "Separation models unavailable."))
            for key, value in models.items():
                separation._validate_choice(available["models"], value, "vocal" if key == "vocal_model" else "background")
            patch["separation"] = {**project.get("separation", {}), **models}
        change_mode = bool(asr_fields & patch.keys()) and validate_asr_settings(project, patch)
        prepare_history.capture(slug, "Prepare settings")
        if change_mode:
            workflow.configure(root, project, patch["dubbing_workflow"])
        saved = save_project(slug, {**project, **patch}, expected_revision=body.expected_revision)
        prepare_history.capture(slug, "Prepare settings")
        return {"project": saved}


def prepare_media(slug: str):
    checked = media.inspect(slug)
    return {"media": checked, "audio": media.extract_audio(slug)}


@app.post("/api/projects/{slug}/stages/prepare_input/run")
def start_media(slug: str):
    return {"job_id": run_job(slug, "stage.prepare_input", prepare_media, slug)}


class Separate(BaseModel):
    target: Literal["vocals", "background", "both"] = "both"
    vocal_model: str | None = None
    background_model: str | None = None
    force: bool = False
    allow_cpu: bool = False


def prepare_job(slug: str, tool: str, label: str, action, **options):
    def process(project_slug, **kwargs):
        # Clear counters from the previous operation before the current worker reports progress.
        with workflow._lock(project_slug):
            prepare_history.capture(project_slug, label)
        state = load_state(project_slug)
        state["progress"] = {"done": 0, "total": 0, "label": label}
        save_state(project_slug, state)
        result = action(project_slug, **kwargs)
        with workflow._lock(project_slug):
            prepare_history.capture(project_slug, label.replace("Starting", "Generate").rstrip("…"))
        return result

    return {"job_id": run_job(slug, tool, process, slug, **options)}


@app.post("/api/projects/{slug}/stages/separation/run")
def start_separation(slug: str, body: Separate | None = None):
    root = require_project(slug)
    options = (body or Separate()).model_dump()
    with workflow._lock(slug):
        dependencies = stem_dependencies(root, load_project(slug))
        for role, reason in dependencies.items():
            if options["target"] in ("both", role) and (root / f"work/separation/{role}.wav").is_file():
                raise ProjectError("STEM_IN_USE", reason)
        return prepare_job(slug, "stage.separation", "Starting separation…", separation.run, **options)


@app.post("/api/projects/{slug}/stages/transcribe_review/run")
def start_transcription(slug: str):
    with workflow._lock(slug):
        return prepare_job(slug, "stage.transcribe_review", "Starting transcription…", segment.transcribe_review)


def review_path(root: Path, project: dict):
    return root / (f"{workflow.REVIEW}/scene_001.json" if workflow.managed(project) else workflow.FINAL)


def delivery_exists(root: Path):
    saved = read_json(root / workflow.SCRIPT, default={})
    return (any(str(line.get("target_text") or "").strip() for line in saved.get("lines", []))
            or any((root / "takes").glob("L*.json"))
            or (root / workflow.APPROVAL).is_file()
            or (root / "work/speakers/human-mapping.json").is_file()
            or (root / workflow.REVIEW / "assignments.json").is_file())


def stem_dependencies(root: Path, project: dict, source=None):
    if source is None:
        source = read_json(root / "work/asr/input.json", default={}) or {}
    reasons = {}
    transcript = (root / "work/asr/transcript.json").is_file() or review_path(root, project).is_file()
    if transcript and source.get("audio_source") != "original":
        reasons["vocals"] = "The current transcript depends on these vocals or has no recorded audio source. Remove its review before changing the vocals."
    elif transcript and source.get("processing") == "windows":
        canonical = read_json(root / "work/asr/transcript.json", default={}) or {}
        plan = canonical.get("window_plan")
        if isinstance(plan, str):
            # Resolve only inside this project's window cache, including when a project has moved.
            cache_key = Path(plan).parent.name
            if len(cache_key) == 64 and all(char in "0123456789abcdef" for char in cache_key):
                cached = read_json(root / "work/asr/windows" / cache_key / "plan.json", default={}) or {}
                activity_source = cached.get("activity_source")
                if isinstance(activity_source, str) and Path(activity_source).name == "vocals.wav":
                    reasons["vocals"] = "The current transcript used these vocals to plan its processing windows. Remove its review before changing them."
    if project.get("background", "keep") == "keep" and delivery_exists(root):
        reasons["background"] = "This project keeps the background in its delivery, and delivery data already exists."
    return reasons


TRANSCRIPT_ARTIFACTS = ("work/asr", f"{workflow.REVIEW}/scene_001.json", workflow.FINAL, workflow.SCRIPT)


def archive(root: Path, paths):
    dest = root / "work/prepare-archive" / uuid.uuid4().hex
    moved = []
    try:
        for relative in paths:
            source = root / relative
            if source.exists():
                target = dest / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                source.replace(target)
                moved.append((source, target))
    except OSError:
        for source, target in reversed(moved):
            target.replace(source)
        raise
    return dest if moved else None


class Retranscription(TranscriptionSettings):
    expected_revision: int | None = None


def rerun_transcription(slug: str, options: Retranscription | None = None):
    root = require_project(slug)
    with workflow._lock(slug):
        recover(root)
        if delivery_exists(root):
            raise ProjectError("TRANSCRIPT_IN_USE", "Casting, translation or generated takes use these dialogue IDs. Keep this transcript or use a new project.")
        patch = options.model_dump(exclude_none=True, exclude={"expected_revision"}) if options else {}
        project = load_project(slug) if patch else {}
        if patch:
            if options.expected_revision != project["revision"]:
                raise ProjectError("REVISION_CONFLICT", "Project settings changed. Reopen transcription settings and try again.")
            validate_asr_settings(project, patch)
        stored = archive(root, TRANSCRIPT_ARTIFACTS)
    applied = False
    try:
        if patch:
            save_project(slug, {**project, **patch}, expected_revision=project["revision"])
            applied = True
        return segment.transcribe_review(slug, force=True)
    except Exception:
        with workflow._lock(slug):
            if stored:
                archive(root, TRANSCRIPT_ARTIFACTS)
                for relative in TRANSCRIPT_ARTIFACTS:
                    previous = stored / relative
                    if previous.exists():
                        previous.replace(root / relative)
            if applied:
                current = load_project(slug)
                revision = current["revision"]
                for key in patch:
                    if key in project:
                        current[key] = project[key]
                    else:
                        current.pop(key, None)
                save_project(slug, current, expected_revision=revision)
        raise


@app.post("/api/projects/{slug}/prepare/retranscribe")
def start_retranscription(slug: str, body: Retranscription | None = None):
    with workflow._lock(slug):
        return prepare_job(slug, "stage.transcribe_review", "Starting transcription…", rerun_transcription, options=body)


@app.post("/api/projects/{slug}/prepare/remove-transcript")
def remove_transcript(slug: str):
    root = require_project(slug)
    with workflow._lock(slug):
        idle(slug)
        recover(root)
        if delivery_exists(root):
            raise ProjectError("TRANSCRIPT_IN_USE", "Casting, translation or generated takes use these dialogue IDs. Keep this transcript or use a new project.")
        prepare_history.capture(slug, "Existing transcript")
        stored = archive(root, TRANSCRIPT_ARTIFACTS)
        set_stage(slug, "imported", "idle", label="Transcript archived")
        prepare_history.capture(slug, "Delete transcript")
        return {"archive": stored}


@app.post("/api/projects/{slug}/prepare/remove-stem/{role}")
def remove_stem(slug: str, role: Literal["vocals", "background"]):
    root = require_project(slug)
    with workflow._lock(slug):
        idle(slug)
        reason = stem_dependencies(root, load_project(slug)).get(role)
        if reason:
            raise ProjectError("STEM_IN_USE", reason)
        prepare_history.capture(slug, "Existing generated audio")
        stored = archive(root, [f"work/separation/{role}.wav", "work/separation/.cache_key"])
        prepare_history.capture(slug, f"Delete {role}")
        return {"archive": stored}


class Correction(BaseModel):
    text: str = Field(min_length=1, max_length=16000)
    expected_text: str


@app.put("/api/projects/{slug}/prepare/transcript/{line_id}")
def correct(slug: str, line_id: str, body: Correction):
    root = require_project(slug)
    idle(slug)
    with workflow._lock(slug):
        recover(root)
        project = load_project(slug)
        path = review_path(root, project)
        doc = read_json(path, default={})
        line = next((row for row in doc.get("lines", []) if row.get("line_id") == line_id), None)
        if line is None:
            raise HTTPException(404, "Dialogue segment no longer exists.")
        if line.get("source_text") != body.expected_text:
            raise ProjectError("REVISION_CONFLICT", "This transcript line changed. Refresh it before saving.")
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "Enter the corrected dialogue text.")
        if not workflow.managed(project) and delivery_exists(root):
            raise ProjectError("TRANSCRIPT_IN_USE", "The legacy transcript has delivery data. Preserve that delivery in its original project.")
        line["source_text"] = text
        prepare_history.capture(slug, "Existing transcript")
        batch = WriteBatch(root)
        batch.write(path, doc)
        batch.commit("prepare-correction-" + uuid.uuid4().hex, None)
        prepare_history.capture(slug, "Correct transcript")
        return {"line": line, "delivery_needs_review": delivery_exists(root)}


class HistoryCheckout(BaseModel):
    version: str
    expected_version: str | None = None


@app.post("/api/projects/{slug}/prepare/history/checkout")
def checkout_history(slug: str, body: HistoryCheckout):
    with workflow._lock(slug):
        idle(slug)
        root = require_project(slug)
        if delivery_exists(root) and prepare_history.active(root) != body.version:
            current = prepare_history.version(root, prepare_history.active(root))
            target = prepare_history.version(root, body.version)
            files = set(prepare_history.PREPARE_FILES) - {workflow.SCRIPT, workflow.FINAL}
            if (any(current["files"][name] != target["files"][name] for name in files)
                    or any(current["settings"].get(name) != target["settings"].get(name)
                           for name in prepare_history.PREPARE_SETTINGS)):
                raise ProjectError("PREPARE_HISTORY_IN_USE", "Casting or delivery data depends on this source transcript and audio.")
        return prepare_history.checkout(slug, body.version, body.expected_version)


from . import production_api
production_api.register(app, idle=idle, run_job=run_job, range_response=_range_response)

from . import system_api
system_api.register(app, idle=idle, publish=publish, control_job=control_job, save_model_storage=save_model_storage)

from . import voice_studio_api
voice_studio_api.register(app, publish=publish, control_job=control_job, range_response=_range_response)

from . import transcription_studio
transcription_studio.register(app)
