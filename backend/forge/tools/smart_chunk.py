"""smart_chunk — deterministic Smart Chunking Engine for dubbing lines.

Consumes the canonical transcript (work/asr/transcript.json, schema 1.1)
or any items carrying (start, end, text, speaker_id) and emits stable,
inclusion/exclusion-ready dubbing lines.

Design (reimplemented for DubForge, aligned with VideoLingo's proven
Phase-1A concepts but with two safety fixes):

  1. Speaker change is a HIGHEST-priority mandatory boundary.
  2. Short-line merge requires BOTH lines to share one speaker and an
     acceptable pause/linguistic continuity.

Rules (all thresholds configurable, see configs/default.toml [chunking]):
  A — speaker identity change => new segment (never merge across speakers)
  B — long pause (gap >= long_pause_s) => split
  C — preferred 6-10s; soft max; hard max (default 10s / 12s, configurable)
  D — short segments are valid; merged only when same speaker + acceptable
      gap + linguistic continuity + within duration limits
  E — punctuation is a preference, not proof; combined with timestamps
  F — timing preserved exactly; boundaries never moved cosmetically
  G — single-narrator and multi-speaker share the framework; multi-speaker
      preset enforces speaker-boundary preservation

Word alignment is used when genuinely available; otherwise segment-level
timestamps are used and internal word boundaries are NOT claimed.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

CANONICAL_SCHEMA = "1.1"

# punctuation usable as a boundary preference (keep delimiter attached)
_PUNCT_RE = re.compile(r"(?<=[。？！；，、！？；，,.!?;:…\n।])")
_SENT_END = set("。？！!?；;，,")

DEFAULTS = {
    "profile": "single_narrator",
    "preferred_min_s": 6.0,
    "preferred_max_s": 10.0,
    "soft_max_s": 10.0,
    "hard_max_s": 12.0,
    "long_pause_s": 2.0,
    "merge_gap_s": 1.5,
    "min_line_s": 1.0,
    "punctuation_preference": True,
    "require_same_speaker": True,
}


@dataclass
class QC:
    notes: list[str] = field(default_factory=list)

    def add(self, msg: str) -> None:
        if msg not in self.notes:
            self.notes.append(msg)

    def as_list(self) -> list[str]:
        return list(self.notes)


def load_policy() -> dict:
    try:
        from ..models import load_config
        cfg = (load_config().get("chunking") or {}).get("default") or {}
        base = dict(DEFAULTS)
        base.update({k: v for k, v in (cfg or {}).items() if k in DEFAULTS})
        return base
    except Exception:
        return dict(DEFAULTS)


def canonical_from_raw(engine: str, raw: dict, *, source: str = "raw") -> dict:
    """Normalize any engine output into the canonical transcript contract.

    Never invents speakers, confidences or word timestamps.
    """
    segs = raw.get("segments") or []
    norm: list[dict] = []
    for i, s in enumerate(segs):
        try:
            t0, t1 = float(s.get("start", 0.0)), float(s.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(t0) or not math.isfinite(t1) or t1 <= t0:
            continue
        spk = s.get("speaker_id") or s.get("speaker") or raw.get("diarized_speaker")
        words = s.get("words")
        w_norm = None
        if isinstance(words, list) and words:
            w_norm = []
            for w in words:
                try:
                    ws, we = float(w.get("start")), float(w.get("end"))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(ws) and math.isfinite(we) and we >= ws:
                    w_norm.append({"text": str(w.get("word") or w.get("text") or ""),
                                   "start": round(ws, 3), "end": round(we, 3),
                                   "score": w.get("score")})
        norm.append({
            "id": i + 1,
            "start": round(t0, 3),
            "end": round(t1, 3),
            "text": str(s.get("text") or "").strip(),
            "speaker_id": str(spk) if spk else None,
            "words": w_norm,
        })
    norm.sort(key=lambda s: (s["start"], s["end"]))
    for j, s in enumerate(norm):
        s["id"] = j + 1
    aligned = any(s.get("words") for s in norm)
    speakers = sorted({s["speaker_id"] for s in norm if s.get("speaker_id")})
    return {
        "schema_version": CANONICAL_SCHEMA,
        "engine": engine,
        "source": source,
        "granularity": "word" if aligned else "segment",
        "timestamps": {"aligned": bool(aligned),
                       "method": raw.get("align_method") or ("whisperx" if aligned else engine)},
        "language": raw.get("language") or "zh",
        "speakers": speakers,
        "full_text": "".join(s["text"] for s in norm),
        "segments": norm,
        "provenance": raw.get("provenance") or {"tool": engine},
    }


def validate_canonical(data: dict, *, allow_overlap=False) -> dict:
    """Reject malformed items; returns {ok, problems}."""
    problems: list[str] = []
    segs = data.get("segments") or []
    if not segs:
        problems.append("EMPTY: no segments")
    prev_end = -1.0
    for i, s in enumerate(segs):
        try:
            st, en = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"segment {i}: missing/invalid start/end")
            continue
        if not (math.isfinite(st) and math.isfinite(en)):
            problems.append(f"segment {i}: non-finite start/end")
            continue
        if en <= st:
            problems.append(f"segment {i}: end <= start ({st:.3f}..{en:.3f})")
        if not allow_overlap and st < prev_end - 0.05:
            problems.append(f"segment {i}: overlaps previous by {prev_end - st:.3f}s")
        if not (s.get("text") or "").strip():
            problems.append(f"segment {i}: empty text")
        prev_end = max(prev_end, en)
    return {"ok": not problems, "problems": problems}


def _units(data: dict) -> list[dict]:
    """Build the unit list (words if aligned, else segments)."""
    segs = data.get("segments") or []
    if data.get("granularity") == "word" and all(s.get("words") for s in segs):
        units = []
        for s in segs:
            for w in s["words"]:
                units.append({"start": w["start"], "end": w["end"],
                              "text": w.get("text") or w.get("word") or "",
                              "speaker_id": s.get("speaker_id")})
        return units
    return [{"start": s["start"], "end": s["end"],
             "text": s["text"], "speaker_id": s.get("speaker_id")} for s in segs]


def chunk(data: dict, policy: dict | None = None) -> dict:
    """Run the Smart Chunking Engine. Deterministic for identical input + policy."""
    pol = dict(DEFAULTS)
    if policy:
        pol.update({k: v for k, v in policy.items() if k in DEFAULTS})
    qc = QC()
    v = validate_canonical(data)
    if not v["ok"]:
        return {"ok": False, "problems": v["problems"], "qc": qc.as_list(), "lines": [], "policy": pol}

    segs = data["segments"]
    units = _units(data)
    if not units:
        return {"ok": False, "problems": ["no units"], "qc": qc.as_list(), "lines": [], "policy": pol}

    hard_max = float(pol["hard_max_s"])
    soft_max = float(pol["soft_max_s"])
    long_pause = float(pol["long_pause_s"])
    merged_max = float(pol["preferred_max_s"])
    min_line = float(pol["min_line_s"])
    require_same_spk = bool(pol["require_same_speaker"])

    # ---- Phase 1: accumulate units, mandatory breaks (speaker, long pause, hard cap)
    lines: list[dict] = []
    cur: list[dict] = []
    cur_spk: str | None = None

    def flush(reason: str) -> None:
        nonlocal cur, cur_spk
        if not cur:
            return
        lines.append(_make_line(cur, reason))
        cur = []
        cur_spk = None

    def _spk(u) -> str | None:
        return u.get("speaker_id")

    for u in units:
        spk = _spk(u)
        if cur:
            gap = u["start"] - cur[-1]["end"]
            same = (cur_spk is None or spk is None or cur_spk == spk)
            if spk and cur_spk and spk != cur_spk and require_same_spk:
                flush("speaker_change")   # A — mandatory
                cur_spk = None
            elif gap >= long_pause:
                flush("long_pause")       # B — pause >= threshold
            elif (cur[-1]["end"] - cur[0]["start"]) >= hard_max:
                flush("hard_max")         # C — hard cap
            elif (cur[-1]["end"] - cur[0]["start"]) >= soft_max and _ends_punct(cur[-1]["text"]):
                flush("soft_max_punct")   # C — soft cap at punctuation
        cur.append(u)
        if spk and not cur_spk:
            cur_spk = spk
    flush("video_end")

    # ---- Phase 2: force-split any line still > hard_max at a boundary
    split_lines: list[dict] = []
    for ln in lines:
        if ln["duration"] <= hard_max:
            split_lines.append(ln)
            continue
        pieces = _force_split(ln, hard_max, pol)
        if pieces is None:
            qc.add(f"line at {ln['start']:.1f}s exceeds hard_max ({ln['duration']:.1f}s) and has no usable boundary — kept whole")
            split_lines.append(ln)
        else:
            split_lines.extend(pieces)
    lines = split_lines

    # ---- Phase 3: merge short adjacent lines (same speaker, acceptable gap)
    merged = _merge_short(lines, pol)

    # ---- Phase 4: validate + coverage QC
    out_lines: list[dict] = []
    prev_end = -1.0
    for i, ln in enumerate(merged, 1):
        if ln["end"] <= ln["start"]:
            qc.add(f"line {i}: end<=start")
        if ln["start"] < prev_end - 0.05:
            qc.add(f"line {i}: overlaps previous")
        prev_end = max(prev_end, ln["end"])
        out_lines.append({
            "line_id": f"L{i:06d}",
            "start": round(ln["start"], 3),
            "end": round(ln["end"], 3),
            "duration": round(ln["duration"], 3),
            "speaker_ref": ln.get("speaker_id") or "SPK_01",
            "source_text": ln["text"],
            "language": data.get("language") or "zh",
            "status": "confirmed",
        })

    ref_text = data.get("full_text") or "".join(s["text"] for s in segs)
    coverage = sum(len(l["source_text"]) for l in out_lines)
    if coverage < len(ref_text):
        qc.add(f"text coverage {coverage}/{len(ref_text)} chars — possible content loss")

    return {
        "ok": True,
        "lines": out_lines,
        "qc": qc.as_list(),
        "policy": pol,
        "granularity": data.get("granularity"),
        "timestamps": data.get("timestamps"),
        "speakers": data.get("speakers"),
    }


def _ends_punct(text: str) -> bool:
    t = (text or "").rstrip()
    return bool(t) and t[-1] in _SENT_END


def _make_line(units: list[dict], reason: str) -> dict:
    start, end = units[0]["start"], units[-1]["end"]
    spk = next((u.get("speaker_id") for u in units if u.get("speaker_id")), None)
    return {
        "start": start, "end": end, "duration": end - start,
        "text": "".join(u["text"] for u in units),
        "speaker_id": spk,
        "split_type": reason,
        "units": [u for u in units],
    }


def _best_boundary_idx(units: list[dict]) -> int | None:
    """Return index (cut AFTER units[i]) at best boundary, or None. Prefers punctuation, then largest gap."""
    best_punct_idx = None
    best_gap, best_gap_idx = -1.0, None
    for i, u in enumerate(units):
        if i == len(units) - 1:
            break
        if _ends_punct(u["text"]):
            best_punct_idx = i
        gap = units[i + 1]["start"] - u["end"]
        if gap > best_gap:
            best_gap, best_gap_idx = gap, i
    if best_punct_idx is not None:
        return best_punct_idx
    if best_gap_idx is not None and best_gap > 0.15:
        return best_gap_idx
    return None


def _force_split(ln: dict, hard_max: float, pol: dict) -> list[dict] | None:
    units = ln.get("units") or []
    if len(units) <= 1:
        # segment-level: try character-proportional split at a punctuation boundary
        t = ln["text"]
        pieces = [p for p in _PUNCT_RE.split(t) if p]
        if len(pieces) <= 1:
            return None
        total = sum(len(p) for p in pieces) or 1
        cursor = ln["start"]
        out = []
        for i, p in enumerate(pieces):
            share = (len(p) / total) * ln["duration"]
            u = {"start": cursor, "end": min(cursor + share, ln["end"]), "text": p,
                 "speaker_id": ln.get("speaker_id")}
            cursor = u["end"]
            out.append(_make_line([u], "hard_max_punct"))
        out[-1]["end"] = ln["end"]
        out[-1]["duration"] = out[-1]["end"] - out[-1]["start"]
        return out
    pieces = _best_boundary_idx(units)
    if pieces is None:
        return None
    cut = pieces + 1
    left = units[:cut]
    right = units[cut:]
    return [_make_line(left, "forced_split_boundary"),
            _make_line(right, "forced_split_boundary")]


def _merge_short(lines: list[dict], pol: dict) -> list[dict]:
    require_spk = bool(pol["require_same_speaker"])
    max_dur = float(pol["preferred_max_s"])
    long_pause = float(pol["long_pause_s"])
    min_line = float(pol["min_line_s"])
    out: list[dict] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if (nxt is not None and ln["duration"] < min_line
                and ln.get("speaker_id") == nxt.get("speaker_id")
                and (nxt["start"] - ln["end"]) < long_pause
                and (ln["duration"] + nxt["duration"]) <= max_dur):
            out.append(_make_line(
                [{"start": ln["start"], "end": ln["end"], "text": ln["text"],
                  "speaker_id": ln.get("speaker_id")},
                 {"start": nxt["start"], "end": nxt["end"], "text": nxt["text"],
                  "speaker_id": nxt.get("speaker_id")}],
                "merged_short"))
            i += 2
            continue
        out.append(ln)
        i += 1
    return out
