"""Hardware and runtime discovery for a portable installation.

Everything here is read-only and best-effort. A value that cannot be established
reliably is reported as ``None``/``unknown`` together with the reason - never
guessed. The module exists so that model recommendations and the first-launch
setup screen can be driven by facts instead of the developer's machine.

Nothing is installed, downloaded or enabled here.
"""
from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

_HIDE = 0x0800_0000 if os.name == "nt" else 0


def _run(command: list[str], timeout: float = 10.0) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace", creationflags=_HIDE,
        )
        return completed.returncode, (completed.stdout or "") + (completed.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)


def _memory() -> dict:
    """Physical memory via kernel32 on Windows, /proc elsewhere."""
    if os.name == "nt":
        try:
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return {"total_bytes": status.ullTotalPhys, "available_bytes": status.ullAvailPhys,
                        "source": "GlobalMemoryStatusEx"}
        except Exception as exc:  # pragma: no cover - platform specific
            return {"total_bytes": None, "available_bytes": None, "source": f"unavailable: {exc}"}
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
        values = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in meminfo.splitlines()
                  if line.split(":")[0] in ("MemTotal", "MemAvailable")}
        return {"total_bytes": values.get("MemTotal"), "available_bytes": values.get("MemAvailable"),
                "source": "/proc/meminfo"}
    except OSError as exc:
        return {"total_bytes": None, "available_bytes": None, "source": f"unavailable: {exc}"}


def _gpu_rows() -> list[dict]:
    rows: list[dict] = []
    code, out = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
                      "--format=csv,noheader,nounits"])
    if code == 0 and out.strip():
        for line in out.strip().splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 4:
                continue
            try:
                total, free = int(parts[1]), int(parts[2])
            except ValueError:
                total = free = None
            rows.append({"vendor": "nvidia", "name": parts[0], "memory_total_mb": total,
                         "memory_free_mb": free, "driver": parts[3], "source": "nvidia-smi",
                         "dedicated": True})
        return rows
    # No NVIDIA tooling: ask Windows for the adapters. AdapterRAM is capped at 4 GB
    # by WMI, so it is reported as a lower bound, not as VRAM truth.
    command = (["powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_VideoController | "
                "Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress"]
               if shutil.which("powershell") else ["wmic", "path", "win32_VideoController",
                                                   "get", "name,AdapterRAM,DriverVersion", "/format:csv"])
    code, out = _run(command)
    if code != 0 or not out.strip():
        return rows
    import json

    def vendor_of(name: str) -> str:
        lowered = name.casefold()
        for key, vendor in (("nvidia", "nvidia"), ("geforce", "nvidia"), ("rtx", "nvidia"),
                            ("amd", "amd"), ("radeon", "amd"), ("intel", "intel"),
                            ("arc", "intel")):
            if key in lowered:
                return vendor
        return "unknown"

    try:
        payload = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return rows
    for item in payload if isinstance(payload, list) else [payload]:
        name = str(item.get("Name") or "").strip()
        if not name:
            continue
        adapter = item.get("AdapterRAM")
        rows.append({"vendor": vendor_of(name), "name": name,
                     "memory_total_mb": (int(adapter) // (1024 * 1024)) if isinstance(adapter, int) and adapter > 0 else None,
                     "memory_free_mb": None, "driver": item.get("DriverVersion"),
                     "source": "win32_VideoController", "dedicated": vendor_of(name) in ("nvidia", "amd")})
    return rows


def _cpu_clock():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        def ticks(value):
            return (value.dwHighDateTime << 32) | value.dwLowDateTime
        return ticks(idle), ticks(kernel) + ticks(user)
    try:
        fields = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
        return fields[3] + fields[4], sum(fields)
    except (OSError, IndexError, ValueError):
        return None


_resource_cpu = None


def resource_usage():
    """Fast live counters, without running model discovery or version checks."""
    global _resource_cpu
    sample, previous = _cpu_clock(), _resource_cpu
    _resource_cpu = sample
    cpu = None
    if sample and previous and sample[1] > previous[1]:
        cpu = max(0.0, min(100.0, 100.0 * (1.0 - (sample[0] - previous[0]) / (sample[1] - previous[1]))))
    memory = _memory()
    gpu = {}
    code, output = _run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                         "--format=csv,noheader,nounits"], timeout=2)
    if code == 0:
        primary = next(iter(output.splitlines()), "")
        if len(fields := [field.strip() for field in primary.split(",")]) == 4:
            gpu = {"name": fields[0], **{key: int(value) if value.isdigit() else None
                   for key, value in zip(("utilization", "used_mib", "total_mib"), fields[1:])}}
    shared = None
    if os.name == "nt":
        code, out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          "(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory "
                          "-ErrorAction Stop | Measure-Object SharedUsage -Sum).Sum"], timeout=2)
        if code == 0:
            try:
                shared = int(out.strip())
            except ValueError:
                pass
    return {"cpu": cpu, "memory": memory, "gpu": gpu, "shared_gpu_bytes": shared}

