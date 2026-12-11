"""Deterministic synthesis recipes derived from stored target annotations.

The stored `target_tagged_text` / `target_annotations` are the single source of
truth. This module turns them into per-line *recipes* — an ordered list of
speech units (text + optional directives) and deterministic silence splices for
`[pause:Nms]` markers — honouring project-level synthesis toggles:

- apply.emotion=True   → [emotion:x] directives reach the engine
- apply.delivery=True  → [delivery:x] directives reach the engine
- apply.pauses=True    → [pause:Nms] splices exact silence at that position

Anything unsupported by an engine is skipped loudly (reported per line as
``annotations_skipped``), never silently; engine-specific directives are
converted to each engine's conditioning mechanism, and raw directive syntax is
never left for the model to speak.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from . import target_tags

MAX_PAUSE_MS = 5_000  # never synthesise absurd silences through this path

DEFAULTS = {"emotion": False, "delivery": False, "pauses": False}

# What every engine can genuinely do today. Reported to the UI via the
# /tts/annotations endpoint so nobody believes in a fake universal mechanism.
ANNOTATION_SUPPORT = {
    "fish_drama3": {
        "emotion": True, "delivery": True, "pauses": True,
        "method": "inline_bracket_directives (S2-style, e.g. [angry][whispering] prefix)",
        "evidence": "Local Drama 3 executes bracket directives without speaking them (verified 2026-10-23 tag run + 2026-11-09 samples)",
        "limitations": "Natural-language style cues, not fine-grained blends; at most one directive per axis per unit is emitted.",
    },
    "voxcpm2": {
        "emotion": True, "delivery": True, "pauses": True,
        "method": "control_instr parenthetical prefix e.g. '(The speaker sounds angry and whispering…)'",
        "evidence": "VoxCPM2 control_instr is prepended to the generated text by the worker (gpu_worker.py)",
        "limitations": "Free-text style descriptor only; not calibrated to numeric intensities.",
    },
    "kitten_tts2": {
        "emotion": False, "delivery": False, "pauses": True,
        "method": "deterministic_silence_splice (units synthesised separately, spliced at native rate)",
        "evidence": "no style conditioning surface exists in the adapter (model.generate kwargs carry voice/reference only)",
        "limitations": "Emotion/delivery directives are skipped and reported; pauses splice audio deterministically.",
    },
    "maya2": {
        "emotion": False, "delivery": False, "pauses": True,
        "method": "deterministic_silence_splice (units synthesised separately, spliced at native rate)",
        "evidence": "no style conditioning surface exists in the adapter (register_voice/generate only)",
        "limitations": "Emotion/delivery directives are skipped and reported; pauses splice audio deterministically.",
    },
}


def get(proj: dict | None) -> dict:
    opts = (proj or {}).get("tts_options") or {}
    stored = opts.get("annotation_apply") if isinstance(opts, dict) else None
    merged = dict(DEFAULTS)
    if isinstance(stored, dict):
        for key in DEFAULTS:
            if isinstance(stored.get(key), bool):
                merged[key] = stored[key]
    return merged


def unsupported(engine: str, recipe: dict | None) -> list[str]:
    """Names of requested synthesis axes this engine cannot honour."""
    if not recipe:
        return []
    support = ANNOTATION_SUPPORT.get(engine, {})
    skipped = []
    if recipe.get("emotion") and not support.get("emotion"):
        skipped.append("emotion")
    if recipe.get("delivery") and not support.get("delivery"):
        skipped.append("delivery")
    return skipped


def _clean_ws(text: str) -> str:
    return " ".join((text or "").split())


def _blank() -> dict[str, Any]:
    return {"text": "", "emotion": None, "delivery": None, "pause_ms_after": None}


def build(tagged_text: str | None, apply: dict) -> dict | None:
    """Build the synthesis recipe for a line.

    Returns None when the toggles are off or no supported directive/pause is
    present — the existing generation path then runs unchanged (and
    fingerprints stay byte-identical to previous versions).
    """
    if not isinstance(tagged_text, str) or not tagged_text.strip():
        return None
    parsed = target_tags.parse(tagged_text)  # raises ValueError on malformed input
    tokens = parsed["target_annotations"]["tokens"]
    apply = {k: bool(apply.get(k)) for k in DEFAULTS}

    units: list[dict[str, Any]] = []
    cur = _blank()
    style = {"emotion": None, "delivery": None}

    def flush() -> None:
        nonlocal cur
        text = _clean_ws(cur["text"])
        if text:
            units.append({"index": len(units), "text": text,
                          "emotion": cur["emotion"] if apply["emotion"] else None,
                          "delivery": cur["delivery"] if apply["delivery"] else None,
                          "pause_ms_after": int(cur["pause_ms_after"]) if apply["pauses"] and cur["pause_ms_after"] else None})
        cur = _blank()
        cur.update(style)

    leading_silence = 0
    for token in tokens:
        kind = token["kind"]
        if kind == "text":
            cur["text"] = (cur["text"] + token["text"]) if cur["text"] else token["text"]
            continue
        if kind in ("emotion", "delivery"):
            # A new enabled cue starts at its actual text position, never retroactively.
            if apply[kind] and token["value"] != style[kind] and _clean_ws(cur["text"]):
                flush()
            style[kind] = token["value"]
            cur[kind] = token["value"]
            continue
        if kind == "pause":
            if not apply["pauses"]:
                continue
            duration = float(token["duration_ms"])
            if not math.isfinite(duration) or duration < 0:
                raise ValueError("Invalid pause marker: duration must be finite and non-negative.")
            duration = min(duration, float(MAX_PAUSE_MS))
            if _clean_ws(cur["text"]):
                cur["pause_ms_after"] = int(duration)
                flush()
            elif units:
                # pause immediately after a flushed unit already belongs to it via pause_ms_after;
                # a pause token with pending empty text then means "after the previous unit".
                units[-1]["pause_ms_after"] = int(duration)
            else:
                leading_silence += int(duration)
                cur = _blank()
                cur.update(style)
            continue
    flush()

    if not units and leading_silence <= 0:
        return None
    if units and leading_silence:
        units[0]["pre_silence_ms"] = leading_silence

    pauses = [int(u["pause_ms_after"]) for u in units if u.get("pause_ms_after")]
    has_directive = any(u["emotion"] or u["delivery"] for u in units)
    has_pre = any(u.get("pre_silence_ms") for u in units)
    if not (pauses or has_directive or has_pre):
        return None

    fingerprint_input = {"version": 2,
                         "units": [{k: u.get(k) for k in
                                    ("text", "emotion", "delivery", "pause_ms_after", "pre_silence_ms")}
                                   for u in units]}
    return {"active": True,
            "units": units,
            "emotion": any(u["emotion"] for u in units),
            "delivery": any(u["delivery"] for u in units),
            "pauses": pauses,
            "fingerprint_input": fingerprint_input}


def fingerprint_hash(recipe: dict | None) -> str | None:
    if not recipe:
        return None
    return hashlib.sha256(
        json.dumps(recipe["fingerprint_input"], ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32]


def directive_prefix(unit: dict, engine: str) -> str:
    """Engine-native prefix for a unit's directives ('' when unusable)."""
    parts = [p for p in (unit.get("delivery"), unit.get("emotion")) if p]
    if not parts:
        return ""
    cleaned = [" ".join(str(p).replace("_", " ").replace("-", " ").split()) for p in parts]
    if engine == "fish_drama3":
        return "".join(f"[{p}]" for p in cleaned) + " "
    if engine == "voxcpm2":
        return f"(The speaker sounds {' and '.join(cleaned)}.)"
    return ""  # engines without a style surface get plain text; caller reports skips


