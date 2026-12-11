"""Test isolation: never touch a real project store or the developer's config.

Every test module imports ``forge`` after this file has run, so the environment is
fixed before any path helper is first used. The store is a fresh temporary
directory per pytest session; the config is the portable default, not
``data/prepare.toml`` (which points at this machine's model installs).
"""
import os
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

_BASE = Path(tempfile.mkdtemp(prefix="dubforge-tests-"))
os.environ["FORGE_PROJECTS_ROOT"] = str(_BASE / "projects")
os.environ["FORGE_VOICE_LIBRARY_ROOT"] = str(_BASE / "voices")
os.environ["FORGE_CONFIG"] = str(BACKEND / "configs" / "default.toml")
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
(_BASE / "projects").mkdir(parents=True, exist_ok=True)
(_BASE / "voices").mkdir(parents=True, exist_ok=True)
