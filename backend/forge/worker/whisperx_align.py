r"""WhisperX forced-alignment runner (word-level timestamps).

Runs under a Python interpreter that has whisperx installed; the interpreter is
resolved from the `whisperx_python` config key (or `FORGE_WHISPERX_PYTHON`), so it
is never hardcoded here.

Usage:
  python -m forge.worker.whisperx_align --job <job.json>

Job input:
  {
    "audio": "<project>\\work\\audio\\source_16k.wav",
    "segments": [{"id":1,"start":0.0,"end":5.0,"text":"...","speaker_id":null}, ...],
    "language": "zh",
    "out": "<project>\\work\\asr\\transcript_aligned.json"
  }

The script never prints transcript payload on stdout; it prints one JSON
result line. Diagnostics go to stderr.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    try:
        from .guard import install as _install_guard
    except ImportError:  # executed as a plain script path
        from guard import install as _install_guard
    _install_guard()
    ap = argparse.ArgumentParser(description="WhisperX forced alignment")
    ap.add_argument("--job", required=True, help="path to job JSON")
    a = ap.parse_args()

    job_path = Path(a.job)
    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
    except Exception as e:
        emit({"event": "result", "ok": False, "code": "JOB_PARSE",
              "reason": f"cannot read job file {a.job}: {e}"})
        return 2

    audio = job.get("audio")
    segments = job.get("segments") or []
    language = job.get("language") or "zh"
    out_path = Path(job.get("out", str(job_path).replace(".json", ".aligned.json")))

    if not audio or not Path(audio).is_file():
        emit({"event": "result", "ok": False, "code": "MEDIA_NOT_FOUND",
              "reason": f"audio not found: {audio}"})
        return 2
    if not segments:
        emit({"event": "result", "ok": False, "code": "ALIGN_EMPTY",
              "reason": "no segments to align"})
        return 2

    try:
        import whisperx
        import torch
    except Exception as e:
        emit({"event": "result", "ok": False, "code": "ALIGN_IMPORT",
              "reason": f"whisperx/torch import failed: {e}"})
        return 3

    device = "cuda" if torch.cuda.is_available() else "cpu"
    started = time.time()

    try:
        _audio_np = whisperx.load_audio(str(Path(audio).resolve()), sr=16000)
        align_model, align_metadata = whisperx.load_align_model(
            language_code=str(language), device=device)
        aligned = whisperx.align(
            segments, align_model, align_metadata, _audio_np, device,
            return_char_alignments=False)
    except Exception as e:
        emit({"event": "result", "ok": False, "code": "ALIGN_FAILED",
              "reason": f"whisperx alignment failed: {e}"})
        return 3

    segs = aligned.get("segments", [])
    word_count = len(aligned.get("word_segments", [])) or sum(len(s.get("words", [])) for s in segs)
    elapsed = round(time.time() - started, 3)

    out = {
        "schema_version": "1.1",
        "engine": segments[0].get("engine", "sensevoice") if segments else "sensevoice",
        "source": str(Path(audio).resolve()),
        "granularity": "word",
        "timestamps": {"aligned": True, "method": "whisperx-wav2vec2-zh"},
        "language": language,
        "align_seconds": elapsed,
        "word_count": word_count,
        "segments": segs,
        "full_text": "".join(s.get("text", "") for s in segs),
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    emit({"event": "result", "ok": True, "out": str(out_path),
          "segments": len(segs), "words": word_count,
          "elapsed_s": elapsed, "device": device})
    return 0


if __name__ == "__main__":
    sys.exit(main())
