"""One authoritative, capability-based model registry.

The service already had three inventories (TTS engines, ASR engines, UVR
separation models) plus a vision endpoint, each with its own availability logic.
This module composes them into a single descriptor shape so a client can list,
filter, recommend, configure and explain every model the same way - without
copying an installation because it appears in two categories.

Design rules ("no overengineering"):

* descriptors are *derived* from the existing adapters, which stay authoritative
  for execution. Nothing here runs inference.
* a model is only executable if its adapter is known; a weights directory alone
  never makes a model selectable (see ``_custom``).
* unknown requirements are reported as unknown, never invented.
* optional user descriptors live in ``models.d/*.toml`` and must name a known
  adapter. No third-party code is imported or executed from that directory.
"""
from __future__ import annotations

import time
import tomllib
from pathlib import Path

from . import capabilities, hardware, install_state
from .paths import package_root

# Adapters this build can actually execute. A descriptor naming anything else is
# reported as unsupported rather than silently attempted.
ADAPTERS = {
    "tts_engines": "Text-to-speech adapter registry (tools/tts_engines.py)",
    "asr_engines": "Transcription adapter registry (tools/asr_engines.py)",
    "separation_runner": "UVR/UBR separation runner (worker/separation_runner.py)",
    "vision_http": "OpenAI-compatible local vision server (tools/ai_visual.py)",
    "vision_native": "Local WeMM GGUF video and audio worker (tools/vision_models.py)",
}

CATEGORIES = ("asr", "tts", "separation", "vision")

CAPABILITY_LABELS = {
    "transcription": "Transcription",
    "transcription.single": "Single-speaker transcription",
    "transcription.multi": "Multi-speaker transcription",
    "diarization": "Speaker diarization",
    "alignment": "Word-level forced alignment",
    "tts": "Speech synthesis",
    "voice_clone": "Reference-based voice cloning",
    "separation": "Audio separation",
    "video_understanding": "Video understanding",
}

_SEPARATION_TTL_S = 60.0
_separation_cache: dict = {"at": 0.0, "value": None, "error": None}

MANIFEST_PATH = Path(__file__).resolve().parents[1] / "configs" / "models.registry.toml"
_MANIFEST_CACHE: dict = {"key": None, "document": None}

INSTALLED_STATES = {"ready", "installed-untested", "detected", "needs-repair", "runtime-required"}


def manifest_document() -> dict:
    """The declarative install manifest, reloaded when the file changes."""
    try:
        stat = MANIFEST_PATH.stat()
        key = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return {"schema": 1, "model": [], "error": f"Manifest missing at {MANIFEST_PATH}"}
    if _MANIFEST_CACHE["key"] != key:
        try:
            with MANIFEST_PATH.open("rb") as handle:
                document = tomllib.load(handle)
            if not isinstance(document.get("model"), list):
                raise ValueError("expected a top-level 'model' array")
        except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
            document = {"schema": 1, "model": [], "error": f"Manifest unreadable: {exc}"}
        _MANIFEST_CACHE.update(key=key, document=document)
    return _MANIFEST_CACHE["document"]


def manifest_models() -> list[dict]:
    return [entry for entry in manifest_document().get("model") or []
            if isinstance(entry, dict) and entry.get("id")]


def manifest_entry(model_id: str) -> dict | None:
    return next((entry for entry in manifest_models() if entry.get("id") == model_id), None)


def _install_state(entry: dict) -> dict:
    try:
        return install_state.state(entry)
    except Exception as exc:  # a broken ledger must not break the catalog
        return {"status": "unknown", "owned": False, "ledger": None, "reason": str(exc)}


_MANIFEST_PUBLIC = (
    "id", "family", "variant", "status", "source", "source_kind", "revision",
    "license", "license_url", "license_acceptance", "gated", "workspaces",
    "required_device", "supported_devices", "vram_mb", "download_bytes",
    "installed_bytes", "staging_bytes", "runtime", "config", "import", "recognize",
    "health", "lifecycle", "note",
)


def manifest_public(entry: dict) -> dict:
    return {key: entry[key] for key in _MANIFEST_PUBLIC
            if key in entry and entry[key] not in (None, [], {})}


