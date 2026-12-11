"""Project model: create/open/save with CAS revision counter (no silent overwrites)."""
from __future__ import annotations
import contextlib
import json
import os
import time
from pathlib import Path
from typing import Any

from .atomicio import atomic_write_json, read_json, FileLocked
from .errors import ProjectError
from .hashing import sha256_file
from .manifest import iso_now
from .paths import project_dir, slugify, require_project

SCHEMA_VERSION = "1.0"

def _defaults() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "revision": 1,
        "languages": {"source": "zh", "target": "hi"},
        "speaker_mode": "single",
        "content_profile": "movie_recap",
        "sync_mode": "smart_hybrid",
        "asr_engine": "sensevoice",
        "tts_engine": "voxcpm2",
        "background": "keep",
        "render": {"video_codec": "libx264", "crf": 18, "preset": "medium",
                   "audio_codec": "aac", "audio_bitrate": "192k", "audio_rate": 48000},
        "settings": {"budget_tolerance": 0.12, "stretch_max": 1.30, "stretch_hard": 1.40,
                     "underrun_fill": True, "underrun_floor": 0.85,
                     "video_permit_floor": 0.70, "video_preferred_floor": 0.80,
                     "gap_borrow_s": 0.25, "gap_guard_s": 0.05,
                     "allow_hard_stretch": False},
        "voice": None,
        "created_at": iso_now(),
    }

def create_project(name: str, video: Path, **overrides: Any) -> dict:
    video = Path(video)
    if not video.is_file():
        raise ProjectError("MEDIA_NOT_FOUND", f"video not found: {video}",
                           "Check the path (quotes around paths with spaces).", retryable=False)
    slug = slugify(name)
    d = project_dir(slug)
    if d.exists() and (d / "project.json").is_file():
        # never clobber; append suffix
        n = 2
        while (project_dir(f"{slug}-{n}") / "project.json").is_file():
            n += 1
        slug = f"{slug}-{n}"
        d = project_dir(slug)
    for sub in ("work/audio", "work/asr", "work/segments", "work/script/revisions",
                "work/separation", "work/jobs", "work/locks", "takes/audio", "exports", "logs", "voices"):
        (d / sub).mkdir(parents=True, exist_ok=True)

    proj = _defaults()
    proj.update({
        "slug": slug,
        "name": name,
        "source": {"video_path": str(video.resolve()),
                   "sha256": sha256_file(video),
                   "size_bytes": video.stat().st_size},
    })
    for k, v in overrides.items():
        if v is not None:
            if k in ("languages", "render", "settings") and isinstance(v, dict):
                proj.setdefault(k, {}).update(v)
            else:
                proj[k] = v
    atomic_write_json(d / "project.json", proj)
    atomic_write_json(d / "state.json", _fresh_state())
    (d / "artifacts.jsonl").touch(exist_ok=True)
    return proj

def _fresh_state() -> dict:
    return {"schema_version": SCHEMA_VERSION, "revision": 1,
            "stage": "created", "status": "idle",
            "progress": {"done": 0, "total": 0, "label": "Created"},
            "current_line": None,
            "job": {"id": None, "tool": None, "pid": None,
                    "started_at": None, "heartbeat_at": None, "lease_expires": None},
            "errors": [], "approvals": [], "updated_at": iso_now()}

def load_project(slug: str) -> dict:
    d = require_project(slug)
    return read_json(d / "project.json") or {}

def save_project(slug: str, proj: dict, expected_revision: int | None = None) -> dict:
    d = require_project(slug)
    cur = read_json(d / "project.json") or {}
    if expected_revision is not None and cur.get("revision") != expected_revision:
        raise ProjectError("REVISION_CONFLICT",
                           f"project revision moved ({cur.get('revision')} != {expected_revision}) — "
                           "another controller (UI or agent) saved in between.",
                           "Re-read the project (`forge projects open`), merge your change, save again.",
                           retryable=False)
    proj = dict(proj)
    proj["revision"] = int(cur.get("revision", 1)) + 1
    atomic_write_json(d / "project.json", proj)
    return proj

def load_state(slug: str) -> dict:
    d = require_project(slug)
    st = read_json(d / "state.json", default=None)
    if st is None:
        st = _fresh_state()
        atomic_write_json(d / "state.json", st)
    return st

def save_state(slug: str, state: dict) -> dict:
    d = require_project(slug)
    state = dict(state)
    state["revision"] = int(state.get("revision", 0)) + 1
    state["updated_at"] = iso_now()
    atomic_write_json(d / "state.json", state)
    return state

def mutate_state(slug: str, **changes: Any) -> dict:
    st = load_state(slug)
    st.update(changes)
    return save_state(slug, st)

