#!/usr/bin/env python3
"""UVR-style two-stage audio separation runner for Premiere Dubber.

Pipeline (each stage is independent and verified separately):

    ONE INPUT
      -> Stage 1  Kim_Vocal_2.onnx             (MDX arch / ONNXRuntime)  -> vocal.wav
      -> Stage 2  MDX23C-8KFFT-InstVoc_HQ.ckpt (MDXC arch / PyTorch)     -> background.wav

Both stages consume the SAME normalized source. Every stage emits a 2-stem
result; the wanted stem is verified (exists + duration) BEFORE the unwanted
intermediate is deleted, so a failed stage never destroys debug output.

Why this module drives the architecture classes directly instead of
`audio_separator.Separator`:

  * `Separator.__init__` has no `primary_stem` / `execution_providers` args.
  * `Separator.download_model_files()` only recognises filenames listed in its
    bundled `models.json`. That file ships 5 non-Roformer entries and contains
    NEITHER Kim_Vocal_2.onnx NOR MDX23C-8KFFT-InstVoc_HQ.ckpt, so any local
    UVR model raises `ValueError: Model file ... not found in supported model
    files`.
  * `load_model_data_using_hash()` downloads `mdx_model_data.json` from GitHub.

Driving `MDXSeparator` / `MDXCSeparator` directly with parameters read from the
user's LOCAL UVR `model_data/model_data.json` avoids all three problems and
needs no network access.

GPU is REQUIRED by default. Both stages prove at runtime that they are actually
executing on CUDA (an ONNXRuntime session that falls back to CPU still returns
correct numbers, so the result alone is not evidence).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

LOG = logging.getLogger("uvr")

# ── Model wiring: stage -> exact filename. Kept explicit so the two stages can
# never silently collapse onto the same model. ────────────────────────────────
VOCAL_MODEL = "Kim_Vocal_2.onnx"                 # Stage 1, MDX / ONNXRuntime
BACKGROUND_MODEL = "MDX23C-8KFFT-InstVoc_HQ.ckpt"  # Stage 2, MDXC / PyTorch

# audio-separator hashes the last 10,240,000 bytes (matches UVR's scheme).
BYTES_TO_HASH = 10000 * 1024

# MDX stays on the fast ONNXRuntime path only when segment_size == dim_t.
MDX_SEGMENT_SIZE = 256


# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
def setup_logging(log_file: Path, verbose: bool = False) -> None:
    LOG.setLevel(logging.DEBUG if verbose else logging.INFO)
    for h in list(LOG.handlers):
        LOG.removeHandler(h)
    fmt = logging.Formatter("%(asctime)s [UVR] %(message)s", "%H:%M:%S")
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    LOG.addHandler(fh)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    LOG.addHandler(sh)


def log(msg: str) -> None:
    LOG.info(msg)


# ─────────────────────────────────────────────────────────────────────────────
# CUDA runtime discovery
# ─────────────────────────────────────────────────────────────────────────────
def ensure_cuda_on_path(explicit: str | None = None) -> list[str]:
    """Put CUDA/cuDNN DLLs on PATH so ONNXRuntime can load its CUDA provider."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("CUDA_LIB_PATH") or os.environ.get("TORCH_LIB_PATH")
    if env:
        candidates.extend(p for p in env.split(os.pathsep) if p)

    # This interpreter's own torch (dynamic - derived from sys.prefix).
    candidates.append(str(Path(sys.prefix) / "Lib" / "site-packages" / "torch" / "lib"))

    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidates.append(
            rf"{local}\Programs\Python\Python311\Lib\site-packages\torch\lib"
        )

    # System CUDA toolkits, newest first.
    for v in ("v13.0", "v12.9", "v12.8", "v12.6", "v12.4"):
        candidates.append(rf"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\{v}\bin")

    path = os.environ.get("PATH", "")
    added = []
    for c in candidates:
        c = c.strip()
        if c and os.path.isdir(c) and c not in path:
            added.append(c)
    if added:
        os.environ["PATH"] = ";".join(added + [path])
    return added


