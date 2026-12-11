"""Compact projection and validated target-only import over canonical Master/Script."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

from ..atomicio import read_json
from ..project import ProjectError, load_project, require_project
from . import ai_visual, dubbing_workflow as workflow, script, target_tags, source_pauses


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _master(slug):
    project = load_project(slug)
    workflow.require_current(slug)
    status = ai_visual.get_status(slug)
    # Projection is read-only: do not invoke get_master's interrupted-review write recovery.
    path = ai_visual._master_path(ai_visual._folder(slug) / "runs" / status["fingerprint"], status["master_state"]) if status.get("available") else None
    document = read_json(path) if path and not status.get("stale") else None
    if workflow.managed(project):
        return workflow.handoff(slug, document)
    if document:
        return document
    segments = script._segments(require_project(slug), "scene_001")["lines"]
    return {"target_language": project["languages"]["target"], "analysis_windows": [], "lines": [
        {**row, "original_text": row["source_text"], "speaker_id": row.get("speaker_ref")}
        for row in segments]}


def source_text(row, evidence=None):
    return source_pauses.render(row, evidence)


def export(slug, line_ids=None):
    with workflow._lock(slug):
        master = _master(slug)
        pause_evidence = source_pauses.Evidence(require_project(slug))
        lines = master["lines"]
        known = {row["line_id"] for row in lines}
        if line_ids is not None and (not isinstance(line_ids, list) or not line_ids or
                any(not isinstance(lid, str) for lid in line_ids) or len(set(line_ids)) != len(line_ids) or set(line_ids) - known):
            raise ProjectError("DUBBING_SCOPE_INVALID", "Choose existing unique Final Segment IDs for this batch.")
        chosen = known if line_ids is None else set(line_ids)
        windows = sorted(master.get("analysis_windows", []), key=lambda b: (b["start"], b["analysis_window_id"]))
        groups = {}
        for row in lines:
            if row["line_id"] not in chosen:
                continue
            contexts = [b for b in windows if b["start"] < row["end"] and b["end"] > row["start"]]
            note = row.get("ai_analysis") or {}
            primary = next((b for b in contexts if b["analysis_window_id"] == note.get("analysis_block_id")), None)
            primary = primary or next(iter(contexts), None)
            bid = primary["analysis_window_id"] if primary else "source"
            group = groups.setdefault(bid, {"id": bid, "lines": []})
            if primary and primary.get("scene", {}).get("scene_situation"):
                group["ai_scene_analysis"] = primary["scene"]["scene_situation"]
            entry = {"id": row["line_id"], "speaker": row.get("speaker_id", row.get("speaker_ref")),
                     "start": row["start"], "end": row["end"], "text": source_text(row, pause_evidence)}
            voice = " · ".join(filter(None, (note.get("vocal_emotion"), note.get("vocal_delivery"))))
            for key, value in (("ai_emotion", voice), ("ai_reaction", note.get("visual_context")),
                               ("ai_uncertainty", note.get("uncertainty"))):
                if value:
                    entry[key] = value
            for context in contexts:
                scene = context.get("scene", {}).get("scene_situation")
                if context is primary or not scene:
                    continue
                related = group.setdefault("related_ai_context", [])
                item = next((c for c in related if c["id"] == context["analysis_window_id"]), None)
                if item is None:
                    item = {"id": context["analysis_window_id"], "analysis": scene, "line_ids": []}
                    related.append(item)
                item["line_ids"].append(row["line_id"])
            group["lines"].append(entry)
        data = {"version": "1.0", "target": master["target_language"], "ai_advisory": True,
                "pause_basis": f"verified_meaningful_source_pauses_min_{pause_evidence.minimum_ms}ms", "blocks": list(groups.values())}
        ids = [row["line_id"] for row in lines if row["line_id"] in chosen]
        source_identity = master.get("source_media") or load_project(slug).get("source", {})
        return {"input": data, "context": {"line_ids": ids, "basis": _digest([slug, source_identity, data, ids]),
                "revision": script.load_dubbed(slug)["revision"]}, "line_count": len(ids)}


def _unique(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"Duplicate JSON property: {key}.")
        data[key] = value
    return data


def _current(slug, context):
    if not isinstance(context, dict) or set(context) != {"line_ids", "basis", "revision"}:
        raise ProjectError("DUBBING_SCOPE_INVALID", "Copy input for an explicit project or batch first.")
    current = export(slug, context["line_ids"])
    if current["context"] != context:
        raise ProjectError("REVISION_CONFLICT", "Source, analysis, speakers or script revision changed. Copy fresh input and revalidate; pasted output is preserved.")
    return current


def validate(slug, context, output):
    with workflow._lock(slug):
        current = _current(slug, context)
        errors, warnings, prepared = [], [], []
        def problem(lid, message):
            errors.append({"line_id": lid, "message": message})
        try:
            if not isinstance(output, str) or len(output) > 2_000_000:
                raise ValueError("Paste a JSON response up to 2 MB.")
            data = json.loads(output, object_pairs_hook=_unique,
                              parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON number: {value}")))
        except (ValueError, RecursionError) as exc:
            return {"ok": False, "errors": [{"line_id": None, "message": str(exc)}], "warnings": []}
        if not isinstance(data, dict) or set(data) - {"version", "target", "lines"} or not isinstance(data.get("lines"), list):
            return {"ok": False, "errors": [{"line_id": None, "message": "Expected {target, lines:[{id, speaker, text}]} only."}], "warnings": []}
        if data.get("version", "1.0") != "1.0":
            problem(None, "Unsupported version; expected 1.0.")
        target = data.get("target")
        if not isinstance(target, str) or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", target) or target != current["input"]["target"]:
            problem(None, f'Target language mismatch: expected {current["input"]["target"]}.')
        expected = {row["id"]: row for block in current["input"]["blocks"] for row in block["lines"]}
        seen = set()
        for index, row in enumerate(data["lines"]):
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                problem(None, f"Entry {index + 1} requires a Final Segment ID.")
                continue
            lid = row["id"]
            if lid in seen:
                problem(lid, "Duplicate Line ID.")
            seen.add(lid)
            if lid not in expected:
                problem(lid, "Unexpected Line ID outside this exported batch.")
                continue
            if set(row) != {"id", "speaker", "text"}:
                problem(lid, "Only id, speaker and text are permitted; source fields are protected.")
            if row.get("speaker") != expected[lid]["speaker"]:
                problem(lid, f'Speaker mismatch: expected {expected[lid]["speaker"]}, received {row.get("speaker")}.')
            try:
                parsed = target_tags.parse(row.get("text"))
                if not parsed["target_text"]:
                    raise ValueError("Missing translation.")
                check = script.validate_scripts([{"line_id": lid, "target_text": parsed["target_text"],
                    "budget_chars": round((expected[lid]["end"] - expected[lid]["start"]) * script.DEFAULT_RATE)}], target)
                for issue in check["problems"]:
                    problem(lid, issue)
                warnings.extend(check["warnings"])
                prepared.append({"line_id": lid, **parsed})
            except ValueError as exc:
                problem(lid, str(exc))
        for lid in expected:
            if lid not in seen:
                problem(lid, "Missing translation.")
        result = {"ok": not errors, "errors": errors, "warnings": warnings, "line_count": len(expected)}
        if not errors:
            result.update(validation_token=_digest([context, output]), prepared=prepared)
        return result


def save(slug, context, output, validation_token):
    with workflow._lock(slug):
        checked = validate(slug, context, output)
        if not checked["ok"] or validation_token != checked.get("validation_token"):
            details = "; ".join(
                f"{error['line_id'] + ' — ' if error['line_id'] else ''}{error['message']}"
                for error in (checked.get("errors") or [])[:3]
            )
            message = "Validate the current pasted response before saving."
            if details:
                message += f" {details}"
            raise ProjectError("DUBBING_IMPORT_INVALID", message,
                               "Validate the pasted response; fix the reported lines; save again. The pasted response is preserved.")
        folder = require_project(slug) / "work/script"
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8", dir=folder) as handle:
            json.dump({"lines": checked["prepared"]}, handle, ensure_ascii=False)
            path = Path(handle.name)
        try:
            return script.put(slug, path, allow_partial=True, expected_revision=context["revision"])
        finally:
            path.unlink(missing_ok=True)
