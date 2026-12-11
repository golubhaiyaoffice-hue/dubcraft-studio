"""KittenTTS2 worker - runs under an isolated Python venv for the KittenTTS2 install.

Job JSON (written by DubForge). Paths come from the job, never from this file:
  {"cmd": "kitten_tts",
   "hf_home": "<models-root>\\KittenTTS2\\models\\hf-cache",
   "model_dir": "<models-root>\\KittenTTS2\\models\\kitten-tts-2",
   "device": "cuda",
   "target_sample_rate": 48000,
   "lines": [{"line_id": "L000001", "text": "...", "out_path": ".../L000001.wav"}],
   "voice": {"builtin": "Hindi", "reference": null, "reference_text": null},
   "params": {"preset": "stable", "normalize": false, "seed": 123, "max_new_tokens": 1000}}

Protocol (JSONL on stdout): progress / line_done / error / refusal / result.
Diagnostics go to stderr only.
"""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def fail(code: str, reason: str, retryable: bool = False) -> int:
    emit(
        {
            "event": "error",
            "ok": False,
            "code": code,
            "reason": reason,
            "retryable": retryable,
        }
    )
    return 3


def refuse(code: str, reason: str) -> int:
    emit({"event": "refusal", "ok": False, "code": code, "reason": reason})
    return 2