# ─────────────────────────────────────────────────────────────────────────────
# UVR discovery (dynamic - never assume a single hard-coded location)
# ─────────────────────────────────────────────────────────────────────────────
def discover_uvr_root(explicit: str | None = None) -> str | None:
    def has_uvr(p: Path) -> bool:
        return (p / "UVR.exe").is_file() and (p / "models" / "MDX_Net_Models").is_dir()

    if explicit:
        p = Path(explicit)
        if has_uvr(p):
            return str(p)
        if p.name == "MDX_Net_Models":
            p = p.parent.parent
        if has_uvr(p):
            return str(p)

    env = os.environ.get("UVR_ROOT") or os.environ.get("PREMIERE_DUBBER_UVR_ROOT")
    if env and has_uvr(Path(env)):
        return env

    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", "")):
        if not base:
            continue
        cand = Path(base) / "Programs" / "Ultimate Vocal Remover"
        if has_uvr(cand):
            return str(cand)

    # Last resort: scan shallowly for a folder containing UVR.exe.
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", ""),
                 os.environ.get("PROGRAMFILES(X86)", "")):
        if not base or not Path(base).is_dir():
            continue
        try:
            for child in Path(base).iterdir():
                try:
                    if has_uvr(child):
                        return str(child)
                except OSError:
                    continue
        except OSError:
            continue
    return None


def mdx_model_dir(uvr_root: str) -> Path:
    return Path(uvr_root) / "models" / "MDX_Net_Models"


def model_hash(path: Path) -> str:
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size < BYTES_TO_HASH:
            return hashlib.md5(f.read()).hexdigest()
        f.seek(size - BYTES_TO_HASH)
        return hashlib.md5(f.read()).hexdigest()


