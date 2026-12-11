"""Shared tool helpers: ffprobe, durations, peaks."""
from __future__ import annotations
import json
import os
import subprocess
import wave
from pathlib import Path
from typing import Any

from ..paths import ffmpeg_bin, ffprobe_bin

def run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=timeout)

def ffprobe_json(path: Path) -> dict:
    p = run([ffprobe_bin(), "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)], timeout=60)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {p.stderr[-400:]}")
    return json.loads(p.stdout)

def media_summary(path: Path) -> dict:
    d = ffprobe_json(path)
    fmt = d.get("format") or {}
    streams = d.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    def fps(s):
        r = (s or {}).get("r_frame_rate") or "0/1"
        try:
            n, d_ = r.split("/")
            return float(n) / float(d_) if float(d_) else 0.0
        except Exception:
            return 0.0
    return {
        "path": str(Path(path).resolve()),
        "size_bytes": int(fmt.get("size") or 0),
        "duration_s": float(fmt.get("duration") or 0.0),
        "bit_rate": int(fmt.get("bit_rate") or 0),
        "video": None if not v else {
            "codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"),
            "fps": round(fps(v), 3), "pix_fmt": v.get("pix_fmt"),
            "frames": int(v.get("nb_frames") or 0) or None,
        },
        "audio": None if not a else {
            "codec": a.get("codec_name"), "sample_rate": int(a.get("sample_rate") or 0),
            "channels": a.get("channels"), "channel_layout": a.get("channel_layout"),
        },
    }

def audio_duration_s(path: Path) -> float:
    d = ffprobe_json(path)
    return float((d.get("format") or {}).get("duration") or 0.0)

def run_watched(cmd: list[str], *, slug: str | None = None, cleanup=(),
                poll_s: float = 0.5, timeout: int | None = None, label: str = "operation",
                on_stderr=None, guard_worker: bool = False, cancel_check=None):
    """Run a long external process with cooperative cancellation.

    Polls ``work/jobs/control.json`` for ``cancel``; on cancel, timeout or
    completion it returns ``{"returncode", "stdout", "stderr", "cancelled"}``.
    Cancellation raises ``CANCELLED`` *after* terminating the child and removing
    partial artifacts, so a caller can never publish a half-written stem.

    Both pipes are drained by reader threads: a chatty tool must not deadlock on
    a full OS pipe buffer while the parent is polling.
    """
    import threading as _threading
    import time as _time

    from ..project import ProjectError

    env = dict(os.environ, DUBFORGE_WATCH_WORKER_PARENT="1") if guard_worker else None
    popen = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", env=env)
    if guard_worker:
        from ..job_control import join_service_job
        join_service_job(popen.pid)
    out: list[str] = []
    err: list[str] = []

    def drain(stream, sink):
        try:
            for line in stream:
                sink.append(line)
        except Exception:
            pass

    readers = [_threading.Thread(target=drain, args=(popen.stdout, out), daemon=True),
               _threading.Thread(target=drain, args=(popen.stderr, err), daemon=True)]
    for reader in readers:
        reader.start()
    deadline = _time.time() + timeout if timeout else None
    cancelled = False
    reported = 0
    while True:
        rc = popen.poll()
        if rc is not None:
            for reader in readers:
                reader.join(timeout=5)
        if on_stderr and rc is None:
            pending = err[reported:]
            reported += len(pending)
            for line in pending:
                on_stderr(line)
        if rc is not None:
            return {"returncode": rc, "stdout": "".join(out), "stderr": "".join(err),
                    "cancelled": False}
        action = None
        if slug:
            try:
                from ..job_control import control

                action = control(slug)
            except Exception:
                action = None
        if action == "cancel" or (cancel_check and cancel_check()):
            cancelled = True
        timed_out = deadline is not None and _time.time() > deadline
        if cancelled or timed_out:
            try:
                popen.terminate()
                popen.wait(timeout=5)
            except Exception:
                try:
                    popen.kill()
                except Exception:
                    pass
            for reader in readers:
                reader.join(timeout=2)
            _release_cleanup(cleanup)
            if cancelled:
                raise ProjectError("CANCELLED",
                                   f"{label} cancelled by user. Partial artifacts were removed.",
                                   "Run the stage again when ready; completed stages are reused.",
                                   retryable=True)
            raise ProjectError("TIMEOUT",
                               f"{label} exceeded its time budget and was stopped. Partial artifacts were removed.",
                               "Investigate the machine load and retry.",
                               retryable=True)
        _time.sleep(poll_s)


