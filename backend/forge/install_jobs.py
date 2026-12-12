"""Background install jobs with queueing, pause/resume, cancel and retry.

Jobs are UI-facing progress records; the installation ledger written by
``installer`` remains the authority for what is installed. A job never survives
a service restart as "running": unfinished jobs reload as ``interrupted`` and
must be retried, which is safe because downloads resume from staging.
"""
from __future__ import annotations

import copy
import queue
import threading
import time
import uuid
from pathlib import Path

from . import events, installer, model_registry
from .manifest import iso_now
from .paths import projects_root

MAX_JOBS = 50
_LOG_LINES = 300
_LOCK = threading.RLock()
_JOBS: dict[str, dict] = {}
_QUEUE: queue.Queue = queue.Queue()
_WORKER: threading.Thread | None = None
_LOADED = False


class JobError(Exception):
    def __init__(self, code: str, reason: str, http_status: int = 400):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.http_status = http_status

    def as_dict(self) -> dict:
        return {"code": self.code, "reason": self.reason}


def _store_path() -> Path:
    return projects_root().parent / "model-install-jobs.json"


def _load() -> None:
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    from .atomicio import read_json
    saved = read_json(_store_path(), default={}) or {}
    rows = saved.get("jobs") if isinstance(saved, dict) else None
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or not row.get("id"):
            continue
        if row.get("status") in ("queued", "running", "cancelling"):
            row["status"] = "interrupted"
            row["stage"] = "interrupted"
            row["message"] = "The service stopped while this job was running. Retry to resume."
        _JOBS[row["id"]] = row


def _save() -> None:
    from .atomicio import atomic_write_json
    with _LOCK:
        rows = sorted(_JOBS.values(), key=lambda job: job.get("created_at") or "")[-MAX_JOBS:]
    try:
        atomic_write_json(_store_path(), {"schema": 1, "jobs": rows})
    except OSError:
        pass


def _public(job: dict) -> dict:
    return copy.deepcopy(job)


def _append_log(job: dict, line: str) -> None:
    text = str(line)[-500:]
    job.setdefault("log", []).append(text)
    del job["log"][:-_LOG_LINES]
    job["log_tail"] = job["log"][-1]


def _progress(job_id: str, event: dict) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        now = time.monotonic()
        stage = event.get("stage")
        if stage:
            job["stage"] = stage
            if job.get("status") not in ("cancelling", "cancelled", "paused"):
                job["status"] = "running"
        if event.get("detail"):
            job["message"] = str(event["detail"])
        if event.get("file"):
            job["file"] = event["file"]
        if event.get("file_index"):
            job["file_index"] = event["file_index"]
            job["file_count"] = event.get("file_count")
        total = int(event.get("total") or job.get("total_bytes") or 0)
        done = int(event.get("bytes") or job.get("bytes") or 0)
        job["total_bytes"] = total or None
        job["bytes"] = done
        if total:
            job["percent"] = round(min(100.0, done * 100.0 / total), 1)
        previous = job.get("_speed_at")
        previous_bytes = job.get("_speed_bytes")
        if stage == "download" and previous is not None and now > previous and done >= (previous_bytes or 0):
            instant = (done - (previous_bytes or 0)) / (now - previous)
            speed = job.get("speed_bps")
            job["speed_bps"] = round(instant if speed is None else speed * 0.7 + instant * 0.3)
            if job["speed_bps"]:
                job["eta_s"] = int(max(0, total - done) / job["speed_bps"]) if total > done else 0
        job["_speed_at"] = now
        job["_speed_bytes"] = done
        job["updated_at"] = iso_now()


def _make_job(kind: str, model_id: str, *, license_accepted: bool, source: str | None) -> dict:
    entry = model_registry.manifest_entry(model_id)
    if not entry:
        raise JobError("MODEL_UNKNOWN", f"Unknown model {model_id!r}", 404)
    total = int(entry.get("download_bytes") or 0)
    return {
        "id": f"install-{uuid.uuid4().hex[:10]}", "kind": kind, "model": model_id,
        "display": entry.get("display") or model_id, "status": "queued", "stage": "queued",
        "message": "Waiting for an install slot…", "percent": 0.0, "bytes": 0,
        "total_bytes": total or None, "speed_bps": None, "eta_s": None,
        "created_at": iso_now(), "updated_at": iso_now(),
        "license_accepted": bool(license_accepted), "source": source,
        "result": None, "error": None, "log": [],
    }