def _apply_manifest(row: dict) -> dict:
    entry = manifest_entry(str(row.get("id") or ""))
    if not entry:
        return row
    state = _install_state(entry)
    status = str(entry.get("status") or "catalog-only")
    row["manifest"] = manifest_public(entry)
    row["install"] = {**(row.get("install") or {}),
                      "mode": "automatic" if status == "installable"
                      else "import" if status == "import-only" else "none",
                      "status": state.get("status"),
                      "owned": bool(state.get("owned")),
                      "reason": state.get("reason"),
                      "download_bytes": entry.get("download_bytes"),
                      "installed_bytes": entry.get("installed_bytes"),
                      "staging_bytes": entry.get("staging_bytes"),
                      "license": entry.get("license"),
                      "license_acceptance": bool(entry.get("license_acceptance")),
                      "gated": bool(entry.get("gated"))}
    installation = row.setdefault("installation", {})
    if status == "import-only":
        installation.setdefault("managed", "external")
    elif state.get("status") in INSTALLED_STATES:
        installation["installed"] = state["status"] != "needs-repair"
    if entry.get("download_bytes"):
        installation["size_mb"] = round(int(entry["download_bytes"]) / 1048576, 1)
    if entry.get("license") and installation.get("license") in (
            None, "", "See upstream model licence", "See the UVR model's own licence"):
        installation["license"] = entry["license"]
    needs = row.setdefault("hardware", {})
    if needs.get("vram_required_mb") is None and entry.get("vram_mb"):
        needs["vram_required_mb"] = int(entry["vram_mb"])
    row.setdefault("state", {})["install_status"] = state.get("status")
    return row


def _manifest_only_row(entry: dict) -> dict:
    row = {
        "id": entry["id"], "display": entry.get("display") or entry["id"],
        "category": entry.get("category") or "unknown",
        "capabilities": list(entry.get("capabilities") or []),
        "languages": list(entry.get("languages") or []),
        "runtime": {"adapter": entry.get("adapter"), "device": entry.get("required_device") or "cuda"},
        "installation": {"installed": False, "managed": "external",
                         "source": entry.get("source") or "Declarative install manifest"},
        "hardware": {"device_types": list(entry.get("supported_devices") or ["cuda"]),
                     "vram_required_verified": False},
        "parameters": {},
        "state": {"available": False, "selectable": False, "resident": None,
                  "status": entry.get("status"), "reason": None, "next_action": None},
        "install": {},
    }
    return _apply_manifest(row)


def _separation_models() -> tuple[list[dict], str | None]:
    """Inventory UVR models, cached: discovery spawns a helper process."""
    now = time.time()
    if _separation_cache["value"] is not None and now - _separation_cache["at"] < _SEPARATION_TTL_S:
        return _separation_cache["value"], _separation_cache["error"]
    from .tools import separation

    try:
        found = separation.discover_models()
    except Exception as exc:  # discovery must never break the registry
        found = {"ok": False, "error": str(exc)}
    if not found.get("ok"):
        _separation_cache.update(at=now, value=[], error=found.get("error") or found.get("hint"))
        return [], _separation_cache["error"]
    rows = list(found.get("models") or [])
    _separation_cache.update(at=now, value=rows, error=None)
    return rows, None


def _tts_descriptors() -> list[dict]:
    from .tools import tts_engines

    rows = []
    for engine in tts_engines.engine_info():
        capabilities_list = ["tts"]
        if engine.get("cloning"):
            capabilities_list.append("voice_clone")
        if engine.get("cloud"):
            rows.append({
                "id": engine["id"], "display": engine["display"], "category": "tts",
                "capabilities": capabilities_list, "languages": engine.get("documented_languages") or [],
                "runtime": {"adapter": "tts_engines", "device": "cloud", "kind": "api"},
                "installation": {"installed": engine["available"], "managed": "external",
                                 "source": engine["provider_name"]},
                "hardware": {}, "parameters": engine["settings_schema"],
                "state": {"available": engine["available"], "selectable": engine["selectable"],
                          "status": engine["status"], "reason": engine["reason"]},
                "install": {"mode": "manual", "hint": "Configure credentials in Models → Cloud API."},
            })
            continue
        rows.append({
            "id": engine["id"],
            "display": engine["display"],
            "category": "tts",
            "capabilities": capabilities_list,
            "languages": engine.get("languages") or [],
            "runtime": {"adapter": "tts_engines", "device": "cuda",
                        "kind": "worker" if engine.get("id") != "fish_drama3" else "server"},
            "installation": {"installed": bool(engine.get("installed")),
                             "managed": "external",
                             "source": "Configured installation (data/prepare.toml)",
                             "license": "See upstream model licence",
                             "redistribution": "not bundled; user-supplied"},
            "hardware": {"vram_required_mb": engine.get("vram_mb"),
                         "vram_required_verified": False,
                         "device_types": ["cuda"],
                         "free_vram_mb": engine.get("vram_free_mb"),
                         "total_vram_mb": engine.get("vram_total_mb")},
            "parameters": engine.get("settings_schema") or {},
            "state": {"available": bool(engine.get("available")),
                      "selectable": bool(engine.get("selectable", engine.get("available"))),
                      "resident": bool(engine.get("resident")),
                      "status": engine.get("status"),
                      "reason": engine.get("reason"),
                      "next_action": engine.get("next_action"),
                      "warning": engine.get("warning")},
            "install": {"mode": "manual",
                        "hint": "Install the engine's runtime and weights, then point "
                                "data/prepare.toml [paths] at them."},
        })
    return rows


