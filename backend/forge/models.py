"""Model registry: loads configs/default.toml, probes availability (read-only)."""
from __future__ import annotations
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .paths import load_config

def registry() -> list[dict]:
    cfg = load_config()
    return list(cfg.get("models") or [])

def get(model_id: str) -> dict | None:
    for m in registry():
        if m.get("id") == model_id:
            return m
    return None

def paths_cfg() -> dict:
    return (load_config().get("paths") or {})

def defaults() -> dict:
    return (load_config().get("defaults") or {})

def timing_cfg(mode: str) -> dict:
    cfg = load_config()
    base = (cfg.get("timing") or {}).get(mode) or {}
    # resolve one level of inheritance: base="smart_hybrid"
    if "base" in base:
        parent = (cfg.get("timing") or {}).get(base["base"]) or {}
        merged = dict(parent)
        merged.update({k: v for k, v in base.items() if k != "base"})
        return merged
    return base

def probe_model(m: dict) -> dict:
    """Return availability verdicts without loading any model."""
    out = dict(m)
    path = m.get("path")
    py = m.get("python")
    exe = py or m.get("command") or m.get("id")
    ok_path = Path(path).exists() if path else True
    ok_py = Path(py).is_file() if py else (shutil.which(exe) is not None if exe else True)
    out["path_exists"] = ok_path
    out["runtime_exists"] = ok_py
    out["available"] = bool(ok_path and ok_py)
    if m.get("status") == "candidate":
        out["status"] = "candidate"          # discovered, not generation-tested
    elif m.get("status") == "verified":
        out["status"] = "verified"           # DubForge ran real inference and verified output
    elif out["available"]:
        out["status"] = "loadable"           # presence checked; NOT inference-tested here
    else:
        out["status"] = "not_available"
    return out

def probe_all() -> list[dict]:
    return [probe_model(m) for m in registry()]

def nvidia_smi_free_mb() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                            capture_output=True, text=True, timeout=10)
        return int(out.stdout.strip().splitlines()[0])
    except Exception:
        return None

def gpu_info() -> dict:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
                              "--format=csv,noheader"], capture_output=True, text=True, timeout=10)
        name, total, free, driver = [x.strip() for x in out.stdout.strip().splitlines()[0].split(",")]
        return {"name": name, "memory_total_mb": int(total.split()[0]),
                "memory_free_mb": int(free.split()[0]), "driver": driver}
    except Exception as e:
        return {"error": str(e)}

def rubberband_available() -> bool:
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=15)
        return "rubberband" in out.stdout
    except Exception:
        return False
