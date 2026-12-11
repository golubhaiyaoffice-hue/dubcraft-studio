#!/usr/bin/env python3
"""MOSS-Transcribe-Diarize runner for Premiere Dubber (Module 02 — Scene/Dialogue transcription).

This runner executes inside the configured MOSS virtualenv, which provides
MOSS's pinned model dependencies.

Pipeline (chunked, like the proven run_1h_chunked.py):

    ONE VOCAL WAV (UBR stem from Module 01)
      -> slice into <= chunk_seconds windows (default 300s)
      -> per chunk: build_transcription_messages -> generate_transcription -> parse_transcript
      -> offset chunk-local timestamps onto the global timeline
      -> emit one JSON object on stdout (the service parses the last line)

The model is loaded ONCE and reused across chunks (the dominant cost is load, not
per-chunk inference). Output schema matches the target scene-transcription contract:
    segments: [{start, end, speaker, text}, ...]   (speaker = S01..Snn)
    speakers:  sorted unique speaker ids
    text:      concatenation of all segment text

GPU is REQUIRED by default (mirrors UVR's no-silent-CPU-fallback policy).
"""
from __future__ import annotations

import argparse
import gc
import inspect
import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path

# Make the MOSS package importable even if the editable install is missing.
# PORTABLE BY DESIGN (2026-10-18): the model inventory root is never assumed.
# Resolution order for the repo that provides the `moss_transcribe_diarize`
# package:
#   1) AG_MOSS_REPO (explicit environment override),
#   2) a sibling repo of --model-dir.
def _repo_candidates(model_dir=None):
    out = []
    env = os.environ.get("AG_MOSS_REPO", "").strip()
    if env:
        out.append(Path(env))
    if model_dir:
        out.append(Path(model_dir).parent / "repo")
    return out


def ensure_repo_on_path(model_dir=None):
    """Put the MOSS repo on sys.path; return the repo used (or None)."""
    for cand in _repo_candidates(model_dir):
        if (cand / "moss_transcribe_diarize").is_dir():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            return cand
    return None


ensure_repo_on_path()

LOG = logging.getLogger("moss")


# ─────────────────────────────────────────────────────────────────────────────
# Paths (dynamic, never hard-coded into the backend)
# ─────────────────────────────────────────────────────────────────────────────
def default_model_dir() -> str:
    env = os.environ.get("AG_MOSS_MODEL_DIR", "").strip()
    if env:
        return env
    root = os.environ.get("AG_MOSS_ROOT")
    return str(Path(root) / "MOSS-Transcribe-Diarize" / "model") if root else ""


def setup_logging(verbose: bool = False) -> None:
    # Diagnostic log stream: UTF-8 but tolerate undecodable bytes with replace so
    # a stray non-ASCII log line can never crash transcription (errors="replace" is
    # ONLY for diagnostic streams, never for the transcript payload on stdout).
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    LOG.setLevel(logging.DEBUG if verbose else logging.INFO)
    for h in list(LOG.handlers):
        LOG.removeHandler(h)
    fmt = logging.Formatter("%(asctime)s [MOSS] %(message)s", "%H:%M:%S")
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    LOG.addHandler(sh)


def log(msg: str) -> None:
    LOG.info(msg)


def _emit_json(obj: dict) -> None:
    """Emit a result object on stdout as STRICT UTF-8.

    The transcript text is the real payload and must NEVER be corrupted, so we
    do not use errors="replace" here. We first try the (already UTF-8) text
    stream; if that still fails (e.g. an exotic stream without reconfigure
    support) we fall back to writing raw UTF-8 bytes directly to the buffer,
    and as a last resort serialize ASCII-only so the pipeline never dies on a
    logging/encoding issue.
    """
    payload = json.dumps(obj, ensure_ascii=False)
    try:
        sys.stdout.write(payload + "\n")
        sys.stdout.flush()
    except (UnicodeEncodeError, ValueError, OSError):
        try:
            sys.stdout.buffer.write((payload + "\n").encode("utf-8"))
            sys.stdout.buffer.flush()
        except Exception:
            # Absolute last resort: do not let encoding kill the job.
            sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=True) + "\n").encode("utf-8"))
            sys.stdout.buffer.flush()