def _asr_descriptors() -> list[dict]:
    from .tools import asr_engines

    rows = []
    for engine in asr_engines.engines():
        caps = ["transcription"]
        caps.append("transcription.multi" if engine.get("diarization") else "transcription.single")
        if engine.get("diarization"):
            caps.append("diarization")
        if engine.get("word_alignment"):
            caps.append("alignment")
        rows.append({
            "id": engine["id"],
            "display": engine.get("label") or engine["id"],
            "category": "asr",
            "capabilities": caps,
            "languages": engine.get("languages") or [],
            "runtime": {"adapter": "asr_engines", "device": engine.get("device") or "cuda",
                        "timestamp_granularity": engine.get("timestamp_granularity")},
            "installation": {"installed": bool(engine.get("available")),
                             "managed": "external",
                             "source": "Configured installation (data/prepare.toml)",
                             "license": "See upstream model licence",
                             "redistribution": "not bundled; user-supplied"},
            "hardware": {"vram_required_mb": None, "vram_required_verified": False,
                         "device_types": [engine.get("device") or "cuda"]},
            "parameters": {},
            "state": {"available": bool(engine.get("available")),
                      "resident": None,
                      "status": "available" if engine.get("available") else "unavailable",
                      "reason": engine.get("reason"),
                      "next_action": engine.get("next_action")},
            "install": {"mode": "manual", "hint": "Install the ASR runtime and point "
                                                  "data/prepare.toml [asr] at it."},
        })
    return rows


def _separation_descriptors() -> list[dict]:
    rows, error = _separation_models()
    out = []
    for model in rows:
        stems = model.get("stems") or []
        out.append({
            "id": model.get("filename"),
            "display": model.get("name") or model.get("filename"),
            "category": "separation",
            "capabilities": ["separation"],
            "languages": [],
            "runtime": {"adapter": "separation_runner", "device": "cuda",
                        "architecture": model.get("arch"), "stems": stems},
            "installation": {"installed": True, "managed": "external",
                             "source": "Ultimate Vocal Remover model folder",
                             "size_mb": model.get("size_mb"),
                             "license": "See the UVR model's own licence",
                             "redistribution": "not bundled; user-supplied"},
            "hardware": {"vram_required_mb": None, "vram_required_verified": False,
                         "device_types": ["cuda"]},
            "parameters": {},
            "state": {"available": True, "resident": None, "status": "installed",
                      "reason": None, "next_action": None},
            "roles": {"vocal": bool(model.get("vocal")), "background": bool(model.get("instrumental"))},
            "install": {"mode": "manual", "hint": "Place the model file in the UVR models folder."},
        })
    if error:
        out.append({
            "id": "uvr:discovery", "display": "UVR model discovery", "category": "separation",
            "capabilities": ["separation"], "languages": [],
            "runtime": {"adapter": "separation_runner"}, "installation": {"installed": False},
            "hardware": {}, "parameters": {},
            "state": {"available": False, "status": "unavailable", "reason": error,
                      "next_action": "Install Ultimate Vocal Remover or set paths.uvr_root."},
            "install": {"mode": "manual"},
        })
    return out


_vision_cache: dict = {"at": 0.0, "value": None}


def _vision_runtime() -> dict:
    """Vision reachability, cached: the probe is a real HTTP request."""
    now = time.time()
    if _vision_cache["value"] is not None and now - _vision_cache["at"] < 30.0:
        return _vision_cache["value"]
    from .tools import ai_visual

    try:
        value = ai_visual.runtime_status()
    except Exception as exc:  # a probe must never break the registry
        value = {"ready": False, "message": str(exc)}
    _vision_cache.update(at=now, value=value)
    return value


