"""DubForge GPU worker — runs under the VoxCPM venv python.

Usage:  python -m forge.worker.gpu_worker --job <job.json>

Job JSON:  {"cmd": "transcribe"|"tts_generate", "out_prefix": "...", ...}
Protocol:  one JSON object per line on stdout:
             {"event":"progress","done":n,"total":m,"label":"..."}
             {"event":"line_done","line_id":"L000001", ...}
             {"event":"result","ok":true, ...}
           exit codes: 0 ok · 2 refusal · 3 failure · 4 cancelled
Never prints anything else on stdout; diagnostics go to stderr.
"""

from __future__ import annotations
import argparse
import json
import os
import sys
import time
from pathlib import Path


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def refuse(
    code: str, reason: str, next_action: str = "", retryable: bool = False
) -> int:
    emit(
        {
            "event": "refusal",
            "ok": False,
            "code": code,
            "reason": reason,
            "next_action": next_action,
            "retryable": retryable,
        }
    )
    return 2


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


# ---------------------------------------------------------------- transcribe


def cmd_transcribe(job: dict, models=None) -> int:
    audio = job["audio"]
    model_id = job.get("model")  # local snapshot dir
    vad_model = job.get("vad_model")
    language = job.get("language", "auto")
    use_itn = bool(job.get("use_itn", True))
    device = job.get("device", "cuda")
    out_path = Path(job["out"])

    if not Path(audio).is_file():
        return refuse(
            "MEDIA_NOT_FOUND",
            f"audio not found: {audio}",
            "Re-run `forge media extract` first.",
        )
    try:
        from funasr import AutoModel
    except Exception as e:
        return fail("ASR_IMPORT", f"funasr import failed: {e}")
    import re

    token_re = re.compile(r"<\|[^|]*?\|>")

    models = {} if models is None else models
    emit({"event": "progress", "done": 0, "total": 2, "label": "Preparing VAD model…"})
    try:
        if "vad" not in models:
            models["vad"] = AutoModel(
                model=vad_model, disable_update=True, log_level="ERROR", device=device
            )
        vad = models["vad"]
    except Exception as e:
        return fail("VAD_LOAD", f"VAD load failed ({vad_model}): {e}")
    emit(
        {
            "event": "progress",
            "done": 1,
            "total": 2,
            "label": "Detecting speech boundaries…",
        }
    )
    t0 = time.time()
    try:
        vad_res = vad.generate(input=audio)
    except Exception as e:
        return fail("VAD_RUN", f"VAD failed: {e}")
    vad_segments = (vad_res[0] or {}).get("value") or []
    if not vad_segments:
        return fail("VAD_EMPTY", "no speech detected in the audio", retryable=False)
    emit(
        {
            "event": "progress",
            "done": 1,
            "total": 2,
            "label": f"VAD: {len(vad_segments)} speech segments; loading ASR…",
        }
    )

    try:
        if "asr" not in models:
            models["asr"] = AutoModel(
                model=model_id, disable_update=True, log_level="ERROR", device=device
            )
        model = models["asr"]
    except Exception as e:
        return fail("ASR_LOAD", f"model load failed ({model_id}): {e}")

    norm = []
    total = len(vad_segments)
    import soundfile as sf

    _audio_np, sr = sf.read(audio, dtype="float32", always_2d=True)
    mono = _audio_np.mean(axis=1) if _audio_np.shape[1] > 1 else _audio_np[:, 0]
    if sr != 16000:
        import math

        from scipy.signal import resample_poly

        factor = math.gcd(sr, 16000)
        mono = resample_poly(mono, 16000 // factor, sr // factor).astype("float32")
        sr = 16000
    # SenseVoice truncates/garbles long inputs: split VAD segments (FSMN caps at
    # 60s, and dense narration yields full-length segments) into <=25s sub-chunks.
    MAX_CHUNK_MS = 25000
    sub_segments = []
    for seg_start_ms, seg_end_ms in vad_segments:
        cur = seg_start_ms
        while cur < seg_end_ms:
            nxt = min(cur + MAX_CHUNK_MS, seg_end_ms)
            sub_segments.append((cur, nxt))
            cur = nxt
    vad_segments = sub_segments
    detected = set()
    for i, (seg_start_ms, seg_end_ms) in enumerate(vad_segments):
        s_f, e_f = int(seg_start_ms / 1000 * sr), int(seg_end_ms / 1000 * sr)
        chunk = mono[s_f:e_f]
        if chunk.shape[0] < int(0.1 * sr):
            continue
        try:
            res = model.generate(
                input=chunk, cache={}, language=language, use_itn=use_itn
            )
            raw_text = (res[0] or {}).get("text", "") if res else ""
        except Exception as e:
            emit(
                {
                    "event": "line_retry",
                    "line_id": str(i + 1),
                    "reason": f"segment failed: {e}"[:300],
                }
            )
            continue
        text = token_re.sub("", raw_text).strip()
        if text:
            detected.update(tag for tag in ("zh", "en", "yue", "ja", "ko") if f"<|{tag}|>" in raw_text)
            norm.append(
                {
                    "id": len(norm) + 1,
                    "start": round(seg_start_ms / 1000.0, 3),
                    "end": round(seg_end_ms / 1000.0, 3),
                    "text": text,
                    "speaker_id": "",
                }
            )
        if (i + 1) % 5 == 0 or i + 1 == total:
            emit(
                {
                    "event": "progress",
                    "done": i + 1,
                    "total": total,
                    "label": f"Transcribing {i + 1}/{total}…",
                }
            )
    detected_language = next(iter(detected)) if language == "auto" and len(detected) == 1 else None
    out = {
        "engine": "sensevoice",
        "model": model_id,
        "language": detected_language or language,
        "detected_language": detected_language,
        "elapsed_s": round(time.time() - t0, 2),
        "full_text": "".join(s["text"] for s in norm),
        "segments": norm,
        "raw_keys": ["key", "text"],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    emit(
        {
            "event": "result",
            "ok": True,
            "out": str(out_path),
            "segments": len(norm),
            "elapsed_s": out["elapsed_s"],
        }
    )
    return 0


def cmd_transcribe_live(job: dict) -> int:
    """Reuse the same VAD and recognizer for ordered, already finalized chunks."""
    from ..atomicio import atomic_write_json

    folder = Path(job["chunks"])
    models = {}
    cursor = 0
    while not (folder / "cancel").exists():
        wav = next(iter(folder.glob(f"{cursor:08d}-*.wav")), None)
        if wav is None:
            if (folder / "finished").exists():
                return 0
            emit({"event": "heartbeat"})
            time.sleep(0.25)
            continue
        offset_ms = int(wav.stem.split("-")[1])
        output = folder / f"{cursor:08d}.json"
        if job.get("engine") == "moss":
            from argparse import Namespace
            from .moss_runner import run_transcription
            def progress(label, done, total):
                emit({"event": "progress", "label": label, "done": done, "total": total})
            try:
                result = run_transcription(Namespace(
                    input=str(wav), out=str(output), model_dir=job["model"],
                    language=job["language"], language_name=job["language_name"],
                    chunk_seconds=30, max_new_tokens=4096, prompt=None, hotword=None,
                    allow_cpu=False, verbose=False,
                ), models, progress)
                status = 0 if result["segments"] else fail("ASR_EMPTY", "MOSS found no timestamped speech in this chunk.")
            except Exception as exc:
                status = fail("MOSS_FAILED", str(exc))
        else:
            status = cmd_transcribe({**job, "audio": str(wav), "out": str(output)}, models)
        if status and not output.is_file():
            atomic_write_json(output, {"segments": []})
        emit({"event": "live_chunk", "index": cursor, "offset_s": offset_ms / 1000,
              "out": str(output), "ok": status == 0})
        cursor += 1
    return 4


# ---------------------------------------------------------------- TTS generate


_MODEL_CACHE = {}

def _load_voxcpm(model_dir: str, device: str = "cuda"):
    import torch  # noqa: F401
    from voxcpm import VoxCPM

    if (model_dir,device) in _MODEL_CACHE:return _MODEL_CACHE[(model_dir,device)]
    model = VoxCPM.from_pretrained(
        model_dir,
        load_denoiser=False,
        optimize=device.startswith("cuda"),
        device=device,
    )

    _MODEL_CACHE[(model_dir,device)]=model
    return model

def _atomic_wav_write(
    model,
    text: str,
    out_path: Path,
    *,
    ref_wav: str | None,
    ref_text: str | None,
    cfg_value: float,
    timesteps: int,
    seed: int | None,
    control_instr: str | None,
    normalize: bool = True,
    units: list | None = None,
) -> tuple[str, str, float]:
    import soundfile as sf
    import numpy as np  # noqa: F401
    import torch

    base_seed = int(seed) if seed is not None else None
    base_text = text
    base_kwargs = {
        "cfg_value": float(cfg_value),
        "inference_timesteps": int(timesteps),
        "normalize": bool(normalize),
        "denoise": False,
    }

    if ref_wav and Path(ref_wav).is_file():
        base_kwargs["reference_wav_path"] = ref_wav
        if ref_text and ref_text.strip():
            base_kwargs.update(prompt_wav_path=ref_wav, prompt_text=ref_text)

    def _gen(unit_text, ci, one_seed):
        kw = dict(base_kwargs)
        kw["text"] = unit_text
        if one_seed is not None:
            torch.manual_seed(one_seed)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(one_seed)
        if ci:
            ci_clean = str(ci).strip().strip("()").strip()
            if ci_clean:
                kw["text"] = f"({ci_clean}){kw['text']}"
        wav = model.generate(**kw)
        sr_u = model.tts_model.sample_rate
        return np.asarray(wav, dtype=np.float32).reshape(-1), sr_u

    if units:
        chunks, sr = [], None
        for ui, unit in enumerate(units):
            unit_text = _clean_ws(unit.get("text", ""))
            unit_ci = " ".join(filter(None, (control_instr, unit.get("control_instr"))))
            one_seed = None if base_seed is None else base_seed + ui
            if unit_text:
                samples, unit_sr = _gen(unit_text, unit_ci, one_seed)
                if sr is None:
                    sr = unit_sr
                elif unit_sr != sr:
                    raise ValueError(f"unit {ui} returned {unit_sr} Hz; expected {sr} Hz")
                if unit.get("pre_silence_ms"):
                    chunks.append(np.zeros(int(sr * int(unit["pre_silence_ms"]) / 1000), dtype=np.float32))
                chunks.append(samples)
                if unit.get("pause_ms_after"):
                    chunks.append(np.zeros(int(sr * int(unit["pause_ms_after"]) / 1000), dtype=np.float32))
                else:
                    pass
            elif unit.get("pre_silence_ms"):
                if sr is None:
                    sr = 24000
                chunks.append(np.zeros(int(sr * int(unit["pre_silence_ms"]) / 1000), dtype=np.float32))
        if not chunks:
            raise ValueError("recipe produced no audio units")
        wav = np.concatenate(chunks)
        mode = "recipe"
    else:
        kwargs = dict(base_kwargs)
        kwargs["text"] = base_text
        if seed is not None:
            torch.manual_seed(int(seed))
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(int(seed))
        if control_instr:
            ci = control_instr.strip().strip("()").strip()
            if ci:
                kwargs["text"] = f"({ci}){base_text}"
        has_ref = bool(ref_wav and Path(ref_wav).is_file())
        has_text = bool(ref_text and ref_text.strip())
        if has_ref and has_text:
            kwargs["reference_wav_path"] = ref_wav
            kwargs["prompt_wav_path"] = ref_wav
            kwargs["prompt_text"] = ref_text
            mode = "ultimate"
        elif has_ref:
            kwargs["reference_wav_path"] = ref_wav
            mode = "controllable"
        else:
            mode = "voice_design"
        wav = model.generate(**kwargs)
        sr = model.tts_model.sample_rate
    dur = len(wav) / float(sr)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.stem + "_tmp.wav")
    sf.write(str(tmp), wav, sr, format="WAV")
    with tmp.open("rb+") as committed:os.fsync(committed.fileno())
    for attempt in range(3):
        try:
            os.replace(tmp, out_path)
            break
        except PermissionError:
            time.sleep(0.25)
    else:
        raise PermissionError(
            f"FILE_LOCKED: cannot replace {out_path} (close Premiere/VLC?)"
        )
    peak = float(np.abs(wav).max()) if len(wav) else 0.0
    return str(out_path), mode, (dur, peak, float(sr))


def _clean_ws(text: str) -> str:
    return " ".join((text or "").split())


def cmd_tts_generate(job: dict) -> int:
    model_dir = job["model_dir"]
    device = job.get("device", "cuda")
    cfg_value = float(job.get("cfg_value", 2.5))
    timesteps = int(job.get("timesteps", 25))
    seed = job.get("seed")
    normalize = bool(job.get("normalize", True))
    do_retry = bool(job.get("retry_silent", True))
    ref_wav = job.get("ref_wav")
    ref_text = job.get("ref_text")
    control_instr = job.get("control_instr")
    lines = job["lines"]  # [{line_id, text, out_path}]
    total = len(lines)
    max_retries = 2 if do_retry else 0

    design = job.get("voice_design") is True
    if design and (ref_wav or ref_text or not (control_instr or "").strip()):
        return refuse("VOICE_DESIGN_INVALID", "Voice design requires a description and no reference.")
    if not design and (not ref_wav or not Path(ref_wav).is_file() or not (ref_text or "").strip()):
        return refuse(
            "VOICE_REF_MISSING",
            "VoxCPM2 cloning requires existing reference audio and transcript; voice-design fallback is disabled",
        )
    load_start = time.perf_counter()
    emit({"event": "progress", "done": 0, "total": total, "label": "Loading VoxCPM2…"})
    try:
        model = _load_voxcpm(model_dir, device)
    except Exception as e:
        return fail("TTS_LOAD", f"VoxCPM2 load failed: {e}")
    emit({"event": "progress", "done": 0, "total": total, "label": "Model ready"})

    from .tts_diagnostics import loaded, line_seed

    loaded(
        emit,
        "voxcpm2",
        model_dir,
        {"ref_wav": ref_wav, "ref_text": ref_text, "mode": "design" if design else "clone"},
        {
            "seed": seed,
            "cfg_value": cfg_value,
            "timesteps": timesteps,
            "normalize": normalize,
            "control_instr": control_instr,
        },
        round(time.perf_counter() - load_start, 3),
        device,
    )
    results = []
    for i, ln in enumerate(lines):
        if job.get('control_file'):
            control_path=Path(job['control_file'])
            control=json.loads(control_path.read_text(encoding='utf-8')) if control_path.exists() else {}
            if control.get('action') in ('pause','cancel'):break
        line_id = ln["line_id"]
        text = ln["text"]
        out_path = Path(ln["out_path"])
        attempt_seed = line_seed(seed, line_id, i)
        ok_line = None
        for attempt in range(max_retries + 1):
            try:
                _, mode, (dur, peak, sr) = _atomic_wav_write(
                    model,
                    text,
                    out_path,
                    ref_wav=ref_wav,
                    ref_text=ref_text,
                    cfg_value=cfg_value,
                    timesteps=timesteps,
                    seed=attempt_seed,
                    control_instr=control_instr,
                    normalize=normalize,
                    units=ln.get("units"),
                )
            except PermissionError as e:
                emit(
                    {
                        "event": "line_done",
                        "line_id": line_id,
                        "ok": False,
                        "code": "FILE_LOCKED",
                        "reason": str(e),
                    }
                )
                ok_line = {
                    "line_id": line_id,
                    "ok": False,
                    "code": "FILE_LOCKED",
                    "reason": str(e),
                }
                break
            except Exception as e:
                emit(
                    {
                        "event": "line_retry",
                        "line_id": line_id,
                        "attempt": attempt + 1,
                        "reason": str(e)[:300],
                    }
                )
                continue
            if peak <= 0.001:
                emit(
                    {
                        "event": "line_retry",
                        "line_id": line_id,
                        "attempt": attempt + 1,
                        "reason": "silent output",
                    }
                )
                continue
            ok_line = {
                "line_id": line_id,
                "ok": True,
                "path": str(out_path),
                "duration_s": round(dur, 3),
                "sample_rate": int(sr),
                "peak": round(peak, 4),
                "mode": mode,
                "seed": attempt_seed,
            }
            break
        if ok_line is None:
            ok_line = {
                "line_id": line_id,
                "ok": False,
                "code": "TTS_FAILED",
                "reason": f"generation failed after {max_retries + 1} attempt(s)",
            }
        results.append(ok_line)
        ok_line["applied_parameters"] = {
            "seed": attempt_seed,
            "cfg_value": cfg_value,
            "timesteps": timesteps,
            "normalize": normalize,
            "control_instr": control_instr,
            **({"units": [{"text": u.get("text"), "control_instr": u.get("control_instr"),
                            "pause_ms_after": u.get("pause_ms_after"), "pre_silence_ms": u.get("pre_silence_ms")}
                           for u in ln["units"]]} if ln.get("units") else {}),
        }
        if ok_line.get("ok"):
            from ..atomicio import atomic_write_json
            from ..manifest import sha256_file
            atomic_write_json(out_path.with_suffix('.receipt.json'), {'fingerprint':ln.get('fingerprint'),'wav_sha256':sha256_file(out_path),'event':ok_line})
        emit({"event": "line_done", **ok_line, "done": i + 1, "total": total})
        if job.get('control_file'):
            control_path=Path(job['control_file'])
            state=json.loads(control_path.read_text(encoding='utf-8')) if control_path.exists() else {}
            if state.get('action') in ('pause','cancel'):break
        if i + 1 < total:
            time.sleep(0.8)  # brief GPU cooldown between lines
    emit({"event": "result", "ok": True, "results": results})
    return 0


def daemon():
    for raw in sys.stdin:
        try:
            job=json.loads(raw)
            if job.get('cmd')=='load':_load_voxcpm(job['model_dir'],job.get('device','cuda'));rc=0
            else:rc=cmd_tts_generate(job)
            emit({'event':'command_done','rc':rc})
        except Exception as e:emit({'event':'command_done','rc':3,'error':str(e)})
    return 0

def main() -> int:
    try:
        from .guard import install as _install_guard
    except ImportError:  # executed as a plain script path
        from guard import install as _install_guard
    _install_guard()
    if "--daemon" in sys.argv:return daemon()
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    a = ap.parse_args()
    try:
        job = json.loads(Path(a.job).read_text(encoding="utf-8-sig"))
    except Exception as e:
        return fail("JOB_PARSE", f"cannot read job file {a.job}: {e}")
    cmd = job.get("cmd")
    try:
        if cmd == "transcribe":
            return cmd_transcribe(job)
        if cmd == "transcribe_live":
            return cmd_transcribe_live(job)
        if cmd == "tts_generate":
            return cmd_tts_generate(job)
        return refuse("UNKNOWN_CMD", f"unknown worker cmd: {cmd!r}")
    except KeyboardInterrupt:
        emit({"event": "cancelled", "ok": False})
        return 4
    except Exception as e:
        import traceback

        traceback.print_exc()
        return fail("WORKER_CRASH", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    sys.exit(main())
