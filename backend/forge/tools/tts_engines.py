"""tts_engines — unified multi-engine TTS adapter (registry + dispatch).

VoxCPM2 keeps its dedicated path in tts.py; the engines below plug into the same
take artifacts (takes/audio/<lid>.wav + takes/<lid>.json) and the same downstream
timing/mix pipeline. Adapters never fall back silently to a different engine.
"""

from __future__ import annotations
import json
import os
import subprocess
import time
from pathlib import Path

from ..paths import model_storage, package_root
from ..project import ProjectError, load_state
from ..models import paths_cfg, nvidia_smi_free_mb

# ---------------------------------------------------------------- registry

HINDI_KITTEN_VOICES = [
    "Hindi",
    "HindiBollywoodDrama",
    "HindiCollegeFriends",
    "HindiDadiKahani",
    "HindiYogaTeacher",
]

MAYA2_VOICES = [
    "Ahana",
    "Vaidehi",
    "Malini",
    "Charvi",
    "Jahnavi",
    "Anirban",
    "Nakul",
    "Vasant",
    "Siddhant",
    "Satvik",
    "Abhay",
    "Nivedita",
    "Ishwari",
    "Ritvik",
    "Vrinda",
    "Sreekar",
    "Kayal",
    "Shaunak",
    "Akshat",
    "Tanushree",
]

ENGINES: dict[str, dict] = {
    "libra": {
        "display": "Libra TTS · 0.3B",
        "languages": "en zh ja ko de fr es it pt ru ar hi pa bn ur id".split(),
        "cloning": False,
        "builtin_voices": ["nina", "sofia", "aliya", "maya", "omar", "jon", "bob", "sam"],
        "sample_rate": 24000,
        "vram_mb": 3400,
        "kind": "worker",
    },
    "voxcpm2": {
        "display": "VoxCPM2",
        "languages": ["zh", "hi", "en"],
        "cloning": True,
        "builtin_voices": None,
        "vram_mb": 8000,
        "kind": "worker",
    },
    "kitten_tts2": {
        "display": "KittenTTS 2",
        "languages": ["hi", "en"],
        "cloning": True,
        "builtin_voices": HINDI_KITTEN_VOICES,
        "vram_mb": 4500,
        "kind": "worker",
    },
    "fish_drama3": {
        "display": "Fish Audio Drama 3",
        "languages": ["auto"],
        "cloning": True,
        "builtin_voices": None,
        "vram_mb": 14000,
        "kind": "server",
    },
    "maya2": {
        "display": "Maya 2 Native",
        "languages": [
            "as",
            "bn",
            "en",
            "gu",
            "hi",
            "kn",
            "ml",
            "mr",
            "or",
            "pa",
            "ta",
            "te",
        ],
        "cloning": True,
        "builtin_voices": MAYA2_VOICES,
        "vram_mb": 9200,
        "kind": "worker",
    },
}

# Engines that are discovered but NOT usable yet, with precise reasons.
UNAVAILABLE: dict[str, str] = {
    "omnivoice": "No installed adapter for OmniVoice.",
    "moss_tts_v15": "No installed adapter for MOSS TTS v1.5.",
}


def get(engine_id: str) -> dict | None:
    if is_cloud(engine_id):
        from . import cloud_tts
        return cloud_tts.spec(engine_id)
    return ENGINES.get(engine_id)


def is_cloud(engine_id) -> bool:
    return isinstance(engine_id, str) and engine_id.startswith("cloud-")


def uses_presets(engine_id, project) -> bool:
    if preset_only(engine_id):
        return True
    spec = get(engine_id) if is_cloud(engine_id) else None
    if not spec or not spec["builtin_voices"]:
        return False
    saved = ((project.get("tts_options") or {}).get(engine_id) or {}).get("voice_mode")
    return saved != "clone"


def preset_only(engine_id: str) -> bool:
    spec = get(engine_id) or {}
    return bool(spec.get("builtin_voices")) and not spec.get("cloning")


def libra_paths() -> tuple[Path, Path]:
    cfg = _cfg()
    return (Path(cfg.get("libra_python", package_root() / "runtimes/libra/Scripts/python.exe")),
            Path(cfg.get("libra_model", model_storage() / "Libra-TTS")))


def known_ids() -> list[str]:
    return list(ENGINES) + list(UNAVAILABLE)


# ---------------------------------------------------------------- paths


def _cfg() -> dict:
    return paths_cfg()


def _kitten_paths() -> tuple[Path, Path, Path, Path]:
    cfg = _cfg()
    root = Path(cfg.get("kitten_tts2_root", package_root() / "models/KittenTTS2"))
    py = Path(cfg.get("kitten_tts2_python", root / ".venv" / "Scripts" / "python.exe"))
    model = Path(cfg.get("kitten_tts2_model", root / "models" / "kitten-tts-2"))
    hf_home = Path(cfg.get("kitten_tts2_hf_home", root / "models" / "hf-cache"))
    return py, model, hf_home, root