def main() -> int:
    try:
        from .guard import install as _install_guard
    except ImportError:  # executed as a plain script path
        from guard import install as _install_guard
    _install_guard()
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    args = ap.parse_args()
    try:
        job = json.loads(Path(args.job).read_text(encoding="utf-8-sig"))
    except Exception as e:
        return fail("JOB_PARSE", f"cannot read job file: {e}")

    import os

    hf_home = job.get("hf_home")
    if hf_home:
        import os

        os.environ["HF_HOME"] = hf_home
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

    model_dir = Path(job.get("model_dir", ""))
    if not model_dir.is_dir():
        return refuse("MODEL_MISSING", f"KittenTTS2 model dir not found: {model_dir}")

    lines = job.get("lines") or []
    if not lines:
        return refuse("NOTHING_TO_DO", "no lines in job")
    params = job.get("params") or {}
    voice = job.get("voice") or {}
    if voice.get("reference") and voice.get("builtin"):
        return refuse(
            "VOICE_CONFLICT", "Choose reference cloning or a built-in voice, not both"
        )
    if voice.get("reference") and not voice.get("reference_text"):
        return refuse(
            "REFERENCE_TEXT_REQUIRED",
            "Cloning requires an explicit reference transcript; auto-transcription is disabled",
        )
    total = len(lines)

    emit(
        {"event": "progress", "done": 0, "total": total, "label": "Loading KittenTTS2…"}
    )
    import time

    t_load = time.perf_counter()
    try:
        import numpy as np
        import soundfile as sf
        from kittenml import KittenTTS
    except Exception as e:
        return fail("IMPORT", f"kittenml import failed: {e}")
    try:
        model = KittenTTS(str(model_dir), device=job.get("device", "cuda"))
    except Exception as e:
        return fail("MODEL_LOAD", f"KittenTTS2 failed to load: {e}")
    load_s = round(time.perf_counter() - t_load, 2)
    emit(
        {
            "event": "progress",
            "done": 0,
            "total": total,
            "label": f"KittenTTS2 loaded in {load_s}s",
        }
    )

    from .tts_diagnostics import loaded, line_seed

    loaded(
        emit, "kitten_tts2", model_dir, voice, params, load_s, job.get("device", "cuda")
    )
    sr = int(getattr(model, "sample_rate", 24000))
    builtin = voice.get("builtin") or "Hindi"
    reference = voice.get("reference")
    reference_text = voice.get("reference_text")
    if not reference and builtin and builtin not in model.available_voices:
        return refuse(
            "VOICE_UNKNOWN",
            f"built-in voice {builtin!r} not available; "
            f"run --list-voices for the full roster",
        )

    target_sr = int(job.get("target_sample_rate") or 0)
    for i, ln in enumerate(lines):
        lid = ln["line_id"]
        t0 = time.perf_counter()
        kwargs = dict(
            preset=params.get("preset", "stable"),
            max_new_tokens=int(params.get("max_new_tokens", 1000)),
            normalize=bool(params.get("normalize", False)),
        )
        kwargs.update(
            {
                k: params[k]
                for k in ("temperature", "top_p", "top_k", "use_reference_prompt")
                if k in params
            }
        )
        seed = params.get("seed")
        if seed is not None:
            kwargs["advanced"] = {"seed": line_seed(seed, lid, i)}
        if reference:
            kwargs["reference"] = reference
            if reference_text:
                kwargs["reference_text"] = reference_text
        else:
            kwargs["voice"] = builtin
        try:
            units = ln.get("units")
            if units:
                parts = []
                for ui, unit in enumerate(units):
                    unit_kwargs = dict(kwargs)
                    unit_seed = kwargs.get("advanced", {}).get("seed") if isinstance(kwargs.get("advanced"), dict) else None
                    if seed is not None:
                        unit_kwargs["advanced"] = {"seed": line_seed(unit_seed if unit_seed is not None else seed, lid, ui)}
                    unit_text = unit.get("text", "").strip()
                    if unit_text:
                        if unit.get("pre_silence_ms"):
                            parts.append(np.zeros(int(sr * int(unit["pre_silence_ms"]) / 1000), dtype=np.float32))
                        parts.append(np.asarray(model.generate(unit_text, **unit_kwargs), dtype=np.float32))
                        if unit.get("pause_ms_after"):
                            parts.append(np.zeros(int(sr * int(unit["pause_ms_after"]) / 1000), dtype=np.float32))
                audio = np.concatenate(parts) if parts else np.zeros(sr * 1, dtype=np.float32)
            else:
                audio = model.generate(ln["text"], **kwargs)
        except Exception as e:
            emit(
                {
                    "event": "line_done",
                    "line_id": lid,
                    "ok": False,
                    "code": "TTS_FAILED",
                    "reason": str(e)[:300],
                    "done": i + 1,
                    "total": total,
                }
            )
            continue
        audio = np.asarray(audio, dtype=np.float32)
        out_sr = sr
        out = Path(ln["out_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        temp = out.with_suffix(".native.wav")
        try:
            sf.write(str(temp), audio, sr)
            if target_sr and target_sr != sr:
                import subprocess

                p = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-v",
                        "error",
                        "-i",
                        str(temp),
                        "-ar",
                        str(target_sr),
                        "-ac",
                        "1",
                        "-c:a",
                        "pcm_s16le",
                        str(out),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if p.returncode == 0:
                    temp.unlink()
                    out_sr = target_sr
                else:
                    temp.rename(out)  # keep native rate rather than lose the take
            else:
                temp.rename(out)
            info = sf.info(str(out))
            dur = round(float(info.frames) / float(info.samplerate), 3)
            out_sr = int(info.samplerate)
        except Exception as e:
            emit(
                {
                    "event": "line_done",
                    "line_id": lid,
                    "ok": False,
                    "code": "WRITE_FAILED",
                    "reason": str(e)[:300],
                    "done": i + 1,
                    "total": total,
                }
            )
            continue
        emit(
            {
                "event": "line_done",
                "line_id": lid,
                "ok": True,
                "duration_s": dur,
                "sample_rate": out_sr,
                "out_path": str(out),
                "applied_parameters": kwargs,
                "voice_mode": "clone" if reference else "builtin",
                "gen_seconds": round(time.perf_counter() - t0, 2),
                "done": i + 1,
                "total": total,
            }
        )
    emit({"event": "result", "ok": True})
    return 0


if __name__ == "__main__":
    sys.exit(main())