def _ensure_worker() -> None:
    global _WORKER
    with _LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            return
        _WORKER = threading.Thread(target=_work, name="model-installer", daemon=True)
        _WORKER.start()


def _work() -> None:
    while True:
        job_id = _QUEUE.get()
        try:
            _run(job_id)
        except Exception:
            pass
        finally:
            _QUEUE.task_done()


def _run(job_id: str) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job or job.get("status") not in ("queued", "retrying"):
            return
        if job.get("cancel_requested"):
            job.update(status="cancelled", stage="cancelled", message="Cancelled.", updated_at=iso_now())
            _save()
            return
        job.update(status="running", stage="resolving", message="Resolving the model…",
                   started_at=iso_now(), updated_at=iso_now(), pause_requested=False)
        model_id = job["model"]
        kind = job.get("kind") or "install"
        license_accepted = bool(job.get("license_accepted"))
        source = job.get("source")
        display = job.get("display")
    entry = model_registry.manifest_entry(model_id)
    if not entry:
        _fail(job_id, {"code": "MODEL_UNKNOWN", "reason": "The model left the install manifest."}, False)
        return

    def should_cancel() -> bool:
        with _LOCK:
            return bool((_JOBS.get(job_id) or {}).get("cancel_requested"))

    def should_pause() -> bool:
        with _LOCK:
            return bool((_JOBS.get(job_id) or {}).get("pause_requested"))

    def log(line: str) -> None:
        with _LOCK:
            job = _JOBS.get(job_id)
            if job is not None:
                _append_log(job, line)

    try:
        if kind == "import":
            result = installer.import_existing(entry, str(source), license_accepted=license_accepted,
                                               progress=lambda event: _progress(job_id, event))
        else:
            result = installer.install(entry, license_accepted=license_accepted,
                                       progress=lambda event: _progress(job_id, event),
                                       should_cancel=should_cancel, should_pause=should_pause,
                                       log=log)
    except installer.Paused:
        with _LOCK:
            job = _JOBS.get(job_id) or {}
            job.update(status="paused", stage="paused",
                       message="Paused. Downloaded bytes are kept; resume continues from them.",
                       updated_at=iso_now(), pause_requested=False)
            _save()
        return
    except installer.Cancelled:
        with _LOCK:
            job = _JOBS.get(job_id) or {}
            job.update(status="cancelled", stage="cancelled", message="Cancelled.", updated_at=iso_now())
            _save()
        return
    except installer.InstallError as exc:
        _fail(job_id, exc.as_dict(), exc.retryable)
        return
    except Exception as exc:
        _fail(job_id, {"code": "MODEL_INSTALL_FAILED", "reason": str(exc),
                       "next_action": "Check the install log and retry."}, True)
        return
    with _LOCK:
        job = _JOBS.get(job_id) or {}
        job.update(status="completed", stage="ready",
                   message=("Installed. Run a model test before first use."
                            if result.get("status") != "runtime-required"
                            else "Files installed; the provider runtime is still required."),
                   percent=100.0, result=result, updated_at=iso_now(),
                   finished_at=iso_now(), speed_bps=None, eta_s=0)
        _save()
    try:
        events.publish({"kind": "models.changed", "model": model_id, "status": result.get("status"),
                        "display": display}, slug="*")
    except Exception:
        pass


def _fail(job_id: str, error: dict, retryable: bool) -> None:
    with _LOCK:
        job = _JOBS.get(job_id) or {}
        job.update(status="failed", stage="failed", message=error.get("reason") or "Install failed.",
                   error={**error, "retryable": bool(retryable)}, updated_at=iso_now(),
                   finished_at=iso_now(), speed_bps=None)
        _save()
    job = _JOBS.get(job_id)
    if job:
        try:
            events.publish({"kind": "models.changed", "model": job.get("model"), "status": "failed"}, slug="*")
        except Exception:
            pass


