"""Maya 2 Native worker - runs under an isolated Python venv for the Maya 2 install.

IMPORTANT — Windows compatibility shim
--------------------------------------
Maya 2 Native officially supports Linux + Python 3.10–3.12 + CUDA 12.8 only.
On this Windows 11 / RTX 5080 machine it loads and generates only after these
substitutions, which this worker applies BEFORE importing maya3:

  1. StaticBackbone(attention="gather", fuse_rope=False)  — pure-PyTorch path;
     the default 'triton' path cannot run (Triton has no Windows wheels).
  2. FastDepth(fused=False)  — pure-PyTorch depth decoder; the Triton-fused
     frame body is unavailable on Windows.
  3. serve.fast_depth_kernels.row_exponential stub  — torch-native exponential
     noise (per-row Generator seeded by seed^counter^level) replacing the
     Triton Philox kernel used by the cb0 sampler. Statistically equivalent
     sampling; NOT bitwise identical to upstream.

Verified 2026-11-04: load 64–68 s; Hindi built-in voice (Ritvik) generated
2.80 s audio in 0.65 s (RTF 0.23, peak VRAM 6.2 GB); Hindi cloning with the
owner's permitted Anika reference + exact Devanagari transcript generated
3.92 s in 0.86 s (peak VRAM 6.4 GB). Perceptual quality NOT verified — the
owner must listen before production use. Linux is still the recommended
deployment target.

Job JSON (written by DubForge):
  {"cmd": "maya2",
   "hf_home": "<models-root>\\Maya2Native\\hf-cache",
   "model_id": "maya-research/maya2-native",
   "device": "cuda",
   "lang": "hi",
   "target_sample_rate": 48000,
   "lines": [{"line_id": "L000001", "text": "...", "out_path": ".../L000001.wav"}],
   "voice": {"builtin": "Ritvik", "reference": null, "reference_text": null},
   "params": {"normalize": true, "seed": 123}}

The reference language equals `lang` for cloning (cross-lingual cloning is
supported upstream; DubForge keeps reference language == project target lang
for predictable results).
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

    # --- Windows compatibility shim (see module docstring) ---
    try:
        import torch
        import types
        import serve.fast_backbone as _fb
        import serve.fast_depth as _fd

        _sb, _fd_cls = _fb.StaticBackbone, _fd.FastDepth

        def _gather_backbone(*a, **kw):
            kw["attention"] = "gather"
            kw["fuse_rope"] = False
            return _sb(*a, **kw)

        def _unfused_depth(*a, **kw):
            kw["fused"] = False
            return _fd_cls(*a, **kw)

        _fb.StaticBackbone = _gather_backbone
        _fd.FastDepth = _unfused_depth
        fdk = types.ModuleType("serve.fast_depth_kernels")

        def row_exponential(B, V, seeds, ctrs, level=0):
            out = torch.empty(B, V, device=seeds.device, dtype=torch.float32)
            for r in range(B):
                g = torch.Generator(device=seeds.device)
                g.manual_seed(
                    (
                        int(seeds[r].item())
                        ^ (int(ctrs[r].item()) * 1000003)
                        ^ (level * 97)
                    )
                    & 0x7FFFFFFFFFFFFFFF
                )
                out[r] = torch.empty(
                    V, device=seeds.device, dtype=torch.float32
                ).exponential_(generator=g)
            return out

        fdk.row_exponential = row_exponential
        sys.modules["serve.fast_depth_kernels"] = fdk
    except Exception as e:
        return fail("SHIM", f"Windows compatibility shim failed: {e}")

    hf_home = job.get("hf_home")
    if hf_home:
        import os

        os.environ["HF_HOME"] = hf_home
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

    lines = job.get("lines") or []
    if not lines:
        return refuse("NOTHING_TO_DO", "no lines in job")
    params = job.get("params") or {}
    voice = job.get("voice") or {}
    lang = job.get("lang", "hi")
    if voice.get("reference") and voice.get("builtin"):
        return refuse("VOICE_CONFLICT", "Choose clone or built-in mode")
    total = len(lines)

    emit(
        {
            "event": "progress",
            "done": 0,
            "total": total,
            "label": "Loading Maya 2 Native…",
        }
    )
    import time

    t_load = time.perf_counter()
    try:
        import numpy as np
        import soundfile as sf
        from maya3 import Maya3TTS
    except Exception as e:
        return fail("IMPORT", f"maya3 import failed: {e}")
    try:
        tts = Maya3TTS.from_pretrained(
            job.get("model_id", "maya-research/maya2-native"), max_seats=1
        )
    except Exception as e:
        return fail("MODEL_LOAD", f"Maya 2 Native failed to load: {e}")
    load_s = round(time.perf_counter() - t_load, 2)
    emit(
        {
            "event": "progress",
            "done": 0,
            "total": total,
            "label": f"Maya 2 Native loaded in {load_s}s",
        }
    )

    use_voice = voice.get("builtin") or "Ritvik"
    reference = voice.get("reference")
    reference_text = voice.get("reference_text")
    if reference:
        if not reference_text:
            tts.close()
            return refuse(
                "REFERENCE_TEXT_REQUIRED",
                "Maya 2 Native cloning requires the reference transcript",
            )
        try:
            tts.register_voice(
                "dubforge_ref", ref_audio=reference, ref_text=reference_text, lang=lang
            )
        except Exception as e:
            tts.close()
            return fail("REGISTER_VOICE", f"failed to register reference voice: {e}")
        use_voice = "dubforge_ref"

    from .tts_diagnostics import loaded, line_seed

    loaded(
        emit,
        "maya2",
        job.get("model_id"),
        voice,
        params,
        load_s,
        job.get("device", "cuda"),
    )
    normalize = bool(params.get("normalize", True))
    target_sr = int(job.get("target_sample_rate") or 0)
    try:
        for i, ln in enumerate(lines):
            lid = ln["line_id"]
            t0 = time.perf_counter()
            try:
                applied = {
                    k: params[k]
                    for k in (
                        "seed",
                        "temperature",
                        "top_k",
                        "top_p",
                        "repetition_penalty",
                        "max_frames",
                    )
                    if k in params
                }
                if "seed" in applied:
                    applied["seed"] = line_seed(applied["seed"], lid, i)
                # Per-speaker voice override (multi-speaker batches); falls back to job voice.
                ln_voice = ln.get("voice") or use_voice
                units = ln.get("units")
                if units:
                    parts = []
                    for ui, unit in enumerate(units):
                        unit_applied = dict(applied)
                        if "seed" in unit_applied:
                            unit_applied["seed"] = line_seed(int(applied["seed"]), lid, ui)
                        unit_text = unit.get("text", "").strip()
                        if unit_text:
                            unit_audio, _ = tts.generate(
                                unit_text,
                                lang=lang,
                                voice=ln_voice,
                                normalize=normalize,
                                return_info=True,
                                **unit_applied,
                            )
                            if unit.get("pre_silence_ms"):
                                parts.append(np.zeros(int(24000 * int(unit["pre_silence_ms"]) / 1000), dtype=np.float32))
                            parts.append(np.asarray(unit_audio, dtype=np.float32))
                            if unit.get("pause_ms_after"):
                                parts.append(np.zeros(int(24000 * int(unit["pause_ms_after"]) / 1000), dtype=np.float32))
                    audio = np.concatenate(parts) if parts else np.zeros(24000, dtype=np.float32)
                else:
                    audio, generation_info = tts.generate(
                        ln["text"],
                        lang=lang,
                        voice=ln_voice,
                        normalize=normalize,
                        return_info=True,
                        **applied,
                    )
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
            sr = 24000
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
                        temp.rename(out)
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
                    "voice": ln_voice,
                    "applied_parameters": {
                        **applied,
                        "normalize": normalize,
                        "lang": lang,
                        "voice": ln_voice,
                    },
                    "generation_info": generation_info,
                    "gen_seconds": round(time.perf_counter() - t0, 2),
                    "done": i + 1,
                    "total": total,
                }
            )
    finally:
        try:
            tts.close()
        except Exception:
            pass
    emit({"event": "result", "ok": True})
    return 0


if __name__ == "__main__":
    sys.exit(main())
