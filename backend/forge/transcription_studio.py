"""Standalone transcription using the existing ASR worker and job registry."""
import math
from pathlib import Path
import sys
import threading
from typing import Literal

from pydantic import BaseModel, Field

from .atomicio import atomic_write_json, read_json
from .models import load_config, nvidia_smi_free_mb, paths_cfg
from .paths import ffmpeg_bin
from .project import ProjectError
from .tools import asr, asr_engines, common, studio_store
from .worker import spawn

SLUG = "transcription-studio"
_lock = threading.Lock()
_active = None


class Start(BaseModel):
    mode: Literal["file", "live"]
    engine: str = "sensevoice"
    language: str = "auto"
    source: str = Field("", max_length=32767)


def request(action):
    with _lock:
        if action != "cancel":
            raise ProjectError("JOB_CONTROL_UNSUPPORTED", "Stop transcription instead of pausing it.")
        if not _active:
            raise ProjectError("JOB_NOT_RUNNING", "Transcription has ended.")
        _active.control.touch()
    return {"ok": True, "action": action}


def _normalize(attempt, source, destination):
    attempt.update("Extracting source audio…")
    proc = common.run_watched([
        ffmpeg_bin(), "-hide_banner", "-nostdin", "-v", "error", "-i", str(source),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(destination),
    ], slug=None, cleanup=(destination,), label="Extract source audio", timeout=3600,
        guard_worker=True, cancel_check=attempt.cancelled)
    attempt.check_cancel()
    if proc["returncode"] != 0 or not destination.is_file():
        raise ProjectError("STUDIO_AUDIO_UNREADABLE", "Could not read an audio stream from this file.",
                           "Check the file format, its audio track and the configured FFmpeg executable.")


def _file(attempt, body, source):
    work = attempt.folder / "work"
    out = work / "asr/transcript.json"
    out.parent.mkdir(parents=True)
    audio = work / "source-16k.wav"
    _normalize(attempt, source, audio)
    # Segment timestamps come from the selected ASR. Prepare's source/segment
    # stages and project-specific WhisperX alignment are never invoked here.
    asr._transcribe_audio(SLUG, attempt.folder, {"asr_language": body.language}, paths_cfg(),
                          body.engine, False, audio, out, out, lambda: None, activity=attempt)
    document = read_json(out, {})
    if not any(str(row.get("text", "")).strip() for row in document.get("segments", [])):
        raise ProjectError("ASR_NO_TRANSCRIPT", "The model did not return timestamped speech.",
                           "Check that the file has audible speech and choose a supported source language.")
    document["source"] = str(source)
    atomic_write_json(attempt.folder / "result.json", document)


def _live(attempt, body):
    config = load_config()["asr"][body.engine]
    folder = attempt.folder / "chunks"
    job = {"cmd": "transcribe_live", "engine": body.engine, "chunks": str(folder),
           "language": body.language, "device": "cuda"}
    if body.engine == "moss":
        python = config.get("python") or sys.executable
        job.update(model=config["model_dir"], language_name=asr_engines.MOSS_LANGUAGES[body.language])
    else:
        python = paths_cfg().get("voxcpm_python") or sys.executable
        job.update(model=config["model"], vad_model=config["vad_model"])
    segments, warnings = [], []
    chunks = 0
    last_error = {}
    detected = set()
    def receive(event):
        nonlocal chunks
        kind = event["event"]
        if kind == "worker_started":
            attempt.worker(event.get("worker_pid"))
        elif kind == "progress":
            attempt.update(event.get("label", "Transcribing…"), chunks)
        elif kind in ("error", "refusal"):
            if not last_error or event.get("code") != "WORKER_EXIT":
                last_error.update(event)
        elif kind == "live_chunk":
            chunks += 1
            raw = read_json(Path(event["out"]), {})
            if raw.get("detected_language"):
                detected.add(raw["detected_language"])
            if not event["ok"]:
                warnings.append(f'Chunk {chunks}. {last_error.get("reason", "No recognized speech.")}')
                last_error.clear()
            offset = event["offset_s"]
            for row in raw.get("segments", []):
                start, end = row.get("start"), row.get("end")
                if (all(isinstance(value, (int, float)) and math.isfinite(value) for value in (start, end))
                        and 0 <= start < end and str(row.get("text", "")).strip()):
                    segments.append({**row, "id": len(segments) + 1, "start": round(start + offset, 3),
                                     "end": round(end + offset, 3)})
            atomic_write_json(attempt.folder / "result.json",
                              {"engine": body.engine, "language": next(iter(detected)) if len(detected) == 1 else (
                                   body.language if body.language != "auto" else None),
                               "granularity": "segment", "segments": segments, "warnings": warnings})
            attempt.update(f"Listening · {chunks} speech chunk(s) processed", chunks)

    attempt.update("Listening for speech…", 0)
    rc = spawn.run_worker(str(python), "forge.worker.gpu_worker", job, attempt.folder / "live.json", receive,
                          cancel_check=attempt.cancelled)
    attempt.check_cancel()
    if rc:
        raise ProjectError(last_error.get("code", "ASR_FAILED"), last_error.get("reason", "The ASR worker stopped."),
                           "Check the selected ASR runtime and see the backend log.")
    if not segments:
        raise ProjectError("ASR_NO_TRANSCRIPT", "Recording ended without a transcript.",
                           "Check the microphone level and selected language, then speak a short phrase.")