def _maya2_paths() -> tuple[Path, Path, str]:
    cfg = _cfg()
    root = Path(cfg.get("maya2_root", package_root() / "models/Maya2Native"))
    py = Path(cfg.get("maya2_python", root / ".venv" / "Scripts" / "python.exe"))
    hf_home = Path(cfg.get("maya2_hf_home", root / "hf-cache"))
    model_id = str(cfg.get("maya2_model_id", "maya-research/maya2-native"))
    return py, hf_home, model_id


def _fish_paths() -> tuple[Path, Path]:
    from .. import fish_runtime
    return fish_runtime.fish_paths()


def _maya2_snapshot_exists(hf_home: Path) -> bool:
    try:
        snaps = list(
            (
                hf_home / "hub" / "models--maya-research--maya2-native" / "snapshots"
            ).glob("*")
        )
        return any(s.is_dir() and any(s.iterdir()) for s in snaps)
    except Exception:
        return False


# ---------------------------------------------------------------- availability


def _required_mb(engine_id: str, spec: dict) -> int:
    """VRAM estimate for an engine.

    The static spec is the fallback; a machine/package config may state a
    measured value (the registry entry `vram_mb`). The estimate stays advisory:
    it never hides or disables an installed engine.
    """
    from ..models import get as registry_get
    entry = registry_get(engine_id) or {}
    try:
        value = int(entry.get("vram_mb") or spec.get("vram_mb"))
    except (TypeError, ValueError):
        value = int(spec.get("vram_mb") or 0)
    return value


