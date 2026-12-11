"""Real adapter capabilities, project settings and unambiguous voice resolution."""

from __future__ import annotations
import math
from pathlib import Path
from ..project import ProjectError
from ..hashing import sha256_file


def number(label, default, low, high, step=1):
    return dict(
        label=label,
        default=default,
        min=low,
        max=high,
        step=step,
        type="integer" if isinstance(default, int) else "number",
    )


def boolean(label, default):
    return dict(label=label, default=default, type="boolean")


def choice(label, default, values):
    return dict(label=label, default=default, type="select", options=values)


# Supported by the installed APIs. Bounds are conservative UI/adapter limits.
SCHEMAS = {
    "libra": {
        "style": choice("Speaking style", "default", ["default", "warm", "cheerful", "excited", "sad",
                        "frightened", "calm", "serious", "wry", "tender", "whispering", "dramatic", "documentary"]),
        "pace": choice("Pace", "normal", ["normal", "slow", "fast"]),
        "seed": number("Seed", 0, 0, 2147483647),
        "gap": number("Sentence gap (s)", 0.3, 0.0, 2.0, 0.05),
    },
    "voxcpm2": {
        "seed": number("Seed", 123, 0, 2147483647),
        "cfg_value": number("Guidance (CFG)", 2.5, 1.0, 5.0, 0.1),
        "timesteps": number("Inference steps", 25, 4, 100),
        "normalize": boolean("Normalize text", True),
        "control_instr": dict(
            label="Delivery instruction", type="text", default="", max_length=200
        ),
    },
    "kitten_tts2": {
        "preset": choice("Decode preset", "stable", ["stable", "expressive"]),
        "seed": number("Seed", 123, 0, 2147483647),
        "temperature": number("Temperature", 0.8, 0.05, 2.0, 0.05),
        "top_p": number("Top-p", 0.8, 0.05, 1.0, 0.05),
        "top_k": number("Top-k", 50, 1, 200),
        "max_new_tokens": number("Maximum audio tokens", 1000, 50, 2000),
        "normalize": boolean("Normalize text", False),
        "use_reference_prompt": boolean("Use reference prompt", True),
    },
    "fish_drama3": {
        "seed": number("Seed", 123, 0, 2147483647),
        "max_tokens": number("Maximum audio frames", 300, 50, 1500),
        "temperature": number("Temperature", 1.0, 0.0, 2.0, 0.05),
        "top_p": number("Top-p", 0.9, 0.05, 1.0, 0.05),
        "top_k": number("Top-k", 4097, 1, 4097),
        "text_chunk_mode": choice(
            "Text chunking", "tag_aware", ["tag_aware", "endline"]
        ),
        "text_chunk_size": number("Chunk characters", 128, 32, 512),
    },
    "maya2": {
        "seed": number("Seed", 123, 0, 2147483647),
        "temperature": number("Temperature", 0.9, 0.05, 2.0, 0.05),
        "top_p": number("Top-p", 1.0, 0.05, 1.0, 0.05),
        "top_k": number("Top-k", 64, 1, 2049),
        "repetition_penalty": number("Repetition penalty", 0.8, 0.0, 5.0, 0.1),
        "max_frames": number("Maximum audio frames", 1500, 100, 3000),
        "normalize": boolean("Normalize text", True),
    },
}


def schema_for(engine):
    from .tts_engines import get, is_cloud
    return ((get(engine) or {}).get("settings_schema") or {}) if is_cloud(engine) else SCHEMAS.get(engine, {})


def validate_params(engine, values):
    from .tts_engines import get
    if get(engine) is None:
        raise ProjectError("TTS_ENGINE_UNKNOWN", f"Unsupported engine: {engine}")
    out = {}
    schema = schema_for(engine)
    for key, value in values.items():
        spec = schema.get(key)
        if not spec:
            raise ProjectError(
                "TTS_PARAMETER_UNKNOWN", f"{engine} does not support {key}"
            )
        kind = spec["type"]
        if kind == "boolean":
            valid = isinstance(value, bool)
        elif kind in ("number", "integer"):
            valid = (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and spec["min"] <= value <= spec["max"]
                and (kind != "integer" or int(value) == value)
            )
        elif kind == "select":
            valid = value in spec["options"]
        else:
            valid = isinstance(value, str) and len(value) <= spec["max_length"]
        if not valid:
            raise ProjectError(
                "TTS_PARAMETER_INVALID", f"Invalid {engine} {key}: {value!r}"
            )
        out[key] = int(value) if kind == "integer" else value
    return out


def combination_error(engine, params):
    if engine == "libra" and params.get("style") == "default" and params.get("pace") != "normal":
        return "Choose a speaking style to use Slow or Fast pace."
    return None


def require_valid_combination(engine, params):
    if error := combination_error(engine, params):
        raise ProjectError("TTS_PARAMETER_INVALID", error)