def _vram() -> dict | None:
    try:
        import torch
        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            total = getattr(props, "total_mem", None) or getattr(props, "total_memory", None) or 0
            total_gb = round(total / (1024 ** 3), 1) if total else 0.0
            used_gb = round(torch.cuda.memory_allocated(0) / (1024 ** 3), 1)
            return {"total_gb": total_gb, "used_gb": used_gb,
                    "free_gb": round(total_gb - used_gb, 1) if total_gb else 0.0}
    except Exception:
        pass
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Status probe (lightweight — no model load, no transformers import of the model)
# ─────────────────────────────────────────────────────────────────────────────
def status(model_dir: str | None = None) -> dict:
    md = Path(model_dir or default_model_dir())
    out = {
        "ok": True,
        "model_dir": str(md),
        "model_present": False,
        "model_file": None,
        "weights_bytes": 0,
        "package_importable": False,
        "package_error": None,
        "torch_cuda_available": False,
        "gpu_name": None,
        "device": "CPU",
    }
    if md.is_dir():
        safetensors = sorted(md.glob("*.safetensors"))
        if safetensors:
            out["model_present"] = True
            out["model_file"] = str(safetensors[0])
            out["weights_bytes"] = safetensors[0].stat().st_size

    # Lightweight package presence check (does not execute the model code).
    try:
        import importlib.util
        spec = importlib.util.find_spec("moss_transcribe_diarize")
        out["package_importable"] = spec is not None
    except Exception as e:
        out["package_importable"] = False
        out["package_error"] = str(e)

    try:
        import torch
        if torch.cuda.is_available():
            out["torch_cuda_available"] = True
            out["gpu_name"] = torch.cuda.get_device_name(0)
            out["device"] = "CUDA"
    except Exception as e:
        out["package_error"] = out["package_error"] or str(e)

    out["ok"] = out["model_present"]
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Audio loading + chunking
# ─────────────────────────────────────────────────────────────────────────────
def load_full_waveform(audio_path: str, sampling_rate: int = 16000) -> tuple[object, float]:
    """Return (float32 numpy waveform in [-1,1], duration_seconds)."""
    import numpy as np
    try:
        import av
    except ImportError as exc:
        raise ImportError("`av` is required to decode audio for MOSS.") from exc

    chunks: list = []
    with av.open(audio_path) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError(f"No audio stream found in {audio_path!r}.")
        resampler = av.audio.resampler.AudioResampler(
            format="s16", layout="mono", rate=sampling_rate
        )
        for frame in container.decode(stream):
            frames = resampler.resample(frame)
            if frames is None:
                continue
            if not isinstance(frames, list):
                frames = [frames]
            for resampled in frames:
                chunks.append(resampled.to_ndarray().reshape(-1))
        tail = resampler.resample(None)
        if tail is not None:
            if not isinstance(tail, list):
                tail = [tail]
            for resampled in tail:
                chunks.append(resampled.to_ndarray().reshape(-1))

    if not chunks:
        raise ValueError(f"No decodable audio samples found in {audio_path!r}.")
    full = np.concatenate(chunks).astype(np.float32) / 32768.0
    total_seconds = len(full) / sampling_rate
    return full, total_seconds


def chunk_boundaries(duration: float, chunk_seconds: float):
    import math
    if duration <= 0:
        return []
    n = max(1, math.ceil(duration / chunk_seconds))
    bounds = []
    for i in range(n):
        s = i * chunk_seconds
        e = min((i + 1) * chunk_seconds, duration)
        if e - s > 1e-6:
            bounds.append((s, e))
    return bounds