def availability(engine_id: str) -> dict:
    if is_cloud(engine_id):
        spec = get(engine_id) or {}
        available = spec.get("available", False)
        return {"available": available, "installed": available, "runtime_exists": True,
                "status": "available" if available else "unavailable", "resident": False,
                "reason": spec.get("reason") or (None if available else "Configure this cloud model in Models.")}
    """Probe (fast, no model load): what is true about this engine right now?

    ARCHITECTURE (owner rule, 2026-11-12): a VRAM *estimate* is advisory only.
    It must never hide an installed model, disable its selection, or block a
    manual Load. The axes are deliberately separate:

      available  -> SELECTABLE: the runtime and model files are present.
                    NEVER false because of free VRAM.
      installed  -> model/runtime files exist on disk.
      resident   -> the model is actually loaded in memory right now
                    (None when the runtime does not expose residency).
      vram_ok    -> advisory: free VRAM >= estimated requirement.
      status     -> display state: ready | loaded | marginal-vram | blocked-vram
                    | missing-runtime | missing-model | unsupported | unknown-engine.
      warning    -> advisory text (e.g. low VRAM). Never a refusal.
      reason     -> a REAL problem only (missing files / unsupported engine).

    A low-VRAM engine stays visible and loadable: the explicit Load attempts the
    real load and the runtime's actual error (e.g. CUDA out of memory) is reported.
    """
    spec = ENGINES.get(engine_id)
    if spec is None:
        reason = UNAVAILABLE.get(engine_id, "unknown engine")
        return {"available": False, "reason": reason, "status": "unsupported",
                "next_action": "Choose a supported engine.",
                "installed": False, "runtime_exists": False, "vram_total_mb": None,
                "resident": None, "vram_ok": None, "warning": None,
                "capability": {"retention": False, "manual_lifecycle": False}}
    from ..paths import excluded_engines, not_included_reason
    if engine_id in excluded_engines():
        # This distribution deliberately ships a reduced model set. The engine
        # stays visible and is reported honestly - never "ready", never loaded.
        reason = not_included_reason()
        return {"available": False, "reason": reason, "status": "not-included",
                "next_action": "Use an engine included in this package, or request the full model set.",
                "installed": False, "runtime_exists": False, "vram_total_mb": None,
                "resident": None, "vram_ok": None, "warning": None,
                "capability": {"retention": False, "manual_lifecycle": False}}
    try:
        gpu = models_gpu_total_mb()
    except Exception:
        gpu = None
    free = nvidia_smi_free_mb()
    # Profile-aware requirement for Fish: the estimate follows the effective CPU-offload
    # profile, anchored to measured peaks (8-layer: 14,000 historical estimate;
    # >=17 layers e.g. 24: measured peak 11,827 -> 12,000 cap). Production default
    # (no env override) is unchanged at 14,000.
    need = _fish_required_mb() if engine_id == "fish_drama3" else _required_mb(engine_id, spec)
    retention_cap = {"retention": True, "manual_lifecycle": True,
                     "note": "Model stays resident until you explicitly unload it (Models dialog > Unload)."}

    def _availability(*, runtime_ok: bool, model_ok: bool, retention: bool = False,
                      loaded_ok: bool = False, marginal_ok: bool = False,
                      resident: bool | None = None,
                      extra_note: str | None = None) -> dict:
        ok = bool(runtime_ok and model_ok)
        vram_ok = True if free is None else free >= need
        if not ok:
            status = "missing-runtime" if not runtime_ok else "missing-model"
            reason = extra_note or f"{engine_id} runtime/model not found"
            next_action = "Fix the reported runtime/model path, or choose another engine."
            loaded = False
            warning = None
        elif loaded_ok:
            status = "loaded"
            reason = None
            next_action = None
            loaded = True
            warning = None
        elif not vram_ok:
            # Advisory only: the model stays visible, selectable and loadable.
            status = "marginal-vram" if marginal_ok else "blocked-vram"
            reason = None
            next_action = None
            loaded = False
            warning = (f"Free VRAM is {free:,} MiB; {spec['display']} estimates ~{need:,} MiB. "
                       f"The load is still attempted — if the runtime cannot allocate, "
                       f"the real error (e.g. CUDA out of memory) is reported.")
        else:
            status = "ready"
            reason = None
            next_action = None
            loaded = False
            warning = None
        note = ('Reusing loaded model already in GPU memory' if loaded
                else ('Reusing loaded VoxCPM2' if engine_id == 'voxcpm2' and _voxcpm_retained()
                      else (reason if not ok else None)))
        return {"available": bool(ok),          # SELECTABLE — never gated by VRAM
                "installed": bool(ok),
                "runtime_exists": bool(runtime_ok),
                "resident": (True if loaded else resident),
                "usable_now": bool(ok and (loaded or vram_ok)),
                "vram_ok": bool(vram_ok),
                "reason": reason, "status": status,
                "next_action": next_action,
                "warning": warning,
                "note": note,
                "vram_free_mb": free, "vram_required_mb": need, "vram_total_mb": gpu,
                "vram_soft_margin_mb": vram_soft_margin_mb(),
                "offload": ({"cpu_expert_layers": _fish_cpu_layers(),
                             "profile": ("production-8-layer" if _fish_cpu_layers() <= 8 else f"qa-{_fish_cpu_layers()}-layer-override")}
                            if engine_id == "fish_drama3" else None),
                "capability": {**retention_cap, "retention": bool(retention)}}

    if engine_id == "voxcpm2":
        cfg = _cfg()
        py = Path(cfg.get("voxcpm_python", package_root() / "runtimes/voxcpm/Scripts/python.exe"))
        model = Path(cfg.get("voxcpm_model", package_root() / "models/VoxCPM2"))
        files_ok = py.is_file() and model.is_dir()
        return _availability(runtime_ok=py.is_file(), model_ok=model.is_dir(), retention=True,
                             loaded_ok=files_ok and _voxcpm_retained(),
                             extra_note=None if files_ok else "VoxCPM2 runtime/model not found")
    if engine_id == "libra":
        py, model = libra_paths()
        packages = py.parent.parent / "Lib/site-packages"
        runtime = py.is_file() and all((packages / file).is_file()
                                      for file in ("libra_tts/api.py", "torch/version.py"))
        weights = all((model / name).is_file() for name in ("model.safetensors", "codec.safetensors",
                      "config.json", "tokenizer.json", "frontend/en_lexicon.tsv",
                      "frontend/en_acronyms.txt", "frontend/zh_rare_tokens.json"))
        state = _availability(runtime_ok=runtime, model_ok=weights,
                              extra_note=f"Libra CUDA runtime or model incomplete ({py} / {model})")
        state["capability"] = {"retention": False, "manual_lifecycle": False,
                               "note": "The CUDA worker releases the model after each batch."}
        return state
    if engine_id == "kitten_tts2":
        py, model, hf_home, _ = _kitten_paths()
        return _availability(runtime_ok=py.is_file(), model_ok=model.is_dir(), retention=False,
                             extra_note=(f"KittenTTS2 runtime missing ({py})" if not py.is_file()
                                         else f"KittenTTS2 model missing ({model})"))
    if engine_id == "fish_drama3":
        exe, model = _fish_paths()
        files_ok = exe.is_file() and model.is_file()
        margin = vram_soft_margin_mb()
        marginal = (files_ok and free is not None and free < need and not _fish_loaded()
                    and (need - free) <= margin)
        return _availability(runtime_ok=exe.is_file(), model_ok=model.is_file(), retention=True,
                             loaded_ok=files_ok and _fish_loaded(),
                             marginal_ok=marginal,
                             extra_note=(f"Fish-Drama3 runtime missing ({exe} / {model})")
                             if not files_ok else None)
    if engine_id == "maya2":
        py, hf_home, _ = _maya2_paths()
        snap = _maya2_snapshot_exists(hf_home)
        return _availability(runtime_ok=py.is_file(), model_ok=snap, retention=False,
                             extra_note=((f"Maya2Native venv/model cache incomplete ({py} / {hf_home})")
                                         if not snap else f"Maya2Native venv missing ({py})"))
    return {"available": False, "reason": "unknown engine", "status": "unknown-engine",
            "next_action": "Choose a supported engine.",
            "installed": False, "runtime_exists": False, "vram_total_mb": gpu,
            "capability": {"retention": False, "manual_lifecycle": False}}


def models_gpu_total_mb() -> int | None:
    from ..models import gpu_info
    info = gpu_info() or {}
    return info.get('memory_total_mb')


def missing_reason(av: dict) -> str | None:
    """A REAL blocker for using this engine right now, or None.

    Only missing runtime/model files and unsupported engines block. A VRAM
    estimate never blocks: the load/generation is attempted and the runtime's
    actual error (e.g. CUDA out of memory) is what the user sees.
    """
    if not av:
        return "Engine runtime is not available."
    status = av.get("status")
    if status in ("missing-runtime", "missing-model", "unsupported", "unknown-engine"):
        return av.get("reason") or "Engine runtime or model files are missing."
    return None


