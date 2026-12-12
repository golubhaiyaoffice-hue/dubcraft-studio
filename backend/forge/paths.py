"""Filesystem layout and environment resolution for DubForge."""
from __future__ import annotations
import os
import re
import sys
from pathlib import Path

from .errors import ProjectError

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "backend" / "configs"
FRONTEND_DIR = Path(env_root) / "frontend" if (env_root := os.environ.get("DUBFORGE_LEGACY_SOURCE")) else REPO_ROOT / "frontend"

def env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v else default

def package_root() -> Path:
    """Root of the installation.

    In the Team Package this is the extracted package directory (FORGE_PACKAGE_ROOT);
    in a source checkout it is the repository root. Relative config paths are
    resolved against it, so the same config file works on any drive or user.
    """
    root = env("FORGE_PACKAGE_ROOT")
    return Path(root) if root else REPO_ROOT

def projects_root() -> Path:
    root = env("FORGE_PROJECTS_ROOT")
    if root:
        return Path(root)
    return REPO_ROOT / "data" / "projects"

def managed_voice_library_root() -> Path:
    """Global references must not follow a QA project-store override."""
    return Path(env("FORGE_VOICE_LIBRARY_ROOT") or load_config().get("paths", {}).get(
        "managed_voice_library", str(REPO_ROOT / "data" / "voices")))


def model_storage() -> Path:
    """The base for relative paths beginning with models/. Absolute paths win."""
    from .atomicio import read_json

    data = projects_root().parent
    settings = read_json(data / "model-storage.json", default={})
    configured = settings.get("directory") if isinstance(settings, dict) else None
    if isinstance(configured, str) and Path(configured).is_absolute():
        return Path(configured)
    package = package_root()
    return data / "models" if (package / "dubforge-alpha.txt").is_file() else package / "models"

# Config keys that hold filesystem locations. A relative value is resolved
# against package_root() so a portable installation needs no absolute paths.
_PATH_KEYS = (
    "projects_root", "uvr_root", "voxcpm_model", "voxcpm_python", "uvr_python",
    "uvr_runner", "uvr_models", "voice_library", "managed_voice_library",
    "modelscope_cache", "whisperx_python", "kitten_tts2_root", "kitten_tts2_python",
    "kitten_tts2_model", "kitten_tts2_hf_home", "fish_drama3_root", "fish_drama3_exe",
    "fish_drama3_model", "maya2_root", "maya2_python", "maya2_hf_home",
    "whisperx_model_dir",
    "libra_python", "libra_model",
)

def _absolutise(value):
    if not isinstance(value, str) or not value.strip():
        return value
    candidate = Path(value)
    if candidate.is_absolute():
        return value
    try:
        if candidate.parts and candidate.parts[0].casefold() == "models" and ".." not in candidate.parts:
            return str(model_storage().joinpath(*candidate.parts[1:]))
        return str((package_root() / candidate))
    except (OSError, ValueError):
        return value

def _normalise_paths(cfg: dict) -> dict:
    paths = cfg.get("paths")
    if isinstance(paths, dict):
        for key in _PATH_KEYS:
            if key in paths:
                paths[key] = _absolutise(paths[key])
    asr = cfg.get("asr")
    if isinstance(asr, dict):
        for engine in asr.values():
            if not isinstance(engine, dict):
                continue
            for key in ("model", "vad_model", "model_dir", "python", "runner"):
                if key in engine:
                    engine[key] = _absolutise(engine[key])
    vision = cfg.get("vision")
    if isinstance(vision, dict):
        for key in ("wemm_runtime", "wemm_models", "lfm3_models"):
            if vision.get(key):
                vision[key] = _absolutise(vision[key])
    for model in cfg.get("models") or []:
        if isinstance(model, dict):
            for key in ("path", "python"):
                if key in model:
                    model[key] = _absolutise(model[key])
    return cfg

def load_config() -> dict:
    """Minimal TOML reader: stdlib tomllib (3.11+)."""
    import tomllib
    local = REPO_ROOT / "data" / "prepare.toml"
    profile = projects_root().parent / "prepare.toml"
    cfg_path = Path(env("FORGE_CONFIG") or (
        profile if profile.is_file() else local if local.is_file() else CONFIG_DIR / "default.toml"
    ))
    with cfg_path.open("rb") as f:
        return _normalise_paths(tomllib.load(f))

def package_cfg() -> dict:
    """Optional [package] section: distribution identity and capability policy."""
    section = load_config().get("package")
    return section if isinstance(section, dict) else {}

def not_included_reason() -> str:
    return str(package_cfg().get("not_included_reason")
               or "Unavailable \u2014 Not included in this Team Package")

def excluded_engines() -> set[str]:
    """Engine ids that this distribution deliberately does not ship."""
    values = package_cfg().get("excluded_engines") or []
    return {str(v) for v in values if str(v)}


def excluded_asr_engines() -> set[str]:
    """Transcription engine ids that this distribution deliberately does not ship."""
    values = package_cfg().get("excluded_asr_engines") or []
    return {str(v) for v in values if str(v)}

_SLUG_RE = re.compile(r"[^a-z0-9]+")

def slugify(name: str) -> str:
    s = _SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return s or "project"

def project_dir(slug: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug):
        # A path-shaped or empty slug is a bad request, not a missing project.
        raise ProjectError("PROJECT_SLUG_INVALID",
                           f"{slug!r} is not a valid project slug.",
                           "Use the slug printed by `forge projects create`.",
                           http_status=400)
    return projects_root() / slug

def require_project(slug: str) -> Path:
    d = project_dir(slug)
    if not (d / "project.json").is_file():
        raise ProjectError(
            "PROJECT_NOT_FOUND",
            f"No project at {d}.",
            "List projects with GET /api/projects, or create one first.",
            http_status=404)
    return d

def ffmpeg_bin() -> str:
    from .bootstrap import ffmpeg
    found = ffmpeg()
    return str(found) if found else env("FORGE_FFMPEG", "ffmpeg") or "ffmpeg"

def ffprobe_bin() -> str:
    from .bootstrap import ffprobe
    found = ffprobe()
    return str(found) if found else env("FORGE_FFPROBE", "ffprobe") or "ffprobe"

def port() -> int:
    try:
        return int(env("FORGE_PORT", "7873") or "7873")
    except ValueError:
        return 7873
