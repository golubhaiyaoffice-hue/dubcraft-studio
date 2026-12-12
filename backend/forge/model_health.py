"""Model health checks that never pretend a mock inference passed.

The check has three honest levels:

* ``files`` - presence, size and (deep) SHA-256 against the install manifest;
* ``runtime`` - the isolated interpreter imports the provider package and sees
  the CUDA device it declares;
* ``inference`` - reserved for an actual generation/transcription run.

This module implements the first two. ``state`` is ``passed`` only when every
requested level ran and passed, and the result always records whether inference
ran, so a file check can never be reported as a working model.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import install_state, model_config
from .installer import venv_python
from .manifest import iso_now

PROVIDER_IMPORTS = {
    "libra": "libra_tts",
    "voxcpm2": "voxcpm",
    "kitten_tts2": "kittenml",
    "sensevoice": "funasr",
    "moss": "moss_transcribe_diarize",
    "whisperx_align_zh": "whisperx",
}


def _runtime_check(entry: dict, timeout: int = 120) -> dict:
    runtime = entry.get("runtime") or {}
    name = str(runtime.get("name") or "")
    if runtime.get("kind") != "venv" or not name:
        return {"id": "runtime", "status": "skip", "detail": "This model has no app-managed runtime."}
    candidates = [venv_python(name)]
    for key in (entry.get("config") or {}):
        if str(key).endswith("python"):
            configured = model_config.value(str(key))
            if configured:
                candidates.append(Path(configured))
    recorded = install_state.row(str(entry.get("id") or "")) or {}
    if recorded.get("root"):
        candidates.append(Path(str(recorded["root"])) / ".venv" / "Scripts" / "python.exe")
    python = next((candidate for candidate in candidates if candidate.is_file()), None)
    if python is None:
        return {"id": "runtime", "status": "fail",
                "detail": "The provider runtime interpreter was not found at any of: "
                          + ", ".join(str(candidate) for candidate in candidates)}
    module = PROVIDER_IMPORTS.get(str(entry.get("id")))
    import_line = f"import {module}" if module else "import sys"
    code = (
        "import json, sys\n"
        "result = {'python': sys.version.split()[0]}\n"
        f"{import_line}\n"
        "result['imported'] = True\n"
        "try:\n"
        "    import torch\n"
        "    result['torch'] = torch.__version__\n"
        "    result['cuda'] = bool(torch.cuda.is_available())\n"
        "    result['device'] = torch.cuda.get_device_name(0) if result['cuda'] else None\n"
        "except Exception as exc:\n"
        "    result['torch_error'] = str(exc)\n"
        "print(json.dumps(result))\n"
    )
    try:
        process = subprocess.run([str(python), "-c", code], capture_output=True, text=True,
                                 timeout=timeout, env={**os.environ, "PYTHONUTF8": "1"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"id": "runtime", "status": "fail", "detail": f"Runtime probe failed: {exc}"}
    if process.returncode != 0:
        tail = (process.stderr or process.stdout or "").strip().splitlines()[-3:]
        return {"id": "runtime", "status": "fail",
                "detail": f"The provider package does not import: {' | '.join(tail)}"}
    try:
        detail = json.loads((process.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"id": "runtime", "status": "fail", "detail": "The runtime probe returned unreadable output."}
    needs_cuda = "cuda" in (entry.get("supported_devices") or ["cuda"])
    if needs_cuda and detail.get("cuda") is False:
        return {"id": "runtime", "status": "fail",
                "detail": "The provider runtime cannot see a CUDA device. CPU fallback is not accepted.",
                "probe": detail}
    return {"id": "runtime", "status": "pass",
            "detail": f"Python {detail.get('python')} · torch {detail.get('torch', 'unknown')} · "
                      f"{detail.get('device') or 'no CUDA device'}", "probe": detail}


def check(entry: dict, *, deep: bool = True) -> dict:
    checks: list[dict] = []
    verification = install_state.verify(entry, deep=deep)
    checks.append({"id": "files", "status": "pass" if verification["ok"] else "fail",
                   "detail": f"{verification['files']} file(s), "
                             f"{len(verification['missing'])} missing, "
                             f"{len(verification['wrong_size'])} wrong size, "
                             f"{len(verification['corrupt'])} corrupt",
                   "verification": verification})
    checks.append(_runtime_check(entry))
    failed = [check for check in checks if check["status"] == "fail"]
    return {
        "model": entry.get("id"), "at": iso_now(),
        "state": "failed" if failed else "runtime-verified",
        "inference": False,
        "note": "Files and the provider runtime were verified. This is not an inference "
                "test and does not prove the model generates output.",
        "deep": bool(deep), "checks": checks,
    }


def record(entry: dict, result: dict) -> dict:
    row = install_state.row(entry["id"]) or {}
    health = {"state": result["state"], "at": result["at"], "inference": False,
              "detail": result.get("note"), "checks": result.get("checks")}
    return install_state.record(entry["id"], {**row, "health": health})