# Soft margin for estimated VRAM requirements. A tiny deficit must never block a load
# "solely because of an estimated threshold": within this margin the REAL GPU inference
# (or, for a Load click, the server start) decides. Beyond the margin a load is refused
# with the real numbers.
FISH_VRAM_SOFT_MARGIN_MB = 64

def vram_soft_margin_mb() -> int:
    try:
        value = int(_cfg().get("vram_soft_margin_mb", FISH_VRAM_SOFT_MARGIN_MB))
    except Exception:
        value = FISH_VRAM_SOFT_MARGIN_MB
    # Hard cap: never soften beyond the documented 64 MiB budget.
    return max(0, min(value, FISH_VRAM_SOFT_MARGIN_MB))


def _fish_cpu_layers() -> int:
    try:
        return int(os.environ.get("FORGE_FISH_CPU_EXPERT_LAYERS", "8"))
    except ValueError:
        return 8


def _fish_required_mb() -> int:
    """VRAM requirement estimate for the effective Fish CPU-offload profile.

    Anchors: 8 layers (production default) keeps the historical 14,000 MiB figure;
    >=17 layers (e.g. the 24-layer 16 GB profile, measured peak 11,827 MiB) estimates
    12,000 MiB. Interpolated conservatively otherwise. This is an estimate, not a
    bypass: beyond the 64 MiB soft margin the caller still refuses honestly, and any
    failure during real inference is caught and reported as GPU_INSUFFICIENT.
    """
    layers = _fish_cpu_layers()
    if layers <= 8:
        return 14000
    if layers <= 16:
        return 13000
    return 12000


def _voxcpm_retained() -> bool:
    from .. import model_runtime
    return bool(model_runtime.proc and model_runtime.proc.poll() is None and model_runtime.status == 'loaded')


def _fish_loaded() -> bool:
    try:
        from .. import fish_runtime
        s = fish_runtime.status()
        if s.get('state') in ('loaded', 'shared'):
            res = s.get('residency')
            if res == 'resident':
                return True
            if res == 'not-loaded':
                # Server up but model not resident — the first inference pays the cold load.
                # Availability falls through to the real free-VRAM gate instead of claiming ready.
                return False
            # residency unknown: fall back to health (historical behavior)
            return True
        return False
    except Exception:
        return False


def engine_info() -> list[dict]:
    from .tts_config import SCHEMAS

    out = []
    for eid, spec in ENGINES.items():
        av = availability(eid)
        out.append(
            {
                "id": eid,
                "display": spec["display"],
                "languages": spec["languages"],
                "cloning": spec["cloning"],
                "builtin_voices": spec["builtin_voices"],
                "vram_mb": spec["vram_mb"],
                "available": av["available"],
                "selectable": av["available"],
                "installed": av.get("installed"),
                "resident": av.get("resident"),
                "vram_ok": av.get("vram_ok"),
                "usable_now": av.get("usable_now"),
                "warning": av.get("warning"),
                "reason": av.get("reason") or av.get("note"),
                "status": av.get("status"),
                "next_action": av.get("next_action"),
                "installed": av.get("installed"),
                "runtime_exists": av.get("runtime_exists"),
                "vram_free_mb": av.get("vram_free_mb"),
                "vram_total_mb": av.get("vram_total_mb"),
                "vram_required_mb": av.get("vram_required_mb"),
                "vram_soft_margin_mb": av.get("vram_soft_margin_mb"),
                "offload": av.get("offload"),
                "capability": av.get("capability"),
                "settings_schema": SCHEMAS[eid],
            }
        )
    from . import cloud_tts
    out.extend({"id": eid, **spec, "selectable": spec["available"], "resident": False,
                "installed": spec["available"], "status": "available" if spec["available"] else "unavailable"}
               for eid, spec in cloud_tts.engines())
    return out


def params_for(engine_id: str, proj: dict) -> dict:
    from .tts_config import options_for, require_valid_combination

    params = options_for(engine_id, proj)["params"]
    require_valid_combination(engine_id, params)
    return params


def voice_for(engine_id: str, proj: dict, line_index: int = 0) -> dict:
    from .tts_config import resolve_voice

    return resolve_voice(engine_id, proj)


# ---------------------------------------------------------------- per-speaker voices


def validate_speaker_voices(engine_id: str, mapping) -> dict:
    """Validate a {speaker_ref: builtin_voice} map against the engine roster."""
    spec = get(engine_id)
    if spec is None:
        raise ProjectError(
            "TTS_ENGINE_UNKNOWN", f"unknown engine: {engine_id}"
        )
    roster = spec.get("builtin_voices") or []
    if not roster:
        raise ProjectError(
            "VOICE_MODE_UNSUPPORTED",
            f"{engine_id} has no built-in voice roster for per-speaker mapping",
        )
    if mapping is None:
        return {}
    if not isinstance(mapping, dict) or not mapping:
        raise ProjectError(
            "SPEAKER_VOICES_INVALID", "speaker_voices must be a non-empty object"
        )
    out = {}
    for spk, voice in mapping.items():
        spk, voice = str(spk).strip(), str(voice).strip()
        if not spk or voice not in roster:
            raise ProjectError(
                "VOICE_UNKNOWN",
                f"{voice!r} is not a valid {engine_id} built-in voice (speaker {spk!r})",
                f"Choose from: {', '.join(roster)}",
            )
        out[spk] = voice
    return out


