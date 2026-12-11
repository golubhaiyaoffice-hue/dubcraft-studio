"""Durable standalone sessions and jobs, separate from the dubbing project tree."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import time
import uuid

from .. import job_control
from ..atomicio import atomic_write_json, read_json
from ..manifest import iso_now
from ..paths import projects_root
from ..project import ProjectError

KINDS = ("voice", "transcription")
UUID = re.compile(r"[a-f0-9]{32}")


def root():
    return projects_root() / ".studio"


def session(kind, key):
    if kind not in KINDS or not UUID.fullmatch(key):
        raise FileNotFoundError("Studio session not found.")
    folder = root() / kind / key
    if not (folder / "session.json").is_file():
        raise FileNotFoundError("Studio session not found.")
    return folder


def create(kind, name, settings=None, *, folder=None, **fields):
    if kind not in KINDS:
        raise FileNotFoundError("Studio workspace not found.")
    folder = folder or root() / kind / uuid.uuid4().hex
    data = {
        "id": folder.name, "kind": kind, "name": name.strip() or "Untitled session",
        "created_at": iso_now(), "updated_at": iso_now(), "revision": 1,
        "settings": settings or {}, **fields,
    }
    atomic_write_json(folder / "session.json", data)
    return data


@contextmanager
def edit_lock(folder):
    """OS lock releases on process exit, including a crash during a write."""
    with (folder / ".edit.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ProjectError("STUDIO_BUSY", "Another save is in progress. Retry shortly.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def read(folder):
    return read_json(folder / "session.json")


def save(folder, revision, **updates):
    current = read(folder)
    if current["revision"] != revision:
        raise ProjectError("REVISION_CONFLICT", "This session changed. Reopen it before saving.")
    current.update(**updates, revision=revision + 1, updated_at=iso_now())
    atomic_write_json(folder / "session.json", current)
    return current


def live(owner):
    return bool(owner and job_control.liveness(owner.get("pid"), owner.get("token")) != "dead")


def snapshot(path):
    data = read_json(path, {})
    if data.get("status") == "running" and not any(live(data.get(key)) for key in ("owner", "worker")):
        data = {**data, "status": "interrupted", "label": "Interrupted. Retry to create a new attempt."}
    return data


def order(item):
    return (item.get("started_at", ""), item.get("sequence", 0))


def attempts(folder):
    return sorted((snapshot(p) for p in (folder / "runs").glob("*/job.json")),
                  key=order, reverse=True)


def recent_jobs(base=None):
    base = base or root()
    return sorted((snapshot(p) for p in base.glob("*/*/runs/*/job.json")),
                  key=order)


class Attempt:
    def __init__(self, folder, data, *, tool=None):
        self.folder = folder / "runs" / uuid.uuid4().hex
        self.path = self.folder / "job.json"
        self.control = self.folder / "control.json"
        self.data = {
            "job_id": self.folder.name, "session_id": data["id"],
            "workspace": data["kind"], "tool": tool or "studio." + data["kind"],
            "name": data["name"], "status": "running", "started_at": iso_now(), "sequence": time.time_ns(),
            "owner": {"pid": os.getpid(), "token": job_control.identity(os.getpid())},
        }
        self.update("Starting")

    def update(self, label, done=None, total=None, **fields):
        self.data.update(label=label, **fields)
        if done is not None:
            self.data["done"] = done
        if total is not None:
            self.data["total"] = total
        atomic_write_json(self.path, self.data)

    def worker(self, pid):
        if pid:
            self.update(self.data["label"], worker={"pid": pid, "token": job_control.identity(pid)})

    def cancelled(self):
        return self.control.is_file()

    def check_cancel(self):
        if self.cancelled():
            raise ProjectError("CANCELLED", "Cancelled. Earlier results are available.")
