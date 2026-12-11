"""Batch adapter for the pinned official Libra TTS CUDA Python API."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def emit(event, **fields):
    print(json.dumps({"event": event, **fields}, ensure_ascii=False), flush=True)


def run(job):
    import torch
    from libra_tts import LibraTTS

    emit("progress", label="Loading Libra TTS on CUDA…")
    started = time.perf_counter()
    if not torch.cuda.is_available():
        raise RuntimeError("Libra TTS requires the installed CUDA-enabled PyTorch runtime.")
    torch.cuda.reset_peak_memory_stats()
    model = LibraTTS(model=job["model_dir"], backend="cuda", batch_size=1, compile=False)
    torch.cuda.synchronize()
    load_seconds = time.perf_counter() - started
    lines = job["lines"]
    params = job["params"]
    emit("progress", label="Libra TTS ready", load_seconds=load_seconds)
    for index, line in enumerate(lines, 1):
        started = time.perf_counter()
        try:
            audio = model.synthesize(line["text"], voice=line["voice"], lang=job["lang"],
                                     style=None if params["style"] == "default" else params["style"],
                                     pace=None if params["pace"] == "normal" else params["pace"],
                                     seed=params["seed"], gap=params["gap"])
            Path(line["out_path"]).parent.mkdir(parents=True, exist_ok=True)
            model.save(line["out_path"], audio)
            torch.cuda.synchronize()
            result = {"ok": True, "voice": line["voice"], "sample_rate": model.sample_rate,
                      "duration_s": len(audio) / model.sample_rate,
                      "gen_seconds": time.perf_counter() - started,
                      "applied_parameters": {**params, "voice": line["voice"], "language": job["lang"],
                          "load_seconds": load_seconds, "peak_cuda_reserved_bytes": torch.cuda.max_memory_reserved()}}
        except Exception as error:
            result = {"ok": False, "code": "LIBRA_SYNTHESIS_FAILED", "reason": str(error)}
        emit("line_done", line_id=line["line_id"], done=index, total=len(lines), **result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    try:
        run(json.loads(parser.parse_args().job.read_text(encoding="utf-8")))
    except Exception as error:
        emit("error", code="LIBRA_RUNTIME_FAILED", reason=str(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