def speaker_voice_map(engine_id: str, proj: dict) -> dict:
    """Resolved per-speaker built-in voice map for this project (may be empty)."""
    mapping = proj.get("speaker_voices")
    if not mapping:
        return {}
    if engine_id != "maya2":
        # VoxCPM2/Fish per-speaker cloning and Kitten multi-voice batches are not implemented;
        # fail loudly instead of silently flattening the cast.
        raise ProjectError(
            "SPEAKER_VOICES_UNSUPPORTED",
            f"per-speaker built-in voices are supported for Maya 2 only; {engine_id} uses one voice",
            "Remove speaker_voices, or switch tts_engine to maya2.",
        )
    return validate_speaker_voices(engine_id, mapping)


# ---------------------------------------------------------------- fish server


# ---------------------------------------------------------------- batch entry


def generate_batch(
    slug: str,
    d: Path,
    engine_id: str,
    todo: list[dict],
    voice: dict,
    proj: dict,
    on_event,
    cancel_check,
    *,
    control_path=None,
):
    """Generate every line in `todo` with the given engine.

    Returns {lid: event} where each event mirrors the VoxCPM worker shape:
    {"ok": bool, "duration_s": float|None, "sample_rate": int|None,
     "code": str|None, "reason": str|None, "gen_seconds": float|None}
    """
    if is_cloud(engine_id):
        from . import cloud_tts
        return cloud_tts.batch(engine_id, todo, proj, on_event, cancel_check)
    spec = ENGINES.get(engine_id)
    if spec is None:
        raise ProjectError(
            "TTS_ENGINE_UNKNOWN",
            f"unknown TTS engine: {engine_id}",
            "Run `forge models list` to see engines.",
        )
    av = availability(engine_id)
    blocked = missing_reason(av)
    if blocked:
        raise ProjectError(
            "TTS_ENGINE_UNAVAILABLE",
            blocked,
            "Fix the reported runtime/model path, or choose another engine.",
        )
    from ..model_runtime import generation_runtime
    with generation_runtime(engine_id):
        if engine_id == "voxcpm2":
            return _vox_batch(d, todo, proj, on_event, cancel_check, control_path)
        if engine_id == "fish_drama3":
            return _fish_batch(slug, d, todo, voice, proj, on_event, cancel_check, control_path=control_path)
        return _worker_batch(slug, d, engine_id, todo, voice, proj, on_event, cancel_check)


def _vox_batch(folder, todo, project, on_event, cancel_check, control_path):
    from ..worker import spawn
    from . import speech_recipe

    design = project.get("studio_voice_design") is True
    resolved = {"ref_wav": None, "ref_text": ""} if design else voice_for("voxcpm2", project)
    cfg = paths_cfg()
    job = {
        "cmd": "tts_generate",
        "model_dir": cfg["voxcpm_model"],
        "device": "cuda",
        **params_for("voxcpm2", project),
        "ref_wav": resolved["ref_wav"],
        "ref_text": resolved["ref_text"],
        "retry_silent": True,
        "voice_design": design,
        "lines": [],
    }
    if control_path:
        job["control_file"] = str(control_path)
    for chunk in todo:
        line = {key: chunk[key] for key in ("line_id", "text", "out_path", "fingerprint")}
        if chunk.get("_recipe"):
            line["units"] = [
                {**unit, "control_instr": speech_recipe.instruction_for(unit) or None}
                for unit in chunk["_recipe"]["units"]
            ]
        job["lines"].append(line)
    events = {}

    def receive(event):
        if event.get("event") == "line_done":
            events[event["line_id"]] = event
        on_event(event)

    rc = spawn.run_worker(cfg["voxcpm_python"], "forge.worker.gpu_worker", job,
                          folder / "vox.json", receive, timeout_s=7200, cancel_check=cancel_check)
    return {"rc": rc, "events": events}


