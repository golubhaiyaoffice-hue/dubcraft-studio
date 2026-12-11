"""Immutable Prepare artifact versions referenced by FilmCraft's native undo snapshots.

This module stores versions and checks them out. Undo ordering belongs to FilmCraft.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
import os
import shutil
import uuid
from pathlib import Path

from .atomicio import atomic_write_json, read_json, replace_asset
from .project import ProjectError, load_project, save_project, load_state, save_state, require_project

PREPARE_FILES = (
    "work/separation/vocals.wav", "work/separation/background.wav", "work/separation/.cache_key",
    "work/asr/transcript.json", "work/asr/input.json", "work/asr/raw_asr_units.json", "work/asr/validation.json",
    "work/speakers/review/scene_001.json", "work/segments/scene_001.json", "work/script/dubbed.json",
)
LEGACY_FILES = PREPARE_FILES + (
    "work/speakers/registry.json", "work/speakers/human-mapping.json",
    "work/speakers/workflow-approval.json",
)
FILES = LEGACY_FILES + ("takes/retired.json", "work/ai_explain/narration_import.json")
PREPARE_SETTINGS = ("asr_engine", "dubbing_workflow", "speaker_mode", "asr_audio_source", "asr_language",
            "asr_processing", "asr_window_seconds", "asr_search_seconds", "separation", "separation_allow_cpu")
SETTINGS = PREPARE_SETTINGS + ("voice", "voice_assignments", "tts_engine", "tts_options",
                                "ai_visual_options", "ai_visual_ranges", "ai_visual_mode", "ai_explain_options",
                                "ai_visual_prompt_preset", "ai_explain_prompt_preset", "narration_voice_profile", "languages")


def folder(root):
    return root / "work/prepare-history"


def digest(path):
    if not path.is_file():
        return None
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _file_stamp(path):
    info = path.stat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@lru_cache(maxsize=512)
def _cached_digest(path, stamp):
    result = digest(path)
    if _file_stamp(path) != stamp:
        raise ProjectError("PREPARE_CONCURRENT_WRITE", "Prepare media changed while saving model settings. Try again.")
    return result


def fingerprints(root, settings_only=False):
    if not settings_only:
        return {name: digest(root / name) for name in FILES}
    return {name: _cached_digest(root / name, _file_stamp(root / name)) if (root / name).is_file() else None
            for name in FILES}


def active(root):
    return (read_json(folder(root) / "current.json", default={}) or {}).get("version")


def version(root, key):
    if not isinstance(key, str) or len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
        raise ProjectError("PREPARE_VERSION_INVALID", "Invalid Prepare history version.")
    document = read_json(folder(root) / "versions" / key / "manifest.json", default={})
    files = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, dict) or document.get("version") != key or set(files) not in (set(FILES), set(LEGACY_FILES), set(PREPARE_FILES)):
        raise ProjectError("PREPARE_VERSION_MISSING", "The requested Prepare version is unavailable. Keep the current project open.")
    settings = document.get("settings")
    state = document.get("state")
    valid_hashes = all(checksum is None or isinstance(checksum, str) and len(checksum) == 64
                       and all(c in "0123456789abcdef" for c in checksum) for checksum in document["files"].values())
    if (not isinstance(settings, dict) or not set(settings).issubset(SETTINGS)
            or not isinstance(state, dict) or set(state) != {"stage", "status", "progress"} or not valid_hashes):
        raise ProjectError("PREPARE_VERSION_DAMAGED", "The preserved Prepare manifest is invalid. Keep the current project open.")
    return document


def capture(slug, label, *, settings_only=False):
    root = require_project(slug)
    recover(slug)
    project = load_project(slug)
    hashes = fingerprints(root, settings_only)
    settings = {key: project[key] for key in SETTINGS if key in project}
    previous = active(root)
    prior = None
    if previous:
        prior = version(root, previous)
        if prior["files"] == hashes and prior["settings"] == settings:
            return prior
    key = uuid.uuid4().hex
    dest = folder(root) / "versions" / key
    for name, checksum in hashes.items():
        if checksum is not None:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            # Copies are deliberate: some legacy writers update canonical JSON in place.
            if prior and prior["files"].get(name) == checksum:
                immutable = folder(root) / "versions" / previous / name
                try:
                    os.link(immutable, target)
                except OSError:
                    shutil.copy2(immutable, target)
            else:
                shutil.copy2(root / name, target)
            copied_hash = (_cached_digest(target, _file_stamp(target)) if settings_only else digest(target))
            if copied_hash != checksum:
                raise ProjectError("PREPARE_CONCURRENT_WRITE", "Prepare data changed while preserving its history. Retry when processing has finished.")
    state = load_state(slug)
    manifest = {"version": key, "parent": previous, "label": label, "files": hashes, "settings": settings,
                "state": {key: state.get(key) for key in ("stage", "status", "progress")}}
    atomic_write_json(dest / "manifest.json", manifest)
    atomic_write_json(folder(root) / "current.json", {"version": key})
    # Saved FilmCraft projects, recovery files and in-memory history can all
    # reference old versions. Only an owner of those references can prune them.
    return manifest


def _apply(slug, document):
    root = require_project(slug)
    base = folder(root) / "versions" / document["version"]
    for name, checksum in document["files"].items():
        if checksum is not None and digest(base / name) != checksum:
            raise ProjectError("PREPARE_VERSION_DAMAGED", "A preserved Prepare artifact is missing or damaged.")
    files = {"takes/retired.json": None, **document["files"]}
    for name, checksum in files.items():
        target = root / name
        if digest(target) == checksum:
            continue
        if checksum is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            candidate = target.with_name(target.name + ".prepare-" + uuid.uuid4().hex)
            try:
                shutil.copy2(base / name, candidate)
                if name in ("work/separation/vocals.wav", "work/separation/background.wav"):
                    replace_asset(candidate, target)
                else:
                    candidate.replace(target)
            finally:
                candidate.unlink(missing_ok=True)
    project = load_project(slug)
    for key in SETTINGS if set(document["files"]) != set(PREPARE_FILES) else PREPARE_SETTINGS:
        project.pop(key, None)
    save_project(slug, {**project, **document["settings"]}, expected_revision=project["revision"])
    state = load_state(slug)
    state.update(document["state"])
    save_state(slug, state)
    atomic_write_json(folder(root) / "current.json", {"version": document["version"]})


def recover(slug):
    root = require_project(slug)
    journal = folder(root) / "pending-checkout.json"
    pending = read_json(journal, default={}) or {}
    if pending:
        # A failed or interrupted checkout always returns to the preserved pre-operation version.
        _apply(slug, version(root, pending["before"]))
        journal.unlink()


def checkout(slug, requested, expected):
    root = require_project(slug)
    recover(slug)
    current = active(root)
    if expected != current:
        raise ProjectError("PREPARE_HISTORY_CONFLICT", "The active Prepare version changed outside this native history. Refresh before restoring an older version.")
    target = version(root, requested)
    if current == requested:
        return target
    previous = version(root, current)
    project = load_project(slug)
    tracked = SETTINGS if set(previous["files"]) != set(PREPARE_FILES) else PREPARE_SETTINGS
    settings = {key: project[key] for key in tracked if key in project}
    if any(digest(root / name) != checksum for name, checksum in previous["files"].items()) or settings != previous["settings"]:
        raise ProjectError("PREPARE_HISTORY_CONFLICT", "Prepare files or settings no longer match the active history version. Preserve those changes before undoing.")
    journal = folder(root) / "pending-checkout.json"
    atomic_write_json(journal, {"before": current, "after": requested})
    try:
        _apply(slug, target)
    except Exception:
        _apply(slug, previous)
        journal.unlink(missing_ok=True)
        raise
    journal.unlink()
    return target