def _vision_descriptor() -> dict:
    from .tools import ai_visual, vision_models

    configured = ai_visual.server()
    runtime = _vision_runtime()
    reachable = bool(runtime.get("ready"))
    return {
        "id": vision_models.LFM3, "display": "LFM3-Omni (video understanding)",
        "category": "vision", "capabilities": ["video_understanding"], "languages": [],
        "runtime": {"adapter": "vision_http", "device": "cuda", "server": configured},
        "installation": {"installed": True, "managed": "external",
                         "source": "Local vision server", "license": "See upstream model licence",
                         "redistribution": "not bundled"},
        "hardware": {"vram_required_mb": None, "vram_required_verified": False,
                     "device_types": ["cuda"]},
        "parameters": {"prompt_mode": {"type": "select", "options": ["default", "custom"], "default": "default",
                                       "label": "Prompt mode"},
                       "custom_prompt": {"type": "text", "default": "", "max_length": 3000,
                                         "label": "Custom analysis prompt"}},
        "state": {"available": reachable, "resident": None,
                  "status": "reachable" if reachable else "unreachable",
                  "reason": None if reachable else f"Vision server not reachable at {configured}",
                  "next_action": None if reachable else "Start the local vision server or set [vision].server."},
        "install": {"mode": "manual", "hint": "Run the vision server and set [vision].server in config."},
    }


def _wemm_descriptor() -> dict:
    from .tools import vision_models

    runtime = vision_models.status()
    available = runtime["installed"] or runtime["ready"]
    return {
        "id": vision_models.WEMM, "display": vision_models.WEMM_MODEL, "category": "vision",
        "capabilities": ["video_understanding"], "languages": ["en", "zh"],
        "runtime": {"adapter": "vision_native", "device": "cuda"},
        "installation": {"installed": runtime["installed"], "managed": "external",
                         "source": "https://huggingface.co/tencent/WeMM-Video-2B-GGUF",
                         "license": "Apache-2.0", "redistribution": "not bundled"},
        "hardware": {"device_types": ["cuda"], "vram_required_verified": False},
        "parameters": {"wemm_fps": {"type": "number", "default": 4, "min": 1, "max": 6, "label": "Sampling FPS"}},
        "state": {"available": available, "resident": runtime["ready"], "status": "installed" if available else "missing",
                  "reason": None if available else runtime["message"],
                  "next_action": None if available else "Choose the shared model folder under Settings."},
        "install": {"mode": "manual", "hint": "Use the WeMM Windows runtime and its matching GGUF bundle."},
    }


def recognized_storage():
    """Recognize supported bundles in the selected folder without moving files."""
    from .paths import model_storage
    directory = model_storage()
    names: list[str] = []
    for entry in manifest_models():
        patterns = [item for item in entry.get("recognize") or [] if isinstance(item, str)]
        if not patterns:
            continue
        present = all((directory / item).exists() for item in patterns if not any(ch in item for ch in "*?"))
        globbed = [item for item in patterns if any(ch in item for ch in "*?")]
        present = present and all(next(iter(directory.glob(item)), None) for item in globbed)
        if present:
            names.append(str(entry.get("display") or entry["id"]))
    if not names:
        from .tools import vision_models
        we_mm = directory / "WeMM-Video-2B-GGUF"
        if all((we_mm / file).is_file() for file in ("language.gguf", "mmproj.gguf", "audio.gguf")):
            names.append(vision_models.WEMM_MODEL)
        libra = directory / "Libra-TTS"
        if (libra / "config.json").is_file():
            names.append("Libra TTS")
    return names