def _disk(path: Path) -> dict:
    try:
        usage = shutil.disk_usage(str(path))
        return {"path": str(path), "total_bytes": usage.total, "free_bytes": usage.free}
    except OSError as exc:
        return {"path": str(path), "total_bytes": None, "free_bytes": None, "reason": str(exc)}


def _binary(name: str) -> dict:
    found = shutil.which(name)
    if not found:
        return {"name": name, "found": False, "path": None, "version": None}
    code, out = _run([found, "-version"], timeout=15.0)
    first = out.strip().splitlines()[0] if out.strip() else ""
    return {"name": name, "found": True, "path": found,
            "version": first if code in (0, 1) else None}


def _packages() -> dict:
    wanted = ("fastapi", "uvicorn", "numpy", "soundfile", "pydantic")
    return {name: importlib.util.find_spec(name) is not None for name in wanted}


def _cpu() -> dict:
    return {
        "model": platform.processor() or platform.machine(),
        "architecture": platform.machine(),
        "logical_cores": os.cpu_count(),
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
    }


def scan(data_root: Path | None = None) -> dict:
    """Structured hardware/runtime report. Unknown values say why."""
    from .paths import ffmpeg_bin, ffprobe_bin, package_root

    root = Path(data_root) if data_root else package_root()
    gpus = _gpu_rows()
    nvidia = next((gpu for gpu in gpus if gpu["vendor"] == "nvidia"), None)
    return {
        "os": {"name": platform.system(), "release": platform.release(),
               "version": platform.version(), "architecture": platform.machine()},
        "cpu": _cpu(),
        "memory": _memory(),
        "gpu": gpus,
        "runtimes": {
            "cuda": {
                "detected": bool(nvidia),
                "driver": (nvidia or {}).get("driver"),
                "source": "nvidia-smi" if nvidia else "no NVIDIA adapter reported",
                "note": "Presence of a CUDA-capable adapter and driver; per-model CUDA "
                        "support is decided by that model's adapter.",
            },
            "directml": {"detected": any(gpu["vendor"] in ("amd", "intel") for gpu in gpus),
                         "note": "Reported from adapter vendor only; no DubForge adapter uses "
                                 "DirectML in this build."},
        },
        "disk": _disk(root),
        "binaries": {"ffmpeg": _binary(ffmpeg_bin()), "ffprobe": _binary(ffprobe_bin())},
        "python_packages": _packages(),
        "data_root": str(root),
    }


PROFILES = [
    {
        "id": "compatibility",
        "label": "Compatibility (CPU-first)",
        "summary": "Prefer models that run without a discrete GPU.",
        "policy": {"require_gpu": False, "prefer_low_vram": True, "quality": "low"},
    },
    {
        "id": "balanced",
        "label": "Auto / Balanced",
        "summary": "Best fit for the detected hardware and installed runtimes.",
        "policy": {"require_gpu": False, "prefer_low_vram": False, "quality": "medium"},
    },
    {
        "id": "quality",
        "label": "GPU / High quality",
        "summary": "Prefer the higher-quality models that fit available VRAM.",
        "policy": {"require_gpu": True, "prefer_low_vram": False, "quality": "high"},
    },
    {
        "id": "custom",
        "label": "Custom",
        "summary": "No recommendation; the user selects every model and runtime.",
        "policy": {"require_gpu": False, "prefer_low_vram": False, "quality": None},
    },
]


def profiles() -> list[dict]:
    return [dict(profile) for profile in PROFILES]


def profile(profile_id: str) -> dict:
    return next((dict(p) for p in PROFILES if p["id"] == profile_id), dict(PROFILES[1]))