def _release_cleanup(paths) -> None:
    from pathlib import Path as _Path

    for target in paths:
        try:
            _Path(target).unlink(missing_ok=True)
        except OSError:
            pass
        except Exception:
            pass


_FILTERGRAPH_LIMIT = 30000  # Windows CreateProcessW caps the whole command line at 32767 chars


def filter_complex(graph: str, *, kind: str = "FILTERGRAPH_TOO_LARGE") -> list[str]:
    """Inline the filter graph (ffmpeg 9.0.2 removed -filter_complex_script).

    Returns the argument list for the ffmpeg invocation. Fails loudly with an
    actionable code before the OS kills the process with a cryptic WinError 206.
    """
    if len(graph) > _FILTERGRAPH_LIMIT:
        from ..project import ProjectError
        raise ProjectError(kind,
                           f"{kind}: filter graph is {len(graph)} characters (limit {_FILTERGRAPH_LIMIT}).",
                           "Reduce the dialogue window or render in background=voice_only mode; "
                           f"the installed ffmpeg does not accept an external graph file.",
                           retryable=False)
    return ["-filter_complex", graph]

def wav_peak(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as w:
            import struct
            peak = 0
            while True:
                frames = w.readframes(65536)
                if not frames:
                    break
                if w.getsampwidth() == 2:
                    vals = struct.unpack("<" + "h" * (len(frames) // 2), frames)
                    m = max(abs(v) for v in vals) if vals else 0
                    peak = max(peak, m)
                elif w.getsampwidth() == 4:
                    vals = struct.unpack("<" + "i" * (len(frames) // 4), frames)
                    m = max(abs(v) for v in vals) if vals else 0
                    peak = max(peak, m >> 16)
                else:
                    return 1.0
            return peak / 32768.0
    except Exception:
        return 1.0

def ensure_audio_48k_stereo(src: Path, dst: Path) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    p = run([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src),
             "-map", "0:a:0", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(dst)],
            timeout=3600)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extract failed: {p.stderr[-400:]}")
    return dst

def ensure_audio_16k_mono(src: Path, dst: Path) -> Path:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    p = run([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src),
             "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
            timeout=3600)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extract failed: {p.stderr[-400:]}")
    return dst

def compute_peaks(wav_path: Path, out_json: Path, buckets: int = 4000) -> Path:
    """Peak envelope covering the complete audio, including the final partial bucket."""
    import struct
    wav_path, out_json = Path(wav_path), Path(out_json)
    if out_json.is_file():
        return out_json
    peaks: list[float] = []
    try:
        with wave.open(str(wav_path), "rb") as w:
            n = w.getnframes()
            ch = w.getnchannels()
            sw = w.getsampwidth()
            if sw != 2:
                subprocess_run = run([ffmpeg_bin(), "-y", "-v", "error", "-i", str(wav_path),
                                      "-ac", "1", "-ar", "8000", "-f", "s16le", str(wav_path) + ".tmp.raw"])
                if subprocess_run.returncode != 0:
                    raise RuntimeError("peak decode failed")
                raw = Path(str(wav_path) + ".tmp.raw").read_bytes()
                Path(str(wav_path) + ".tmp.raw").unlink()
                vals = struct.unpack("<" + "h" * (len(raw) // 2), raw)
                return _write_peaks(peaks=_buckets_from_vals(vals, buckets), out_json=out_json)
            for index in range(buckets):
                start = index * n // buckets
                end = (index + 1) * n // buckets
                buf = w.readframes(end - start)
                if not buf:
                    peaks.append(0.0)
                    continue
                vals = struct.unpack("<" + "h" * (len(buf) // 2), buf)
                if ch > 1:
                    vals = vals[::ch]
                peaks.append(round(max(abs(v) for v in vals) / 32768.0, 4) if vals else 0.0)
            peaks = peaks[:buckets]
    except Exception:
        # last-resort: silence envelope (UI still works, shows flat bars)
        peaks = [0.0] * buckets
    return _write_peaks(peaks=peaks, out_json=out_json)

def _buckets_from_vals(vals, buckets):
    if not vals:
        return [0.0] * buckets
    out = []
    for index in range(buckets):
        chunk = vals[index * len(vals) // buckets:(index + 1) * len(vals) // buckets]
        out.append(round(max(abs(v) for v in chunk) / 32768.0, 4) if chunk else 0.0)
    return out

def _write_peaks(peaks: list[float], out_json: Path) -> Path:
    import json
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps({"buckets": len(peaks), "peaks": peaks}), encoding="utf-8")
    return out_json
