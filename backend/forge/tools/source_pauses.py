"""Shared conservative source-pause policy; ASR boundaries alone are not pauses."""
from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from bisect import bisect_right
import math
import re
import subprocess
import threading

from ..paths import ffmpeg_bin
from ..project import ProjectError
from ..atomicio import read_json

MIN_PAUSE_MS = 300
_DETECTION_LOCK = threading.RLock()


@lru_cache(maxsize=8)
def _silences(path, size, mtime_ns, ffmpeg):
    # Same lightweight energy detector as ASR chunking, without any ASR/model inference.
    result = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-nostats", "-i", path,
        "-vn", "-af", "silencedetect=noise=-38dB:d=0.3", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=120)
    intervals, start = [], None
    for kind, value in re.findall(r"silence_(start|end):\s*([0-9.]+)", result.stderr):
        if kind == "start":
            start = float(value)
        elif start is not None:
            intervals.append((start, float(value)))
            start = None
    return tuple(intervals)


class Evidence:
    def __init__(self, root, minimum_ms=None):
        self.root = root
        # Draft settings do not change the already-published Script/export projection.
        published = read_json(root / "work/segments/scene_001.json", default={}).get("meta", {}).get("options", {})
        self.minimum_ms = published.get("min_pause_ms", MIN_PAUSE_MS) if minimum_ms is None else minimum_ms
        self.loaded = False
        self.intervals = ()
        self.starts = ()
        self.audio = None
        self.error = None

    def load(self):
        if self.loaded:
            return
        self.loaded = True
        for relative in ("work/separation/vocals.wav", "work/audio/source_16k.wav", "work/audio/source_48k.wav"):
            path = self.root / relative
            if not path.is_file():
                continue
            try:
                stat = path.stat()
                with _DETECTION_LOCK:
                    self.intervals = _silences(str(path), stat.st_size, stat.st_mtime_ns, ffmpeg_bin())
                self.starts = tuple(start for start, _ in self.intervals)
                self.audio = {"path": relative, "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
                return
            except (OSError, subprocess.SubprocessError) as exc:
                self.error = str(exc)[:300]

    def confirm(self, gap):
        self.load()
        a, b = gap["start"], gap["end"]
        for index in range(max(0, bisect_right(self.starts, a) - 1), len(self.intervals)):
            start, end = self.intervals[index]
            if start >= b:
                break
            left, right = max(a, start), min(b, end)
            quiet_ms = round((right - left) * 1000, 3)
            # Reject timestamp holes containing speech; a duration threshold alone is insufficient.
            if quiet_ms >= self.minimum_ms and quiet_ms + .001 >= .8 * gap["duration_ms"]:
                return {**gap, "start": left, "end": right, "duration_ms": quiet_ms,
                        "gap_duration_ms": gap["duration_ms"], "type": "meaningful_pause",
                        "meaningful": True, "basis": "audio_silence_check", "audio_evidence": self.audio}
        return None


def meaningful(gaps, evidence=None, minimum_ms=None):
    minimum_ms = minimum_ms if minimum_ms is not None else getattr(evidence, "minimum_ms", MIN_PAUSE_MS)
    result = []
    for gap in gaps:
        duration = gap.get("duration_ms")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
            raise ProjectError("DUBBING_SOURCE_INVALID", "Invalid recorded source-gap duration.")
        if duration < max(MIN_PAUSE_MS, minimum_ms):
            continue
        if gap.get("meaningful") is True and gap.get("basis") == "human_review":
            result.append({**gap, "type": "meaningful_pause"})
        elif evidence is not None:
            if not all(isinstance(gap.get(k), (int, float)) and not isinstance(gap[k], bool)
                       and math.isfinite(gap[k]) for k in ("start", "end")) or gap["end"] <= gap["start"]:
                continue
            confirmed = evidence.confirm(gap)
            if confirmed:
                result.append(confirmed)
    return result


def project_line(row, evidence=None):
    # Legacy published records stored *all* positive timestamp gaps in `pauses`.
    gaps = row.get("gaps", row.get("pauses")) or []
    pauses = meaningful(gaps, evidence)
    return {**row, "gaps": gaps, "pauses": pauses,
            "source_pause_policy": f"meaningful_min_{getattr(evidence, 'minimum_ms', MIN_PAUSE_MS)}ms"}


def render(row, evidence=None):
    text = row.get("original_text", row.get("source_text", ""))
    pauses = meaningful(row.get("gaps", row.get("pauses")) or [], evidence)
    if not pauses:
        return text
    positions, cursor = {}, 0
    for part in row.get("parts") or []:
        fragment = part.get("text", "")
        start = text.find(fragment, cursor) if fragment else -1
        if start < 0:
            raise ProjectError("DUBBING_SOURCE_INVALID", f'{row["line_id"]} — source parts do not match published text.')
        cursor = start + len(fragment)
        positions[part["line_id"]] = cursor
    insertions = []
    for pause in pauses:
        after, before = pause.get("after_line_id"), pause.get("before_line_id")
        if after not in positions or before not in positions:
            raise ProjectError("DUBBING_SOURCE_INVALID", f'{row["line_id"]} — pause has an invalid source-part reference.')
        number = format(Decimal(str(pause["duration_ms"])), "f")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        insertions.append((positions[after], f"[pause:{number}ms]"))
    for position, marker in sorted(insertions, reverse=True):
        text = text[:position] + marker + text[position:]
    return text