def _custom_descriptors() -> list[dict]:
    """User-supplied descriptors. A descriptor can describe, never execute."""
    out: list[dict] = []
    for folder in (package_root() / "models.d", package_root() / "backend" / "configs" / "models.d"):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.toml")):
            try:
                with path.open("rb") as handle:
                    document = tomllib.load(handle)
            except (OSError, tomllib.TOMLDecodeError) as exc:
                out.append({"id": f"descriptor:{path.name}", "display": path.stem,
                            "category": "unknown", "capabilities": [], "languages": [],
                            "runtime": {"adapter": None}, "installation": {"installed": False},
                            "hardware": {}, "parameters": {},
                            "state": {"available": False, "status": "invalid",
                                      "reason": f"Descriptor unreadable: {exc}", "next_action": None},
                            "install": {"mode": "manual"}})
                continue
            entries = document.get("model")
            for entry in entries if isinstance(entries, list) else ():
                if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip():
                    continue
                adapter = str(entry.get("adapter") or "")
                supported = adapter in ADAPTERS
                model_path = entry.get("path")
                present = False
                if isinstance(model_path, str) and Path(model_path).is_absolute():
                    try:
                        present = Path(model_path).exists()
                    except (OSError, ValueError):
                        pass
                out.append({
                    "id": entry.get("id"), "display": entry.get("display") or entry.get("id"),
                    "category": entry.get("category") or "unknown",
                    "capabilities": list(entry.get("capabilities") or []),
                    "languages": list(entry.get("languages") or []),
                    "runtime": {"adapter": adapter, "device": entry.get("device") or "cuda"},
                    "installation": {"installed": present,
                                     "managed": "custom", "source": str(path),
                                     "path": entry.get("path"),
                                     "license": entry.get("license") or "See upstream model licence",
                                     "redistribution": entry.get("redistribution") or "not bundled"},
                    "hardware": {"vram_required_mb": entry.get("vram_mb"),
                                 "vram_required_verified": False,
                                 "device_types": [entry.get("device") or "cuda"]},
                    "parameters": entry.get("parameters") or {},
                    "state": {"available": False, "selectable": False,
                              "resident": None,
                              "status": "catalog-only" if supported else "unsupported-adapter",
                              "reason": "This descriptor does not register an executable model with its adapter." if supported else f"No adapter named {adapter!r} in this build",
                              "next_action": "Configure an installation recognized by the adapter." if supported else "Ship an adapter for this architecture first."},
                    "install": {"mode": "manual", "descriptor": str(path)},
                })
    return out


def descriptors(*, category: str | None = None, capability: str | None = None) -> list[dict]:
    rows = [_apply_manifest(row) for row in
            _tts_descriptors() + _asr_descriptors() + _separation_descriptors()
            + [_vision_descriptor(), _wemm_descriptor()]]
    known = {row.get("id") for row in rows}
    rows += [_manifest_only_row(entry) for entry in manifest_models() if entry["id"] not in known]
    rows += _custom_descriptors()
    if category:
        rows = [row for row in rows if row.get("category") == category]
    if capability:
        rows = [row for row in rows if capability in (row.get("capabilities") or [])]
    return rows


def find(model_id: str) -> dict | None:
    return next((row for row in descriptors() if row.get("id") == model_id), None)


def by_capability(capability: str) -> list[dict]:
    return descriptors(capability=capability)


def _vram_free(hw: dict) -> int | None:
    for gpu in hw.get("gpu") or []:
        if gpu.get("vendor") == "nvidia" and gpu.get("memory_free_mb") is not None:
            return int(gpu["memory_free_mb"])
    return None


def evaluate(model: dict, hw: dict | None = None) -> dict:
    """Conservative compatibility verdict with explicit reasons.

    ``blockers`` mean the model cannot run here. ``unknowns`` mean the machine
    may well run it but a requirement could not be established - which is
    reported instead of being rounded into a confident answer.
    """
    hw = hw or hardware.scan()
    model_state = model.get("state") or {}
    install = model.get("installation") or {}
    needs = model.get("hardware") or {}
    required = needs.get("vram_required_mb")
    free = _vram_free(hw)
    has_gpu = any(gpu.get("vendor") == "nvidia" for gpu in hw.get("gpu") or [])
    disks = hw.get("disk") or {}
    installed = bool(install.get("installed")) and bool(model_state.get("available"))

    blockers: list[str] = []
    unknowns: list[str] = []
    if not installed:
        blockers.append(model_state.get("reason") or "Not installed on this machine")
    if required:
        if not has_gpu:
            blockers.append("Requires a CUDA GPU; none detected")
        elif free is None:
            unknowns.append("VRAM requirement known but free VRAM could not be read")
        elif required > free:
            blockers.append(f"Needs about {required} MB VRAM; {free} MB free")
    size_mb = install.get("size_mb")
    if size_mb and disks.get("free_bytes") is not None and size_mb * 1024 * 1024 > disks["free_bytes"]:
        blockers.append("Not enough free disk space for this model")

    if not installed:
        verdict = "not-installed"
    elif blockers:
        verdict = "incompatible"
    elif unknowns:
        verdict = "unverified"
    else:
        verdict = "compatible"
    return {"model": model.get("id"), "state": verdict,
            "reasons": blockers + unknowns, "blockers": blockers, "unknowns": unknowns,
            "required_vram_mb": required, "free_vram_mb": free,
            "requirement_verified": bool(needs.get("vram_required_verified"))}


