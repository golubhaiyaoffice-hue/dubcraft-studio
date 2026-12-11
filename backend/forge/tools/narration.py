"""Validate and publish externally written narration onto the Final timing spine.

The narration is written externally, optionally using the Explanation export. This module never writes narration itself and never re-segments
or retimes what the writer returned. It only:

* normalizes the response honestly: ``start``/``end`` and non-empty text are the
  only required fields, speaker values, external IDs and block IDs are optional
  provenance, and unambiguous timecodes (seconds, ``MM:SS.mmm``,
  ``HH:MM:SS.mmm``) are accepted;
* trims small overlaps at the later segment's start and reports every
  adjustment; a large overlap, a contained segment or a line that would be
  emptied is refused for review rather than silently rewritten;
* allocates stable internal ``L######`` Final Segment IDs that never alias the
  Dubbing spine, keeping the external ID as provenance;
* publishes the timing spine (``work/segments/scene_001.json``) and the matching
  Script document atomically, archiving whatever it replaces.

There is no fabricated ASR or speaker evidence: a narration line has no source
transcript and no speaker mapping. Source Segments, ASR and Casting are reference
context and never block import. Timing is validated against the project's source video. A project with generated takes or a translated
Dubbing script is a completed delivery and is refused rather than overwritten.
"""
from __future__ import annotations

import hashlib
import math
import re
from subprocess import TimeoutExpired
import time
import uuid
from pathlib import Path

from ..atomicio import atomic_write_json, read_json
from ..manifest import iso_now
from ..project import ProjectError, load_project, require_project
from . import ai_explain, common
from . import dubbing_workflow as workflow
from .speaker_storage import WriteBatch, recover

FINAL = "work/segments/scene_001.json"
SCRIPT = "work/script/dubbed.json"
LEDGER = "work/segments/narration-ids.json"
WORKFLOW_LEDGER = "work/segments/workflow-ids.json"
RECORD = "work/ai_explain/narration_import.json"
EXTERNAL_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
LINE_ID = re.compile(r"^L[0-9]{6}$")
_TIMECODE = re.compile(r"^(?:(\d{1,3}):)?(\d{1,3}):(\d{1,2}(?:\.\d+)?)$")
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
MIN_SEGMENT_S = 0.2
OVERLAP_TOLERANCE_S = 0.5
SOURCE_END_TOLERANCE_S = 0.1
MAX_SEGMENTS = 500
MAX_TEXT = 2000


def _error(index, code, message, external_id=None):
    row = {"index": index, "code": code, "message": message}
    if external_id:
        row["external_id"] = external_id
    return row


def _warning(index, code, message, external_id=None):
    row = {"index": index, "code": code, "message": message}
    if external_id:
        row["external_id"] = external_id
    return row


def _value(segment, keys):
    for key in keys:
        value = segment.get(key)
        if value is not None:
            return value
    return None


