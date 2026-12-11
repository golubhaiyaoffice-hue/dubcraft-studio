"""English reference import worker, run in the installed MOSS venv; one model load."""
from __future__ import annotations
import argparse
import gc
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from forge.atomicio import atomic_write_json, read_json
from forge.paths import ffmpeg_bin, load_config
from forge.project import _pid_alive, ProjectError
from forge.tools import voice_library as library


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(source, limit=None, retry_failed=False, profile_ids=None):
    discovery = library.discover_english(source)
    root = library.library_root().resolve()
    if root.is_relative_to(Path(source).resolve()): raise ValueError("Managed library must be outside the source collection")
    journal = root / "_import/english"
    journal.mkdir(parents=True, exist_ok=True)
    lock_path = journal / "active.json"
    lock = read_json(lock_path, {})
    if lock and _pid_alive(lock.get("pid", 0)): raise ProjectError("GPU_BUSY", "An English voice import is already running")
    if lock_path.exists(): lock_path.unlink()
    with os.fdopen(os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL), "w") as f:
        json.dump({"pid": os.getpid(), "started": time.time()}, f); f.flush(); os.fsync(f.fileno())
    checkpoint = journal / "checkpoint.json"
    state = read_json(checkpoint, {"items": {}})
    state.update(source=discovery["source"], discovered=discovery["discovered"], eligible_count=len(discovery["eligible"]),
                 excluded=discovery["excluded"], worker_pid=os.getpid(), status="running", started=time.time())
    atomic_write_json(journal / "discovery.json", discovery)
    atomic_write_json(checkpoint, state)
    model = processor = runner = device = dtype = None
    started = time.perf_counter()
    count = 0
    try:
        for item in discovery["eligible"]:
            pid = item["id"]
            if profile_ids and pid not in profile_ids: continue
            if limit is not None and count >= limit: break
            count += 1
            old = state["items"].get(pid, {})
            if old.get("status") == "failed" and not retry_failed: continue
            folder = library.profile_dir(pid)
            try:
                source_sha = digest(item["audio"])
                metadata_sha = digest(Path(item["folder"]) / "metadata.json")
                existing = read_json(folder / "profile.json", {})
                if existing:
                    if existing.get("source_sha256") != source_sha or existing.get("metadata_sha256") != metadata_sha:
                        raise ValueError("Source changed; existing imported profile preserved for review")
                    if digest(folder / "audio.wav") != existing.get("audio_sha256"):
                        raise ValueError("Managed audio changed; existing profile preserved for review")
                    library.validate_transcript(read_json(folder / "reference.transcript.json", {}), existing["duration_s"], allow_multi=True)
                    state["items"][pid] = {**old, "status": "review" if existing.get("transcript_status") == "needs_review" else "imported", "reused": True, "source_sha256": source_sha}
                    atomic_write_json(checkpoint, state)
                    continue
                folder.mkdir(parents=True, exist_ok=True)
                wav = folder / "audio.wav"
                subprocess.run([ffmpeg_bin(), "-nostdin", "-y", "-v", "error", "-i", item["audio"],
                                "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
                               capture_output=True, check=True, timeout=90)
                info = library.wav_info(wav)
                if not .5 <= info["duration_s"] <= 90: raise ValueError("Reference duration outside safe transcription range (0.5–90s)")
                # A failed validation can be recovered from its immutable model evidence.
                # Do not repeat identical inference merely to accept reviewable speaker labels.
                attempts = sorted((folder / "attempts").glob("*.json"), reverse=True)
                prior = read_json(attempts[0], {}) if attempts else {}
                reusable = retry_failed and prior.get("source_sha256") == source_sha and prior.get("profile_id") == pid and int(prior.get("generated_tokens") or 0) < 1024
                if reusable:
                    try: library.validate_transcript(prior, info["duration_s"], allow_multi=True)
                    except ValueError: reusable = False
                if reusable:
                    meta = library.complete_import(item, folder, prior, source_sha, metadata_sha)
                    state["items"][pid] = {"status": "review" if meta["transcript_status"] == "needs_review" else "imported",
                                           "reused_attempt": True, "source_sha256": source_sha}
                    atomic_write_json(checkpoint, state)
                    continue
                if model is None:
                    cfg = load_config()["asr"]["moss"]
                    spec = importlib.util.spec_from_file_location("dubforge_installed_moss", cfg["runner"])
                    runner = importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)
                    runner.ensure_repo_on_path(cfg["model_dir"])
                    import torch
                    from transformers import AutoModelForCausalLM, AutoProcessor
                    from moss_transcribe_diarize.inference_utils import resolve_device
                    if not torch.cuda.is_available(): raise RuntimeError("MOSS GPU unavailable; CPU fallback is disabled")
                    device, dtype = resolve_device("cuda"), torch.bfloat16
                    load_start = time.perf_counter()
                    model = AutoModelForCausalLM.from_pretrained(cfg["model_dir"], trust_remote_code=True, dtype="auto", attn_implementation="sdpa")
                    model = model.to(dtype=dtype).to(device).eval()
                    processor = AutoProcessor.from_pretrained(cfg["model_dir"], trust_remote_code=True)
                    state.update(model_dir=cfg["model_dir"], load_seconds=round(time.perf_counter()-load_start, 3), model_loads=1, gpu=torch.cuda.get_device_name(0))
                    print(json.dumps({"event": "model_loaded", **{k: state[k] for k in ("load_seconds", "model_loads", "gpu")}}), flush=True)
                from moss_transcribe_diarize import parse_transcript
                from moss_transcribe_diarize.inference_utils import build_transcription_messages, generate_transcription
                import torch
                import numpy as np
                samples, duration = runner.load_full_waveform(str(wav))
                peak, rms = float(np.max(np.abs(samples))), float(np.sqrt(np.mean(samples*samples)))
                if peak < .005 or rms < .0005: raise ValueError("Reference is silent or too quiet")
                t0 = time.perf_counter()
                messages = build_transcription_messages(wav, prompt="")
                raw = generate_transcription(model, processor, messages, max_new_tokens=1024, do_sample=False, device=device, dtype=dtype)
                segments = [{"start": round(s.start,3), "end": round(s.end,3), "speaker": s.speaker, "text": s.text} for s in parse_transcript(raw["text"])]
                result = {"engine": "moss", "actual_engine": "moss", "model_dir": state["model_dir"], "profile_id": pid,
                          "source_audio": item["audio"], "source_sha256": source_sha, "raw_response": raw["text"],
                          "segments": segments, "text": " ".join(s["text"] for s in segments).strip(),
                          "generated_tokens": raw.get("generated_tokens"), "parameters": {"max_new_tokens": 1024, "do_sample": False},
                          "duration_s": duration, "inference_seconds": round(time.perf_counter()-t0,3), "worker_pid": os.getpid(),
                          "sample_rate": 16000, "peak": peak, "rms": rms,
                          "clipped_fraction": float(np.mean(np.abs(samples) >= .999)), "human_verified": False}
                # Every attempt is retained independently, including malformed/failed transcripts.
                attempt = folder / "attempts" / f"{time.time_ns()}.json"
                atomic_write_json(attempt, result)
                if raw.get("generated_tokens", 0) >= 1024: raise ValueError("MOSS reached the output token budget; transcript needs review")
                meta = library.complete_import(item, folder, result, source_sha, metadata_sha)
                state["items"][pid] = {"status": "review" if meta["transcript_status"] == "needs_review" else "imported", "source_sha256": source_sha, "duration_s": meta["duration_s"],
                                       "inference_seconds": result["inference_seconds"], "transcript_chars": len(meta["transcript"])}
                del samples, raw, segments, messages
                torch.cuda.empty_cache()
            except Exception as exc:
                state["items"][pid] = {"status": "failed", "error": str(exc), "retryable": True}
            state["elapsed_s"] = round(time.perf_counter()-started, 3)
            atomic_write_json(checkpoint, state)
            print(json.dumps({"event": "item", "profile_id": pid, **state["items"][pid]}, ensure_ascii=True), flush=True)
        state.update(status="finished", elapsed_s=round(time.perf_counter()-started,3), finished=time.time())
        if model is not None:
            state["peak_gpu_mb"] = round(torch.cuda.max_memory_allocated()/1024**2)
        atomic_write_json(checkpoint, state)
        print(json.dumps(library.import_status()), flush=True)
        return 0
    finally:
        del model, processor
        gc.collect()
        if read_json(lock_path, {}).get("pid") == os.getpid(): lock_path.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        from .guard import install as _install_guard
    except ImportError:  # executed as a plain script path
        from guard import install as _install_guard
    _install_guard()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=r"E:\ElevenLabs Audio\English")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--profile", action="append")
    args = parser.parse_args()
    sys.exit(run(args.source, args.limit, args.retry_failed, args.profile))