def set_stage(slug: str, stage: str, status: str = "running",
              done: int | None = None, total: int | None = None, label: str | None = None,
              current_line: str | None = None) -> dict:
    st = load_state(slug)
    st["stage"] = stage
    st["status"] = status
    if stage == "tts" and (current_line is not None or done is not None or status != "running"):
        st["current_line"] = current_line
    prog = dict(st.get("progress") or {})
    if done is not None:
        prog["done"] = done
    if total is not None:
        prog["total"] = total
    if label is not None:
        prog["label"] = label
    st["progress"] = prog
    st["job"] = dict(st.get("job") or {})
    st["job"]["heartbeat_at"] = iso_now()
    saved = save_state(slug, st)
    if status == "running":
        from . import events
        events.publish({"type": "job.progress", "stage": stage, **prog}, slug=slug)
    return saved

def push_error(slug: str, code: str, message: str, line_id: str | None = None) -> dict:
    st = load_state(slug)
    errs = list(st.get("errors") or [])
    errs.append({"code": code, "message": message, "line_id": line_id, "at": iso_now()})
    st["errors"] = errs[-50:]
    return save_state(slug, st)

def push_job_error(slug: str, code: str, message: str, line_id: str | None = None,
                   *, stage: str | None = None, engine: str | None = None,
                   job_id: str | None = None, retryable: bool = False,
                   next_action: str | None = None) -> dict:
    """Terminal-job failure record for the UI/API.

    Never carries secrets: callers pass already-safe short strings. Keeps the
    classic {code,message,line_id,at} shape and adds stage/engine/job context.
    """
    st = load_state(slug)
    errs = list(st.get("errors") or [])
    entry = {"code": code, "message": (message or "")[:400], "line_id": line_id,
             "at": iso_now(), "stage": stage, "engine": engine, "job_id": job_id,
             "retryable": bool(retryable), "next_action": next_action}
    errs.append({k: v for k, v in entry.items() if v is not None})
    st["errors"] = errs[-50:]
    return save_state(slug, st)

@contextlib.contextmanager
def gpu_lock(slug: str, tool: str, lease_s: int = 3600):
    """Cross-process GPU lock with token-verified stale-PID detection.

    Only one GPU job at a time. A lock is released automatically when its recorded
    process is verifiably dead (creation-time token), so a reused PID can never
    wedge the lock; an unverifiable lock blocks with an actionable code instead
    of being deleted blindly.
    """
    from . import job_control
    d = require_project(slug)
    lock = d / "work" / "locks" / "gpu.lock"
    if lock.exists():
        try:
            info = read_json(lock, default={}) or {}
            if job_control.liveness(int(info.get("pid", 0) or 0), info.get("token")) == "alive":
                raise ProjectError("GPU_BUSY",
                                   f"another GPU job holds the lock (tool={info.get('tool')}, pid={info.get('pid')})",
                                   "Wait for it, or `forge state cancel` if it is yours and stuck.",
                                   retryable=True)
            if job_control.liveness(int(info.get("pid", 0) or 0), info.get("token")) == "unverified":
                raise ProjectError("GPU_LOCK_UNVERIFIED",
                                   "a GPU lock exists but its owner cannot be verified (process exists yet is unreadable)",
                                   "Wait a minute; if it persists, inspect the process or remove the lock file manually.",
                                   retryable=True)
            lock.unlink(missing_ok=True)  # verifiably dead — stale
        except ProjectError:
            raise
        except Exception:
            lock.unlink(missing_ok=True)
    atomic_write_json(lock, {"tool": tool, "pid": os.getpid(),
                             "token": job_control.identity(os.getpid()),
                             "started_at": iso_now(), "lease_expires": iso_now()})
    try:
        yield
    finally:
        try:
            info = read_json(lock, default={}) or {}
            if int(info.get("pid", 0) or 0) == os.getpid() and info.get("token") == job_control.identity(os.getpid()):
                lock.unlink(missing_ok=True)
        except OSError:
            pass

def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # The signal-zero probe is POSIX only. Windows os.kill can terminate the
        # process, and a health check must never signal a runtime owner.
        from .job_control import _process_gone
        return not _process_gone(pid)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False

def list_projects(root: Path | None = None) -> list[dict]:
    from .paths import projects_root
    root = root or projects_root()
    out = []
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        pj = d / "project.json"
        if not pj.is_file():
            continue
        try:
            p = read_json(pj, default={}) or {}
            st = read_json(d / "state.json", default={}) or {}
            out.append({"slug": p.get("slug"), "name": p.get("name"),
                        "target_lang": (p.get("languages") or {}).get("target"),
                        "sync_mode": p.get("sync_mode"), "stage": st.get("stage"),
                        "status": st.get("status"),
                        "video_path": (p.get("source") or {}).get("video_path")})
        except Exception:
            continue
    return out