def load_model_index(uvr_root: str) -> dict:
    """Load UVR's LOCAL hash->params table (ships with the app, no download)."""
    p = mdx_model_dir(uvr_root) / "model_data" / "model_data.json"
    if not p.is_file():
        raise RuntimeError(f"UVR model_data.json not found at {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def resolve_model(uvr_root: str, filename: str, index: dict) -> dict:
    # Manual settings may store the bare model name ("Kim_Vocal_2") while the
    # file on disk is "Kim_Vocal_2.onnx" / ".ckpt". Resolve the exact filename
    # so a stale/extension-less setting never dead-ends the UBR run.
    base = mdx_model_dir(uvr_root)
    candidates = [Path(filename)]
    if not Path(filename).suffix:
        candidates += [Path(filename + ".onnx"), Path(filename + ".ckpt")]
    path = next((p for p in candidates if (base / p).is_file()), None)
    if path is None:
        raise RuntimeError(
            f"Model file not found: {base / filename} "
            f"(also tried {filename}.onnx / {filename}.ckpt)"
        )
    h = model_hash(base / path)
    if h not in index:
        raise RuntimeError(
            f"Model {filename} (hash {h}) has no entry in UVR model_data.json. "
            f"Refusing to guess inference parameters."
        )
    data = index[h]
    arch = "MDXC" if "config_yaml" in data else "MDX"
    return {
        "filename": path.name,
        "path": str(base / path),
        "size_mb": round((base / path).stat().st_size / 1048576, 1),
        "hash": h,
        "arch": arch,
        "data": data,
    }


def load_yaml_config(uvr_root: str, yaml_name: str) -> dict:
    import yaml  # provided by audio-separator's dependency tree

    p = mdx_model_dir(uvr_root) / "model_data" / "mdx_c_configs" / yaml_name
    if not p.is_file():
        raise RuntimeError(f"MDXC config yaml not found: {p}")
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def discover_models(uvr_root: str) -> dict:
    """Enumerate usable UVR models on disk. Model files are never copied."""
    index = load_model_index(uvr_root)
    md = mdx_model_dir(uvr_root)

    models: list = []
    skipped: list = []
    arch_by_ext = {".onnx": "MDX", ".ckpt": "MDXC"}

    for p in sorted(md.iterdir()):
        if not p.is_file():
            continue
        if p.suffix.lower() not in arch_by_ext:
            continue
        try:
            m = resolve_model(uvr_root, p.name, index)
            entry = {
                "filename": p.name,
                "name": p.stem,
                "arch": m["arch"],
                "size_mb": m["size_mb"],
                "hash": m["hash"],
                "path": m["path"],
            }
            if m["arch"] == "MDX":
                entry["primary_stem"] = m["data"]["primary_stem"]
                entry["compensate"] = m["data"].get("compensate")
                entry["n_fft"] = m["data"]["mdx_n_fft_scale_set"]
                if not isinstance(entry["primary_stem"], str) or not entry["primary_stem"]:
                    raise ValueError("Missing primary stem")
                if not isinstance(m["data"]["mdx_dim_t_set"], int):
                    raise ValueError("Invalid MDX segment dimension")
            else:
                entry["config_yaml"] = m["data"]["config_yaml"]
                y = load_yaml_config(uvr_root, entry["config_yaml"])
                entry["instruments"] = y["training"]["instruments"]
                if not isinstance(entry["instruments"], list) or not entry["instruments"]:
                    raise ValueError("Invalid or missing instrument list")
                entry["sample_rate"] = (y.get("audio") or {}).get("sample_rate")
        except Exception as e:
            skipped.append({"filename": p.name, "reason": str(e)})
            continue
        models.append(entry)

    # VR-architecture models are genuine UVR models but not wired in this phase.
    vr_dir = Path(uvr_root) / "models" / "VR_Models"
    if vr_dir.is_dir():
        for p in sorted(vr_dir.iterdir()):
            if p.is_file() and p.suffix.lower() == ".pth":
                skipped.append({
                    "filename": p.name,
                    "reason": "VR architecture not wired in this phase (MDX/MDXC only)",
                })

    return {"uvr_root": uvr_root, "models": models, "skipped": skipped}


# ─────────────────────────────────────────────────────────────────────────────
# GPU probe - REAL verification, not a provider-string lookup
# ─────────────────────────────────────────────────────────────────────────────
@contextlib.contextmanager
def spy_onnx_session():
    """Record providers of every ONNXRuntime session created inside the block.

    An ORT session that cannot load CUDA still runs correctly on CPU, so the
    numeric result proves nothing. Only `get_providers()` tells the truth.
    """
    import onnxruntime as ort

    captured: dict = {"sessions": []}
    original = ort.InferenceSession

    def factory(*args, **kwargs):
        sess = original(*args, **kwargs)
        captured["sessions"].append(
            {
                "requested": list(kwargs.get("providers") or []),
                "active": list(sess.get_providers()),
            }
        )
        return sess

    ort.InferenceSession = factory
    try:
        yield captured
    finally:
        ort.InferenceSession = original


def probe_gpu(require_gpu: bool) -> dict:
    import torch

    info = {
        "torch_version": torch.__version__,
        "torch_cuda_available": bool(torch.cuda.is_available()),
        "torch_cuda_version": torch.version.cuda,
        "onnxruntime_version": None,
        "available_providers": [],
        "ort_cuda_usable": False,
        "gpu_name": None,
        "device": "CPU",
    }
    if torch.cuda.is_available():
        info["gpu_name"] = torch.cuda.get_device_name(0)

    import onnxruntime as ort
    from onnx import TensorProto, helper

    info["onnxruntime_version"] = ort.__version__
    info["available_providers"] = list(ort.get_available_providers())

    if "CUDAExecutionProvider" in ort.get_available_providers():
        graph = helper.make_graph(
            [helper.make_node("Add", ["X", "one"], ["Y"])],
            "probe",
            [helper.make_tensor_value_info("X", TensorProto.FLOAT, [1, 3])],
            [helper.make_tensor_value_info("Y", TensorProto.FLOAT, [1, 3])],
            initializer=[helper.make_tensor("one", TensorProto.FLOAT, [1, 3], [1.0, 1.0, 1.0])],
        )
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
        model.ir_version = 8
        try:
            sess = ort.InferenceSession(model.SerializeToString(), providers=["CUDAExecutionProvider"])
            active = list(sess.get_providers())
            info["ort_cuda_usable"] = active and active[0] == "CUDAExecutionProvider"
            info["ort_active_providers"] = active
        except Exception as e:
            info["ort_error"] = str(e)

    cuda_ok = info["torch_cuda_available"] and info["ort_cuda_usable"]
    info["device"] = "CUDA" if cuda_ok else "CPU"

    if require_gpu and not cuda_ok:
        raise RuntimeError(
            "GPU is not usable - refusing to fall back to CPU silently. "
            f"torch.cuda.is_available()={info['torch_cuda_available']} "
            f"(torch {info['torch_version']}, cuda {info['torch_cuda_version']}), "
            f"onnxruntime CUDA EP usable={info['ort_cuda_usable']} "
            f"(ort {info['onnxruntime_version']}, providers={info['available_providers']}). "
            f"ort_error={info.get('ort_error')} "
            "Fix the CUDA runtime or pass --allow-cpu to override."
        )
    return info


# ─────────────────────────────────────────────────────────────────────────────
# Input normalization
# ─────────────────────────────────────────────────────────────────────────────
def find_ffmpeg(uvr_root: str | None = None) -> str:
    f = shutil.which("ffmpeg")
    if f:
        return f
    if uvr_root:
        cand = Path(uvr_root) / "ffmpeg.exe"
        if cand.is_file():
            return str(cand)
    for p in (r"C:\Program Files\Shutter Encoder\app\Library\ffmpeg.exe", r"C:\ffmpeg\bin\ffmpeg.exe"):
        if Path(p).is_file():
            return p
    raise RuntimeError("FFmpeg not found (needed to normalize the input to 44.1 kHz stereo WAV).")


def wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as w:
            return round(w.getnframes() / w.getframerate(), 3) if w.getframerate() else 0.0
    except Exception:
        return 0.0


def _vram() -> dict | None:
    """Real VRAM usage in GB via torch. None when torch/CUDA unavailable."""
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


def normalize_input(src: str, out_wav: Path, ffmpeg: str,
                    in_point: float | None, duration: float | None) -> dict:
    cmd = [ffmpeg, "-y", "-vn"]
    if in_point is not None:
        cmd += ["-ss", f"{in_point:.6f}"]
    cmd += ["-i", src]
    if duration is not None:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(out_wav)]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if r.returncode != 0 or not out_wav.is_file() or out_wav.stat().st_size < 1024:
        raise RuntimeError(f"FFmpeg normalization failed (rc={r.returncode}): {r.stderr[-600:]}")
    return {"path": str(out_wav), "duration": wav_duration(out_wav),
            "elapsed": round(time.time() - t0, 2)}