def start(body):
    from . import prepare_api

    global _active
    asr_engines.compatible(body.engine, "single", body.language, installed=True)
    source = Path(body.source.strip().strip('"'))
    if body.mode == "file" and not source.is_file():
        raise ProjectError("STUDIO_MEDIA_MISSING", "Choose an existing audio or video file.")
    free = nvidia_smi_free_mb()
    if free is not None and free < 2500:
        raise ProjectError("GPU_INSUFFICIENT", f"ASR needs about 2500 MiB free (available: {free} MiB).")
    with _lock:
        if _active:
            raise ProjectError("STUDIO_BUSY", "Wait for the current transcription to finish.")
        session = studio_store.create("transcription", source.name if body.mode == "file" else "Live Voice Typing",
                                      settings={"engine": body.engine, "language": body.language, "mode": body.mode})
        parent = studio_store.session("transcription", session["id"])
        attempt = studio_store.Attempt(parent, session, tool=f"studio.transcription.{body.mode}")
        chunks = attempt.folder / "chunks"
        if body.mode == "live":
            chunks.mkdir()
        _active = attempt

        def run():
            global _active
            try:
                if body.mode == "file":
                    _file(attempt, body, source)
                else:
                    _live(attempt, body)
                attempt.update("Transcription complete", status="done")
            except Exception as error:
                cancelled = isinstance(error, ProjectError) and error.code == "CANCELLED"
                reason = error.reason if isinstance(error, ProjectError) else str(error)
                help_text = error.next_action if isinstance(error, ProjectError) else "See the backend log and retry."
                attempt.update("Stopped" if cancelled else reason, next_action=None if cancelled else help_text,
                               status="cancelled" if cancelled else "failed")
                raise
            finally:
                with _lock:
                    _active = None
            return {"session_id": session["id"], "attempt": attempt.folder.name}

        try:
            prepare_api.run_workspace_job(SLUG, f"studio.transcription.{body.mode}", run)
        except Exception:
            _active = None
            attempt.update("Job did not start", status="failed")
            raise
    return {"session_id": session["id"], "attempt": attempt.folder.name,
            "chunks_path": str(chunks) if body.mode == "live" else None}


def register(app):
    @app.get("/api/transcription-studio/engines")
    def engines():
        return {"engines": [
            {**engine, "label": "SenseVoice", "word_alignment": False, "timestamp_granularity": "segment",
             "note": "WhisperX is an alignment stage in Prepare. Standalone SenseVoice returns segment timings."}
            if engine["id"] == "sensevoice" else
            {**engine, "note": "Auto Detect uses the audio. An explicit language gives MOSS a transcription hint."}
            for engine in asr_engines.engines()
        ]}

    @app.post("/api/transcription-studio/start")
    def start_job(body: Start):
        return start(body)

    @app.get("/api/transcription-studio/{session_id}/{attempt}")
    def status(session_id: str, attempt: str):
        if not studio_store.UUID.fullmatch(attempt):
            raise FileNotFoundError("Transcription attempt not found.")
        folder = studio_store.session("transcription", session_id) / "runs" / attempt
        if not (folder / "job.json").is_file():
            raise FileNotFoundError("Transcription attempt not found.")
        return {"job": studio_store.snapshot(folder / "job.json"),
                "result": read_json(folder / "result.json", {})}

    @app.post("/api/transcription-studio/cancel")
    def cancel():
        return request("cancel")
