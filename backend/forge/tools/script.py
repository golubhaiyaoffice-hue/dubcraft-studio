"""script.* — read/validate/save the dubbed script artifact (revisioned, CAS)."""
from __future__ import annotations
import copy
import json
import re
from pathlib import Path

from ..atomicio import atomic_write_json, read_json
from ..manifest import record, iso_now
from ..project import require_project, ProjectError, load_project
from . import target_tags

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uff5f]")
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_LINE_RE = re.compile(r"^L\d{6}$")

DEFAULT_RATE = 11.5  # Devanagari chars ≈ mātrā proxy for fast Hindi delivery (owner-tuned)

def _segments(d: Path, scene_id: str) -> dict:
    p = d / "work" / "segments" / f"{scene_id}.json"
    if not p.is_file():
        raise ProjectError("SEGMENTS_MISSING", f"{p} not found", "Run `forge segment build`.")
    return json.loads(p.read_text(encoding="utf-8"))

def dubbed_path(d: Path) -> Path:
    return d / "work" / "script" / "dubbed.json"


def _pending_row(line, target_lang):
    return {
        "line_id": line["line_id"], "scene_id": line["scene_id"],
        "speaker_ref": line["speaker_ref"], "source_text": line["source_text"],
        "target_text": "", "target_language": target_lang,
        "status": "pending", "revision": 0,
        "validation": {"script_leak": None, "timing": "pending"},
    }


def _reconcile_document(doc, seg_lines, target_lang):
    """Bring the dubbed document in line with the current Final Segments skeleton.

    Heals line rows missing from the document (created as pending empties — never
    guessed, never remapped) and reports rows whose Final line no longer exists
    (preserved, never dropped). Returns (doc, healed_ids, orphan_ids).
    """
    lines = doc.setdefault("lines", [])
    final_ids = {line["line_id"] for line in seg_lines}
    doc_ids = {row.get("line_id") for row in lines}
    healed = sorted(final_ids - doc_ids)
    orphans = sorted(doc_ids - final_ids)
    if healed:
        by_id = {}
        for row in lines:
            by_id.setdefault(row.get("line_id"), row)
        rebuilt = [by_id.get(s["line_id"]) or _pending_row(s, target_lang) for s in seg_lines]
        rebuilt.extend(row for row in lines if row.get("line_id") not in final_ids)
        doc["lines"] = rebuilt
    return doc, healed, orphans

def empty_document(project, segments, *, revision=0):
    languages = project.get("languages") or {}
    target = languages.get("target", "hi")
    return {
        "schema_version": "1.0", "revision": revision, "based_on": None,
        "language": target, "source_language": languages.get("source", "zh"),
        "lines": [{
            "line_id": line["line_id"], "scene_id": line["scene_id"], "speaker_ref": line["speaker_ref"],
            "source_text": line["source_text"], "target_text": "", "target_language": target,
            "status": "pending", "revision": 0,
            "validation": {"script_leak": None, "timing": "pending"},
        } for line in segments["lines"]],
    }


def load_dubbed(slug: str) -> dict:
    from .dubbing_workflow import require_current
    require_current(slug)
    d = require_project(slug)
    p = dubbed_path(d)
    if not p.is_file():
        seg = _segments(d, "scene_001")
        doc = empty_document(load_project(slug), seg)
        atomic_write_json(p, doc)
        return doc
    return json.loads(p.read_text(encoding="utf-8"))

def show(slug: str, line_id: str | None = None, scene_id: str = "scene_001") -> dict:
    from .speakers import apply_published_to_script
    doc = apply_published_to_script(slug, load_dubbed(slug))
    lines = doc["lines"]
    if line_id:
        lines = [l for l in lines if l["line_id"] == line_id]
        if not lines:
            raise ProjectError("LINE_UNKNOWN", f"no such line: {line_id}", "See `forge script show --json`.")
    seg = {l["line_id"]: l for l in _segments(require_project(slug), scene_id)["lines"]}
    out = []
    for l in lines:
        s = seg.get(l["line_id"], {})
        out.append({**l, "start": s.get("start"), "end": s.get("end"),
                    "duration": s.get("duration"),
                    "budget_chars": round((s.get("duration") or 0) * DEFAULT_RATE)})
    return {"revision": doc["revision"], "lines": out}