_TASKS = {
    "transcription_single": ("asr", ["transcription.single", "transcription"]),
    "transcription_multi": ("asr", ["transcription.multi", "diarization"]),
    "tts": ("tts", ["tts"]),
    "tts_clone": ("tts", ["tts", "voice_clone"]),
    "separation": ("separation", ["separation"]),
    "vision": ("vision", ["video_understanding"]),
}


def recommend(task: str, *, profile_id: str = "balanced", hw: dict | None = None,
              language: str | None = None) -> dict:
    """Rank installed models for a task. Recommendations explain themselves."""
    mapping = _TASKS.get(task)
    if not mapping:
        return {"task": task, "error": f"Unknown task {task!r}",
                "known": sorted(_TASKS)}
    category, required_caps = mapping
    policy = hardware.profile(profile_id)["policy"]
    hw = hw or hardware.scan()
    verdicts = []
    for model in descriptors(category=category):
        caps = set(model.get("capabilities") or [])
        if not all(cap in caps for cap in required_caps):
            continue
        verdict = evaluate(model, hw)
        score = 0
        if verdict["state"] == "compatible":
            score += 100
        elif verdict["state"] == "unverified":
            score += 40
        if language and (language in (model.get("languages") or [])
                         or "auto" in (model.get("languages") or [])):
            score += 15
        elif language and model.get("languages"):
            score -= 30
        if policy.get("require_gpu") and not model.get("hardware", {}).get("device_types"):
            score -= 20
        if policy.get("prefer_low_vram") and (model.get("hardware", {}).get("vram_required_mb") or 0) > 8000:
            score -= 25
        verdicts.append({**verdict, "display": model.get("display"), "score": score,
                         "languages": model.get("languages") or []})
    verdicts.sort(key=lambda row: (-row["score"], str(row.get("model"))))
    return {"task": task, "profile": profile_id, "language": language,
            "requires": {"category": category, "capabilities": required_caps},
            "recommended": verdicts[0]["model"] if verdicts and verdicts[0]["score"] > 0 else None,
            "candidates": verdicts,
            "policy": policy}


def validate_parameters(model_id: str, values: dict) -> dict:
    """Check parameters against the descriptor's declared schema."""
    model = find(model_id)
    if not model:
        return {"ok": False, "code": "MODEL_UNKNOWN", "reason": f"Unknown model {model_id!r}"}
    schema = model.get("parameters") or {}
    unknown = sorted(key for key in values if key not in schema)
    if unknown:
        return {"ok": False, "code": "MODEL_PARAMETER_UNKNOWN",
                "reason": f"{model_id} does not accept: {', '.join(unknown)}",
                "accepted": sorted(schema)}
    problems = []
    normalised = {}
    for key, value in values.items():
        spec = schema[key]
        kind = spec.get("type")
        try:
            if kind in ("integer", "number"):
                number = float(value)
                if kind == "integer" and number != int(number):
                    raise ValueError("must be a whole number")
                low, high = spec.get("min"), spec.get("max")
                if low is not None and number < low:
                    raise ValueError(f"minimum {low}")
                if high is not None and number > high:
                    raise ValueError(f"maximum {high}")
                normalised[key] = int(number) if kind == "integer" else number
            elif kind == "boolean":
                normalised[key] = bool(value)
            elif kind == "select":
                if value not in (spec.get("options") or []):
                    raise ValueError(f"choose one of {spec.get('options')}")
                normalised[key] = value
            elif kind == "text":
                text = str(value)
                limit = spec.get("max_length")
                if limit and len(text) > limit:
                    raise ValueError(f"at most {limit} characters")
                normalised[key] = text
            else:
                normalised[key] = value
        except (TypeError, ValueError) as exc:
            problems.append({"parameter": key, "reason": str(exc)})
    if problems:
        return {"ok": False, "code": "MODEL_PARAMETER_INVALID", "problems": problems}
    return {"ok": True, "model": model_id, "values": normalised, "deferred": False}


def summary() -> dict:
    rows = descriptors()
    statuses = [str((row.get("install") or {}).get("status") or "unknown") for row in rows]
    return {
        "models": rows,
        "count": len(rows),
        "categories": {category: [row["id"] for row in rows if row.get("category") == category]
                       for category in CATEGORIES},
        "capabilities": capabilities.manifest()["implemented"],
        "manifest": {"schema": manifest_document().get("schema"),
                     "path": str(MANIFEST_PATH),
                     "error": manifest_document().get("error"),
                     "count": len(manifest_models())},
        "install_counts": {state: statuses.count(state) for state in sorted(set(statuses))},
    }
