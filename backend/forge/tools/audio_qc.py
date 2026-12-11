"""audio_qc — practical, stdlib-only checks for fitted/generated WAVs.

Purpose: a WAV is not "successful" just because it exists. These checks catch
structural problems (empty/silent/clipping/wrong rate/truncated/duration drift)
and compare a fitted file against its natural source.

These are *structural* checks. They cannot prove perceptual naturalness; a file
that passes every check can still sound bad, and one that trips a "review" flag
may be perfectly usable. Flags are for targeted regeneration or human review.
"""
from __future__ import annotations
import math
import struct
import wave
import array
from pathlib import Path

_EPS = 1e-9

def _read_pcm16(path: Path):
    """Return (sample_rate, channels, frames, peak, rms, near_zero_ratio, tail_hot)."""
    import audioop  # stdlib (deprecated in 3.13; DubForge pins 3.11)
    with wave.open(str(path), "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        n = w.getnframes()
        if sw != 2 or n == 0:
            return sr, nch, n, None, None, None, None
        peak = 0
        sq_sum = 0.0      # of normalized squares, weighted by frames
        nz = 0
        nz_total = 0
        stride = 37       # deterministic sample stride for the near-zero estimate
        need_tail = max(1, int(0.05 * sr)) * 2 * nch   # bytes for last 50 ms
        tail_buf = b""
        idx = 0
        while True:
            buf = w.readframes(65536)
            if not buf:
                break
            peak = max(peak, audioop.max(buf, 2))
            r = audioop.rms(buf, 2)
            sq_sum += (r / 32768.0) ** 2 * (len(buf) // (2 * nch))
            if nch == 1:
                arr = array.array("h", buf)
                vals = tuple(arr[::stride])
            else:
                arr = array.array("h", buf)
                vals = tuple(arr[::nch * stride])
            nz += sum(1 for v in vals if abs(v) < 327)
            nz_total += len(vals)
            tail_buf = (tail_buf + buf)[-need_tail:]
            idx += len(buf)
        frames_total = idx // (2 * nch) if nch else 0
        rms = math.sqrt(sq_sum / frames_total) if frames_total else 0.0
        nz_ratio = (nz / nz_total) if nz_total else 1.0
        tail_peak = 0.0
        if tail_buf:
            tail_peak = audioop.max(tail_buf, 2) / 32768.0
        return sr, nch, n, peak / 32768.0, rms, nz_ratio, tail_peak

def inspect(path: Path, *, expected_rate: float | None = None,
            natural_duration_s: float | None = None,
            expected_ratio: float | None = None,
            min_duration_s: float = 0.2,
            expected_sample_rate: int = 48000) -> dict:
    """Check one fitted/generated WAV. Returns {ok, flags, metrics}.

    flags use short codes: EMPTY, UNREADABLE, WRONG_RATE, WRONG_CHANNELS,
    TOO_SHORT, TOO_QUIET, SILENT, CLIPPING, DUR_MISMATCH, ABRUPT_END,
    RMS_DROP, RMS_BOOST, EXCESSIVE_STRETCH.
    """
    flags: list[str] = []
    metrics: dict = {}
    p = Path(path)
    if not p.is_file() or p.stat().st_size < 64:
        return {"ok": False, "flags": ["EMPTY"], "metrics": {"size_bytes": p.stat().st_size if p.is_file() else 0}}
    try:
        sr, nch, frames, peak, rms, nz, tail_peak = _read_pcm16(p)
    except Exception:
        return {"ok": False, "flags": ["UNREADABLE"], "metrics": {}}
    dur = frames / sr if sr else 0.0
    metrics.update({"sample_rate": sr, "channels": nch, "frames": frames,
                    "duration_s": round(dur, 4)})
    if sr != expected_sample_rate:
        flags.append("WRONG_RATE")
    if nch not in (1, 2):
        flags.append("WRONG_CHANNELS")
    if dur < min_duration_s:
        flags.append("TOO_SHORT")
    if peak is None:   # non-16-bit or empty frames
        flags.append("UNREADABLE")
        return {"ok": False, "flags": flags, "metrics": metrics}
    peak_db = 20 * math.log10(peak) if peak > _EPS else -120.0
    rms_db = 20 * math.log10(rms) if rms and rms > _EPS else -120.0
    metrics.update({"peak": round(peak, 4), "peak_dbfs": round(peak_db, 2),
                    "rms": round(rms, 4), "rms_dbfs": round(rms_db, 2),
                    "near_zero_ratio": round(nz, 4)})
    if peak_db >= -0.1:
        flags.append("CLIPPING")
    if rms_db <= -45.0:
        flags.append("TOO_QUIET")
    if nz >= 0.95:
        flags.append("SILENT")
    if rms_db <= -60.0 or nz >= 0.995:
        flags.append("SILENT")
    # abrupt ending: speech still hot in the last 50 ms (possible mid-word cut)
    if tail_peak is not None and tail_peak > 0.5:
        metrics["tail_peak"] = round(tail_peak, 4)
        flags.append("ABRUPT_END")
    # duration vs expectation
    if natural_duration_s and expected_ratio and expected_ratio > 0:
        want = natural_duration_s / expected_ratio
        if want > 0:
            rel = abs(dur - want) / want
            metrics["expected_duration_s"] = round(want, 4)
            metrics["duration_error"] = round(rel, 4)
            if rel > 0.05:
                flags.append("DUR_MISMATCH")
    if expected_ratio and expected_ratio > 1.30:
        flags.append("EXCESSIVE_STRETCH")
    # de-dup, preserve order
    seen, uniq = set(), []
    for f in flags:
        if f not in seen:
            seen.add(f)
            uniq.append(f)
    return {"ok": not uniq, "flags": uniq, "metrics": metrics}

def compare(natural: Path, fitted: Path, *, expected_ratio: float) -> dict:
    """Natural vs fitted comparison. Returns {ok, flags, metrics}."""
    flags: list[str] = []
    metrics: dict = {}
    try:
        n = _read_pcm16(natural)
        f = _read_pcm16(fitted)
    except Exception:
        return {"ok": False, "flags": ["UNREADABLE"], "metrics": {}}
    n_sr, n_ch, n_fr, n_peak, n_rms, _, _ = n
    f_sr, f_ch, f_fr, f_peak, f_rms, _, _ = f
    if n_peak is None or f_peak is None:
        return {"ok": False, "flags": ["UNREADABLE"], "metrics": {}}
    n_dur = n_fr / n_sr if n_sr else 0.0
    f_dur = f_fr / f_sr if f_sr else 0.0
    if f_sr != n_sr:
        flags.append("WRONG_RATE")
    if n_dur > 0 and expected_ratio > 0:
        want = n_dur / expected_ratio
        rel = abs(f_dur - want) / want if want > 0 else 0.0
        metrics["duration_error"] = round(rel, 4)
        if rel > 0.05:
            flags.append("DUR_MISMATCH")
    rms_ratio = (f_rms / n_rms) if n_rms and n_rms > _EPS else None
    if rms_ratio is not None:
        metrics["rms_ratio"] = round(rms_ratio, 4)
        # Owner A/B evidence: rubberband transients=smooth drops RMS to ~0.68 while
        # crisp/atempo keep >= 0.96. Flag anything meaningfully below that.
        if rms_ratio < 0.75:
            flags.append("RMS_DROP")
        elif rms_ratio > 1.6:
            flags.append("RMS_BOOST")
    peak_ratio = (f_peak / n_peak) if n_peak and n_peak > _EPS else None
    if peak_ratio is not None:
        metrics["peak_ratio"] = round(peak_ratio, 4)
    return {"ok": not flags, "flags": flags, "metrics": metrics}