def validate_scripts(items: list[dict], target_lang: str) -> dict:
    problems, warnings = [], []
    for it in items:
        lid = it.get("line_id")
        txt = (it.get("target_text") or "").strip()
        if not lid:
            problems.append("entry without line_id")
            continue
        if _CJK.search(txt):
            problems.append(f"{lid}: SOURCE_LANGUAGE_LEAK (CJK characters in target text)")
        if target_lang == "hi" and txt and not _DEVANAGARI.search(txt):
            warnings.append(f"{lid}: no Devanagari characters (pure Latin line?)")
        chars = len(txt)
        if it.get("budget_chars") and chars:
            ratio = chars / max(it["budget_chars"], 1)
            if ratio > 2.0:
                warnings.append(f"{lid}: {ratio:.1f}x budget (long — fit stage or a shorter rewrite needed)")
            elif ratio > 1.3:
                warnings.append(f"{lid}: {ratio:.1f}x budget (long for slot)")
    ok = not problems
    return {"ok": ok, "problems": problems, "warnings": warnings}

def put(slug: str, file: str | Path, allow_partial: bool = False,
        expected_revision: int | None = None) -> dict:
    from .dubbing_workflow import _lock
    with _lock(slug):
        return _put(slug, file, allow_partial, expected_revision)