# ─────────────────────────────────────────────────────────────────────────────
# Separation stages
# ─────────────────────────────────────────────────────────────────────────────
def build_common_config(*, model_name: str, model_path: str, model_data: dict,
                        output_dir: Path, device: str, providers: list[str],
                        sample_rate: int = 44100) -> dict:
    import torch

    torch_device = torch.device("cuda") if device == "CUDA" else torch.device("cpu")
    return {
        "logger": LOG,
        "log_level": logging.DEBUG,
        "torch_device": torch_device,
        "torch_device_cpu": torch.device("cpu"),
        "torch_device_mps": None,
        "onnx_execution_provider": providers,
        "model_name": model_name,
        "model_path": model_path,
        "model_data": model_data,
        "output_format": "wav",
        "output_bitrate": None,
        "output_dir": str(output_dir),
        "normalization_threshold": 0.9,
        "amplification_threshold": 0.0,
        "output_single_stem": None,   # write BOTH stems so we can verify then clean up
        "invert_using_spec": False,
        "sample_rate": sample_rate,
        "use_soundfile": False,
        "use_autocast": False,
        "use_native_fp16": False,
        "use_torch_compile": False,
    }


def run_stage(*, stage: str, model: dict, uvr_root: str, input_wav: str,
              stage_dir: Path, device: str, providers: list[str],
              wanted_stem: str, wanted_name: str, unwanted_name: str,
              mode_label: str) -> dict:
    from audio_separator.separator.architectures.mdx_separator import MDXSeparator
    from audio_separator.separator.architectures.mdxc_separator import MDXCSeparator

    stage_dir.mkdir(parents=True, exist_ok=True)
    log(f"──────── {stage} ────────")
    log(f"[{stage}] Mode = {mode_label}")
    log(f"[{stage}] Model = {model['filename']}")
    log(f"[{stage}] Model Path = {model['path']} ({model['size_mb']} MB)")
    log(f"[{stage}] Model Hash = {model['hash']}")
    log(f"[{stage}] Architecture = {model['arch']}")
    log(f"[{stage}] Wanted stem = {wanted_stem}")
    log(f"[{stage}] Input = {input_wav}")

    common = build_common_config(
        model_name=Path(model["filename"]).stem,
        model_path=model["path"],
        model_data=model["data"],
        output_dir=stage_dir,
        device=device,
        providers=providers,
    )

    # Deterministic output naming: no substring guessing later.
    custom_names = {
        "Vocals": wanted_name if wanted_stem == "Vocals" else unwanted_name,
        "Instrumental": wanted_name if wanted_stem == "Instrumental" else unwanted_name,
    }
    log(f"[{stage}] Output names = {custom_names}")

    gpu_evidence: dict = {}
    t0 = time.time()
    log(f"[MODEL] Loading {model['filename']}")

    if model["arch"] == "MDX":
        # segment_size MUST equal dim_t (2**mdx_dim_t_set) to stay on the
        # ONNXRuntime path; otherwise the model is converted to PyTorch.
        dim_t = 2 ** model["data"]["mdx_dim_t_set"]
        arch_config = {
            "hop_length": 1024,
            "segment_size": dim_t,
            "overlap": 0.25,
            "batch_size": 1,
            "enable_denoise": False,
        }
        log(f"[{stage}] MDX params = {model['data']}")
        log(f"[{stage}] segment_size={dim_t} (equals dim_t -> ONNXRuntime path)")
        with spy_onnx_session() as spy:
            sep = MDXSeparator(common_config=common, arch_config=arch_config)
            log(f"[MODEL] Processing with {model['filename']}")
            outputs = sep.separate(input_wav, custom_output_names=custom_names)
        sessions = spy.get("sessions", [])
        gpu_evidence = {
            "backend": "onnxruntime",
            "sessions": sessions,
            "active_provider": sessions[0]["active"][0] if sessions else None,
        }
    else:
        yaml_data = load_yaml_config(uvr_root, model["data"]["config_yaml"])
        log(f"[{stage}] Config YAML = {model['data']['config_yaml']}")
        log(f"[{stage}] instruments = {yaml_data.get('training', {}).get('instruments')}")
        log(f"[{stage}] inference = {yaml_data.get('inference')}")
        common["model_data"] = yaml_data
        arch_config = {
            "segment_size": MDX_SEGMENT_SIZE,
            "override_model_segment_size": False,
            "batch_size": None,
            "overlap": None,
            "pitch_shift": 0,
            "process_all_stems": True,
        }
        sep = MDXCSeparator(common_config=common, arch_config=arch_config)
        # Real proof: where do the model weights actually live?
        try:
            param_device = str(next(sep.model_run.parameters()).device)
        except Exception as e:
            param_device = f"unknown ({e})"
        gpu_evidence = {"backend": "torch", "model_param_device": param_device}
        log(f"[MODEL] Processing with {model['filename']}")
        outputs = sep.separate(input_wav, custom_output_names=custom_names)

    elapsed = round(time.time() - t0, 2)
    log(f"[{stage}] Process complete ({elapsed}s)")
    vr = _vram()
    if vr:
        log(f"[GPU] VRAM after: {vr['used_gb']} GB used / {vr['total_gb']} GB total")
    log(f"[MODEL] {model['filename']} loaded")
    log(f"[{stage}] Raw outputs = {outputs}")

    if providers and providers[0] == "CUDAExecutionProvider":
        active = gpu_evidence.get("active_provider")
        pdev = gpu_evidence.get("model_param_device")
        on_gpu = (active == "CUDAExecutionProvider") if active else (isinstance(pdev, str) and pdev.startswith("cuda"))
        if not on_gpu:
            raise RuntimeError(
                f"[{stage}] GPU was requested but the model is NOT on CUDA "
                f"(evidence={gpu_evidence}). Aborting rather than continuing on CPU."
            )
    log(f"[{stage}] GPU evidence = {gpu_evidence}")

    # separate() returns BARE FILENAMES (get_stem_output_path does not join
    # output_dir); the files themselves are written into output_dir. So compare
    # by filename and resolve against stage_dir ourselves.
    returned = {Path(o).name.lower() for o in outputs}
    wanted_file = f"{wanted_name}.wav"
    unwanted_file = f"{unwanted_name}.wav"
    if wanted_file.lower() not in returned:
        raise RuntimeError(
            f"[{stage}] Wanted stem '{wanted_file}' was not produced. Outputs: {outputs}"
        )
    wanted_path = Path(stage_dir) / wanted_file
    unwanted_path = Path(stage_dir) / unwanted_file

    if not wanted_path.is_file() or wanted_path.stat().st_size < 1024:
        raise RuntimeError(f"[{stage}] Output missing or empty: {wanted_path}")
    dur = wav_duration(wanted_path)
    log(f"[{stage}] Output verified: {wanted_path} (exists, {dur}s, "
        f"{wanted_path.stat().st_size} bytes)")

    return {
        "stage": stage,
        "model": model["filename"],
        "model_path": model["path"],
        "model_hash": model["hash"],
        "architecture": model["arch"],
        "mode": mode_label,
        "wanted_stem": wanted_stem,
        "device": device,
        "gpu_evidence": gpu_evidence,
        "outputs": [str(o) for o in outputs],
        "wanted_path": str(wanted_path),
        "unwanted_path": str(unwanted_path) if unwanted_path.is_file() else None,
        "duration": dur,
        "elapsed": elapsed,
        "separator": sep,
    }


