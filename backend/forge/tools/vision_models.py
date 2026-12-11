"""Shared AI Visual model settings and the installed WeMM CUDA adapter."""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
import importlib.util
import json
import os
from pathlib import Path
import threading
from typing import Literal

from pydantic import BaseModel, Field

from ..paths import load_config, model_storage
from ..project import ProjectError, gpu_lock, require_project

LFM3 = "lfm3_omni"
WEMM = "wemm_video_2b"
LFM3_MODEL = "LFM3-Omni-2B-Q8_0"
LFM3_MEDIA = "llama.cpp native video_url with embedded original soundtrack"
WEMM_MODEL = "WeMM-Video-2B-Q4_K_M"
WEMM_MEDIA = "WeMM native CUDA video with embedded original soundtrack"
WEMM_REVISION = "bc9a1064bc05bce321d55ab5054cb3beca83d9b9"
_WEMM_FIELDS = {"model", "wemm_fps", "wemm_max_frames", "wemm_pixels", "wemm_context"}
_owned = None


class Options(BaseModel):
    model: Literal["lfm3_omni", "wemm_video_2b"] = LFM3
    wemm_fps: float = Field(4, ge=1, le=6, allow_inf_nan=False)
    wemm_max_frames: int = Field(192, ge=4, le=240)
    wemm_pixels: int = Field(8_000_000, ge=4096, le=25_165_824)
    wemm_context: int = Field(32768, ge=4096, le=49152)

    def fingerprint_options(self, exclude=()):
        fields = set(exclude)
        if self.model == LFM3:
            # The original LFM3 signature stays byte-compatible for old jobs,
            # even if the user has changed the inactive WeMM settings.
            fields |= _WEMM_FIELDS
        return self.model_dump(exclude=fields)


def is_wemm(options):
    return getattr(options, "model", LFM3) == WEMM


def model_name(options):
    return WEMM_MODEL if is_wemm(options) else LFM3_MODEL


def media_mode(options):
    return WEMM_MEDIA if is_wemm(options) else LFM3_MEDIA


def _installation():
    config = load_config().get("vision") or {}
    selected = model_storage()
    runtime = Path(config.get("wemm_runtime") or selected / "runtimes/wemm-native")
    models = Path(config.get("wemm_models") or selected / "WeMM-Video-2B-GGUF")
    paths = (runtime / "native_runtime.py", runtime / "cuda-b11684/wemm-native.exe",
             runtime / "cuda-13.4/cudart64_13.dll", *(models / file for file in ("language.gguf", "mmproj.gguf", "audio.gguf")))
    return runtime, models, all(path.is_file() for path in paths)


def status():
    runtime, models, installed = _installation()
    return {"id": WEMM, "label": WEMM_MODEL, "installed": installed,
            "ready": bool(owned_runtime()),
            "message": "Installed · starts with analysis" if installed else
            f"Expected the Windows CUDA runtime at {runtime} and language.gguf, mmproj.gguf "
            f"and audio.gguf at {models}. Choose the model folder in Settings or set "
            "[vision].wemm_runtime and [vision].wemm_models in prepare.toml."}


def owned_runtime():
    if _owned:
        worker, slug = _owned
        if worker.process is not None and worker.process.poll() is None:
            return {"id": WEMM, "name": WEMM_MODEL, "pid": worker.process.pid, "slug": slug,
                    "status": "loading" if worker.model_load_s is None else "analyzing", "busy": True}
    return None


@lru_cache(maxsize=2)
def _load_installed_worker(path):
    # Import the same worker used by the optional standalone runner. No model
    # is loaded by this import or by the registry's availability probe.
    spec = importlib.util.spec_from_file_location("dubcraft_wemm_native", path)
    if not spec or not spec.loader:
        raise RuntimeError(f"Cannot load the WeMM runtime at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def batch(slug, event, options):
    global _owned
    runtime, models, installed = _installation()
    if not installed:
        raise ProjectError("ANALYSIS_RUNTIME_UNAVAILABLE", status()["message"])
    log = require_project(slug) / "work/wemm-native.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with gpu_lock(slug, "vision:wemm_video_2b"):
        worker = _load_installed_worker(runtime / "native_runtime.py").NativeRunner(
            options.wemm_context, runtime=runtime / "cuda-b11684/wemm-native.exe", models=models, log=log)
        _owned = (worker, slug)
        finished = threading.Event()

        def stop_if_cancelled():
            while not finished.wait(.1):
                if event.is_set():
                    worker.close()
                    return

        monitor = threading.Thread(target=stop_if_cancelled, daemon=True)
        monitor.start()
        try:
            try:
                if not event.is_set():
                    worker.start()
            except (OSError, RuntimeError, ValueError) as exc:
                if not event.is_set():
                    raise ProjectError("ANALYSIS_RUNTIME_UNAVAILABLE", str(exc)) from exc
            yield
        finally:
            finished.set()
            try:
                worker.close()
            finally:
                _owned = None


def infer(clip, prompt, options, schema):
    if not _owned:
        raise ValueError("The project does not own a running WeMM model.")
    if schema:
        # Tencent's runner has no grammar-constrained decode. Dubbing keeps
        # its existing strict response validation and recovery contract.
        prompt += "\nReturn an object with this JSON schema:\n" + json.dumps(schema, ensure_ascii=False)
    try:
        result = _owned[0].run(clip, prompt, fps=options.wemm_fps,
                               max_frames=options.wemm_max_frames, total_pixels=options.wemm_pixels,
                               max_tokens=options.max_tokens, audio=True, thinking=False)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    if not result.get("has_audio"):
        raise ValueError("The WeMM runner did not process the original soundtrack.")
    info = result["video_info"][0]
    return result["text"], {"runtime": "wemm-native / llama.cpp b11684 / CUDA",
                             "model_revision": WEMM_REVISION,
                             "finish_reason": "length" if result["finish_reason"] == "length" else "stop",
                             "usage": {"prompt_tokens": result["input_tokens"],
                                       "completion_tokens": result["measurements"]["output_tokens"]},
                             "sampling": {key: info[key] for key in ("sampled_frames", "actual_sampled_fps",
                                          "actual_relative_timestamps_s", "resized_width", "resized_height")},
                             "timings": result["measurements"], "native_config": result["native_config"]}

