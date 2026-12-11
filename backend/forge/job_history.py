"""Durable, append-only job log.

The live job table is an in-process dict, so a restart erased every finished job
and the UI showed an empty history (audit B-05). Finished jobs are now appended
to ``<data>/jobs.jsonl`` and reloaded at start-up. Running entries are *not*
trusted after a restart: they are marked ``interrupted`` and the project's own
``state.json`` stays authoritative for recovery.

The log is a convenience index, never a source of truth. Writes are atomic-ish
(one line per record under a lock, flushed), reads tolerate a truncated tail.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from .manifest import iso_now
from .paths import projects_root

_LOCK = threading.Lock()
MAX_BYTES = 4 * 1024 * 1024
KEEP_LINES = 2000


def path() -> Path:
    return projects_root().parent / "jobs.jsonl"


def _lines() -> list[dict]:
    try:
        text = path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue  # a torn final line must not break the whole history
        if isinstance(value, dict) and value.get("job_id"):
            rows.append(value)
    return rows


def _compact(rows: list[dict]) -> None:
    latest: dict[str, dict] = {}
    for row in rows:
        latest[row["job_id"]] = row
    kept = list(latest.values())[-KEEP_LINES:]
    target = path()
    temp = target.with_suffix(".jsonl.tmp")
    temp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept),
                    encoding="utf-8")
    temp.replace(target)


def record(job: dict) -> None:
    """Append the current shape of a job. Never raises into a job thread."""
    row = dict(job)
    row.setdefault("recorded_at", iso_now())
    with _LOCK:
        try:
            target = path()
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and target.stat().st_size > MAX_BYTES:
                _compact(_lines())
            with target.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                handle.flush()
        except OSError:
            pass


def recent(limit: int = 200) -> list[dict]:
    """Latest record per job id, newest last."""
    latest: dict[str, dict] = {}
    for row in _lines():
        latest[row["job_id"]] = row
    rows = sorted(latest.values(), key=lambda row: (row.get("started_at") or "", row["job_id"]))
    return rows[-limit:]


def reconcile_interrupted() -> list[str]:
    """A record still marked running belongs to a dead process: say so once."""
    changed = []
    for row in recent(limit=1000):
        if row.get("status") == "running":
            row.update(status="interrupted", finished_at=iso_now(),
                       error={"code": "INTERRUPTED",
                              "reason": "The service stopped before this job reported a result."})
            record(row)
            changed.append(row["job_id"])
    return changed


def snapshot(limit: int = 200) -> dict:
    rows = recent(limit=limit)
    return {"jobs": rows, "total": len(rows), "path": str(path())}