def options_for(engine, proj):
    from .tts_engines import get

    spec = get(engine)
    if spec is None:
        raise ProjectError("TTS_ENGINE_UNKNOWN", f"Unsupported engine: {engine}")
    saved = dict((proj.get("tts_options") or {}).get(engine) or {})
    default_mode = (
        "clone"
        if not spec.get("builtin_voices") or (not spec.get("cloud") and (proj.get("voice") or {}).get("ref_wav"))
        else "builtin"
    )
    mode = saved.get("voice_mode") or (default_mode if spec.get("cloning") else "builtin")
    if (
        mode not in ("clone", "builtin")
        or (mode == "clone" and not spec.get("cloning"))
        or (mode == "builtin" and not spec.get("builtin_voices"))
    ):
        raise ProjectError(
            "VOICE_MODE_UNSUPPORTED", f"{engine} does not support voice mode {mode}"
        )
    roster = spec.get("builtin_voices") or []
    builtin = (
        saved.get("builtin_voice")
        or (
            proj.get("tts_builtin_voice")
            if proj.get("tts_builtin_voice") in roster
            else None
        )
        or (roster[0] if roster else None)
    )
    if builtin and builtin not in roster:
        raise ProjectError("VOICE_UNKNOWN", f"{builtin!r} is not a {engine} voice")
    params = {k: v["default"] for k, v in schema_for(engine).items()}
    if "seed" in params and engine != "libra":
        params["seed"] = int((proj.get("settings") or {}).get("seed", 123))
    if engine == "kitten_tts2":
        params["preset"] = (proj.get("settings") or {}).get("kitten_preset", "stable")
    params.update(validate_params(engine, saved.get("params") or {}))
    return {
        "voice_mode": mode,
        "builtin_voice": builtin if mode == "builtin" else None,
        "reference_text": saved.get("reference_text"),
        "params": params,
    }


def requires_reference_text(engine):
    from .tts_engines import is_cloud
    return not is_cloud(engine)


def resolve_voice(engine, proj):
    opt = options_for(engine, proj)
    if opt["voice_mode"] == "builtin":
        return dict(
            mode="builtin",
            builtin=opt["builtin_voice"],
            profile=None,
            ref_wav=None,
            ref_sha256=None,
            ref_text="",
        )
    lib = proj.get("voice") or {}
    path = Path(lib.get("ref_wav") or "")
    if not lib.get("ref_wav") or not path.is_file():
        raise ProjectError(
            "VOICE_REF_MISSING",
            f"{engine} clone mode requires a saved reference; no default voice will be substituted.",
        )
    text = (
        opt.get("reference_text")
        if opt.get("reference_text") is not None
        else lib.get("ref_text") or ""
    ).strip()
    if not text and requires_reference_text(engine):
        raise ProjectError(
            "REFERENCE_TEXT_REQUIRED",
            f"{engine} clone mode needs the reference transcript.",
        )
    digest = sha256_file(path)
    if lib.get("ref_sha256") and digest != lib["ref_sha256"]:
        raise ProjectError(
            "REFERENCE_CHANGED",
            "Reference audio fingerprint changed. Re-select the saved profile before generating.",
        )
    return dict(
        mode="clone",
        builtin=None,
        profile=lib.get("profile"),
        ref_wav=str(path),
        ref_sha256=digest,
        ref_text=text,
    )


def update_options(engine, proj, patch, reset=False):
    from .tts_engines import get

    if get(engine) is None:
        raise ProjectError(
            "TTS_ENGINE_UNAVAILABLE", f"{engine} is not a supported engine"
        )
    if set(patch) - {"voice_mode", "builtin_voice", "reference_text", "params"}:
        raise ProjectError("TTS_PARAMETER_UNKNOWN", "Unknown engine settings field")
    saved = {} if reset else dict((proj.get("tts_options") or {}).get(engine) or {})
    if "params" in patch:
        saved["params"] = {
            **(saved.get("params") or {}),
            **validate_params(engine, patch["params"]),
        }
    for key in ("voice_mode", "builtin_voice", "reference_text"):
        if key in patch:
            saved[key] = patch[key]
    if saved.get("voice_mode") == "clone" and patch.get("builtin_voice"):
        raise ProjectError(
            "VOICE_CONFLICT", "Clone mode cannot also select a built-in voice"
        )
    if saved.get("voice_mode") == "clone":
        saved["builtin_voice"] = None
    if saved.get("reference_text") is not None and (
        not isinstance(saved["reference_text"], str)
        or len(saved["reference_text"]) > 4000
    ):
        raise ProjectError(
            "REFERENCE_TEXT_INVALID",
            "Reference transcript must be text, up to 4000 characters",
        )
    all_options = dict(proj.get("tts_options") or {})
    all_options[engine] = saved
    candidate = {**proj, "tts_options": all_options}
    options = options_for(engine, candidate)
    require_valid_combination(engine, options["params"])
    return all_options