# ─────────────────────────────────────────────────────────────────────────────
# Transcription
# ─────────────────────────────────────────────────────────────────────────────
def run_transcription(args, cache=None, on_progress=None) -> dict:
    setup_logging(verbose=args.verbose)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    model_dir = args.model_dir or default_model_dir()
    repo_used = ensure_repo_on_path(model_dir)
    if repo_used is None:
        raise RuntimeError(
            "MOSS repo (the folder containing moss_transcribe_diarize) was not "
            f"found. Looked at: {[str(p) for p in _repo_candidates(model_dir)]}. "
            "Set AG_MOSS_REPO or pass --model-dir pointing at <root>/model with "
            "<root>/repo next to it.")
    log(f"[MOSS] repo       = {repo_used}")
    log(f"[MOSS] ============ MOSS-Transcribe-Diarize ============")
    log(f"[MOSS] input      = {args.input}")
    log(f"[MOSS] model_dir  = {model_dir}")

    src = Path(args.input)
    if not src.is_file():
        raise RuntimeError(f"Input file not found: {args.input}")

    vr_before = _vram()
    if vr_before:
        log(f"[GPU] VRAM before: {vr_before['used_gb']} GB used / {vr_before['total_gb']} GB total")

    cache = {} if cache is None else cache
    import torch
    from transformers import AutoModelForCausalLM, AutoProcessor
    from moss_transcribe_diarize import parse_transcript
    from moss_transcribe_diarize.inference_utils import (
        DEFAULT_PROMPT, build_transcription_messages, generate_transcription, resolve_device,
    )
    if "moss" not in cache:
        if on_progress:
            on_progress("Loading MOSS…", 0, None)
        t0 = time.time()
        device = resolve_device("cuda" if torch.cuda.is_available() and not args.allow_cpu else "cpu")
        dtype = torch.bfloat16
        log(f"[MOSS] Loading model (device={device.type}, dtype={dtype}) ...")
        model = AutoModelForCausalLM.from_pretrained(
            model_dir, trust_remote_code=True, dtype="auto", attn_implementation="sdpa", local_files_only=True
        )
        model = model.to(dtype=dtype).to(device).eval()
        processor = AutoProcessor.from_pretrained(model_dir, trust_remote_code=True, local_files_only=True)
        load_seconds = round(time.time() - t0, 2)
        cache["moss"] = model, processor, device, dtype
        log(f"[MOSS] Model loaded in {load_seconds}s on {device.type.upper()}"
            + (f" ({torch.cuda.get_device_name(0)})" if device.type == 'cuda' else ""))
    else:
        model, processor, device, dtype = cache["moss"]
        load_seconds = 0.0

    import numpy as np
    import soundfile as sf

    full, duration = load_full_waveform(str(src), sampling_rate=16000)
    log(f"[MOSS] Audio: {duration:.1f}s ({len(full)} samples)")

    bounds = chunk_boundaries(duration, args.chunk_seconds)
    n_chunks = len(bounds)
    log(f"[MOSS] {n_chunks} chunk(s) of <= {args.chunk_seconds}s")

    all_segments: list[dict] = []
    total_tokens = 0
    t_all = time.time()

    supports_progress = "token_callback" in inspect.signature(generate_transcription).parameters
    for ci, (cs, ce) in enumerate(bounds):
        chunk_audio = full[int(cs * 16000): int(ce * 16000)]
        chunk_path = out_path.parent / f"_moss_chunk_{ci:03d}.wav"
        sf.write(str(chunk_path), chunk_audio, 16000)

        prompt = args.prompt or DEFAULT_PROMPT
        if args.language != "auto":
            # This is a hint to the multilingual recognizer. Keep the official
            # timestamp/speaker format and request verbatim source-language text.
            language = args.language_name
            prompt += f" The source language is {language}. Transcribe the original speech in {language} without translating."
        messages = build_transcription_messages(chunk_path, prompt=prompt)
        if on_progress:
            on_progress(f"Transcribing with MOSS · chunk {ci + 1} of {n_chunks}", ci, n_chunks)
        if args.hotword:
            # Append the hotword hint to the generated prompt (character names etc.)
            messages[0]["content"][1]["text"] = (
                messages[0]["content"][1]["text"]
                + f" 请特别注意正确识别以下专有名词：{args.hotword}。"
            )

        def report_tokens(tokens):
            if tokens > 0 and tokens % 32 == 0:
                label = f"MOSS chunk {ci + 1}/{n_chunks} · {tokens} decoded tokens"
                if on_progress:
                    on_progress(label, ci, n_chunks)
                else:
                    log(f"[MOSS] Progress {label}")

        progress = {"token_callback": report_tokens} if supports_progress else {}
        chunk_t = time.time()
        result = generate_transcription(
            model, processor, messages,
            max_new_tokens=args.max_new_tokens, do_sample=False,
            device=device, dtype=dtype, **progress,
        )
        chunk_time = time.time() - chunk_t
        total_tokens += result.get("generated_tokens", 0)

        segs = parse_transcript(result["text"])
        for seg in segs:
            all_segments.append({
                "start": round(seg.start + cs, 3),
                "end": round(seg.end + cs, 3),
                "speaker": seg.speaker,
                "text": seg.text,
            })
        log(f"[MOSS] Chunk {ci + 1}/{n_chunks}: {cs:.0f}-{ce:.0f}s -> "
            f"{len(segs)} segs, {chunk_time:.1f}s")
        try:
            chunk_path.unlink()
        except OSError:
            pass
        if on_progress:
            on_progress(f"Processed MOSS chunk {ci + 1} of {n_chunks}", ci + 1, n_chunks)
        if on_progress is None:
            if device.type == "cuda":
                torch.cuda.empty_cache()
            gc.collect()

    all_segments.sort(key=lambda x: x["start"])
    speakers = sorted({s["speaker"] for s in all_segments})
    text = " ".join(s["text"] for s in all_segments).strip()
    infer_seconds = round(time.time() - t_all, 2)
    vram_peak = round(torch.cuda.max_memory_allocated() / (1024 ** 3), 2) if device.type == "cuda" else 0.0

    result_obj = {
        "ok": True,
        "input": str(src),
        "model_dir": model_dir,
        "device": device.type.upper(),
        "gpu_name": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
        "chunk_seconds": args.chunk_seconds,
        "duration": round(duration, 3),
        "n_chunks": n_chunks,
        "requested_language": args.language,
        "segments": all_segments,
        "speakers": speakers,
        "text": text,
        "load_seconds": load_seconds,
        "infer_seconds": infer_seconds,
        "total_tokens": total_tokens,
        "vram_peak_gb": vram_peak,
    }

    # Persist the transcript artifact (the service reads it back too).
    try:
        out_path.write_text(json.dumps(result_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        result_obj["out_path"] = str(out_path)
    except Exception as e:
        log(f"[MOSS] WARNING: could not write {out_path}: {e}")

    log(f"[MOSS] Complete: {len(all_segments)} segments, {len(speakers)} speakers, "
        f"{load_seconds}s load + {infer_seconds}s infer, peak VRAM {vram_peak} GB")
    log("[MOSS] ===================================================")
    return result_obj


def main() -> int:
    try:
        from .guard import install as _install_guard
    except ImportError:  # executed as a plain script path
        from guard import install as _install_guard
    _install_guard()
    # Force UTF-8 I/O so non-ASCII (Chinese / Hindi / ...) transcripts never raise
    # a 'charmap' codec error on Windows (cp1252) consoles. The transcript goes to
    # stdout as STRICT UTF-8 (never corrupted); only diagnostic logs tolerate
    # errors="replace" (see setup_logging / the stderr reconfigure below).
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="MOSS-Transcribe-Diarize runner")
    ap.add_argument("--input", help="Source vocal WAV (stem from Module 01 UBR)")
    ap.add_argument("--out", help="Destination JSON path for the transcript")
    ap.add_argument("--model-dir", default=None, help="MOSS model dir (auto-detected)")
    ap.add_argument("--chunk-seconds", type=float, default=300.0,
                    help="Max seconds per inference chunk (default 300 = 5 min)")
    ap.add_argument("--max-new-tokens", type=int, default=4096,
                    help="Generation budget per chunk")
    ap.add_argument("--hotword", default=None,
                    help="Comma/space separated proper nouns to bias (character names)")
    ap.add_argument("--prompt", default=None, help="Override the transcription prompt")
    ap.add_argument("--language", default="auto", help="Source language code")
    ap.add_argument("--language-name", default="", help="Validated language name for the prompt")
    ap.add_argument("--allow-cpu", action="store_true", help="Permit CPU fallback (LOUD warning)")
    ap.add_argument("--status", action="store_true", help="Probe readiness only and exit")
    ap.add_argument("--verbose", action="store_true", help="Debug logging")
    args = ap.parse_args()

    if args.status:
        setup_logging(verbose=args.verbose)
        try:
            s = status(args.model_dir)
            _emit_json(s)
            return 0 if s["ok"] else 2
        except Exception as e:
            _emit_json({"ok": False, "error": str(e)})
            return 2

    if not args.input or not args.out:
        ap.error("missing required argument(s): --input and --out")

    try:
        res = run_transcription(args)
        _emit_json(res)
        return 0
    except Exception as e:
        try:
            LOG.exception("MOSS TRANSCRIPTION FAILED")
        except Exception:
            pass
        _emit_json({"ok": False, "error": str(e),
                    "error_type": type(e).__name__,
                    "traceback": traceback.format_exc()})
        return 1


if __name__ == "__main__":
    sys.exit(main())