def start(model_id: str, *, license_accepted: bool = False, force: bool = False) -> dict:
    _load()
    entry = model_registry.manifest_entry(model_id)
    if not entry:
        raise JobError("MODEL_UNKNOWN", f"Unknown model {model_id!r}", 404)
    if entry.get("status") != "installable":
        raise JobError("MODEL_NOT_INSTALLABLE",
                       f"{entry.get('display') or model_id} is {entry.get('status')} and cannot be installed.",
                       409)
    from . import install_state
    state = install_state.state(entry)
    if state.get("status") == "ready" and not force:
        raise JobError("MODEL_ALREADY_INSTALLED", f"{model_id} is already installed and tested.", 409)
    with _LOCK:
        for job in _JOBS.values():
            if job.get("model") == model_id and job.get("kind") == "install" \
                    and job.get("status") in ("queued", "running", "paused", "cancelling"):
                raise JobError("MODEL_INSTALL_RUNNING", f"An install job for {model_id} is already active.", 409)
        job = _make_job("install", model_id, license_accepted=license_accepted, source=None)
        _JOBS[job["id"]] = job
    _ensure_worker()
    _QUEUE.put(job["id"])
    return _public(job)


def import_folder(model_id: str, source: str, *, license_accepted: bool = False) -> dict:
    _load()
    entry = model_registry.manifest_entry(model_id)
    if not entry:
        raise JobError("MODEL_UNKNOWN", f"Unknown model {model_id!r}", 404)
    with _LOCK:
        for job in _JOBS.values():
            if job.get("model") == model_id and job.get("status") in ("queued", "running", "paused"):
                raise JobError("MODEL_INSTALL_RUNNING", f"Another job for {model_id} is active.", 409)
        job = _make_job("import", model_id, license_accepted=license_accepted, source=source)
        _JOBS[job["id"]] = job
    _ensure_worker()
    _QUEUE.put(job["id"])
    return _public(job)


def _job_or_404(job_id: str) -> dict:
    _load()
    job = _JOBS.get(job_id)
    if not job:
        raise JobError("INSTALL_JOB_UNKNOWN", f"No install job {job_id!r}.", 404)
    return job


def job(job_id: str) -> dict:
    return _public(_job_or_404(job_id))


def jobs() -> list[dict]:
    _load()
    with _LOCK:
        rows = [_public(job) for job in _JOBS.values()]
    rows.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return rows


def pause(job_id: str) -> dict:
    with _LOCK:
        job = _job_or_404(job_id)
        if job.get("status") == "queued":
            job.update(status="paused", stage="paused", message="Paused before it started.",
                       pause_requested=False, updated_at=iso_now())
        elif job.get("status") == "running":
            job.update(pause_requested=True, message="Pausing after the current chunk…",
                       updated_at=iso_now())
        else:
            raise JobError("INSTALL_JOB_NOT_PAUSABLE", f"Job is {job.get('status')}.", 409)
        return _public(job)


def resume(job_id: str) -> dict:
    with _LOCK:
        job = _job_or_404(job_id)
        if job.get("status") != "paused":
            raise JobError("INSTALL_JOB_NOT_PAUSED", f"Job is {job.get('status')}.", 409)
        job.update(status="queued", stage="queued", message="Waiting for an install slot…",
                   pause_requested=False, updated_at=iso_now())
    _ensure_worker()
    _QUEUE.put(job_id)
    return _public(job)


def cancel(job_id: str) -> dict:
    with _LOCK:
        job = _job_or_404(job_id)
        status = job.get("status")
        if status in ("completed", "failed", "cancelled", "interrupted"):
            raise JobError("INSTALL_JOB_FINISHED", f"Job is already {status}.", 409)
        if status in ("queued", "paused"):
            job.update(status="cancelled", stage="cancelled", message="Cancelled.",
                       cancel_requested=False, updated_at=iso_now())
        else:
            job.update(cancel_requested=True, status="cancelling", stage="cancelling",
                       message="Cancelling…", updated_at=iso_now())
        return _public(job)


def retry(job_id: str) -> dict:
    with _LOCK:
        job = _job_or_404(job_id)
        if job.get("status") not in ("failed", "cancelled", "interrupted"):
            raise JobError("INSTALL_JOB_NOT_RETRYABLE", f"Job is {job.get('status')}.", 409)
        job.update(status="queued", stage="queued", message="Waiting for an install slot…",
                   error=None, cancel_requested=False, pause_requested=False,
                   percent=0.0, bytes=0, speed_bps=None, eta_s=None, updated_at=iso_now())
    _ensure_worker()
    _QUEUE.put(job_id)
    return _public(job)


def active() -> dict | None:
    _load()
    with _LOCK:
        for job in _JOBS.values():
            if job.get("status") in ("queued", "running", "paused", "cancelling"):
                return _public(job)
    return None
