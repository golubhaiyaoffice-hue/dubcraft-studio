"""Build final dubbing lines from immutable review evidence, with a stable Script handoff."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..atomicio import atomic_write_json, read_json
from ..manifest import iso_now
from ..project import ProjectError, load_project, require_project
from . import asr_engines
from .speaker_storage import WriteBatch, recover
from . import source_pauses

REVIEW = "work/speakers/review"
FINAL = "work/segments/scene_001.json"
SCRIPT = "work/script/dubbed.json"
APPROVAL = "work/speakers/workflow-approval.json"
REBUILD_REPORT = "work/segments/rebuild-reports/latest.json"
LINEAGE = "work/segments/lineage.json"
TERMINAL = "。！？.!?।"
PHRASE = "，、；：,;:"
CONNECTORS = ("然后", "于是", "接着", "但是", "然而", "不过", "随后")

# Fields that actually determine source cuts, speaker identity and TTS units.
# Registry bookkeeping (revision, colour, name, portrait) is deliberately absent so
# cosmetic speaker edits cannot stale the production timeline.
PRODUCTION_FIELDS = (
    "line_id", "raw_unit_id", "window_index", "window_unit_id", "parent_line_id",
    "start", "end", "source_text", "words", "speaker_ref", "raw_speaker_ref",
    "overlap_review", "window_boundary_review",
)


class Options(BaseModel):
    target_s: float = Field(7.5, ge=4, le=20)
    max_s: float = Field(12.0, ge=7, le=60)
    merge_gap_ms: int = Field(500, ge=0, le=1500)
    min_pause_ms: int = Field(300, ge=300, le=3000)
    split_gap_s: float = Field(2.0, ge=0, le=30)
    mode: Literal["smart", "speaker_boundaries"] = "smart"

    @model_validator(mode="after")
    def check_range(self):
        if self.target_s > self.max_s:
            raise ValueError("Preferred length must not exceed the soft maximum.")
        return self


def managed(project):
    return project.get("dubbing_workflow") in ("single", "multi")


def _finite_range(line):
    try:
        start, end = float(line.get("start")), float(line.get("end"))
    except (TypeError, ValueError):
        return False
    return math.isfinite(start) and math.isfinite(end) and 0 <= start < end


def narration_current(doc) -> bool:
    """Recognize the published narration spine independently of analysis evidence."""
    meta = doc.get("meta") or {}
    lines = doc.get("lines") or []
    if meta.get("policy") != "narration" or meta.get("producer") != "narration" or not lines:
        return False
    if meta.get("segment_count") != len(lines):
        return False
    line_ids = list(meta.get("line_ids") or [])
    if line_ids != [line.get("line_id") for line in lines]:
        return False
    for line in lines:
        line_id = line.get("line_id")
        narration = line.get("narration")
        if not isinstance(line_id, str) or not re.fullmatch(r"L[0-9]{6}", line_id):
            return False
        if line.get("speaker_resolution") != "narration" or not isinstance(narration, dict):
            return False
        if not narration.get("external_id") or not _finite_range(line):
            return False
    return len(set(line_ids)) == len(lines)


def rules(slug, project=None):
    """Retain published legacy fingerprints until the user explicitly saves new rules."""
    project = project or load_project(slug)
    stored = project.get("segment_options") or {}
    published = read_json(require_project(slug) / FINAL, default={}).get("meta", {})
    keys = {"min_pause_ms", "split_gap_s", "mode"}
    legacy = bool(published.get("workflow_signature")) and not (keys & stored.keys() or keys & published.get("options", {}).keys())
    options = Options.model_validate(stored)
    if legacy:
        options = options.model_copy(update={"split_gap_s": options.merge_gap_ms / 1000})
    signature_options = options.model_dump(include={"target_s", "max_s", "merge_gap_ms"}) if legacy else options.model_dump()
    return options, signature_options, {"configured": not legacy, "saved": options.model_dump(),
                                      "defaults": Options().model_dump(), "published": published.get("options")}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _production_rows(rows):
    """Strip registry-only decoration so the signature follows production inputs only."""
    return [{key: row.get(key) for key in PRODUCTION_FIELDS if key in row} for row in rows]


def _identity(parts):
    """Content identity used to adopt a Final ID from a previous published workflow."""
    return digest([{k: v for k, v in part.items() if k != "needs_alignment_review"
                    and (k != "parent_line_id" or v is not None)} for part in parts])


def _line_source_refs(line):
    refs = [str(part.get("raw_unit_id") or part.get("line_id")) for part in line.get("parts", [])
            if part.get("raw_unit_id") or part.get("line_id")]
    if not refs:
        refs = [str(x) for x in line.get("source_line_ids", [])]
    return list(dict.fromkeys(refs))


def configure(root, project, mode, force=False):
    """Explicit opt-in. Only 1:1 historical reviews can be adopted safely."""
    raw = read_json(root / "work/asr/transcript.json", default={})
    if raw.get("segments") and mode == "multi":
        asr_engines.compatible(raw.get("engine"), mode, asr_engines.source_language(project))
    if not managed(project):
        scene = read_json(root / FINAL, default={})
        script = read_json(root / SCRIPT, default={})
        if scene and scene.get("meta", {}).get("policy") != "raw_review":
            raise ProjectError("WORKFLOW_LEGACY_SEGMENTS", "This project has legacy dialogue boundaries. Use a new project to adopt the dual workflow.")
        if any(line.get("target_text") for line in script.get("lines", [])) or any((root / "takes").glob("*.json")):
            raise ProjectError("WORKFLOW_EXISTING_DELIVERY", "This project has an existing script or takes. Use a new project to preserve that delivery.")
        if scene:
            atomic_write_json(root / REVIEW / "scene_001.json", scene)
            if script:
                atomic_write_json(root / REVIEW / "assignments.json", script)
    elif mode != project.get("dubbing_workflow") and not force:
        scene = read_json(root / FINAL, default={})
        script = read_json(root / SCRIPT, default={})
        filled = [line for line in script.get("lines", []) if (line.get("target_text") or "").strip()]
        takes = sorted((root / "takes").glob("L*.json"))
        if filled or takes:
            raise ProjectError(
                "WORKFLOW_DELIVERY_EXISTS",
                f"This project already has {len(filled)} translated line(s) and {len(takes)} take(s). "
                "Switching Single/Multi rebuilds final line identities.",
                "Pass an explicit force switch (which archives the current delivery snapshot) only if you accept the rebuild.",
            )
    if managed(project) and mode != project.get("dubbing_workflow"):
        # Preserve the delivery snapshot the user is deliberately leaving behind.
        snapshot = read_json(root / SCRIPT, default={})
        scene = read_json(root / FINAL, default={})
        if snapshot or scene:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            atomic_write_json(root / "work/script/workflows" / f"mode-switch-{stamp}-{time.time_ns()}.json",
                              {"from": project.get("dubbing_workflow"), "to": mode,
                               "script": snapshot, "final_segments": scene, "at": iso_now()})
    project["dubbing_workflow"] = mode
    project["speaker_mode"] = mode
    project["asr_engine"] = asr_engines.DEFAULTS[mode]


def _terminal(text):
    return text.rstrip().rstrip('"\'”’」』）)').endswith(tuple(TERMINAL))


def _spoken(row):
    return any(char.isalnum() for char in row["source_text"])


def _split(row, options):
    """Find text offsets against real aligned tokens. Never interpolate times."""
    text, start, end = row["source_text"], row["start"], row["end"]
    words = row.get("words") or []
    edges = []
    cursor = 0
    previous = start
    for word in words:
        token = str(word.get("text") or "").strip()
        i = text.find(token, cursor) if token else -1
        a, b = word.get("start"), word.get("end")
        if (i < 0 or a is None or b is None or not previous <= a < b <= end
                or any(c.isalnum() for c in text[cursor:i])):
            edges = []
            break
        edges.append((i, a, b))
        cursor = i + len(token)
        previous = b
    if any(c.isalnum() for c in text[cursor:]):
        edges = []
    cuts = []
    anchor = start
    first = 0
    while options.mode == "smart" and end - anchor > options.max_s:
        candidates = []
        for index in range(first + 1, len(edges)):
            char, following, _ = edges[index]
            last = edges[index - 1][2]
            length = last - anchor
            if length < 2 or end - following < .7:
                continue
            if length > options.max_s:
                break
            prefix = text[:char]
            gap = following - last
            reason = ("aligned_pause" if gap >= .18 else "sentence_punctuation" if _terminal(prefix)
                      else "phrase_boundary" if prefix.rstrip().endswith(tuple(PHRASE))
                      or text[char:].startswith(CONNECTORS) or (gap >= .06 and prefix.endswith(" ")) else None)
            if reason:
                penalty = {"aligned_pause": 0, "sentence_punctuation": .5, "phrase_boundary": 1}[reason]
                candidates.append((abs(length - options.target_s) + penalty, index, char, last, following, reason))
        if not candidates:
            break
        _, first, char, last, following, reason = min(candidates)
        cuts.append((char, last, following, reason))
        anchor = following
    parts = []
    char_start, at = 0, start
    for char, stop, next_start, reason in [*cuts, (len(text), end, end, "source_turn_end")]:
        parts.append({
            "line_id": row["line_id"], "raw_unit_id": row.get("raw_unit_id", row["line_id"]),
            "window_index": row.get("window_index"), "window_unit_id": row.get("window_unit_id"),
            "parent_line_id": row.get("parent_line_id"),
            "provisional_speaker_id": row.get("raw_speaker_ref", row.get("speaker_ref")),
            "speaker_ref": row.get("speaker_ref"), "start": at, "end": stop,
            "text": text[char_start:char], "text_range": [char_start, char],
            "boundary_after": reason, "overlap_review": bool(row.get("overlap_review") or row.get("window_boundary_review")),
            "needs_alignment_review": stop - at > options.max_s,
        })
        char_start, at = char, next_start
    return parts


def build_lines(rows, mode, options, pause_evidence=None):
    rows = [dict(row) for row in sorted(rows, key=lambda r: (r["start"], r["end"], r["line_id"]))]
    if not rows:
        raise ProjectError("ASR_EMPTY", "No source turns are available.")
    seen = set()
    furthest = None
    for row in rows:
        start, end = row["start"], row["end"]
        if (row["line_id"] in seen or not math.isfinite(end) or not 0 <= start < end
                or not row["source_text"].strip()):
            raise ProjectError("INVALID_REVIEW_UNIT", f"Invalid source turn {row['line_id']}.")
        seen.add(row["line_id"])
        if furthest and start < furthest["end"]:
            row["overlap_review"] = furthest["overlap_review"] = True
        if furthest is None or end > furthest["end"]:
            furthest = row
    groups = []
    for row in rows:
        for part in _split(row, options):
            if not groups:
                groups.append([part])
                continue
            group = groups[-1]
            prev = group[-1]
            gap_ms = round((part["start"] - prev["end"]) * 1000, 3)
            duration = part["end"] - group[0]["start"]
            short = min(part["end"] - part["start"], prev["end"] - group[0]["start"]) < 1.0
            speaker_ok = part["speaker_ref"] == prev["speaker_ref"] and (mode == "single" or part["speaker_ref"])
            continuous = not _terminal(prev["text"])
            if (speaker_ok and not (part["overlap_review"] or prev["overlap_review"])
                    and part["start"] >= prev["end"] and gap_ms <= options.split_gap_s * 1000
                    and prev["boundary_after"] == "source_turn_end"
                    and (options.mode == "speaker_boundaries" or (
                        duration <= options.max_s and (continuous or short)
                        and (duration <= options.target_s + .5 or short
                             or abs(duration - options.target_s) < abs(prev["end"] - group[0]["start"] - options.target_s))))):
                group.append(part)
            else:
                groups.append([part])
    lines = []
    for group in groups:
        first, last = group[0], group[-1]
        gaps = [{
            "after_line_id": a["line_id"], "before_line_id": b["line_id"],
            "start": a["end"], "end": b["start"], "duration_ms": round((b["start"] - a["end"]) * 1000, 3),
            "type": "source_gap", "basis": "source_turn_timestamps",
        } for a, b in zip(group, group[1:]) if b["start"] > a["end"]]
        text = " ".join(part["text"].strip() for part in group)
        lines.append({
            "scene_id": "scene_001", "source_text": text, "start": first["start"], "end": last["end"],
            "duration": round(last["end"] - first["start"], 6), "included": True,
            "speaker_ref": first["speaker_ref"], "raw_speaker_ref": first["provisional_speaker_id"],
            "source_line_ids": list(dict.fromkeys(part["line_id"] for part in group)),
            "parts": group, "gaps": gaps, "pauses": source_pauses.meaningful(gaps, pause_evidence, options.min_pause_ms),
            "source_pause_policy": f"meaningful_min_{options.min_pause_ms}ms", "status": "confirmed",
            "sentence_continues": last["boundary_after"] != "source_turn_end" and not _terminal(last["text"]),
            "segmentation_reason": ("short_turn_merge" if len(group) > 1 and any(p["end"] - p["start"] < 1 for p in group)
                                    else "continuous_turn_merge" if len(group) > 1 else last["boundary_after"]),
            "needs_alignment_review": any(part["needs_alignment_review"] for part in group) or last["end"] - first["start"] > options.max_s,
            "needs_tts_review": last["end"] - first["start"] > options.max_s,
            "overlap_review": any(part["overlap_review"] for part in group),
        })
    for left, right in zip(lines, lines[1:]):
        if left["speaker_ref"] != right["speaker_ref"]:
            reason = "speaker_change"
        elif left["end"] > right["start"]:
            reason = "overlap_review"
        elif round((right["start"] - left["end"]) * 1000) > options.split_gap_s * 1000:
            reason = "source_pause"
        elif _terminal(left["source_text"]):
            reason = "sentence_punctuation"
        else:
            reason = "duration_or_continuity"
        left["boundary_to_next"] = reason
    return lines


def _basis(slug, project, *, allow_unvalidated=False):
    from . import speakers

    root = require_project(slug)
    raw = read_json(root / REVIEW / "scene_001.json", default={})
    if not raw.get("lines"):
        raise ProjectError("ASR_REVIEW_REQUIRED", "Transcribe the source first.")
    mode = project["dubbing_workflow"]
    options, signature_options, _ = rules(slug, project)
    if mode == "multi":
        approval = read_json(root / APPROVAL, default={})
        mapping = approval.get("mode", "ai")
        state = speakers.state(slug, mapping)
        if not allow_unvalidated and (not state["validated"] or not state["validation"]["ok"]):
            raise ProjectError("SPEAKER_VALIDATION_REQUIRED", "Validate the speaker mapping to build final dubbing segments.")
        revision = state["revision"]
        rows = speakers.enriched(slug, mapping, review=True)
    else:
        mapping, revision = "source", None
        # Optional speaker edits must not split or regroup the single narrator's production lines.
        evidence = read_json(root / "work/asr/raw_asr_units.json", default=raw)
        rows = evidence["lines"]
    # Unspoken punctuation artifacts affect the delivery view, not the raw evidence.
    version = 2 if any(not _spoken(row) for row in rows) else 1
    semantic = digest(["semantic-v1", version, mode, mapping, signature_options, _production_rows(rows)])
    # Legacy signature (registry revision included) is still accepted for documents
    # published before the semantic signature existed, so valid projects do not
    # become stale merely because DubForge was upgraded.
    legacy = digest([version, mode, mapping, revision, signature_options, rows])
    return raw, rows, options, mapping, revision, semantic, legacy


def _doc_matches(doc, semantic, legacy):
    """A published workflow is current if either fingerprint proves it.

    Legacy documents (published before the semantic signature, identifiable by the
    reduced options fingerprint they were built with) are judged only by the legacy
    fingerprint; new documents prefer the semantic one, which ignores cosmetic edits.
    """
    meta = doc.get("meta", {}) or {}
    options = meta.get("options") or {}
    legacy_document = bool(meta.get("workflow_signature")) and not ({"min_pause_ms", "split_gap_s", "mode"} & options.keys())
    if not legacy_document and meta.get("semantic_signature") == semantic:
        return True
    stored = meta.get("workflow_signature")
    return bool(stored) and stored == legacy


def _allocate_ids(lines, ledger, previous, mode, mapping):
    """Allocate stable Final IDs. Unrelated lines are never renumbered.

    The counter also clears the spine currently being replaced so a rebuild can
    never reissue an ID that an active narration Final Segments document holds.
    For a Dubbing-only project this is identical to the ledger maximum.
    """
    number = max([int(lid[1:]) for lid in ledger.values()]
                 + [int(line["line_id"][1:]) for line in previous.get("lines", [])
                    if isinstance(line.get("line_id"), str)
                    and re.fullmatch(r"L[0-9]{6}", line["line_id"])]
                 + [500000])
    prior = {line["line_id"]: line for line in previous.get("lines", [])}
    same_workflow = (previous.get("meta", {}).get("workflow_mode") == mode
                     and previous.get("meta", {}).get("mapping_mode") == mapping)
    prior_ids = {_identity(line.get("parts", [])): line["line_id"]
                 for line in prior.values()} if same_workflow else {}
    used, allocated = set(), []
    for line in lines:
        key = digest([mode, mapping, [{k: v for k, v in part.items() if k != "parent_line_id" or v is not None}
                                      for part in line["parts"]]])
        if key not in ledger:
            adopted = prior_ids.get(_identity(line["parts"]))
            if adopted and adopted not in used:
                ledger[key] = adopted
            else:
                number += 1
                if number > 999999:
                    raise ProjectError("SEGMENT_ID_EXHAUSTED", "Too many distinct final segments in this project.")
                ledger[key] = f"L{number:06d}"
        lid = ledger[key]
        if lid in used:
            # Defensive: never let two current lines share one identity. Prior IDs
            # are legitimate (the ledger is authoritative); only this run must be unique.
            number += 1
            if number > 999999:
                raise ProjectError("SEGMENT_ID_EXHAUSTED", "Too many distinct final segments in this project.")
            ledger[key] = f"L{number:06d}"
            lid = ledger[key]
        used.add(lid)
        allocated.append(lid)
    return allocated


def _reconcile(previous, old_script, lines, root):
    """Compare a prospective line set with the published one. Read-only."""
    prior = {line["line_id"]: line for line in previous.get("lines", [])}
    prior_script = {line["line_id"]: line for line in old_script.get("lines", [])}
    current = {line["line_id"]: line for line in lines}
    retired = [lid for lid in prior if lid not in current]
    new = [lid for lid in current if lid not in prior]
    prior_by_raw = {}
    for lid, line in prior.items():
        for raw in _line_source_refs(line):
            refs = prior_by_raw.setdefault(raw, [])
            if lid not in refs:
                refs.append(lid)
    new_to_old = {}
    for lid in new:
        old_ids = []
        for raw in _line_source_refs(current[lid]):
            for candidate in prior_by_raw.get(raw, []):
                if candidate not in old_ids:
                    old_ids.append(candidate)
        new_to_old[lid] = old_ids
    old_to_new = {}
    for new_id, old_ids in new_to_old.items():
        for old_id in old_ids:
            old_to_new.setdefault(old_id, []).append(new_id)
    archived = []
    for lid in retired:
        row = prior_script.get(lid, {})
        text = (row.get("target_text") or "").strip()
        src = prior[lid]
        takes_path = root / "takes" / f"{lid}.json"
        take = read_json(takes_path, default={}) or {}
        archived.append({
            "line_id": lid, "target_text": text,
            "target_tagged_text": row.get("target_tagged_text"),
            "source_text": src.get("source_text", ""), "speaker_ref": src.get("speaker_ref"),
            "start": src.get("start"), "end": src.get("end"),
            "source_line_ids": src.get("source_line_ids", []),
            "replacement_line_ids": old_to_new.get(lid, []),
            "has_translation": bool(text),
            "has_take": takes_path.is_file(),
            "take_wav_sha256": take.get("wav_sha256"),
        })
    preserved = [lid for lid in current if (prior_script.get(lid, {}).get("target_text") or "").strip()]
    review = []
    for lid, line in current.items():
        old = prior.get(lid)
        if old is None:
            review.append(lid)
        elif (old.get("source_text") or "") != (line.get("source_text") or "") \
                or old.get("speaker_ref") != line.get("speaker_ref"):
            review.append(lid)
    review.sort(key=lambda lid: (current[lid].get("start") or 0, lid))
    affected = []
    for lid in review:
        line = current[lid]
        old_ids = new_to_old.get(lid, [])
        candidates = [{"line_id": o, "target_text": prior_script[o].get("target_text")}
                      for o in old_ids if (prior_script.get(o, {}).get("target_text") or "").strip()]
        affected.append({
            "line_id": lid,
            "state": "new" if lid in new else "changed",
            "previous_line_ids": old_ids,
            "previous_target_text": candidates[0]["target_text"] if len(candidates) == 1 else None,
            "archived_target_candidates": candidates,
            "source_text": line.get("source_text"), "speaker_ref": line.get("speaker_ref"),
            "start": line.get("start"), "end": line.get("end"),
            "source_line_ids": line.get("source_line_ids", []),
        })
    ordered = sorted(current.values(), key=lambda line: (line.get("start") or 0, line["line_id"]))
    boundary = []
    review_set = set(review)
    for index, line in enumerate(ordered):
        if line["line_id"] not in review_set:
            continue
        for neighbour in (index - 1, index + 1):
            if 0 <= neighbour < len(ordered):
                nid = ordered[neighbour]["line_id"]
                if nid not in review_set and nid not in boundary:
                    boundary.append(nid)
    report = {
        "schema_version": "1",
        "created_at": iso_now(),
        "counts": {
            "previous": len(prior), "current": len(current), "kept": len(current) - len(new),
            "new": len(new), "retired": len(retired),
            "translations_preserved": len(preserved),
            "translations_archived": sum(1 for entry in archived if entry["has_translation"]),
            "takes_preserved": sum(1 for lid in current if (root / "takes" / f"{lid}.json").is_file()),
            "takes_orphaned": sum(1 for entry in archived if entry["has_take"]),
            "review_required": len(review),
        },
        "kept_line_ids": [lid for lid in current if lid in prior],
        "new_line_ids": new,
        "retired_line_ids": retired,
        "archived_translations": [entry for entry in archived if entry["has_translation"]],
        "orphaned_takes": [{"line_id": entry["line_id"], "replacement_line_ids": entry["replacement_line_ids"],
                            "wav_sha256": entry["take_wav_sha256"]}
                           for entry in archived if entry["has_take"]],
        "review_line_ids": review,
        "affected_lines": affected,
        "boundary_line_ids": boundary,
        "lineage": {"raw_to_final": _index_sources(lines),
                    "retired_to_replacement": {entry["line_id"]: entry["replacement_line_ids"] for entry in archived}},
    }
    meta = {}
    for entry in affected:
        lid = entry["line_id"]
        meta[lid] = {
            "supersedes": new_to_old.get(lid, []),
            "previous_line_ids": new_to_old.get(lid, []),
            "needs_translation_review": True,
            "translation_review_reason": "new_segment" if lid in new else "source_changed",
            "archived_target_candidates": [c["target_text"] for c in entry["archived_target_candidates"]],
        }
    return report, meta, archived, old_to_new


def status(slug, project=None):
    project = project or load_project(slug)
    is_managed = managed(project)
    if not is_managed and project.get("ai_visual_mode") != "explanation":
        return {"managed": False}
    root = require_project(slug)
    with _lock(slug):
        recover(root)
        doc = read_json(root / FINAL, default={})
        if not is_managed:
            if narration_current(doc):
                return {"managed": False, "ready": True, "policy": "narration",
                        "narration": True, "segments": len(doc["lines"])}
            return {"managed": False}
        review = read_json(root / REVIEW / "scene_001.json", default={})
        base = {"managed": True, "mode": project["dubbing_workflow"], "ready": False,
                "policy": (doc.get("meta") or {}).get("policy"), "narration": False,
                "rules": rules(slug, project)[2],
                "review_ready": bool(review.get("lines")),
                "recorded_asr": review.get("meta", {}).get("engine"),
                "recorded_alignment": review.get("meta", {}).get("aligned"),
                "previous_final": bool(doc.get("meta", {}).get("workflow_signature")),
                "rebuild": latest_rebuild(slug)}
        if narration_current(doc):
            # Explanation is the active timing authority; ASR/review are reference
            # context and may legitimately be absent or stale for that workflow.
            return {**base, "ready": True, "narration": True, "segments": len(doc["lines"]),
                    "alignment_reviews": 0, "tts_reviews": 0,
                    "narration_fingerprint": doc["meta"].get("analysis_fingerprint")}
        try:
            _, _, _, _, _, semantic, legacy = _basis(slug, project)
        except ProjectError as exc:
            return {**base, "reason": exc.reason, "code": exc.code}
        if not _doc_matches(doc, semantic, legacy):
            return {**base, "reason": "Build final segments for the current workflow.", "code": "FINAL_SEGMENTS_STALE"}
        return {**base, "ready": True, "segments": len(doc["lines"]),
                "alignment_reviews": sum(line["needs_alignment_review"] for line in doc["lines"]),
                "tts_reviews": sum(bool(line.get("needs_tts_review")) for line in doc["lines"]),
                "semantic_signature": doc.get("meta", {}).get("semantic_signature")}


def _lock(slug):
    from .speakers import _lock as speaker_lock
    return speaker_lock(slug)


def require_current(slug):
    result = status(slug)
    if result["managed"] and not result["ready"]:
        raise ProjectError(result["code"], result["reason"])
    return result


def final_lines(slug):
    require_current(slug)
    return read_json(require_project(slug) / FINAL, default={}).get("lines", [])


def latest_rebuild(slug):
    root = require_project(slug)
    doc = read_json(root / REBUILD_REPORT, default={}) or {}
    if not doc:
        return None
    return {"created_at": doc.get("created_at"), "counts": doc.get("counts", {}),
            "report": REBUILD_REPORT}


def archived_translations(slug, limit=200):
    root = require_project(slug)
    records = []
    for path in sorted((root / "work/script/archived").glob("*.json"))[-10:]:
        doc = read_json(path, default={}) or {}
        for line in doc.get("lines", []):
            records.append({**line, "archived_at": doc.get("created_at"), "source": path.name})
    return {"archived": records[-limit:], "rebuild": latest_rebuild(slug)}


def build(slug):
    from . import script

    root = require_project(slug)
    with _lock(slug):
        project = load_project(slug)
        if not managed(project):
            raise ProjectError("WORKFLOW_NOT_SELECTED", "Select a dubbing workflow in Transcription settings.")
        recover(root)
        previous = read_json(root / FINAL, default={})
        if project.get("ai_visual_mode") == "explanation" and narration_current(previous):
            return status(slug, project)
        raw, rows, options, mapping, revision, semantic, legacy = _basis(slug, project)
        if _doc_matches(previous, semantic, legacy):
            return status(slug, project)
        mode = project["dubbing_workflow"]
        lines = build_lines([row for row in rows if _spoken(row)], mode, options, source_pauses.Evidence(root, options.min_pause_ms))
        non_spoken = [{**row, "reason": "punctuation_only_asr_turn"} for row in rows if not _spoken(row)]
        ledger_path = root / "work/segments/workflow-ids.json"
        ledger = read_json(ledger_path, default={})
        allocated = _allocate_ids(lines, ledger, previous, mode, mapping)
        prior = {line["line_id"]: line for line in previous.get("lines", [])}
        for line, lid in zip(lines, allocated):
            line.update(line_id=lid, language=raw.get("lines", [{}])[0].get("language"),
                        speaker_mapping="human" if mapping == "human" else "ai",
                        speaker_resolution="validated" if mode == "multi" and line["speaker_ref"] else "source",
                        included=prior.get(lid, {}).get("included", True))
        source_to_final = {**{row["line_id"]: [] for row in non_spoken}, **_index_sources(lines)}
        old_script = read_json(root / SCRIPT, default={})
        report, line_meta, archived, old_to_new = _reconcile(previous, old_script, lines, root)
        report["previous_signature"] = previous.get("meta", {}).get("workflow_signature")
        report["new_signature"] = semantic
        report["mode"] = mode
        report["mapping_mode"] = mapping
        doc = {**raw, "lines": lines, "meta": {**raw.get("meta", {}), "policy": "final_dubbing",
               "workflow_mode": mode, "workflow_signature": semantic, "semantic_signature": semantic,
               "mapping_mode": mapping, "mapping_revision": revision, "options": options.model_dump(),
               "source_to_final": source_to_final, "non_spoken_source": non_spoken,
               "rebuild_report": REBUILD_REPORT}}
        old_key = previous.get("meta", {}).get("workflow_signature") or "legacy"
        previous_rows = {row["line_id"]: row for row in old_script.get("lines", [])}
        history = root / "work/script/workflows"
        saved = read_json(history / f"{semantic}.json", default={})
        previous_rows.update({row["line_id"]: row for row in saved.get("lines", [])})
        next_revision = old_script.get("revision", 0) + 1
        next_script = script.empty_document(project, doc, revision=next_revision)
        for line in next_script["lines"]:
            old = previous_rows.get(line["line_id"], {})
            if old.get("target_text"):
                for field in ("target_text", "target_tagged_text", "target_annotations", "target_language", "status", "validation", "revision"):
                    if field in old:
                        line[field] = old[field]
            meta = line_meta.get(line["line_id"])
            if meta:
                line["needs_translation_review"] = True
                line["translation_review_reason"] = meta["translation_review_reason"]
                if meta["supersedes"]:
                    line["supersedes"] = meta["supersedes"]
                if meta["archived_target_candidates"]:
                    line["archived_target_candidates"] = meta["archived_target_candidates"]
        batch = WriteBatch(root)
        if previous:
            batch.write(root / "work/segments/workflows" / f"{old_key}.json", previous)
        if old_script:
            batch.write(history / f"{old_key}.json", old_script)
        batch.write(ledger_path, ledger)
        batch.write(root / SCRIPT, next_script)
        batch.write(root / "work/script/revisions" / f"{next_revision}.json", next_script)
        batch.write(root / FINAL, doc)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        report_path = f"work/segments/rebuild-reports/{stamp}-{time.time_ns()}.json"
        batch.write(root / report_path, report)
        batch.write(root / REBUILD_REPORT, report)
        archived_lines = [entry for entry in archived if entry["has_translation"]]
        if archived_lines:
            batch.write(root / "work/script/archived" / f"{stamp}-{time.time_ns()}.json",
                        {"schema_version": "1", "created_at": iso_now(), "replaced_signature": old_key,
                         "new_signature": semantic, "lines": archived_lines})
        lineage_path = root / LINEAGE
        lineage = read_json(lineage_path, default={}) or {}
        history_rows = (lineage.get("history") or [])[-49:]
        history_rows.append({"signature": semantic, "at": iso_now(), "mode": mode, "mapping_mode": mapping,
                             "source_to_final": source_to_final,
                             "retired_line_ids": report["retired_line_ids"],
                             "retired_to_replacement": report["lineage"]["retired_to_replacement"]})
        batch.write(lineage_path, {"schema_version": "1", "current": {"signature": semantic, "source_to_final": source_to_final},
                                   "history": history_rows})
        for entry in report["orphaned_takes"]:
            path = root / "takes" / f"{entry['line_id']}.json"
            take = read_json(path, default={}) or {}
            if take:
                take["orphaned_by_rebuild"] = {"at": iso_now(), "signature": semantic,
                                               "replacement_line_ids": entry["replacement_line_ids"],
                                               "original_line_id": entry["line_id"]}
                batch.write(path, take)
        batch.commit(None, next_revision)
        return status(slug, project)


def impact(slug, mode=None):
    """Dry-run: project the rebuild delta for a pending, not-yet-validated mapping."""
    from . import speakers

    project = load_project(slug)
    root = require_project(slug)
    with _lock(slug):
        if not managed(project):
            raise ProjectError("WORKFLOW_NOT_SELECTED", "Select a dubbing workflow in Transcription settings.")
        recover(root)
        if project["dubbing_workflow"] == "multi":
            mapping_mode = mode or read_json(root / APPROVAL, default={}).get("mode", "ai")
            validation = speakers.state(slug, mapping_mode)["validation"]
        else:
            validation = {"ok": True, "issues": [], "warnings": []}
        if not validation.get("ok"):
            return {"ok": False, "code": "SPEAKER_VALIDATION_INCOMPLETE",
                    "reason": "Fix the speaker mapping issues before building final lines.",
                    "validation": validation}
        raw, rows, options, mapping, revision, semantic, legacy = _basis(slug, project, allow_unvalidated=True)
        previous = read_json(root / FINAL, default={})
        ledger = read_json(root / "work/segments/workflow-ids.json", default={})
        lines = build_lines([row for row in rows if _spoken(row)], project["dubbing_workflow"],
                            options, source_pauses.Evidence(root, options.min_pause_ms))
        allocated = _allocate_ids(lines, copy.deepcopy(ledger), previous, project["dubbing_workflow"], mapping)
        for line, lid in zip(lines, allocated):
            line["line_id"] = lid
        old_script = read_json(root / SCRIPT, default={})
        report, _, _, _ = _reconcile(previous, old_script, lines, root)
        report["current_signature"] = previous.get("meta", {}).get("workflow_signature")
        report["impact_signature"] = semantic
        report["changed"] = not _doc_matches(previous, semantic, legacy)
        return {"ok": True, "changed": report["changed"], "rebuild": report,
                "validation": validation, "rules": rules(slug, project)[2]}


def _index_sources(lines):
    mapping = {}
    for line in lines:
        for raw in line["source_line_ids"]:
            mapping.setdefault(raw, []).append(line["line_id"])
    return mapping


def target_voice(project, line):
    profile = (project.get("voice") or {}).get("profile")
    if project["dubbing_workflow"] == "single":
        return {"kind": "narrator", "key": "narrator", "profile": profile}
    speaker = line.get("speaker_ref", line.get("speaker_id"))
    key = f"human:{speaker}" if speaker and line.get("speaker_mapping") == "human" else speaker
    binding = (project.get("speaker_voices") or {}).get(key)
    return {"kind": "character", "key": key, "binding": binding,
            "default_profile": profile if not binding else None}


def handoff(slug, document=None):
    """The Master source view remains readable even when optional analysis is skipped."""
    project = load_project(slug)
    root = require_project(slug)
    with _lock(slug):
        require_current(slug)
        final = read_json(root / FINAL)
        meta = final.get("meta") or {}
        script = read_json(root / SCRIPT, default={})
        scripts = {line["line_id"]: line.get("target_text", "") for line in script.get("lines", [])}
        annotations = {line["line_id"]: line.get("ai_analysis") for line in (document or {}).get("lines", [])}
        languages = project.get("languages") or {}
        workflow_mode = project.get("dubbing_workflow")
        return {**(document or {}), "schema_version": "2.0", "project_id": slug,
                "workflow_mode": workflow_mode, "source_media": project.get("source"),
                "source_language": languages.get("source"), "target_language": languages.get("target"),
                "asr": {**read_json(root / "work/asr/input.json", default={}),
                        "engine": meta.get("engine"), "aligned": meta.get("aligned"),
                        "granularity": meta.get("granularity"),
                        "window_plan": meta.get("window_plan")},
                "mapping_mode": meta.get("mapping_mode"),
                "mapping_revision": meta.get("mapping_revision"),
                "narration": narration_current(final),
                "validation": {"final_segments": "current", "speakers": "approved" if workflow_mode == "multi" else "optional"},
                "source_to_final": meta.get("source_to_final") or {},
                "non_spoken_source": meta.get("non_spoken_source", []),
                "analysis_windows": (document or {}).get("analysis_windows", []),
                "analysis_state": (document or {}).get("analysis_state", "not_started"),
                "lines": [{**line, "segment_id": line["line_id"], "original_text": line["source_text"],
                           "speaker_id": line["speaker_ref"], "target_voice": target_voice(project, line),
                           "target_text": scripts.get(line["line_id"], ""),
                           "ai_analysis": annotations.get(line["line_id"]) or {"status": "pending", "human_verified": False}}
                          for line in final["lines"]]}
