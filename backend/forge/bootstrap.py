"""Private runtime discovery for a clean Windows installation.

The installed product must work with no system Python, FFmpeg or build tools.
The package therefore carries its own CPython and FFmpeg builds; this module
reports what is present and never downloads an unpinned executable. Detection is
read-only and safe to call from the first-run wizard.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/"


def package_root() -> Path:
    root = os.environ.get("FORGE_PACKAGE_ROOT")
    return Path(root) if root else Path(__file__).resolve().parents[2]


def _first(*candidates: Path | None) -> Path | None:
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate
    return None


def python() -> Path | None:
    """Private CPython first, then an explicit override, then the running one."""
    root = package_root()
    bundled = [root / "python" / "python.exe", root / "python" / "bin" / "python3"]
    override = [Path(value) for value in (os.environ.get("DUBFORGE_BOOTSTRAP_PYTHON"),
                                          os.environ.get("DUBFORGE_PYTHON")) if value]
    running = Path(sys.executable)
    return _first(*bundled, *override, running)


def ffmpeg() -> Path | None:
    root = package_root()
    override = os.environ.get("FORGE_FFMPEG")
    return _first(root / "ffmpeg" / "bin" / "ffmpeg.exe", root / "ffmpeg" / "ffmpeg.exe",
                  Path(override) if override else None, Path(shutil.which("ffmpeg") or ""))


def ffprobe() -> Path | None:
    root = package_root()
    override = os.environ.get("FORGE_FFPROBE")
    return _first(root / "ffmpeg" / "bin" / "ffprobe.exe", root / "ffmpeg" / "ffprobe.exe",
                  Path(override) if override else None, Path(shutil.which("ffprobe") or ""))


def vcruntime() -> dict:
    """Detect the Microsoft Visual C++ 2015-2022 x64 runtime without installing it."""
    if os.name != "nt":
        return {"present": None, "checked": False, "reason": "Not Windows."}
    windows = Path(os.environ.get("SystemRoot") or "C:/Windows")
    system32 = windows / "System32"
    checks = [system32 / "vcruntime140.dll", system32 / "vcruntime140_1.dll",
              system32 / "msvcp140.dll"]
    present = all(path.is_file() for path in checks)
    return {"present": present, "checked": True,
            "missing": [str(path) for path in checks if not path.is_file()],
            "note": None if present else
            "Install the Microsoft Visual C++ 2015-2022 Redistributable (x64) from Microsoft, "
            "then restart Setup."}


def status() -> dict:
    python_path = python()
    ffmpeg_path = ffmpeg()
    ffprobe_path = ffprobe()
    runtime = vcruntime()
    problems = []
    if not python_path:
        problems.append("No Python runtime is available.")
    if not ffmpeg_path or not ffmpeg_path.exists():
        problems.append("FFmpeg is not available.")
    if not ffprobe_path or not ffprobe_path.exists():
        problems.append("FFprobe is not available.")
    if runtime.get("checked") and runtime.get("present") is False:
        problems.append(runtime.get("note"))
    return {
        "ready": not problems,
        "python": {"path": str(python_path) if python_path else None,
                   "bundled": bool(python_path and package_root() in python_path.parents),
                   "version": sys.version.split()[0]},
        "ffmpeg": {"path": str(ffmpeg_path) if ffmpeg_path else None},
        "ffprobe": {"path": str(ffprobe_path) if ffprobe_path else None},
        "vcruntime": runtime,
        "bootstrap_url": FFMPEG_URL if not ffmpeg_path else None,
        "problems": [problem for problem in problems if problem],
    }


def ensure_core(progress=None) -> dict:
    """Verify the packaged runtime. Missing pinned components are never downloaded."""
    progress = progress or (lambda _event: None)
    report = status()
    progress({"stage": "runtime", "detail": "Checking the private Python, FFmpeg and VC++ runtime…"})
    if report["problems"]:
        raise RuntimeError("; ".join(report["problems"]))
    return report