def _put(slug, file, allow_partial, expected_revision):
    d = require_project(slug)
    proj = load_project(slug)
    target_lang = proj.get("languages", {}).get("target", "hi")
    doc = load_dubbed(slug)
    if expected_revision is not None and doc["revision"] != expected_revision:
        raise ProjectError("REVISION_CONFLICT",
                           f"script revision moved ({doc['revision']} != {expected_revision})",
                           "Re-read (`forge script show`), merge, save again.")
    raw = json.loads(Path(file).read_text(encoding="utf-8"))
    items = _normalize_import(raw)
    seg_lines = _segments(d, "scene_001")["lines"]
    seg = {l["line_id"]: l for l in seg_lines}
    doc, healed, orphans = _reconcile_document(doc, seg_lines, target_lang)
    final_ids = set(seg)
    unknown = sorted({it["line_id"] for it in items if it["line_id"] not in final_ids})
    if unknown:
        sample = ", ".join(unknown[:8]) + (" …" if len(unknown) > 8 else "")
        raise ProjectError("LINE_UNKNOWN",
                           f"import contains unknown line_id(s): {sample} (not part of the current Final Segments)",
                           "Copy fresh Input JSON and revalidate; the pasted response is preserved.")
    existing = {l["line_id"]: i for i, l in enumerate(doc["lines"])}
    merged = {l["line_id"]: dict(l) for l in doc["lines"]}
    for it in items:
        lid = it["line_id"]
        if lid not in existing:  # defensive; `unknown` above already raised once with the full list
            raise ProjectError("LINE_UNKNOWN",
                               f"import contains unknown line_id(s): {lid}",
                               "Copy fresh Input JSON and revalidate; the pasted response is preserved.")
        m = merged[lid]
        tagged = it.get("target_tagged_text", it["target_text"])
        if "target_tagged_text" in it or m.get("target_annotations") or any(tag in tagged for tag in ("[emotion", "[delivery", "[pause")):
            try:
                m.update(target_tags.parse(tagged))
            except ValueError as exc:
                raise ProjectError("SCRIPT_INVALID", f"{lid} — {exc}") from exc
        else:
            m["target_text"] = it["target_text"].strip()
            m.pop("target_tagged_text", None)
            m.pop("target_annotations", None)
        if it.get("speaker_ref") and not proj.get("dubbing_workflow"):
            m["speaker_ref"] = it["speaker_ref"]  # confirmed diarization correction (persisted)
            m["speaker_override"] = it["speaker_ref"]
            m["speaker_origin"] = "manual"
        m["status"] = "machine"
        m["revision"] = m.get("revision", 0) + 1
        m["validation"] = {"script_leak": False, "timing": "pending"}
        dur = seg.get(lid, {}).get("duration", 0)
        m["_budget_chars"] = round(dur * DEFAULT_RATE)
    # completeness report (never silently partial)
    filled = [l for l in merged.values() if l["target_text"].strip()]
    missing = [l["line_id"] for l in merged.values() if not l["target_text"].strip()]
    check = validate_scripts(
        [{"line_id": l["line_id"], "target_text": l["target_text"],
           "budget_chars": l.get("_budget_chars")} for l in merged.values()], target_lang)
    if check["problems"]:
        raise ProjectError("SCRIPT_INVALID",
                           "; ".join(check["problems"][:5]) + (" …" if len(check["problems"]) > 5 else ""),
                           "Fix those lines in the import file and retry.")
    if missing and not allow_partial:
        raise ProjectError("SCRIPT_INCOMPLETE",
                           f"{len(missing)} line(s) have no target text: {', '.join(missing[:8])}" +
                           (" …" if len(missing) > 8 else ""),
                           "Provide all lines, or pass --allow-partial to keep a work-in-progress.")
    for l in merged.values():
        l.pop("_budget_chars", None)
    doc["lines"] = list(merged.values())
    doc["revision"] += 1
    doc["based_on"] = f"revisions/{doc['revision'] - 1}.json"
    doc["updated_at"] = iso_now()
    rev = d / "work" / "script" / "revisions" / f"{doc['revision']}.json"
    atomic_write_json(rev, doc)
    atomic_write_json(dubbed_path(d), doc)
    note = f"revision {doc['revision']}, {len(items)} lines"
    if healed:
        note += f", healed {len(healed)} line(s) missing from the dubbed document"
    record(d, "script.put", dubbed_path(d), inputs=[Path(file)], note=note)
    return {"revision": doc["revision"], "filled": len(filled), "total": len(merged),
            "missing": missing, "warnings": check["warnings"],
            "repaired_missing": len(healed), "orphan_lines": orphans[:20]}

def _normalize_import(raw):
    """Accept: {"lines":[...]} | bare array | legacy {"1": {"human_like": "..."}, ...}."""
    if isinstance(raw, dict) and "lines" in raw and isinstance(raw["lines"], list):
        raw = raw["lines"]
    items = []
    if isinstance(raw, list):
        for i, it in enumerate(raw):
            if not isinstance(it, dict):
                continue
            lid = it.get("line_id")
            if not lid and isinstance(it.get("line"), int):
                lid = f"L{it['line']:06d}"
            text = (it.get("target_text") or it.get("translated_text") or it.get("text") or it.get("human_like") or "").strip()
            if lid:
                entry = {"line_id": lid, "target_text": text}
                if "target_tagged_text" in it:
                    entry["target_tagged_text"] = it["target_tagged_text"]
                if it.get("speaker_ref"):
                    entry["speaker_ref"] = str(it["speaker_ref"]).strip()
                items.append(entry)
        return items
    if isinstance(raw, dict):  # legacy: keys are 1-based positions
        for k, v in raw.items():
            if not str(k).isdigit():
                continue
            lid = f"L{int(k):06d}"
            text = ""
            if isinstance(v, dict):
                text = (v.get("human_like") or v.get("text") or "").strip()
            elif isinstance(v, str):
                text = v.strip()
            items.append({"line_id": lid, "target_text": text})
        items.sort(key=lambda x: x["line_id"])
        return items
    raise ProjectError("IMPORT_FORMAT", "unrecognised import payload",
                       "Expected {\"lines\":[...]}, a bare array, or legacy {\"1\":{\"human_like\":...}}.")