def _worker_batch(slug, d, engine_id, todo, voice, proj, on_event, cancel_check):
    from ..worker import spawn
    from ..manifest import iso_now

    params = params_for(engine_id, proj)
    voice_cfg = voice_for(engine_id, proj)
    ref = voice_cfg.get("ref_wav")
    smap = speaker_voice_map(engine_id, proj)  # {} unless project uses per-speaker voices
    lines = [
        {
            "line_id": l["line_id"],
            "text": l["text"],
            "out_path": l["out_path"],
            **({"voice": smap[l["speaker_ref"]]} if l.get("speaker_ref") in smap and smap[l["speaker_ref"]] else {}),
            **({"units": [unit for unit in l["_recipe"]["units"]]}
               if l.get("_recipe") and any(
                   u.get("pause_ms_after") or u.get("pre_silence_ms") or u.get("emotion") or u.get("delivery")
                   for u in l["_recipe"]["units"])
               else {}),
        }
        for l in todo
    ]
    results: dict[str, dict] = {}
    job_dir = (
        Path(todo[0]["out_path"]).parent
        if todo[0]["line_id"] == "preview" or slug is None
        else d / "work/jobs"
    )

    if engine_id == "libra":
        py, model = libra_paths()
        language = (proj.get("languages") or {}).get("target")
        job = {"cmd": "libra", "model_dir": str(model), "lang": language, "params": params,
               "lines": [{**line, "voice": item.get("voice") or voice_cfg.get("builtin")}
                         for line, item in zip(lines, todo)]}
        module = "forge.worker.libra_worker"
        job_file = job_dir / "tts_libra.json"
        vtag = "Libra TTS (CUDA)"
    elif engine_id == "kitten_tts2":
        py, model, hf_home, _ = _kitten_paths()
        job = {
            "cmd": "kitten_tts",
            "hf_home": str(hf_home),
            "model_dir": str(model),
            "device": "cuda",
            "target_sample_rate": 48000,
            "lines": lines,
            "voice": {
                "builtin": voice_cfg.get("builtin"),
                "reference": ref,
                "reference_text": voice_cfg.get("ref_text") or None,
            },
            "params": params,
        }
        module = "forge.worker.kitten_tts_worker"
        job_file = job_dir / "tts_kitten.json"
        vtag = f"KittenTTS2 ({voice_cfg.get('builtin') or 'clone:' + str(voice_cfg.get('profile'))})"
    elif engine_id == "maya2":
        py, hf_home, model_id = _maya2_paths()
        lang = (proj.get("languages") or {}).get("target") or "hi"
        job = {
            "cmd": "maya2",
            "hf_home": str(hf_home),
            "model_id": model_id,
            "device": "cuda",
            "lang": lang,
            "target_sample_rate": 48000,
            "lines": lines,
            "voice": {
                "builtin": voice_cfg.get("builtin"),
                "reference": ref,
                "reference_text": voice_cfg.get("ref_text") or None,
            },
            "params": params,
        }
        module = "forge.worker.maya2_worker"
        job_file = job_dir / "tts_maya2.json"
        vtag = f"Maya 2 Native ({voice_cfg.get('builtin') or 'clone:' + str(voice_cfg.get('profile'))})"
    else:
        raise ProjectError(
            "TTS_ENGINE_UNKNOWN",
            f"engine {engine_id} has no worker adapter",
            "Choose voxcpm2, kitten_tts2, fish_drama3 or maya2.",
        )

    def _on_event(ev: dict) -> None:
        et = ev.get("event")
        if et == "line_done":
            lid = ev.get("line_id")
            results[lid] = ev
        elif et == "progress":
            pass
        elif et in ("error", "refusal"):
            results["_fatal"] = ev
        if on_event:
            on_event(ev)

    rc = spawn.run_worker(
        str(py),
        module,
        job,
        job_file,
        _on_event,
        timeout_s=8 * 3600,
        cancel_check=cancel_check,
    )
    fatal = results.pop("_fatal", None)
    if fatal:
        raise ProjectError(
            fatal.get("code", "TTS_FAILED"),
            fatal.get("reason", "engine failed"),
            "Inspect the worker log; see work/jobs/.",
        )
    return {
        "events": results,
        "rc": rc,
        "engine_voice": vtag,
        "params": {
            **params,
            "engine": engine_id,
            "voice_mode": voice_cfg.get("mode"),
            "builtin_voice": voice_cfg.get("builtin"),
            "speaker_voices": smap,
            "reference_sha256": voice_cfg.get("ref_sha256"),
        },
    }


