"""Legacy validated dialogue build and historical Master JSON compatibility."""
from __future__ import annotations

import hashlib
import json

from ..atomicio import atomic_write_json, read_json
from ..project import ProjectError, load_project, require_project
from . import speakers

def _signature(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _approved(slug):
    human = speakers.state(slug, "human")
    mode = "human" if human["published_revision"] is not None else "ai"
    return mode, human if mode == "human" else speakers.state(slug, mode)


def status(slug):
    root = require_project(slug)
    data = read_json(root / "work/analysis/master_dubbing.json", default={})
    if not data:
        return {"available": False}
    mode, state = _approved(slug)
    windows = data.get("analysis_windows", [])
    return {
        "available": True,
        "stale": not state["validated"] or (mode, state["revision"]) !=
                 (data.get("mapping_mode"), data.get("mapping_revision")),
        "completed": sum(item["status"] == "ok" for item in windows),
        "failed": sum(item["status"] == "failed" for item in windows),
        "total": data.get("planned_window_count", len(windows)),
    }


def _split_aligned(line, next_id):
    """Use real word timing only when tokens can be located in the source text."""
    words = line["alignment_words"]
    text = line["original_text"]
    if len(words) < 2 or line["end"] - line["start"] <= 12:
        return [line]
    cursor = 0
    edges = []
    for word in words:
        token = word.get("text", "").strip()
        position = text.find(token, cursor) if token else -1
        if position < 0:
            return [line]
        edges.append(position)
        cursor = position + len(token)
    cuts = []
    offset = 0
    while line["end"] - (words[offset]["start"] if offset else line["start"]) > 12:
        anchor = words[offset]["start"] if offset else line["start"]
        options = [
            i for i in range(offset + 1, len(words))
            if anchor + 3 <= words[i-1]["end"] <= anchor + 12
            and words[i-1]["end"] <= words[i]["start"]
            and (words[i]["start"] - words[i-1]["end"] >= .32
                 or text[:edges[i]].rstrip().endswith(("。", "！", "？", "，", ".", ",", "?", "!")))
        ]
        if not options:
            break
        offset = options[-1]
        cuts.append(offset)
    if not cuts:
        return [line]
    result = []
    for i, (a, b) in enumerate(zip([0, *cuts], [*cuts, len(words)])):
        result.append({
            **line,
            "line_id": line["line_id"] if not i else next(next_id),
            "start": line["start"] if not i else words[a]["start"],
            "end": line["end"] if b == len(words) else words[b-1]["end"],
            "original_text": text[edges[a] if a else 0:edges[b] if b < len(words) else len(text)],
            "alignment_words": words[a:b],
            "review_line_id": line["line_id"],
        })
    return result


def build(slug):
    root = require_project(slug)
    with speakers._lock(slug):
        mode, state = _approved(slug)
        if not state["validated"] or not state["validation"]["ok"]:
            raise ProjectError("SPEAKER_VALIDATION_REQUIRED", "Validate the current speaker mapping before building dialogue.")
        lines = speakers.enriched(slug, mode)
    utterances = []
    ids = set()
    for line in lines:
        lid = line["line_id"]
        if lid in ids or not 0 <= line["start"] < line["end"]:
            raise ProjectError("INVALID_REVIEW_UNIT", f"Invalid review unit {lid}")
        ids.add(lid)
        utterances.append({
            "line_id": lid, "start": line["start"], "end": line["end"],
            "speaker_id": line["speaker_ref"], "original_text": line["source_text"],
            "raw_speaker_id": line["raw_speaker_ref"],
            "source_unit_ids": [line.get("raw_unit_id", lid)],
            "alignment_words": line.get("words") or [],
        })
    utterances.sort(key=lambda line: (line["start"], line["line_id"]))
    snapshot = {"mode": mode, "revision": state["revision"], "utterances": utterances}
    signature = _signature(snapshot)
    # Merge only a close, unfinished continuation by the same known speaker.
    from itertools import count
    highest = max((int(lid[1:]) for lid in ids if lid.startswith("L") and lid[1:].isdigit()), default=0)
    next_id = (f"L{i:06d}" for i in count(highest + 1))
    segments = []
    for line in (piece for unit in utterances for piece in _split_aligned(unit, next_id)):
        previous = segments[-1] if segments else None
        if (previous and line["speaker_id"] and previous["speaker_id"] == line["speaker_id"]
                and 0 <= line["start"] - previous["end"] <= .35
                and line["end"] - previous["start"] <= 12
                and previous["original_text"].rstrip().endswith(("，", "、", ","))):
            previous["end"] = line["end"]
            previous["original_text"] += " " + line["original_text"]
            previous["source_unit_ids"] += line["source_unit_ids"]
            previous["review_line_ids"].append(line.get("review_line_id", line["line_id"]))
        else:
            segments.append({**{k: v for k, v in line.items() if k != "alignment_words"},
                             "review_line_ids": [line.get("review_line_id", line["line_id"])]})
    folder = root / "work/analysis"
    atomic_write_json(folder / "validated_utterances.json", {**snapshot, "signature": signature})
    result = {"speaker_snapshot": signature, "mapping_mode": mode,
              "mapping_revision": state["revision"], "lines": segments}
    atomic_write_json(folder / "final_dubbing_segments.json", result)
    return result


def windows(lines, duration):
    groups = []
    for line in lines:
        if line["end"] > duration + .05:
            raise ProjectError("ANALYSIS_RANGE_INVALID", f'{line["line_id"]} extends past the source')
        if not groups or (line["end"] - groups[-1][0]["start"] > 20
                          or line["start"] - groups[-1][-1]["end"] > 3):
            groups.append([])
        groups[-1].append(line)
    result = []
    for i, group in enumerate(groups, 1):
        start = max(0, group[0]["start"] - .25)
        end = min(duration, max(line["end"] for line in group) + .25)
        result.append({"id": f"AV{i:05d}", "start": start, "end": end, "lines": group})
    return result


def parse(content, lines):
    data = json.loads(content)
    if not isinstance(data, dict) or not isinstance(data.get("scene"), dict):
        raise ValueError("Expected scene object")
    rows = data.get("dialogues", [])
    if not isinstance(rows, list):
        raise ValueError("Expected dialogue array")
    valid = {line["line_id"] for line in lines}
    seen = set()
    dialogues = []
    for row in rows:
        if not isinstance(row, dict) or row.get("line_id") not in valid or row["line_id"] in seen:
            raise ValueError("Unknown or duplicate dialogue ID")
        seen.add(row["line_id"])
        result = {"line_id": row["line_id"]}
        for field in ("vocal_emotion", "vocal_delivery", "emotion_change", "visual_context",
                      "speaker_visual_match", "uncertainty"):
            if isinstance(row.get(field), str):
                result[field] = row[field][:400]
        if len(result) == 1:
            raise ValueError("No usable fields for dialogue " + row["line_id"])
        dialogues.append(result)
    if seen != valid:
        raise ValueError("Missing dialogue observations: " + ", ".join(sorted(valid - seen)))
    scene = {k: v[:500] for k, v in data["scene"].items()
             if k in {"environment", "visible_actions", "scene_situation", "visual_emotion", "uncertainty"}
             and isinstance(v, str)}
    if not scene:
        raise ValueError("No usable scene fields")
    return {"scene": scene, "dialogues": dialogues}