def _seconds(value):
    """Accept plain seconds, numeric strings and unambiguous clock timecodes."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            return None
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        match = _TIMECODE.fullmatch(text)
        if match:
            hours, minutes, seconds = match.groups()
            minutes, seconds = int(minutes), float(seconds)
            if seconds >= 60 or (hours is not None and minutes >= 60):
                return None
            number = minutes * 60 + seconds
            if hours is not None:
                number += int(hours) * 3600
        else:
            try:
                number = float(text)
            except ValueError:
                return None
    else:
        return None
    return number if math.isfinite(number) else None


def _text(segment):
    for key in ("text", "dialogue"):
        value = segment.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _metadata(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _stored_master(slug):
    try:
        master = read_json(require_project(slug) / "work/ai_explain/master_explain.json", default={})
    except (OSError, ValueError):
        # An unavailable or invalid optional analysis artifact cannot prevent import.
        return {}
    return master if isinstance(master, dict) else {}


def _source_duration(project):
    """Use inspected metadata or read the source without running Prepare."""
    source = ai_explain._source(project)
    duration = _seconds((project.get("source") or {}).get("duration_s"))
    if duration is not None and duration > 0:
        return duration

    try:
        probe = common.ffprobe_json(source)
    except (OSError, RuntimeError, ValueError, TimeoutExpired) as exc:
        raise ProjectError(
            "NARRATION_SOURCE_DURATION_UNAVAILABLE", "Could not read the source video's duration.",
            "Check that the source is readable and try importing again.",
        ) from exc
    video = next((stream for stream in probe.get("streams", [])
                  if stream.get("codec_type") == "video" and not stream.get("disposition", {}).get("attached_pic")), None)
    if video is not None:
        for value in ((probe.get("format") or {}).get("duration"), video.get("duration")):
            duration = _seconds(value)
            if duration is not None and duration > 0:
                return duration
    raise ProjectError("NARRATION_SOURCE_DURATION_UNAVAILABLE",
                       "The source file has no measurable video duration.",
                       "Choose a readable source video with a known duration.")


def validate_narration(slug: str, payload, *, project: dict | None = None) -> dict:
    """Validate externally written timing against the inspected source video."""
    project = project if project is not None else load_project(slug)
    duration = _source_duration(project)
    source_language = (project.get("languages") or {}).get("source")
    errors, warnings, adjustments = [], [], []
    based_on = payload.get("based_on") if isinstance(payload, dict) else None
    based_on = based_on if isinstance(based_on, dict) else {}
    fingerprint = _metadata(based_on.get("analysis_fingerprint"))
    plan = _metadata(based_on.get("plan_fingerprint"))
    master = _stored_master(slug) if fingerprint else {}
    matching_analysis = bool(fingerprint and fingerprint == master.get("analysis_fingerprint"))
    if matching_analysis and not plan:
        plan = _metadata(master.get("plan_fingerprint"))
    provenance = {"analysis_fingerprint": fingerprint, "plan_fingerprint": plan,
                  "complete": (matching_analysis and plan == master.get("plan_fingerprint")
                               and master.get("analysis_state") == "completed")}

    segments = payload.get("segments") if isinstance(payload, dict) else None
    if not isinstance(segments, list) or not segments or len(segments) > MAX_SEGMENTS:
        errors.append(_error(-1, "SEGMENTS_MISSING",
                             f"Provide between 1 and {MAX_SEGMENTS} narration segments."))
        return {"ok": False, "errors": errors, "warnings": warnings, "adjustments": adjustments,
                "segments": [], **provenance}

    # Reserve explicit IDs before allocating positional fallbacks.
    external_ids = [_metadata(row.get("external_id")) if isinstance(row, dict) else None for row in segments]
    reserved = {key for key in external_ids if key and EXTERNAL_ID.fullmatch(key)}
    seen, normalized = set(), []
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            errors.append(_error(index, "SEGMENT_INVALID", "Each segment must be an object."))
            continue
        key = external_ids[index]
        if key and key in seen:
            errors.append(_error(index, "DUPLICATE_EXTERNAL_ID", "external_id must be unique.", key))
            continue
        if key:
            seen.add(key)
        if key not in reserved:
            if key:
                warnings.append(_warning(index, "EXTERNAL_ID_IGNORED",
                                         "external_id is unusable; an internal key was assigned.", key))
            base = f"N{index + 1:04d}"
            key, suffix = base, 0
            while key in reserved:
                suffix += 1
                key = f"{base}_{suffix}"
        start = _seconds(_value(segment, ("start", "start_time", "start_s")))
        end = _seconds(_value(segment, ("end", "end_time", "end_s")))
        if start is None or end is None:
            errors.append(_error(index, "RANGE_INVALID",
                                 "start and end are required (seconds or HH:MM:SS.mmm).", key))
            continue
        if not 0 <= start < end or start >= duration:
            errors.append(_error(index, "RANGE_INVALID",
                                 f"Segment {index + 1} ({key}) must start inside the video and end after its start.",
                                 key))
            continue
        text = _text(segment)
        if text is None or len(text.strip()) > MAX_TEXT:
            errors.append(_error(index, "TEXT_MISSING",
                                 f"text must be non-empty and at most {MAX_TEXT} characters.", key))
            continue
        text = text.strip()
        if source_language in ("zh", "ja", "ko") and _CJK.search(text):
            errors.append(_error(index, "SOURCE_LANGUAGE_LEAK",
                                 "The narration contains source-language characters.", key))
            continue
        block_id = _metadata(segment.get("block_id"))
        normalized.append({"index": index, "external_id": key, "block_id": block_id,
                           "start": start, "end": end, "text": text,
                           "imported": {"start": start, "end": end}})

    ordered = sorted(normalized, key=lambda item: (item["start"], item["end"], item["external_id"]))
    kept = []
    for position, segment in enumerate(ordered):
        start, end = segment["start"], segment["end"]
        index, key = segment["index"], segment["external_id"]
        if end > duration:
            excess = end - duration
            if excess > 1e-6 and (position != len(ordered) - 1
                                  or excess > SOURCE_END_TOLERANCE_S + 1e-9):
                errors.append(_error(index, "RANGE_INVALID",
                                     f"Segment {index + 1} ({key}) ends at {end:.6f} s, "
                                     f"past the source end at {duration:.6f} s.", key))
                continue
            segment["end"] = duration
        if segment["end"] - start < MIN_SEGMENT_S - 1e-6:
            errors.append(_error(index, "DURATION_INVALID",
                                 f"A segment must last at least {MIN_SEGMENT_S:g} seconds within the source.", key))
            continue
        if segment["end"] < end:
            adjustments.append({"external_id": key, "field": "end", "from": end, "to": duration,
                                "reason": "source_end_clamped"})
        if kept and segment["start"] < kept[-1]["end"] - 1e-6:
            previous = kept[-1]
            overlap = previous["end"] - segment["start"]
            if (overlap > OVERLAP_TOLERANCE_S + 1e-6
                    or segment["end"] <= previous["end"] + 1e-6
                    or segment["start"] - previous["start"] < MIN_SEGMENT_S - 1e-6):
                errors.append(_error(
                    segment["index"], "OVERLAP_CONFLICT",
                    f"{segment['external_id']} overlaps {previous['external_id']} by {overlap:.3f} s; "
                    f"automatic trimming is limited to {OVERLAP_TOLERANCE_S:g} s. "
                    "Move one boundary or merge the lines; nothing was changed.",
                    segment["external_id"]))
                continue
            adjusted = round(segment["start"], 6)
            adjustments.append({"external_id": previous["external_id"], "field": "end",
                                "from": previous["end"], "to": adjusted,
                                "reason": "overlap_normalized"})
            previous["end"] = adjusted
        kept.append(segment)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "adjustments": adjustments,
            "segments": [{"external_id": segment["external_id"], "block_id": segment["block_id"],
                          "start": segment["start"], "end": segment["end"], "text": segment["text"],
                          "imported": segment["imported"]} for segment in kept] if not errors else [],
            **provenance}


def _publish_guard(root: Path) -> None:
    """Refuse to replace a completed delivery, not the reference evidence.

    Filled source text or generated takes are delivery evidence. Source Segments
    (``policy: final_dubbing``), ASR, Casting and an empty Script are reference
    context for Explanation and must not block publication.
    """
    final = read_json(root / FINAL, default={}) or {}
    script = read_json(root / SCRIPT, default={}) or {}
    policy = (final.get("meta") or {}).get("policy")
    filled = [line for line in script.get("lines", [])
              if isinstance(line, dict) and (line.get("target_text") or "").strip()]
    from . import tts
    retired = read_json(root / tts.RETIRED, default={}) or {}
    takes = [path for path in (root / "takes").glob("L*.json")
             if not final.get("meta", {}).get("narration_unpublished")
             or tts.active_take(read_json(path, default={}), retired)]
    if policy == "narration":
        owned_ids = {row["line_id"] for row in final.get("lines", [])}
        removed_ids = retired.get("_removed_narration_slots", {})
        takes = [path for path in takes if path.stem not in owned_ids and path.stem not in removed_ids
                 and tts.active_take(read_json(path, default={}), retired)]
    if takes or (filled and policy != "narration"):
        raise ProjectError(
            "NARRATION_PUBLISH_BLOCKED",
            "This project already has generated takes or a translated Dubbing script. "
            "Publishing narration would replace that delivery.",
            "Keep this project for dubbing, or start a project whose script is still empty. "
            "Source Segments, ASR and Casting are reference context and do not block import; "
            "nothing was changed.",
            http_status=409)


def _dubbing_ids(root: Path) -> set[str]:
    """Final IDs already owned by the Dubbing spine; narration must never reuse them."""
    ledger = read_json(root / WORKFLOW_LEDGER, default={}) or {}
    return {value for value in ledger.values()
            if isinstance(value, str) and LINE_ID.fullmatch(value)}


def _next_number(root: Path, ledger: dict, previous: dict) -> int:
    """Shared Final counter: above every narration, Dubbing and published Final ID."""
    numbers = [500000]
    entries = ledger.get("segments") if isinstance(ledger.get("segments"), dict) else {}
    for entry in entries.values():
        line_id = entry.get("line_id") if isinstance(entry, dict) else None
        if isinstance(line_id, str) and LINE_ID.fullmatch(line_id):
            numbers.append(int(line_id[1:]))
    numbers.extend(int(line_id[1:]) for line_id in _dubbing_ids(root))
    for line in previous.get("lines") or []:
        line_id = line.get("line_id") if isinstance(line, dict) else None
        if isinstance(line_id, str) and LINE_ID.fullmatch(line_id):
            numbers.append(int(line_id[1:]))
    if isinstance(ledger.get("next"), int):
        numbers.append(int(ledger["next"]) - 1)
    return max(numbers)


def publish_narration(slug: str, payload, expected_revision=None) -> dict:
    project = load_project(slug)
    if ai_explain.mode(project) != "explanation":
        raise ProjectError("NARRATION_MODE_REQUIRED",
                           "This project is using the Dubbing workflow.",
                           "Select Explanation before importing narration.")
    result = validate_narration(slug, payload, project=project)
    fingerprint, plan = result["analysis_fingerprint"], result["plan_fingerprint"]
    if not result["ok"]:
        first = result["errors"][0]
        raise ProjectError(
            "NARRATION_INVALID",
            f'{len(result["errors"])} problem(s) in the narration response; first: {first["message"]}',
            "Fix the reported segments and import again. Small overlaps and a final end rounding "
            "difference of up to 0.1 s can be trimmed and reported.")
    root = require_project(slug)
    recover(root)
    _publish_guard(root)

    previous_final = read_json(root / FINAL, default={}) or {}
    previous_script = read_json(root / SCRIPT, default={}) or {}
    if expected_revision is not None and previous_script.get("revision") != expected_revision:
        raise ProjectError("REVISION_CONFLICT", "The script changed. Review the current narration before replacing it.")
    previous_policy = (previous_final.get("meta") or {}).get("policy")
    previous_ids = {line.get("line_id") for line in previous_final.get("lines") or []
                    if isinstance(line, dict)}
    dubbing_ids = _dubbing_ids(root)

    ledger = read_json(root / LEDGER, default={}) or {}
    entries = ledger.get("segments") if isinstance(ledger.get("segments"), dict) else {}
    number = _next_number(root, ledger, previous_final)
    used, lines = set(), []
    allocated = 0
    for segment in result["segments"]:
        entry = entries.get(segment["external_id"])
        line_id = entry.get("line_id") if isinstance(entry, dict) else None
        text_hash = hashlib.sha256(segment["text"].encode("utf-8")).hexdigest()
        same_segment = isinstance(entry, dict) and all(
            entry.get(key) == value for key, value in {
                "start": segment["start"], "end": segment["end"], "text_sha256": text_hash,
            }.items()
        )
        # An external ID can be reused by a different writing tool. Never give
        # changed content the internal identity of an existing or archived take.
        reusable = (same_segment and isinstance(line_id, str) and LINE_ID.fullmatch(line_id) and line_id not in used
                    and (line_id not in dubbing_ids or line_id in previous_ids))
        if not reusable:
            number += 1
            if number > 999999:
                raise ProjectError("SEGMENT_ID_EXHAUSTED", "Too many distinct final segments in this project.")
            line_id = f"L{number:06d}"
            allocated += 1
        used.add(line_id)
        entries[segment["external_id"]] = {
            "line_id": line_id, "block_id": segment["block_id"], "start": segment["start"],
            "end": segment["end"], "text_sha256": text_hash,
            "updated_at": iso_now(),
        }
        lines.append({
            "line_id": line_id, "scene_id": "scene_001", "start": segment["start"],
            "end": segment["end"], "duration": round(segment["end"] - segment["start"], 6),
            "source_text": "", "speaker_ref": None, "raw_speaker_ref": None,
            "speaker_mapping": None, "speaker_resolution": "narration", "included": True,
            "source_line_ids": [],
            "narration": {"external_id": segment["external_id"], "block_id": segment["block_id"],
                          "analysis_fingerprint": fingerprint,
                          "plan_fingerprint": plan,
                          "text_sha256": entries[segment["external_id"]]["text_sha256"],
                          "imported": segment.get("imported")},
        })

    languages = project.get("languages") or {}
    target = languages.get("target") or "hi"
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns()}"
    archive_final = f"work/segments/archives/narration-import-{stamp}.json"
    archive_script = f"work/script/archives/narration-import-{stamp}.json"
    replaced = None
    if previous_final:
        replaced = {"policy": previous_policy,
                    "line_count": len(previous_final.get("lines") or []),
                    "line_ids": [line.get("line_id") for line in previous_final.get("lines") or []],
                    "archive": archive_final,
                    "script_revision": previous_script.get("revision"),
                    "script_archive": archive_script if previous_script else None}
    meta = {"policy": "narration", "producer": "narration", "created_at": iso_now(),
            "revision": int((previous_final.get("meta") or {}).get("revision", 0)) + 1,
            "source": "external_narration", "analysis_fingerprint": fingerprint,
            "plan_fingerprint": plan,
            "segment_count": len(lines), "line_ids": [line["line_id"] for line in lines],
            "adjustments": len(result["adjustments"]), "warnings": len(result["warnings"])}
    if replaced:
        meta["replaced"] = replaced
    final_doc = {"schema_version": "1.0", "scene_id": "scene_001", "meta": meta, "lines": lines}
    script_revision = int(previous_script.get("revision", 0)) + 1
    script_doc = {
        "schema_version": "1.0", "revision": script_revision,
        "based_on": f"narration:{fingerprint}" if fingerprint else "narration:external",
        "language": target, "source_language": languages.get("source") or "zh",
        "lines": [{
            "line_id": line["line_id"], "scene_id": "scene_001", "speaker_ref": None,
            "source_text": "", "target_text": segment["text"], "target_language": target,
            "status": "imported", "revision": 0,
            "validation": {"script_leak": None, "timing": "narration"},
            "narration": {"external_id": segment["external_id"], "block_id": segment["block_id"]},
        } for line, segment in zip(lines, result["segments"])],
    }
    ledger["schema_version"] = "1.0"
    ledger["segments"] = entries
    ledger["updated_at"] = iso_now()
    ledger["next"] = number + 1

    batch = WriteBatch(root)
    if previous_policy == "narration":
        removed = {line["line_id"]: line["start"] for line in previous_final["lines"] if line["line_id"] not in used}
        if removed:
            from . import tts
            tts.retire_takes(root, removed, batch, removed_slots=removed)
    if previous_final:
        batch.write(root / archive_final, previous_final)
    if previous_script:
        batch.write(root / archive_script, previous_script)
    batch.write(root / LEDGER, ledger)
    batch.write(root / FINAL, final_doc)
    batch.write(root / SCRIPT, script_doc)
    batch.write(root / "work/script/revisions" / f"{script_revision}.json", script_doc)

    record = {
        "schema_version": "1.0", "published_at": iso_now(), "policy": "narration",
        "analysis_fingerprint": fingerprint,
        "plan_fingerprint": plan,
        "script_revision": script_revision,
        "counts": {"segments": len(lines), "allocated": allocated,
                   "reused": len(lines) - allocated,
                   "adjusted": len({row["external_id"] for row in result["adjustments"]}),
                   "blocks": len({s["block_id"] for s in result["segments"] if s["block_id"]})},
        "line_ids": [line["line_id"] for line in lines],
        "external_ids": [segment["external_id"] for segment in result["segments"]],
        "adjustments": result["adjustments"], "warnings": result["warnings"],
        "replaced": replaced,
        "validation": {"ok": True, "complete_analysis": result["complete"]},
    }
    batch.write(root / RECORD, record)
    batch.commit(f"narration-{uuid.uuid4().hex[:12]}", script_revision)
    return {"ok": True, "policy": "narration", "published": len(lines),
            "script_revision": script_revision, "line_ids": record["line_ids"],
            "external_ids": record["external_ids"], "analysis_fingerprint": fingerprint,
            "complete_analysis": result["complete"], "adjustments": result["adjustments"],
            "warnings": result["warnings"], "final": FINAL, "script": SCRIPT}


def unpublish(root, final, script, batch, revision, removed):
    """Archive the current publication and update active Final Segments."""
    stamp = f"narration-delete-{time.time_ns()}.json"
    batch.write(root / "work/segments/archives" / stamp, final)
    batch.write(root / "work/script/archives" / stamp, script)
    remaining = [row for row in final["lines"] if row["line_id"] not in removed]
    if remaining:
        line_ids = [row["line_id"] for row in remaining]
        meta = {**final["meta"], "line_ids": line_ids, "segment_count": len(remaining), "revision": revision}
        record = read_json(root / RECORD, default={}) or {}
        record.update(line_ids=line_ids, external_ids=[row["narration"]["external_id"] for row in remaining],
                      script_revision=revision)
        record["counts"] = {**record.get("counts", {}), "segments": len(remaining)}
    else:
        meta = {"narration_unpublished": True, "revision": revision}
        record = {}
    batch.write(root / FINAL, {**final, "meta": meta, "lines": remaining})
    batch.write(root / RECORD, record)


def status(slug: str) -> dict:
    project = load_project(slug)
    root = require_project(slug)
    recover(root)
    master = _stored_master(slug)
    record = read_json(root / RECORD, default={}) or {}
    final = read_json(root / FINAL, default={}) or {}
    script = read_json(root / SCRIPT, default={}) or {}
    policy = (final.get("meta") or {}).get("policy")
    filled = sum(bool((line.get("target_text") or "").strip())
                 for line in script.get("lines", []) if isinstance(line, dict))
    from . import tts
    takes = len(tts.list_takes(slug))
    provenance = workflow.narration_current(final)
    current = ai_explain.mode(project) == "explanation" and provenance
    final_ids = [line.get("line_id") for line in final.get("lines") or [] if isinstance(line, dict)]
    script_ids = [line.get("line_id") for line in script.get("lines") or []
                  if isinstance(line, dict) and (line.get("target_text") or "").strip()]
    return {
        "mode": ai_explain.mode(project),
        "master": {"present": bool(master), "analysis_fingerprint": master.get("analysis_fingerprint"),
                   "analysis_state": master.get("analysis_state")},
        "last_import": record or None,
        "final": {"present": bool(final.get("lines")), "policy": policy, "provenance_ok": provenance,
                  "line_count": len(final.get("lines", [])), "narration_current": current},
        "script": {"present": bool(script), "revision": script.get("revision", 0), "filled_lines": filled},
        "takes": takes,
        "tts_ready": bool(current and filled and script_ids == final_ids),
    }
