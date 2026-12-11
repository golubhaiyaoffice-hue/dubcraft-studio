"""Retained Fish Drama 3 server with machine-level single-GPU sharing.

Fish-Drama3 ships as `audiocpp_server.exe` (HTTP server, lazy model load). The
machine has exactly one GPU and one configured fish port, so at most one Fish
server may serve the machine at a time. Compatibility rules:

- a healthy server this process spawned is REUSED across batches (retention);
- a healthy server already bound to the port (e.g. started by the other DubForge
  server) is REUSED as a shared instance — it is never terminated from here;
- orphaned Fish servers (parent process gone, port still healthy) are REPORTED
  with PID, image, memory and parent liveness — never killed automatically;
- an occupied but unhealthy/unresponsive port is refused, not replaced;
- this process terminates only servers it spawned, and only on idle-retention
  expiry (or an explicit unload).

The server keeps the model resident for `idle_unload_ms` (effectively forever,
7 days in current config) so the owner controls the lifecycle explicitly:
Models dialog > Unload is the only unload path (besides process exit).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
import urllib.request

from pathlib import Path

from . import models
from .atomicio import read_json, atomic_write_json
from .manifest import iso_now
from .paths import package_root, projects_root
from .project import ProjectError

_lock = threading.Lock()
_proc = None
_owned_local = False
_last_used = None
_state = "unloaded"
_error = None
_vram_warning = None

_active_lock = threading.Lock()
_active = 0  # in-flight Fish inferences on this process (busy lease)

_port_owner_lock = threading.Lock()
_port_owner_cache = {"ts": 0.0, "port": None, "data": None}

DEFAULT_PORT = 8040
# Manual lifecycle: the Fish server stays resident until the user explicitly unloads it
# (Models dialog > Unload). The retention dropdown and its value are honored.
DEFAULT_RETENTION_S = 0
IDLE_UNLOAD_MS = 604800000  # 7 days — effectively never auto-unload; the model is kept resident until explicitly unloaded


def _cfg() -> dict:
    return models.paths_cfg()


def fish_paths() -> tuple[Path, Path]:
    cfg = _cfg()
    root = Path(cfg.get("fish_drama3_root", package_root() / "models/Fish-Drama3"))
    exe = Path(cfg.get("fish_drama3_exe", root / "runtime" / "audiocpp_server.exe"))
    model = Path(cfg.get(
        "fish_drama3_model",
        root / "models" / "drama-3-backbone-8bit-experts-Q2_K.gguf",
    ))
    return exe, model


def _soft_margin_mb() -> int:
    try:
        value = int(_cfg().get("vram_soft_margin_mb", 64))
    except Exception:
        value = 64
    return max(0, min(value, 64))


def _required_mb() -> int:
    """Profile-aware VRAM requirement (mirrors tools.tts_engines._fish_required_mb).

    Keep in sync: same ceilings, same measured-peak anchors. Production default
    (no env override) is unchanged at 14,000 MiB.
    """
    try:
        layers = int(os.environ.get("FORGE_FISH_CPU_EXPERT_LAYERS", "8"))
    except ValueError:
        layers = 8
    if layers <= 8:
        return 14000
    if layers <= 16:
        return 13000
    return 12000


def port() -> int:
    try:
        return int(os.environ.get("FORGE_FISH_PORT", str(DEFAULT_PORT)))
    except ValueError:
        return DEFAULT_PORT


def retention_setting() -> int:
    prefs = read_json(projects_root() / ".runtime" / "model-preferences.json", {}) or {}
    try:
        value = int(prefs.get("retention_seconds", DEFAULT_RETENTION_S))
    except (TypeError, ValueError):
        value = DEFAULT_RETENTION_S
    return value if value in (0, 1, 60, 180, 300, 600, 1800) else DEFAULT_RETENTION_S


def residency(port_n: int | None = None, timeout: float = 2.0):
    """Is the drama3 model actually resident in the server's memory?

    The server does lazy loading; health only proves the server process is alive.
    /v1/models is the only residency signal this HTTP API exposes. Returns
    True/False when the flag is present, or None when it cannot be determined
    (endpoint missing/unreachable) — callers fall back to health in that case.
    Never raises.
    """
    try:
        port_n = int(port_n or port())
        with urllib.request.urlopen(f"http://127.0.0.1:{port_n}/v1/models", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        for entry in data.get("data") or []:
            if entry.get("id") == "drama3":
                return bool(entry.get("loaded"))
        return None
    except Exception:
        return None


def health(port_n: int, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port_n}/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def _pid_alive(pid: int) -> bool:
    from .project import _pid_alive as process_alive
    return process_alive(pid)


def _probe_port_owner(port_n: int) -> dict | None:
    """Best-effort report of what is bound to the fish port. Never terminates anything.

    Fish servers spawned by any DubForge process (or by hand) are treated as shared
    capital: we report their PID, image, working-set memory, parent and whether that
    parent is still alive. An orphaned Fish server keeps serving the port (which is
    fine and even desirable) — this function only reports, it never kills.
    """
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                             capture_output=True, text=True, timeout=8).stdout
    except Exception:
        return None
    pids: set[int] = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        if parts[-2].upper() != "LISTENING":
            continue
        addr = parts[1]
        sep = addr.rfind(":")
        if sep <= 0:
            continue
        try:
            lp = int(addr[sep + 1:])
            pid = int(parts[-1])
        except ValueError:
            continue
        if lp == port_n:
            pids.add(pid)
    owners = []
    for pid in sorted(pids):
        image = None
        memory_mb = None
        parent_pid = None
        try:
            t = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                               capture_output=True, text=True, timeout=8).stdout
            import re as _re
            for row in t.splitlines():
                cols = _re.findall(r'"([^"]*)"', row)
                if len(cols) >= 5 and cols[1] == str(pid):
                    image = cols[0]
                    raw = cols[-1].replace(",", "").replace("K", "").replace(" ", "")
                    try:
                        memory_mb = int(float(raw) / 1024)
                    except ValueError:
                        memory_mb = None
                    break
        except Exception:
            pass
        try:
            t = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}' -ErrorAction SilentlyContinue).ParentProcessId"],
                capture_output=True, text=True, timeout=10).stdout.strip()
            parent_pid = int(t) if t.isdigit() else None
        except Exception:
            parent_pid = None
        parent_alive = _pid_alive(parent_pid) if parent_pid is not None else None
        owners.append({
            "pid": pid,
            "image": image,
            "memory_mb": memory_mb,
            "parent_pid": parent_pid,
            "parent_alive": parent_alive,
            # Only an otherwise-healthy port owner with a dead parent is an orphan.
            "orphan": parent_alive is False,
        })
    if not owners:
        return None
    return {"port": port_n, "owners": owners}


def port_owner(port_n: int | None = None) -> dict | None:
    """Cached (15 s) best-effort port-owner report. Never raises, never kills."""
    port_n = int(port_n or port())
    now = time.time()
    with _port_owner_lock:
        cache = _port_owner_cache
        if cache["port"] == port_n and cache["data"] is not None and now - cache["ts"] < 15:
            return cache["data"]
        data = _probe_port_owner(port_n)
        cache.update({"ts": now, "port": port_n, "data": data})
        return data


def wait_health(port_n: int, timeout_s: float = 900.0, proc: subprocess.Popen | None = None) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False  # server died before becoming healthy — fail fast with logs
        if health(port_n, timeout=2):
            return True
        time.sleep(0.5)
    return False


def begin_inference() -> None:
    global _active
    with _active_lock:
        _active += 1


def end_inference() -> None:
    global _active
    with _active_lock:
        _active = max(0, _active - 1)


def active_inferences() -> int:
    with _active_lock:
        return _active


def _fish_config(job_dir: Path, exe: Path, model: Path, port_n: int) -> dict:
    return {
        "host": "127.0.0.1",
        "port": port_n,
        "backend": "cuda",
        "device": 0,
        "threads": 8,
        "lazy_load": True,
        "max_loaded_models": 1,
        "idle_unload_ms": IDLE_UNLOAD_MS,
        "ui": False,
        "models": [
            {
                "id": "drama3",
                "family": "fish_drama3",
                "path": str(model).replace("\\", "/"),
                "task": "tts",
                "mode": "offline",
                "session_options": {
                    # Offload more layers to CPU to fit tight VRAM. Default 8 layers (owner's profile).
                    # Override with FORGE_FISH_CPU_EXPERT_LAYERS for memory-constrained QA runs (e.g. 24).
                    "fish_drama3.cpu_expert_layers": int(os.environ.get("FORGE_FISH_CPU_EXPERT_LAYERS", "8")),
                    "fish_drama3.context_length": 2048,
                },
                "default_request_options": {"max_tokens": 300, "seed": 123},
            }
        ],
    }


def speech(port_n: int, body: dict, timeout_s: float = 900.0) -> tuple[int, bytes, dict]:
    import urllib.request as _u

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = _u.Request(
        f"http://127.0.0.1:{port_n}/v1/audio/speech",
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    begin_inference()
    try:
        with _u.urlopen(req, timeout=timeout_s) as r:
            return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
    finally:
        end_inference()


def _spawn(job_dir: Path) -> subprocess.Popen:
    exe, model = fish_paths()
    port_n = port()
    job_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = job_dir / "fish_server.json"
    log_path = job_dir / "fish_server.log"
    cfg_path.write_text(json.dumps(_fish_config(job_dir, exe, model, port_n), indent=2),
                        encoding="utf-8")
    log = open(log_path, "ab")
    proc = subprocess.Popen(
        [str(exe), "--config", str(cfg_path), "--no-ui",
         "--log", "--load-progress", "1", "--log-file", str(job_dir / "fish_server_full.log")],
        stdout=log, stderr=log,
    )
    return proc


def ensure(job_dir: Path | None = None) -> dict:
    """Guarantee a healthy Fish server. Returns {mode, port, reason}."""
    global _proc, _owned_local, _last_used, _state, _error, _vram_warning
    with _lock:
        port_n = port()
        if _proc and _proc.poll() is None and health(port_n):
            _last_used = time.time()
            _state = "loaded"
            return {"mode": "this-process", "port": port_n,
                    "reason": "reusing retained Fish server started by this process"}
        if health(port_n):
            # A healthy Fish is already bound (maybe started by the other DubForge server).
            _owned_local = False
            _state = "shared"
            _last_used = time.time()
            _error = None
            return {"mode": "shared", "port": port_n,
                    "reason": "reusing healthy Fish server already bound to the port (single-GPU sharing); "
                              "this process will not terminate it"}
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port_n))
            except OSError:
                raise ProjectError(
                    "TTS_PORT_IN_USE",
                    f"Fish port {port_n} is occupied by an unresponsive process; refusing to replace it.",
                    "Inspect the occupant (it is not a healthy Fish server), or set FORGE_FISH_PORT to a free port.",
                    retryable=False,
                )
        # Spawn advisory (never a refusal): the estimate is compared with free VRAM so
        # the UI can warn, but the server is still started. The real allocation happens
        # inside the Fish server at first inference and its actual error (CUDA OOM) is
        # reported as GPU_INSUFFICIENT. Only a physically empty GPU is refused.
        free = models.nvidia_smi_free_mb()
        need = _required_mb()
        margin = _soft_margin_mb()
        if free is not None and free < 256:
            _state = "unloaded"
            _error = f"only {free} MiB VRAM free; there is no memory to load the model into"
            raise ProjectError(
                "GPU_INSUFFICIENT",
                f"Only {free} MiB of VRAM is free; there is no memory to load Fish Drama 3 into.",
                "Close other GPU applications and retry.",
                retryable=True,
            )
        _vram_warning = (None if free is None or free >= need else
                         f"Free VRAM is {free} MiB; Fish Drama 3 estimates ~{need} MiB. "
                         f"The server starts anyway — a real allocation failure is reported as the actual error.")
        job_dir = Path(job_dir) if job_dir else projects_root() / ".runtime" / "fish"
        proc = _spawn(job_dir)
        if not wait_health(port_n, timeout_s=900, proc=proc):
            if proc.poll() is not None:
                _state = "error"
                _error = "Fish server exited before becoming healthy."
                raise ProjectError("FISH_SERVER_EXIT", _error, f"Check {job_dir}\\fish_server.log", retryable=True)
            try:
                proc.terminate()
                proc.wait(timeout=30)
            except Exception:
                proc.kill()
            _state = "error"
            _error = f"Fish server did not become healthy in 900s; check logs in {job_dir}"
            raise ProjectError("FISH_NOT_READY", _error, f"Check {job_dir}\\fish_server.log", retryable=True)
        if proc.poll() is not None:
            _state = "error"
            _error = "Fish server exited before inference."
            raise ProjectError("FISH_SERVER_EXIT", _error, "Check the fish_server log.", retryable=True)
        _proc = proc
        _owned_local = True
        _state = "loaded"
        _last_used = time.time()
        _error = None
        return {"mode": "spawned", "port": port_n,
                "reason": "started Fish server (retained for up to {} s of idle time)".format(retention_setting())}


def touch() -> None:
    global _last_used
    _last_used = time.time()


def idle_due(now: float | None = None) -> bool:
    if not (_proc and _proc.poll() is None and _owned_local):
        return False
    if _last_used is None:
        return False
    ret = retention_setting()
    return bool(ret) and ((now or time.time()) - _last_used >= ret)


def sweep() -> None:
    """Idle unload for THIS process's Fish server only. Never mid-inference."""
    global _proc, _state, _owned_local
    if not idle_due():
        return
    if active_inferences() > 0:
        return
    proc = _proc
    try:
        proc.terminate()
        proc.wait(timeout=30)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    _proc = None
    _owned_local = False
    _state = "unloaded"