def export_clipboard(slug: str) -> dict:
    from .speakers import apply_published_to_script
    doc = apply_published_to_script(slug, load_dubbed(slug))
    seg = {l["line_id"]: l for l in _segments(require_project(slug), "scene_001")["lines"]}
    lines = []
    for l in doc["lines"]:
        s = seg.get(l["line_id"], {})
        lines.append({"line": int(l["line_id"][1:]), "line_id": l["line_id"],
                      "speaker": l.get("speaker_ref"),
                      "start": s.get("start"), "end": s.get("end"),
                      "text": l.get("target_text") or ""})
    return {"lines": lines}

def stats(slug: str) -> dict:
    doc = load_dubbed(slug)
    total = len(doc["lines"])
    filled = sum(1 for l in doc["lines"] if l["target_text"].strip())
    return {"revision": doc["revision"], "total": total, "filled": filled,
            "pending": total - filled, "complete": filled == total}


def revisions(slug: str) -> dict:
    """Read-only history index. Restoring always creates a new revision."""
    d = require_project(slug)
    current = read_json(dubbed_path(d), default={}) or {}
    rows = []
    for path in (d / "work/script/revisions").glob("*.json"):
        if not path.stem.isdigit():
            continue
        doc = read_json(path, default={}) or {}
        lines = doc.get("lines") or []
        rows.append({"revision": int(path.stem), "lines": len(lines),
                     "filled": sum(1 for line in lines if (line.get("target_text") or "").strip()),
                     "updated_at": doc.get("updated_at"),
                     "current": int(path.stem) == current.get("revision")})
    rows.sort(key=lambda row: row["revision"])
    return {"current": current.get("revision", 0), "revisions": rows}


def restore(slug: str, revision: int, expected_revision: int | None = None) -> dict:
    from .dubbing_workflow import _lock
    with _lock(slug):
        d = require_project(slug)
        doc = load_dubbed(slug)  # refuses while final segments are stale
        if expected_revision is not None and doc["revision"] != expected_revision:
            raise ProjectError("REVISION_CONFLICT", f"script revision moved ({doc['revision']} != {expected_revision})",
                               "Re-read the script, merge, and restore again.")
        source = d / "work/script/revisions" / f"{int(revision)}.json"
        if not source.is_file():
            raise ProjectError("SCRIPT_REVISION_UNKNOWN", f"no script revision {int(revision)}")
        old = read_json(source, default={}) or {}
        current_ids = {line["line_id"] for line in doc["lines"]}
        unknown = sorted({line.get("line_id") for line in old.get("lines", [])
                          if line.get("line_id") not in current_ids})
        if unknown:
            raise ProjectError("SCRIPT_REVISION_INCOMPATIBLE",
                               "That revision references final lines that no longer exist: " + ", ".join(unknown[:8]),
                               "Use the archived-translation candidates for the current line IDs instead.")
        old_by_id = {line["line_id"]: line for line in old.get("lines", [])}
        restored = copy.deepcopy(doc)
        for line in restored["lines"]:
            prior = old_by_id.get(line["line_id"])
            if prior is None:
                continue
            for field in ("target_text", "target_tagged_text", "target_annotations",
                          "target_language", "status", "validation"):
                if field in prior:
                    line[field] = copy.deepcopy(prior[field])
                else:
                    line.pop(field, None)
        restored["revision"] = doc["revision"] + 1
        restored["based_on"] = f"revisions/{doc['revision']}.json"
        restored["restored_from"] = f"revisions/{int(revision)}.json"
        restored["updated_at"] = iso_now()
        atomic_write_json(d / "work/script/revisions" / f"{restored['revision']}.json", restored)
        atomic_write_json(dubbed_path(d), restored)
        record(d, "script.restore", dubbed_path(d), note=f"revision {restored['revision']} from {int(revision)}")
        return {"revision": restored["revision"], "restored_from": int(revision), "lines": len(restored["lines"])}
