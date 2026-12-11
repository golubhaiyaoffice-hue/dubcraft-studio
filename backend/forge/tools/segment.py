"""segment.* — Smart Chunking Engine: ASR → dubbing lines with stable IDs.

Reads the canonical transcript (work/asr/transcript.json, schema 1.1) and
emits work/segments/<scene>.json, preserving the exact schema the rest of
the pipeline (script/TTS/timing/mix/render) consumes.
"""
from __future__ import annotations
import json
import re
from pathlib import Path

from ..atomicio import atomic_write_json
from ..manifest import record
from ..project import require_project, ProjectError, load_project, set_stage
from .smart_chunk import CANONICAL_SCHEMA, canonical_from_raw, chunk, validate_canonical, load_policy

def build(slug: str, scene_id: str = "scene_001", profile: str | None = None, *, raw_review: bool = False) -> dict:
    from . import dubbing_workflow as workflow
    d = require_project(slug)
    project = load_project(slug)
    managed = workflow.managed(project)
    if managed and not raw_review:
        prepare_review(slug)
        return workflow.build(slug)
    if not raw_review and (d / "work/segments" / f"{scene_id}.json").is_file():
        if (d / "work/asr/raw_asr_units.json").is_file() or (d / "work/script/dubbed.json").is_file():
            raise ProjectError("LEGACY_SEGMENTS_PROTECTED", "Existing review or Script uses these IDs. Build in a new project.")
    src = d / "work" / "asr" / "transcript.json"
    if not src.is_file():
        raise ProjectError("ASR_MISSING", "transcript.json not found", "Run `forge asr transcribe`.")
    data = json.loads(src.read_text(encoding="utf-8"))

    # Opportunistically upgrade legacy (schema-less) transcripts written before
    # the canonical contract existed, so the chunker never sees junk.
    if data.get("schema_version") != CANONICAL_SCHEMA:
        segs = data.get("segments") or []
        norm = []
        for i, s in enumerate(segs):
            try:
                t0_, t1_ = float(s.get("start", 0)), float(s.get("end", 0))
            except (TypeError, ValueError):
                continue
            norm.append({"id": i + 1, "start": round(t0_, 3), "end": round(t1_, 3),
                         "text": str(s.get("text") or "").strip(),
                         "speaker": s.get("speaker_id") or s.get("speaker")})
        data = canonical_from_raw(data.get("engine") or "legacy", {
            "segments": norm,
            "language": data.get("language") or "zh",
            "align_method": "legacy-normalized",
        }, source=str(src))
        data["timestamps"] = {"aligned": False, "method": "legacy-normalized"}
        data["granularity"] = "segment"
        # Normalize legacy data in memory; retain the original transcript.

    v = validate_canonical(data, allow_overlap=managed)
    if not v["ok"]:
        raise ProjectError("ASR_INVALID",
                           "canonical transcript invalid: " + "; ".join(v["problems"][:6]),
                           "Re-run `forge asr transcribe`.")

    policy = load_policy()
    if profile:
        policy["profile"] = profile
    if raw_review:
        units = []
        for i, unit in enumerate(data["segments"], 1):
            units.append({
                "line_id": f"L{i:06d}", "start": unit["start"], "end": unit["end"],
                "duration": unit["end"] - unit["start"], "source_text": unit["text"],
                "speaker_ref": unit.get("speaker_id"), "language": data.get("language"),
                "raw_unit_id": unit.get("id", i), "words": unit.get("words") or [],
                "window_index": unit.get("window_index"), "window_unit_id": unit.get("window_unit_id"),
                "window_boundary_review": bool(unit.get("window_boundary_review")),
            })
        result = {"lines": units, "policy": "raw_review", "qc": v}
    else:
        result = chunk(data, policy)
    if not result["lines"]:
        raise ProjectError("ASR_EMPTY", "Smart Chunking produced no lines",
                           "Check the transcript and ASR output.")

    proj = project
    scene = {
        "schema_version": "1.0",
        "scene_id": scene_id,
        "source": {"media_rel": "source",
                   "fps": (proj.get("source") or {}).get("fps"),
                   "duration_s": (proj.get("source") or {}).get("duration_s")},
        "lines": [{
            "line_id": l["line_id"],
            "scene_id": scene_id,
            "start": l["start"],
            "end": l["end"],
            "duration": l["duration"],
            "speaker_ref": l["speaker_ref"],
            "source_text": l["source_text"],
            "language": l["language"],
            "status": "confirmed",
            "included": True,
            **({key: l[key] for key in ("raw_unit_id", "words", "window_index", "window_unit_id", "window_boundary_review")} if raw_review else {}),
        } for l in result["lines"]],
        "meta": {
            "engine": data.get("engine"),
            "granularity": data.get("granularity"),
            "aligned": (data.get("timestamps") or {}).get("aligned"),
            "policy": result["policy"],
            "qc": result["qc"],
            "speakers": data.get("speakers"),
            "window_plan": data.get("window_plan"),
        },
    }
    out = d / (workflow.REVIEW if managed else "work/segments") / f"{scene_id}.json"
    if raw_review:
        immutable = d / "work/asr/raw_asr_units.json"
        if out.exists() or (immutable.exists() and json.loads(immutable.read_text(encoding="utf-8")) != scene):
            raise ProjectError("REVIEW_ALREADY_EXISTS", "Existing review lines require a separate project for rebuilding.")
        if not immutable.exists():
            atomic_write_json(immutable, scene)
    atomic_write_json(out, scene)
    record(d, "segment.build", out, inputs=[src])
    set_stage(slug, "segmented", "idle", total=len(scene["lines"]), done=0,
              label=f"{len(scene['lines'])} lines built")
    return {"scene_id": scene_id, "lines": len(scene["lines"]),
            "path": str(out),
            "max_line_s": max((l["duration"] for l in scene["lines"]), default=0),
            "granularity": data.get("granularity"),
            "aligned": (data.get("timestamps") or {}).get("aligned"),
            "qc": result["qc"]}