def deliver(stage_info: dict, dest: Path, label: str, expected_duration: float,
            tol: float = 0.35) -> dict:
    """Copy the verified stem to its final path, with lock-safety and duration verification."""
    stage = stage_info["stage"]
    src = Path(stage_info["wanted_path"])
    dest.parent.mkdir(parents=True, exist_ok=True)

    final_dest = dest
    if final_dest.exists():
        try:
            with open(final_dest, "r+b"):
                pass
        except (PermissionError, OSError):
            # Target file is currently locked by another process (e.g. Premiere Pro).
            # Find the next available non-locked version path.
            parent = dest.parent
            stem_name = dest.stem
            ext = dest.suffix
            idx = 1
            while True:
                alt = parent / f"{stem_name}_{idx:02d}{ext}"
                if not alt.exists():
                    final_dest = alt
                    break
                try:
                    with open(alt, "r+b"):
                        final_dest = alt
                        break
                except (PermissionError, OSError):
                    idx += 1

    shutil.copyfile(str(src), str(final_dest))

    if not final_dest.is_file() or final_dest.stat().st_size < 1024:
        raise RuntimeError(f"[{stage}] Final copy failed: {final_dest}")
    dur = wav_duration(final_dest)
    log(f"[{stage}] Delivered -> {final_dest} ({dur}s)")
    if expected_duration and abs(dur - expected_duration) > tol:
        raise RuntimeError(
            f"[{stage}] Duration mismatch: output {dur}s vs source {expected_duration}s "
            f"(tolerance {tol}s). Refusing to delete intermediates."
        )
    log(f"[{stage}] Duration check OK ({dur}s ~= source {expected_duration}s)")

    # Cleanup only after the deliverable is verified on disk.
    unwanted = stage_info.get("unwanted_path")
    if unwanted and Path(unwanted).is_file():
        try:
            Path(unwanted).unlink()
            log(f"[{stage}] Cleaned unwanted intermediate: {unwanted}")
        except Exception as e:
            log(f"[{stage}] Warning: could not delete intermediate {unwanted}: {e}")
    return {"path": str(final_dest), "duration": dur, "size": final_dest.stat().st_size,
            "label": label}