def _fish_batch(slug, d, todo, voice, proj, on_event, cancel_check, *, control_path=None):
    from .. import fish_runtime
    from .. import job_control
    exe, model = _fish_paths()
    voice_cfg = voice_for("fish_drama3", proj) if not (proj.get("dubbing_workflow") == "multi" and proj.get("voice_assignments")) else {"mode": "clone", "profile": None, "ref_wav": None, "ref_sha256": None, "ref_text": "", "builtin": None}
    if voice_cfg.get("mode") == "clone" and not voice_cfg.get("ref_text") and not (proj.get("dubbing_workflow") == "multi" and proj.get("voice_assignments")):
        raise ProjectError(
            "REFERENCE_TEXT_REQUIRED",
            "Fish-Drama3 cloning requires the reference transcript",
            "Fill ref_text in the voice profile and retry.",
        )
    from ..worker.tts_diagnostics import line_seed
    from ..project import ProjectError as _ProjectError

    def _fish_speech_or_raise(port_n, body, timeout_s=900.0):
        try:
            return fish_runtime.speech(port_n, body, timeout_s=timeout_s)
        except Exception as exc:
            msg = str(exc).lower()
            if any(k in msg for k in ("out of memory", "oom", "cuda", "cublas", "memory")):
                raise _ProjectError(
                    "GPU_INSUFFICIENT",
                    f"Fish Drama 3 ran out of GPU memory during inference: {str(exc)[:400]}",
                    "Free VRAM (close other GPU applications) or use a smaller-footprint profile, then retry. "
                    "Model weights were not modified and remain installed.",
                    retryable=True,
                )
            raise

    params = params_for("fish_drama3", proj)
    port = fish_runtime.port()
    d.joinpath("work", "jobs").mkdir(parents=True, exist_ok=True)
    job_dir = (
        Path(todo[0]["out_path"]).parent
        if todo[0]["line_id"] == "preview" or slug is None
        else d / "work/jobs"
    )
    results: dict[str, dict] = {}
    load_start = time.perf_counter()
    ensure = fish_runtime.ensure(job_dir)
    proc = fish_runtime._proc
    if on_event:
        on_event(
            {
                "event": "worker_started",
                "worker_pid": proc.pid if proc else None,
                "worker_module": "audiocpp_server",
                "worker_python": str(exe),
                "requested_engine": "fish_drama3",
                "fish_server_mode": ensure.get("mode"),
            }
        )
    if on_event:
        on_event(
            {
                "event": "server_ready",
                "health_ready_seconds": round(time.perf_counter() - load_start, 3),
                "model_load_status": "waiting_for_first_inference",
                "fish_server_mode": ensure.get("mode"),
            }
        )
    import urllib.error

    cancel_action = {"current": None}

    def _action_now():
        if cancel_check and cancel_check():
            return (job_control.control(slug) if control_path is None else "cancel") or "cancel"
        return None

    fish_runtime.begin_inference()
    try:
        for i, ln in enumerate(todo):
            action = _action_now()
            if action:
                cancel_action["current"] = action
                results["_cancelled"] = action
                break
            lid = ln["line_id"]
            line_voice = ln.get("voice_binding") or voice_cfg
            ref = line_voice.get("ref_wav")
            from . import speech_recipe

            units = (ln.get("_recipe") or {}).get("units") if isinstance(ln.get("_recipe"), dict) else None
            skipped_axes = speech_recipe.unsupported("fish_drama3", ln.get("_recipe"))
            t0 = time.perf_counter()

            def _body(unit_text: str, seed: int) -> dict:
                body = {
                    "model": "drama3",
                    "input": unit_text,
                    "response_format": "wav",
                    "max_tokens": int(params.get("max_tokens", 300)),
                    "seed": seed,
                }
                body["options"] = {
                    k: params[k]
                    for k in (
                        "temperature",
                        "top_p",
                        "top_k",
                        "text_chunk_mode",
                        "text_chunk_size",
                    )
                }
                if ref:
                    body["voice_ref"] = str(ref).replace("\\", "/")
                    body["reference_text"] = line_voice["ref_text"]
                return body

            base_seed = line_seed(params.get("seed", 123), lid, i)
            applied = None
            if units:
                import io

                import numpy as np
                import soundfile as sf

                parts: list = []
                unit_bodies = []
                sample_rate = None
                for ui, unit in enumerate(units):
                    prefix = speech_recipe.directive_prefix(unit, "fish_drama3")
                    unit_text = (prefix + unit["text"]).strip()
                    body = _body(unit_text, base_seed + ui)
                    status, payload, headers = _fish_speech_or_raise(port, body, timeout_s=900)
                    if "audio/" not in headers.get("content-type", ""):
                        raise ProjectError(
                            "TTS_RESPONSE_INVALID",
                            "Fish server did not return audio for a recipe unit; no WAV will be published.",
                            "Fish the corpus raw if this is the first effort; if it persists, report the line.",
                        )
                    arr, sr = sf.read(io.BytesIO(payload), dtype="float32", always_2d=False)
                    if arr.ndim == 2:
                        arr = arr.mean(axis=1)
                    if sample_rate is None:
                        sample_rate = sr
                    elif sr != sample_rate:
                        raise ProjectError("TTS_RESPONSE_INVALID",
                                           f"Fish returned mixed sample rates ({sample_rate} vs {sr}).",
                                           "Report this line; the splice cannot mix rates.")
                    if unit.get("pre_silence_ms"):
                        parts.append(np.zeros(speech_recipe.silence_samples(int(unit["pre_silence_ms"]), sample_rate), dtype=np.float32))
                    parts.append(arr)
                    if unit.get("pause_ms_after"):
                        parts.append(np.zeros(speech_recipe.silence_samples(int(unit["pause_ms_after"]), sample_rate), dtype=np.float32))
                    unit_bodies.append(body)
                merged = np.concatenate(parts) if parts else np.zeros(sample_rate or 48000, dtype=np.float32)
                bio = io.BytesIO()
                sf.write(bio, merged, sample_rate or 48000, format="WAV", subtype="PCM_16")
                payload = bio.getvalue()
                headers = {"content-type": "audio/wav"}
                applied = {"units": unit_bodies, "spliced": True, "sample_rate": sample_rate}
            else:
                body = _body(ln["text"], base_seed)
                try:
                    status, payload, headers = _fish_speech_or_raise(port, body, timeout_s=900)
                except Exception as e:
                    code = getattr(e, "code", "TTS_FAILED") or "TTS_FAILED"
                    ev = {
                        "line_id": lid,
                        "ok": False,
                        "code": code,
                        "reason": str(getattr(e, "reason", None) or e)[:300],
                        "done": i + 1,
                        "total": len(todo),
                    }
                    results[lid] = ev
                    if on_event:
                        on_event({"event": "line_done", **ev})
                    continue
                applied = body
            if "audio/" not in headers.get("content-type", ""):
                raise ProjectError(
                    "TTS_RESPONSE_INVALID",
                    "Fish server did not return audio; no WAV will be published.",
                )
            evidence = fish_log_summary(job_dir / "fish_server_full.log")
            if on_event:
                on_event(
                    {
                        "event": "model_loaded",
                        "actual_engine": "fish_drama3",
                        "model": str(model),
                        "worker_pid": fish_runtime._proc.pid if fish_runtime._proc else None,
                        "device": "cuda",
                        "fish_server_mode": ensure.get("mode"),
                        "voice_mode": line_voice["mode"],
                        "reference_sha256": line_voice.get("ref_sha256"),
                        "reference_text_sha256": __import__("hashlib")
                        .sha256(line_voice["ref_text"].encode("utf-8"))
                        .hexdigest(),
                        "parameters": params,
                        "model_load_status": "loaded"
                        if evidence.get("load_seconds") is not None
                        else "inference_completed",
                        "session_options": {
                            "fish_drama3.cpu_expert_layers": _fish_cpu_layers(),
                            "fish_drama3.context_length": 2048,
                        },
                        **evidence,
                    }
                )
            out = Path(ln["out_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(payload)
            # normalize to 48 kHz mono s16le like the other engines
            orig = out.with_suffix(".native.wav")
            out.rename(orig)
            p = subprocess.run(
                [
                    os.environ.get("FORGE_FFMPEG", "ffmpeg"),
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(orig),
                    "-ar",
                    "48000",
                    "-ac",
                    "1",
                    "-c:a",
                    "pcm_s16le",
                    str(out),
                ],
                capture_output=True,
                text=True,
                timeout=300,
            )
            sample_rate = 48000
            if p.returncode != 0:
                out.unlink(missing_ok=True)
                orig.replace(out)
                import wave

                with wave.open(str(out), "rb") as wav:
                    sample_rate = wav.getframerate()
            else:
                orig.unlink()
            dur = _wav_duration_s(out)
            wall = round(time.perf_counter() - t0, 2)
            ev = {
                "line_id": lid,
                "ok": True,
                "duration_s": dur,
                "sample_rate": sample_rate,
                "out_path": str(out),
                "gen_seconds": wall,
                "done": i + 1,
                "total": len(todo),
            }
            ev["applied_parameters"] = applied
            ev["annotations_skipped"] = skipped_axes
            ev["reference_sha256"] = line_voice.get("ref_sha256")
            ev["reference_text_sha256"] = __import__("hashlib").sha256(line_voice["ref_text"].encode("utf-8")).hexdigest()
            ev["response_headers"] = headers
            results[lid] = ev
            if on_event:
                on_event({"event": "line_done", **ev})
    finally:
        end = getattr(fish_runtime, "end_inference", None)
        if callable(end):
            end()
        fish_runtime.touch()
    paused = cancel_action["current"] == "pause"
    cancelled = results.pop("_cancelled", None)
    if paused:
        raise ProjectError(
            "PAUSED",
            "generation paused by user after the current line completed",
            "Use Resume to continue; completed takes are preserved.",
            retryable=True,
        )
    if cancelled:
        raise ProjectError(
            "CANCELLED",
            "generation cancelled by user",
            "Re-run `forge tts generate` to resume pending lines.",
            retryable=True,
        )
    cast_mode = bool(proj.get("dubbing_workflow") == "multi" and proj.get("voice_assignments"))
    params_out = {
        **params,
        "engine": "fish_drama3",
        "voice_mode": "clone",
        "builtin_voice": None,
        "per_speaker_casting": cast_mode,
    }
    return {
        "events": results,
        "rc": 0,
        "engine_voice": "Fish-Drama3 (multi-speaker reference casting)"
        if cast_mode
        else (f"Fish-Drama3 (clone:{voice_cfg.get('profile')})" if voice_cfg.get("ref_wav") else "Fish-Drama3"),
        "params": params_out,
    }


def _wav_duration_s(path: Path) -> float | None:
    import wave

    try:
        with wave.open(str(path), "rb") as w:
            return round(w.getnframes() / w.getframerate(), 3)
    except Exception:
        return None


def fish_log_summary(path):
    """Separate lazy model load from health readiness and native inference timing."""
    import re
    from datetime import datetime

    text = (
        Path(path).read_text(encoding="utf-8", errors="replace")
        if Path(path).is_file()
        else ""
    )
    phases = re.findall(r"ts=(\d{8}-\d{6})\] runtime.load.phase (inspect|loaded)", text)
    start = next((t for t, p in phases if p == "inspect"), None)
    end = next((t for t, p in reversed(phases) if p == "loaded"), None)
    metrics = {
        k: float(v)
        for k, v in re.findall(
            r"\] (session.wall_ms|drama3.backbone_prefill_ms|drama3.tower_prefill_ms|drama3.generated_frames) ([0-9.]+)",
            text,
        )
    }
    return {
        "load_seconds": (
            datetime.strptime(end, "%Y%m%d-%H%M%S")
            - datetime.strptime(start, "%Y%m%d-%H%M%S")
        ).total_seconds()
        if start and end
        else None,
        "native_timing": metrics,
        "server_log": str(path),
    }