def unload() -> dict:
    """Explicit unload: only servers this process started may be terminated.

    A busy lease is honored: an owned Fish server with in-flight inference is never
    terminated mid-generation — the caller gets MODEL_BUSY (retryable) instead.
    Shared/foreign servers are never terminated here at all (MODEL_OWNED_ELSEWHERE).
    """
    global _proc, _state, _owned_local
    with _lock:
        proc = _proc
        if proc and proc.poll() is None and _owned_local and active_inferences() > 0:
            raise ProjectError(
                "MODEL_BUSY",
                "Fish Drama 3 is mid-generation; refusing to unload a model in use.",
                "Wait for the current generation to finish, then unload.",
                retryable=True,
            )
        if proc and proc.poll() is None and _owned_local:
            try:
                proc.terminate()
                proc.wait(timeout=30)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            _proc = None
            _owned_local = False
            _state = "unloaded"
            return {"unloaded": True, "mode": "terminated-this-process"}
        if health(port()) and not _owned_local:
            raise ProjectError(
                "MODEL_OWNED_ELSEWHERE",
                "Fish server is shared and was not started by this process; it is not terminated here.",
                "Wait for the owning server's retention to expire, or stop it on the owning server.",
                retryable=True,
            )
        _proc = None
        _owned_local = False
        _state = "unloaded"
        return {"unloaded": True, "mode": "no-local-server"}