# ─────────────────────────────────────────────────────────────────────────────
# Orchestration
# ─────────────────────────────────────────────────────────────────────────────
def run_separation(args) -> dict:
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(work_dir / "separation.log", verbose=args.verbose)

    log("[UVR] ============ two-stage separation pipeline ============")
    added = ensure_cuda_on_path(args.cuda_lib_path)
    log(f"[UVR] CUDA path additions = {added}")

    uvr_root = discover_uvr_root(args.uvr_root)
    if not uvr_root:
        raise RuntimeError(
            "UVR installation not found. Pass --uvr-root <dir containing UVR.exe>."
        )
    log(f"[UVR] UVR root = {uvr_root}")

    index = load_model_index(uvr_root)
    log(f"[UVR] Model index loaded ({len(index)} entries) from UVR local model_data.json")

    # Models are chosen by the caller (UI selection persisted in settings).
    vocal_name = getattr(args, "vocal_model", None) or VOCAL_MODEL
    bg_name = getattr(args, "background_model", None) or BACKGROUND_MODEL
    only = args.only
    vocal_model = resolve_model(uvr_root, vocal_name, index) if only in ("both", "vocal") else None
    bg_model = resolve_model(uvr_root, bg_name, index) if only in ("both", "background") else None

    gpu = probe_gpu(require_gpu=not args.allow_cpu)
    device = gpu["device"]
    providers = ["CUDAExecutionProvider"] if device == "CUDA" else ["CPUExecutionProvider"]
    vr = _vram()
    if vr:
        log(f"[GPU] VRAM before: {vr['used_gb']} GB used / {vr['total_gb']} GB total")
    log(f"[UVR] GPU probe: device={device} gpu={gpu.get('gpu_name')} "
        f"torch={gpu['torch_version']}/cuda={gpu['torch_cuda_version']} "
        f"ort={gpu['onnxruntime_version']} ort_cuda_usable={gpu['ort_cuda_usable']}")
    if device == "CPU":
        log("[UVR] WARNING: running on CPU (--allow-cpu). Expect slow processing.")

    ffmpeg = find_ffmpeg(uvr_root)
    norm = normalize_input(args.input, work_dir / "source_44k.wav", ffmpeg,
                           args.in_point, args.duration)
    log(f"[UVR] Input = {args.input}")
    log(f"[UVR] Normalized source = {norm['path']} (duration={norm['duration']}s, "
        f"{norm['elapsed']}s)")

    result = {
        "uvr_root": uvr_root,
        "device": device,
        "gpu": gpu,
        "ffmpeg": ffmpeg,
        "input": args.input,
        "source": norm,
        "stages": {},
    }

    if only in ("both", "vocal"):
        # ── Stage 1: VOCAL (MDX / ONNXRuntime) ───────────────────────────────
        s1 = run_stage(
            stage="stage1_vocal",
            model=vocal_model,
            uvr_root=uvr_root,
            input_wav=norm["path"],
            stage_dir=work_dir / "stage1_vocal",
            device=device,
            providers=providers,
            wanted_stem="Vocals",
            wanted_name="vocal",
            unwanted_name="instrumental_intermediate",
            mode_label="VOCALS_ONLY",
        )
        s1["delivered"] = deliver(s1, Path(args.vocal_out), "Vocal", norm["duration"])
        s1.pop("separator", None)
        result["stages"]["vocal"] = s1
        log("[UVR] Vocal output verified")
        del s1  # release the separator before loading a second, larger model
        import gc

        gc.collect()
        try:
            import torch as _torch
            if _torch.cuda.is_available():
                _torch.cuda.empty_cache()
        except Exception:
            pass
        log("[MODEL] Releasing stage-1 model from memory")
        log("[MEMORY] CUDA cache cleared")

    if only in ("both", "background"):
        # ── Stage 2: BACKGROUND (MDXC / PyTorch) ─────────────────────────────
        s2 = run_stage(
            stage="stage2_background",
            model=bg_model,
            uvr_root=uvr_root,
            input_wav=norm["path"],   # same source, independent run
            stage_dir=work_dir / "stage2_background",
            device=device,
            providers=providers,
            wanted_stem="Instrumental",
            wanted_name="background",
            unwanted_name="vocals_intermediate",
            mode_label="BACKGROUND_ONLY",
        )
        s2["delivered"] = deliver(s2, Path(args.background_out), "Background",
                                  norm["duration"])
        s2.pop("separator", None)
        result["stages"]["background"] = s2
        log("[UVR] Background output verified")

    # ── Final cleanup: only after the deliverables exist and are verified ────
    leftovers = []
    for p in (work_dir / "source_44k.wav", work_dir / "stage1_vocal",
              work_dir / "stage2_background"):
        try:
            if p.is_dir():
                shutil.rmtree(p)
            elif p.is_file():
                p.unlink()
            log(f"[UVR] Cleaned scratch: {p}")
        except Exception as e:
            leftovers.append(str(p))
            log(f"[UVR] WARNING: could not remove {p}: {e}")

    result["final_assets"] = {
        k: v["delivered"] for k, v in result["stages"].items()
    }
    result["only"] = only
    log(f"[UVR] Pipeline complete. assets={list(result['final_assets'])}")
    log("[UVR] ======================================================")

    # Remove the scratch directory itself. On Windows the FileHandler keeps
    # separation.log open, so flush/close every handler before deleting.
    # (Job log lines are already held in memory by the service, so removing
    #  the file costs nothing user-visible.)
    try:
        for _h in list(LOG.handlers):
            try:
                _h.flush()
                _h.close()
            except Exception:
                pass
            LOG.removeHandler(_h)
    except Exception:
        pass
    try:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        result["work_dir_cleaned"] = not work_dir.exists()
        if result["work_dir_cleaned"]:
            print(f"[UVR] Removed scratch dir: {work_dir}", file=sys.stderr)
        else:
            leftovers.append(str(work_dir))
            print(f"[UVR] WARNING: scratch dir remains: {work_dir}", file=sys.stderr)
    except Exception as e:
        result["work_dir_cleaned"] = False
        leftovers.append(str(work_dir))
        print(f"[UVR] WARNING: could not remove scratch dir {work_dir}: {e}",
              file=sys.stderr)

    result["leftovers"] = leftovers
    return result