def prepare_review(slug):
    from . import dubbing_workflow as workflow
    root = require_project(slug)
    folder = workflow.REVIEW if workflow.managed(load_project(slug)) else "work/segments"
    path = root / folder / "scene_001.json"
    return {"path": str(path), "cached": True} if path.is_file() else build(slug, raw_review=True)


def transcribe_review(slug, **options):
    from . import asr, dubbing_workflow as workflow
    project = load_project(slug)
    status = workflow.status(slug, project)
    if status.get("review_ready") and not (options.get("engine") or options.get("force")):
        # Explicit mode changes rebuild derivations from the already recorded ASR evidence.
        result = {"cached": True, "reused_review": True}
    else:
        result = asr.transcribe(slug, **options)
    check = asr.validate(slug)
    if not check["ok"]:
        raise ProjectError("ASR_INVALID", str(check["problems"]), "Review transcription before continuing.")
    review = prepare_review(slug)
    final = workflow.build(slug) if project.get("dubbing_workflow") == "single" else None
    return {"transcription": result, "validation": check, "lines": review, "final": final}


def validate(slug: str, scene_id: str = "scene_001") -> dict:
    d = require_project(slug)
    p = d / "work" / "segments" / f"{scene_id}.json"
    if not p.is_file():
        raise ProjectError("SEGMENTS_MISSING", f"{p} not found", "Run `forge segment build`.")
    data = json.loads(p.read_text(encoding="utf-8"))
    lines = data.get("lines") or []
    problems = []
    prev_end = -1.0
    ids = set()
    for ln in lines:
        lid = ln["line_id"]
        if lid in ids:
            problems.append(f"duplicate line_id {lid}")
        ids.add(lid)
        if ln["end"] <= ln["start"]:
            problems.append(f"{lid}: end <= start")
        if ln["start"] < prev_end - 0.05:
            problems.append(f"{lid}: overlaps previous")
        if not ln["source_text"].strip():
            problems.append(f"{lid}: empty text")
        prev_end = max(prev_end, ln["end"])
    return {"lines": len(lines), "problems": problems, "ok": not problems}