def instruction_for(unit: dict) -> str:
    """Human-readable style descriptor for control_instr engines."""
    parts = [str(p).replace("_", " ").replace("-", " ")
             for p in (unit.get("delivery"), unit.get("emotion")) if p]
    return " and ".join(parts)


def silence_samples(ms: int, rate: int) -> int:
    return max(0, int(round(rate * ms / 1000.0)))


def save(slug: str, settings: dict, expected_revision: int) -> dict:
    """Persist project-level synthesis toggles with CAS + history snapshot."""
    import time as _time

    from ..atomicio import atomic_write_json
    from ..project import ProjectError, load_project, require_project, save_project
    from . import dubbing_workflow as workflow

    updates: dict[str, bool] = {}
    if not isinstance(settings, dict):
        raise ProjectError("ANNOTATIONS_INVALID", "settings must be an object.")
    for key in ("emotion", "delivery", "pauses"):
        if key in settings:
            if not isinstance(settings[key], bool):
                raise ProjectError("ANNOTATIONS_INVALID", f"settings.{key} must be a boolean.")
            updates[key] = settings[key]
    if not updates:
        return {"settings": get(load_project(slug)), "revision": load_project(slug).get("revision")}
    with workflow._lock(slug):
        project = load_project(slug)
        if project["revision"] != expected_revision:
            raise ProjectError("REVISION_CONFLICT",
                               "Project changed. Refresh synthesis annotation settings before saving.",
                               "Re-read the project, merge your change, save again.")
        merged = dict(get(project))
        merged.update(updates)
        before = {"revision": project["revision"],
                  "annotation_apply": get(project),
                  "tts_options": project.get("tts_options")}
        candidate = dict(project)
        tts_options = dict(candidate.get("tts_options") or {})
        tts_options["annotation_apply"] = merged
        candidate["tts_options"] = tts_options
        history = require_project(slug) / "work" / "settings" / "history"
        history.mkdir(parents=True, exist_ok=True)
        atomic_write_json(history / f"{expected_revision:08d}-{_time.time_ns()}.json", before)
        save_project(slug, candidate, expected_revision=expected_revision)
        return {"settings": merged, "revision": expected_revision + 1}