def main() -> int:
    try:
        from .guard import install as _install_guard
    except ImportError:  # executed as a plain script path
        from guard import install as _install_guard
    _install_guard()
    ap = argparse.ArgumentParser(description="Two-stage UVR separation runner")
    ap.add_argument("--input", help="Source audio/video file")
    ap.add_argument("--vocal-out", help="Destination path for vocal.wav")
    ap.add_argument("--background-out", help="Destination path for background.wav")
    ap.add_argument("--work-dir", help="Scratch directory")
    ap.add_argument("--uvr-root", default=None, help="UVR install root (auto-detected)")
    ap.add_argument("--cuda-lib-path", default=None, help="Extra PATH entry for CUDA DLLs")
    ap.add_argument("--in-point", type=float, default=None, help="Seconds into source")
    ap.add_argument("--duration", type=float, default=None, help="Seconds to process")
    ap.add_argument("--allow-cpu", action="store_true", help="Permit CPU fallback (LOUD warning)")
    ap.add_argument("--gpu-check", action="store_true", help="Probe GPU only and exit")
    ap.add_argument("--verbose", action="store_true", help="Debug logging")
    ap.add_argument("--vocal-model", default=None,
                    help=f"Filename of the vocal model (default: {VOCAL_MODEL})")
    ap.add_argument("--background-model", default=None,
                    help=f"Filename of the background model (default: {BACKGROUND_MODEL})")
    ap.add_argument("--list-models", action="store_true",
                    help="Discover UVR models and exit")
    # 'both' = full pipeline; 'vocal'/'background' = a single stage only.
    ap.add_argument("--only", choices=("both", "vocal", "background"), default="both",
                    help="Run the full pipeline or a single stage")
    args = ap.parse_args()

    if args.list_models:
        try:
            root = discover_uvr_root(args.uvr_root)
            if not root:
                print(json.dumps({"ok": False,
                                  "error": "UVR installation not found"}, ensure_ascii=False))
                return 2
            print(json.dumps({"ok": True, **discover_models(root)}, ensure_ascii=False))
            return 0
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 2

    if args.gpu_check:
        ensure_cuda_on_path(args.cuda_lib_path)
        try:
            info = probe_gpu(require_gpu=not args.allow_cpu)
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 2
        print(json.dumps({"ok": True, **info}, ensure_ascii=False))
        return 0

    missing = []
    if not args.input:
        missing.append("--input")
    if not args.work_dir:
        missing.append("--work-dir")
    if args.only in ("both", "vocal") and not args.vocal_out:
        missing.append("--vocal-out")
    if args.only in ("both", "background") and not args.background_out:
        missing.append("--background-out")
    if missing:
        ap.error("missing required argument(s): " + ", ".join(missing))

    try:
        res = run_separation(args)
        print(json.dumps({"ok": True, **res}, ensure_ascii=False))
        return 0
    except Exception as e:
        try:
            LOG.exception("PIPELINE FAILED")
        except Exception:
            pass
        print(json.dumps({"ok": False, "error": str(e),
                          "error_type": type(e).__name__}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
