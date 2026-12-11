"""Capabilities for installed, wired transcription engines."""
from pathlib import Path
import sys
from ..models import load_config, paths_cfg
from ..paths import excluded_asr_engines, not_included_reason
from ..project import ProjectError

DEFAULTS = {"single": "sensevoice", "multi": "moss"}
SOURCE_LANGUAGES = ("auto", "zh", "en", "yue", "ja", "ko")
# The installed MOSS model accepts an optional transcription-language hint.
# List the verified Hindi route and languages covered by upstream evaluations.
MOSS_LANGUAGES = {
    "auto": "Auto Detect", "hi": "Hindi", "en": "English", "zh": "Chinese",
    "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
    "es": "Spanish", "ja": "Japanese", "ko": "Korean", "ru": "Russian",
    "th": "Thai", "vi": "Vietnamese", "tl": "Tagalog", "ur": "Urdu", "tr": "Turkish",
}


def source_language(project):
    return project.get("asr_language") or project.get("languages", {}).get("source") or "auto"


def engines():
    cfg = load_config().get("asr") or {}
    sensevoice, moss = cfg.get("sensevoice") or {}, cfg.get("moss") or {}
    registrations = (
        ("sensevoice", "SenseVoice + WhisperX", False, True, list(SOURCE_LANGUAGES),
         {"Python": paths_cfg().get("voxcpm_python") or sys.executable,
          "SenseVoice weights": Path(sensevoice["model"]) / "model.pt" if sensevoice.get("model") else None,
          "VAD weights": Path(sensevoice["vad_model"]) / "model.pt" if sensevoice.get("vad_model") else None}),
        ("moss", "MOSS", True, False, list(MOSS_LANGUAGES),
         {"Python": moss.get("python") or sys.executable, "MOSS weights": next(Path(moss["model_dir"]).glob("*.safetensors"), None) if moss.get("model_dir") else None,
          "MOSS worker": Path(__file__).resolve().parents[1] / "worker/moss_runner.py"}),
    )
    excluded = excluded_asr_engines()
    rows = []
    for key, label, diarization, alignment, languages, required in registrations:
        if key in excluded:
            # Shipped on purpose but not included in this distribution.
            rows.append({"id": key, "label": label, "transcription": True,
                         "diarization": diarization, "word_alignment": alignment,
                         "timestamp_granularity": "word_if_aligned" if alignment else "turn",
                         "languages": languages, "device": "cuda", "installed": False, "available": False,
                         "reason": not_included_reason(),
                         "next_action": "Use an engine included in this package, or request the full model set."})
            continue
        missing = [name for name, path in required.items() if not path or not Path(path).exists()]
        hint = ("Set [paths].voxcpm_python and [asr.sensevoice].model and vad_model in prepare.toml."
                if key == "sensevoice" else "Set [asr.moss].python and model_dir in prepare.toml.")
        rows.append({
            "id": key, "label": label, "transcription": True, "diarization": diarization,
            "word_alignment": alignment, "timestamp_granularity": "word_if_aligned" if alignment else "turn",
            "languages": languages, "device": "cuda",
            "installed": not any("weights" in name for name in missing),
            "available": not missing,
            "reason": f"Missing {', '.join(missing)}." if missing else None,
            "next_action": hint if missing else None,
        })
    return rows


def compatible(engine, mode, language=None, *, installed=False):
    candidate = next((item for item in engines() if item["id"] == engine), None)
    if not candidate or (mode == "multi" and not candidate["diarization"]):
        raise ProjectError("ASR_WORKFLOW_INCOMPATIBLE", "Multi Voice requires an ASR engine with speaker-turn diarization."
                           if mode == "multi" else f"Unsupported ASR engine: {engine}.")
    if language and language not in candidate["languages"]:
        raise ProjectError("ASR_LANGUAGE_UNSUPPORTED", f"{candidate['label']} does not support {language}.")
    if installed and not candidate["available"]:
        raise ProjectError("ASR_RUNTIME_MISSING", f"{candidate['label']}. {candidate.get('reason') or 'Unavailable.'}",
                           candidate.get("next_action") or "Check Models for installation requirements.")
    return candidate