def load() -> dict:
    """Model Manager 'Load' for Fish: start/reuse the server (no inference)."""
    out = ensure()
    return {"loaded": True, **out}


def status() -> dict:
    alive = bool(_proc and _proc.poll() is None)
    if alive and health(port()):
        state = _state if _state else "loaded"
    elif health(port()) and not _owned_local:
        state = "shared"
    else:
        state = "unloaded"
    owner = port_owner(port()) if state != "unloaded" else None
    res = residency(port()) if state != "unloaded" else None
    residency_label = ("resident" if res is True else "not-loaded" if res is False else "unknown") if state != "unloaded" else None
    return {
        "state": state,
        "port": port(),
        "started_by_this_process": bool(_owned_local),
        "retention_seconds": retention_setting(),
        "last_used": _last_used,
        "error": _error,
        "active_inferences": active_inferences(),
        "vram_warning": _vram_warning,
        "residency": residency_label,
        "port_owner": owner,
        "orphan": bool(owner and any(o.get("orphan") for o in owner.get("owners", []))) if owner else None,
        "offload": {"cpu_expert_layers": int(os.environ.get("FORGE_FISH_CPU_EXPERT_LAYERS", "8") or 8),
                    "vram_required_mb": _required_mb()},
        "capability": {"retention": True, "manual_lifecycle": True,
                       "shared_port_reuse": True,
                       "note": "Model stays resident until you explicitly unload it (Models dialog > Unload)."},
    }


def terminate_on_exit() -> None:
    """Best-effort cleanup when this process exits (never kills a shared server)."""
    global _proc, _owned_local
    if _proc and _proc.poll() is None and _owned_local:
        try:
            _proc.terminate()
        except Exception:
            pass


import atexit
atexit.register(terminate_on_exit)
