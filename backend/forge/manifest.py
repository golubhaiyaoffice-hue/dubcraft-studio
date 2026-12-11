"""Artifact manifest (artifacts.jsonl): append-only provenance ledger."""
from __future__ import annotations
import json
import time
from pathlib import Path

from .atomicio import append_jsonl, read_json
from .hashing import sha256_file

def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())

def record(project_dir: Path, tool: str, path: Path, inputs: list[Path] | None = None,
           note: str | None = None) -> dict:
    p = Path(path)
    entry = {
        "tool": tool,
        "path": str(p),
        "sha256": sha256_file(p) if p.is_file() else None,
        "bytes": p.stat().st_size if p.is_file() else None,
        "inputs": [{"path": str(i), "sha256": sha256_file(i)} for i in (inputs or []) if Path(i).is_file()],
        "note": note,
        "at": iso_now(),
    }
    append_jsonl(Path(project_dir) / "artifacts.jsonl", entry)
    return entry

def verify(project_dir: Path) -> dict:
    """Check manifest vs disk. Returns {missing, mismatched, ok}."""
    manifest = Path(project_dir) / "artifacts.jsonl"
    missing, mismatched, ok = [], [], 0
    if not manifest.is_file():
        return {"missing": [], "mismatched": [], "ok": 0, "entries": 0}
    with manifest.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                mismatched.append({"entry": "UNPARSEABLE", "path": None})
                continue
            p = e.get("path")
            if not p:
                continue
            pp = Path(p)
            if not pp.is_file():
                missing.append(p)
                continue
            if e.get("sha256") and sha256_file(pp) != e["sha256"]:
                mismatched.append({"path": p, "expected": e["sha256"]})
            else:
                ok += 1
    return {"missing": missing, "mismatched": mismatched, "ok": ok}

def read_state(project_dir: Path) -> dict:
    return read_json(Path(project_dir) / "state.json", default={}) or {}

def write_state(project_dir: Path, state: dict) -> None:
    from .atomicio import atomic_write_json
    state = dict(state)
    state["heartbeat_at"] = iso_now()
    atomic_write_json(Path(project_dir) / "state.json", state)
