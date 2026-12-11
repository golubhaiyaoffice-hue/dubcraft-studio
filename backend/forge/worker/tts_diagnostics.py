"""Worker-originated identity and binding evidence; no inference dependencies."""

import hashlib, os, sys
from pathlib import Path


def loaded(emit, engine, model, voice, params, load_seconds, device="cuda"):
    reference = voice.get("reference") or voice.get("ref_wav")
    mode = voice.get("mode") or ("clone" if reference else "builtin")
    digest = (
        hashlib.sha256(Path(reference).read_bytes()).hexdigest() if reference else None
    )
    text = voice.get("reference_text") or voice.get("ref_text") or ""
    emit(
        dict(
            event="model_loaded",
            actual_engine=engine,
            model=str(model),
            worker_pid=os.getpid(),
            worker_python=sys.executable,
            device=device,
            model_load_status="loaded",
            load_seconds=load_seconds,
            voice_mode=mode,
            builtin_voice=None if reference else voice.get("builtin"),
            reference_sha256=digest,
            reference_text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()
            if reference
            else None,
            parameters=params,
        )
    )


def line_seed(seed, line_id, index=0):
    """Stable per-line seeds across a batch and a targeted retry; previews use base."""
    import re

    match = re.fullmatch(r"L(\d{6})", str(line_id))
    offset = int(match[1]) - 1 if match else index
    return int(seed) + offset if seed is not None else None
