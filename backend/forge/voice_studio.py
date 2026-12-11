"""Standalone Voice Studio: real TTS takes with no dubbing project.

This is deliberately *not* a second TTS implementation. Every take goes through
``tts_engines.generate_batch`` (the same adapters the dubbing pipeline uses) with
``slug=None`` and a synthetic project document, so:

* the selected engine performs the real inference,
* the same model registry, runtimes, VRAM rules and error codes apply,
* reference audio is resolved through ``tts_config.resolve_voice`` and the same
  Voice Library profiles the Casting workspace uses,
* jobs are registered in the existing ``_jobs`` registry (``prepare_api``),
  appear in ``/api/jobs`` and are cancelled through the same control file.

Nothing here writes into a dubbing project. Takes live under
``<data>/voice-studio/`` and are never mixed with project artifacts.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
import time
import uuid
import wave
from pathlib import Path

from .atomicio import atomic_write_json, read_json
from .hashing import sha256_file
from .manifest import iso_now
from .paths import load_config, projects_root
from .project import ProjectError
from .tools import tts_engines, tts_config, voice_library

# Reserved slug: the existing job registry keys every job by slug, so Voice
# Studio jobs are visible in GET /api/jobs without a project existing.
SLUG = "voice-studio"

# Engines this build actually exercised end-to-end in Voice Studio. The UI shows
# this separately so "installed and registered" is never presented as "tested".
TESTED_ENGINES = ("voxcpm2",)

_LOCK = threading.RLock()
_publish = None
# Last real worker event, so the UI can show what the engine is doing without
# inventing a percentage. Replaced on every new take / transcription.
_progress: dict = {}


def configure(publish) -> None:
    """Receive the API's SSE publisher (registered once at startup)."""
    global _publish
    _publish = publish


def _emit(event: dict) -> None:
    kind = event.get("type")
    if kind in ("voice-studio.progress", "voice-studio.transcribe"):
        _progress.clear()
        _progress.update({key: value for key, value in event.items() if value is not None})
    elif kind in ("voice-studio.done", "voice-studio.failed"):
        _progress.clear()
    if _publish is None:
        return
    try:
        _publish({"slug": SLUG, **event})
    except Exception:
        # A browser that is not listening must not fail a generation.
        pass


# ---------------------------------------------------------------- workspace


def workspace() -> Path:
    return projects_root().parent / "voice-studio"


def _work() -> Path:
    return workspace() / "work"


def _takes() -> Path:
    return workspace() / "takes"


def _refs() -> Path:
    return _work() / "refs"


def _ensure() -> None:
    for folder in (workspace(), _work(), _takes(), _refs(), _work() / "transcripts"):
        folder.mkdir(parents=True, exist_ok=True)


def _control_path() -> Path:
    return _work() / "control.json"


def _requested(action: str) -> None:
    _ensure()
    atomic_write_json(_control_path(), {"action": action, "requested_at": iso_now()})


def _cancel_requested() -> bool:
    try:
        return (read_json(_control_path(), {}) or {}).get("action") == "cancel"
    except Exception:
        return False


def clear_control() -> None:
    _control_path().unlink(missing_ok=True)


def request(action: str) -> dict:
    if action != "cancel":
        raise ProjectError(
            "JOB_CONTROL_UNSUPPORTED",
            "Voice Studio generation can be cancelled, not paused.",
            "Cancel this take and generate again; completed takes are kept.",
        )
    _requested("cancel")
    return {
        "requested": "cancel",
        "note": "The running worker is stopped and its partial audio is removed. Earlier takes are untouched.",
    }


# ---------------------------------------------------------------- settings


def settings() -> dict:
    _ensure()
    saved = read_json(workspace() / "settings.json", {}) or {}
    export = Path(saved.get("export_dir") or (workspace() / "exports"))
    return {"export_dir": str(export), "workspace": str(workspace()),
            "library": str(voice_library.library_root())}


def save_settings(export_dir: str | None) -> dict:
    _ensure()
    if export_dir is not None:
        candidate = Path(export_dir)
        if not candidate.is_absolute():
            raise ProjectError("EXPORT_DIR_INVALID", "Choose an absolute export folder.")
        try:
            candidate.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ProjectError("EXPORT_DIR_INVALID", f"Cannot use that export folder: {exc}") from exc
        atomic_write_json(workspace() / "settings.json", {"export_dir": str(candidate)})
    return settings()


# ---------------------------------------------------------------- engines


def engines() -> dict:
    """Only engines whose runtime and model files are genuinely present.

    A low VRAM *estimate* never removes an engine: it is reported as a warning
    (``vram_ok``/``warning``) and the explicit load is still attempted.
    """
    rows = []
    for info in tts_engines.engine_info():
        if not info.get("available"):
            continue
        rows.append({**info, "tested": info["id"] in TESTED_ENGINES})
    unavailable = [
        {"id": eid, "reason": (tts_engines.availability(eid) or {}).get("reason")}
        for eid in tts_engines.ENGINES
        if eid not in {row["id"] for row in rows}
    ]
    return {"engines": rows, "unavailable": unavailable,
            "tested_engines": list(TESTED_ENGINES)}


# ---------------------------------------------------------------- takes


def _take_dir(take_id: str) -> Path:
    if not isinstance(take_id, str) or not take_id or any(
            char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in take_id):
        raise ProjectError("TAKE_ID_INVALID", "Invalid take identifier.")
    return _takes() / take_id


def _take_meta(take_id: str) -> dict:
    meta = read_json(_take_dir(take_id) / "take.json", None)
    if not meta:
        raise ProjectError("TAKE_MISSING", f"No Voice Studio take {take_id}.",
                           "Generate a take first.", http_status=404)
    return meta


def take_audio(take_id: str) -> Path:
    meta = _take_meta(take_id)
    path = _take_dir(take_id) / "take.wav"
    if meta.get("status") != "generated" or not path.is_file():
        raise ProjectError("TAKE_AUDIO_MISSING", "This take has no playable audio.",
                           "Generate the take again.", http_status=404)
    return path


def _summary(meta: dict, take_id: str) -> dict:
    # The UI only needs a preview: a 200,000 character take must not be resent
    # on every poll. The full text stays in take.json.
    text = meta.get("text") or ""
    return {
        **{key: value for key, value in meta.items() if key != "text"},
        "text": text[:280],
        "text_chars": len(text),
        "id": take_id,
        "audio_url": f"/api/voice-studio/takes/{take_id}/audio",
    }


def _takes_list() -> list[dict]:
    rows = []
    for folder in _takes().iterdir() if _takes().is_dir() else []:
        if not folder.is_dir():
            continue
        meta = read_json(folder / "take.json", {}) or {}
        if meta:
            rows.append(_summary(meta, folder.name))
    rows.sort(key=lambda row: row.get("created_at") or "", reverse=True)
    return rows


def state() -> dict:
    _ensure()
    return {**settings(), "takes": _takes_list(),
            "progress": dict(_progress),
            "control": read_json(_control_path(), {}) or {}}


# ---------------------------------------------------------------- references


def _wav_info(path: Path) -> dict:
    with wave.open(str(path), "rb") as audio:
        if audio.getnframes() <= 0 or audio.getframerate() <= 0:
            raise ValueError("The WAV has no audio frames")
        return {"duration_s": round(audio.getnframes() / audio.getframerate(), 4),
                "sample_rate": audio.getframerate(), "channels": audio.getnchannels()}


def _to_pcm(source: Path, target: Path) -> None:
    """Decode a WAV the ``wave`` module cannot read (e.g. IEEE float, tag 3)
    into a 16-bit PCM copy. Only the copy is written; ``source`` is read-only."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    try:
        done = subprocess.run(
            [ffmpeg, "-v", "error", "-y", "-i", str(source), "-vn",
             "-acodec", "pcm_s16le", str(target)],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProjectError("REFERENCE_INVALID",
                           f"This file is not readable audio: {exc}",
                           "Choose a valid WAV recording.") from exc
    if done.returncode != 0 or not target.is_file() or target.stat().st_size <= 44:
        lines = [line for line in (done.stderr or "").strip().splitlines() if line.strip()]
        raise ProjectError("REFERENCE_INVALID",
                           f"This file is not readable audio: {lines[-1] if lines else 'decode failed'}",
                           "Choose a valid WAV recording.")


def import_reference(source_path: str, name: str | None = None) -> dict:
    """Copy a chosen WAV into the workspace; the original is never modified.

    Python's ``wave`` only understands PCM, but float WAVs are ordinary,
    valid audio (the TTS adapters decode them fine), so a non-PCM file is
    decoded once into a PCM copy instead of being rejected.
    """
    _ensure()
    source = Path(source_path)
    if not source.is_file():
        raise ProjectError("REFERENCE_MISSING", f"Reference not found: {source}",
                           "Choose an existing WAV file.")
    if source.suffix.lower() != ".wav":
        raise ProjectError("REFERENCE_FORMAT_INVALID", "Only WAV references are supported.",
                           "Convert the recording to WAV and choose it again.")
    stored = source
    normalized = False
    temporary: Path | None = None
    try:
        info = _wav_info(source)
    except (wave.Error, OSError, EOFError, ValueError) as exc:
        temporary = _work() / f"ref-{uuid.uuid4().hex[:8]}.pcm.wav"
        try:
            _to_pcm(source, temporary)
            info = _wav_info(temporary)
        except (wave.Error, OSError, EOFError, ValueError, ProjectError) as decode:
            temporary.unlink(missing_ok=True)
            raise ProjectError("REFERENCE_INVALID",
                               f"This file is not a readable WAV: {exc}",
                               "Choose a valid PCM or float WAV recording.") from decode
        stored = temporary
        normalized = True
    digest = sha256_file(stored)
    target = _refs() / f"{digest[:16]}.wav"
    if not target.is_file():
        temp = target.with_suffix(".partial")
        shutil.copyfile(stored, temp)
        os.replace(temp, target)
    if temporary is not None:
        temporary.unlink(missing_ok=True)
    return {
        "path": str(target),
        "name": (name or source.stem).strip() or source.stem,
        "source_name": source.name,
        "sha256": digest,
        "normalized": normalized,
        **info,
    }


def _studio_reference(path: str) -> Path:
    candidate = Path(path)
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ProjectError("REFERENCE_MISSING", f"Reference not found: {candidate}") from exc
    refs = _refs().resolve()
    if not resolved.is_relative_to(refs):
        raise ProjectError(
            "REFERENCE_PATH_INVALID",
            "Select the reference inside Voice Studio first.",
            "Choose the WAV again so it is copied into the workspace.")
    return resolved


def transcribe(path: str, language: str = "auto") -> dict:
    """Real SenseVoice transcription of a workspace reference clip.

    Uses the same standalone ``gpu_worker`` command the dubbing ASR path uses;
    no separate ASR implementation, model or cache is introduced.
    """
    from .models import nvidia_smi_free_mb, paths_cfg
    from .worker import spawn

    _ensure()
    audio = _studio_reference(path)
    cfg = load_config()
    sen = (cfg.get("asr") or {}).get("sensevoice") or {}
    model, vad = sen.get("model"), sen.get("vad_model")
    if not model or not vad:
        raise ProjectError("ASR_RUNTIME_MISSING",
                           "Configure the installed SenseVoice and VAD models.",
                           "Check [asr.sensevoice] in the configuration.")
    python = Path(paths_cfg().get("voxcpm_python") or "")
    if not python.is_file():
        raise ProjectError("ASR_RUNTIME_MISSING",
                           f"The ASR interpreter is missing ({python}).",
                           "Fix [paths].voxcpm_python or reinstall the runtime.")
    free = nvidia_smi_free_mb()
    if free is not None and free < 2500:
        raise ProjectError("GPU_INSUFFICIENT",
                           f"Transcription needs about 2500 MiB free (available: {free} MiB).",
                           "Free VRAM (close other GPU applications) and retry.")
    token = uuid.uuid4().hex[:12]
    out = _work() / "transcripts" / f"{token}.json"
    job = {"cmd": "transcribe", "audio": str(audio), "model": model,
           "vad_model": vad, "language": language or "auto", "use_itn": True,
           "device": "cuda", "out": str(out)}
    job_file = _work() / "transcripts" / f"{token}.job.json"
    seen: dict = {}
    started = time.time()

    def receive(event: dict) -> None:
        seen.update(event)
        _emit({"type": "voice-studio.transcribe", "event": event.get("event"),
               "label": event.get("label"), "done": event.get("done"),
               "total": event.get("total")})

    rc = spawn.run_worker(str(python), "forge.worker.gpu_worker", job, job_file, receive,
                          timeout_s=1800)
    result = read_json(out, None) or {}
    if rc != 0 or not result:
        code = seen.get("code") or "ASR_FAILED"
        reason = seen.get("reason") or f"Transcription worker exited {rc}."
        raise ProjectError(code, reason,
                           seen.get("next_action") or "Inspect the worker output and retry.",
                           retryable=bool(seen.get("retryable")))
    text = (result.get("full_text") or result.get("text") or "").strip()
    if not text:
        raise ProjectError("ASR_EMPTY",
                           "The transcription returned no text for this clip.",
                           "Check that the reference contains audible speech, or paste the transcript.")
    return {"text": text, "segments": result.get("segments") or [],
            "language": result.get("language") or language,
            "elapsed_s": round(time.time() - started, 2)}


# ---------------------------------------------------------------- generation


def _validate_engine(engine: str) -> dict:
    spec = tts_engines.get(engine)
    if spec is None:
        raise ProjectError("TTS_ENGINE_UNKNOWN", f"Unknown TTS engine: {engine}",
                           "Choose a model listed in Voice Studio.")
    availability = tts_engines.availability(engine)
    blocker = tts_engines.missing_reason(availability)
    if blocker:
        raise ProjectError("TTS_ENGINE_UNAVAILABLE", blocker,
                           "Fix the reported runtime/model path, or choose another engine.")
    return spec


def _voice_document(engine: str, spec: dict, voice: dict, params: dict) -> tuple[dict, dict]:
    """Return (synthetic project voice block, saved engine options)."""
    mode = (voice or {}).get("mode") or ("builtin" if spec.get("builtin_voices") else "clone")
    profile_id = (voice or {}).get("profile_id") or ""
    reference_path = (voice or {}).get("reference_path") or ""
    builtin = (voice or {}).get("builtin") or None

    document: dict = {}
    saved: dict = {"params": tts_config.validate_params(engine, params)}
    if mode == "builtin":
        if not spec.get("builtin_voices"):
            raise ProjectError("VOICE_MODE_UNSUPPORTED",
                               f"{spec['display']} has no built-in voices; select a reference recording.")
        roster = spec["builtin_voices"]
        chosen = builtin if builtin in roster else roster[0]
        saved.update({"voice_mode": "builtin", "builtin_voice": chosen})
        return document, saved
    if mode != "clone":
        raise ProjectError("VOICE_MODE_UNSUPPORTED", f"Unsupported voice mode: {mode}")

    if profile_id:
        binding = voice_library.binding(profile_id)
        document = {"ref_wav": binding["ref_wav"], "ref_text": binding["ref_text"],
                    "profile": binding["profile"], "profile_id": profile_id,
                    "ref_sha256": binding["ref_sha256"]}
        saved.update({"voice_mode": "clone", "reference_text": binding["ref_text"]})
        return document, saved

    if not reference_path:
        raise ProjectError("VOICE_REF_MISSING",
                           f"{spec['display']} cloning needs a reference recording.",
                           "Choose a reference WAV in Voice Cloning, or select a saved voice.")
    reference = _studio_reference(reference_path)
    text = str((voice or {}).get("reference_text") or "").strip()
    if not text:
        raise ProjectError("REFERENCE_TEXT_REQUIRED",
                           f"{spec['display']} cloning needs the reference transcript.",
                           "Type the words spoken in the reference, or use Auto Transcribe.")
    document = {"ref_wav": str(reference), "ref_text": text,
                "profile": reference.stem, "ref_sha256": sha256_file(reference)}
    saved.update({"voice_mode": "clone", "reference_text": text})
    return document, saved


def _new_take_id() -> str:
    return f"t-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


def _write_failure(take_dir: Path, meta: dict, code: str, reason: str) -> None:
    status = "cancelled" if code == "CANCELLED" else "failed"
    atomic_write_json(take_dir / "take.json", {
        **meta, "status": status, "error": {"code": code, "reason": reason},
        "finished_at": iso_now()})
    (take_dir / "take.wav").unlink(missing_ok=True)
    _emit({"type": "voice-studio.failed", "take_id": meta.get("take_id"),
           "code": code, "reason": reason, "engine": meta.get("engine")})


def _generate(take_id: str, take_dir: Path, meta: dict, engine: str, text: str,
              voice: dict, proj: dict, control: Path) -> dict:
    from .worker import spawn  # noqa: F401  (documented dependency of generate_batch)

    started = time.time()

    def on_event(event: dict) -> None:
        kind = event.get("event")
        if kind in ("progress", "line_done", "model_loaded", "worker_started",
                    "server_ready", "error", "refusal"):
            payload = {"type": "voice-studio.progress", "take_id": take_id,
                       "event": kind, "label": event.get("label"),
                       "done": event.get("done"), "total": event.get("total"),
                       "engine": engine}
            if kind in ("error", "refusal"):
                payload["code"] = event.get("code")
                payload["reason"] = event.get("reason")
            _emit(payload)

    out = take_dir / "take.wav"
    todo = [{
        "line_id": "take",
        "text": text,
        "out_path": str(out),
        "fingerprint": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }]
    # The retained VoxCPM2 worker is app-owned: a cancel stops it immediately
    # (real interruption, partial audio removed) instead of waiting for the
    # single long line to finish. Other engines are cancelled through the
    # control file / worker cancel hook.
    stop_watch = threading.Event()
    watcher = None
    if engine == "voxcpm2":
        from . import model_runtime

        def watch() -> None:
            while not stop_watch.wait(0.4):
                if _cancel_requested():
                    try:
                        model_runtime.abort()
                    except Exception:
                        pass
                    return

        watcher = threading.Thread(target=watch, name="voice-studio-cancel", daemon=True)
        watcher.start()
    try:
        try:
            result = tts_engines.generate_batch(
                None, take_dir, engine, todo, voice, proj, on_event,
                _cancel_requested, control_path=control)
        finally:
            stop_watch.set()
            if watcher is not None:
                watcher.join(timeout=5)
        rc = int((result or {}).get("rc") or 0)
        events = (result or {}).get("events") or {}
        event = events.get("take") or {}
        if rc == 4 or event.get("code") == "CANCELLED" or _cancel_requested():
            raise ProjectError("CANCELLED", "Generation cancelled.",
                               "The partial take was removed.", retryable=True)
        if not event:
            raise ProjectError("TTS_FAILED", "The engine produced no audio for this take.",
                               "Inspect the worker output and retry.")
        if not event.get("ok"):
            raise ProjectError(event.get("code") or "TTS_FAILED",
                               event.get("reason") or "The engine failed to generate audio.",
                               "Adjust the text, voice or engine settings and retry.",
                               retryable=True)
        if not out.is_file() or out.stat().st_size <= 44:
            raise ProjectError("TTS_OUTPUT_INVALID",
                               "The engine reported success but wrote no usable WAV.",
                               "Retry the take; report the engine log if it repeats.")
        with wave.open(str(out), "rb") as audio:
            frames, rate = audio.getnframes(), audio.getframerate()
        if frames <= 0 or rate <= 0:
            raise ProjectError("TTS_OUTPUT_INVALID", "The generated WAV contains no audio frames.")
        done = {
            **meta,
            "status": "generated",
            "duration_s": round(frames / rate, 4),
            "sample_rate": rate,
            "elapsed_s": round(time.time() - started, 2),
            "wav_sha256": sha256_file(out),
            "wav_bytes": out.stat().st_size,
            "finished_at": iso_now(),
            "engine_voice": (result or {}).get("engine_voice"),
            "applied_parameters": (result or {}).get("params"),
        }
        atomic_write_json(take_dir / "take.json", done)
        _emit({"type": "voice-studio.done", "take_id": take_id,
               "duration_s": done["duration_s"], "engine": engine})
        return {"take": _summary(done, take_id)}
    except ProjectError as exc:
        _write_failure(take_dir, meta, exc.code, exc.reason)
        raise
    except Exception as exc:  # never leave a running take behind
        _write_failure(take_dir, meta, "TTS_FAILED", str(exc)[:400])
        raise ProjectError("TTS_FAILED", f"Generation failed: {str(exc)[:400]}",
                           "Inspect the engine log and retry.", retryable=True) from exc


def generate(body: dict) -> dict:
    from . import prepare_api

    _ensure()
    engine = str(body.get("engine") or "")
    text = str(body.get("text") or "")
    if not text.strip():
        raise ProjectError("TTS_TEXT_EMPTY", "Enter the text to speak.",
                           "Type or paste the dialogue, then generate.")
    spec = _validate_engine(engine)
    voice = body.get("voice") or {}
    params = body.get("params") or {}
    document, options = _voice_document(engine, spec, voice, params)
    language = str(body.get("language") or "hi")
    proj = {
        "slug": None,
        "tts_engine": engine,
        "tts_options": {engine: options},
        "voice": document,
        "languages": {"target": language, "source": language},
        "settings": {"seed": int(params.get("seed") or 123)},
        "dubbing_workflow": "single",
    }
    # Resolve the reference exactly as the dubbing path does, so a missing file,
    # changed fingerprint or missing transcript is refused before any GPU work.
    try:
        tts_config.resolve_voice(engine, proj)
    except ProjectError:
        raise
    except Exception as exc:
        raise ProjectError("VOICE_REFERENCE_INVALID", str(exc)[:400]) from exc

    take_id = _new_take_id()
    take_dir = _take_dir(take_id)
    take_dir.mkdir(parents=True, exist_ok=False)
    meta = {
        "take_id": take_id,
        "engine": engine,
        "engine_display": spec.get("display"),
        "text": text,
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "language": language,
        "voice": {
            "mode": options.get("voice_mode"),
            "profile": document.get("profile"),
            "profile_id": document.get("profile_id"),
            "builtin": options.get("builtin_voice"),
            "reference_text": document.get("ref_text"),
        },
        "params": options.get("params") or {},
        "status": "running",
        "created_at": iso_now(),
        "engine_tested": engine in TESTED_ENGINES,
    }
    atomic_write_json(take_dir / "take.json", meta)
    clear_control()
    control = _control_path()
    job = prepare_api.run_workspace_job(
        SLUG, "tts.studio",
        lambda: _generate(take_id, take_dir, meta, engine, text, document, proj, control),
        meta={"take_id": take_id, "engine": engine},
    )
    _emit({"type": "voice-studio.started", "take_id": take_id, "engine": engine,
           "job_id": job})
    return {"job_id": job, "take_id": take_id, "take": _summary(meta, take_id)}


# ---------------------------------------------------------------- model lifecycle


def model_action(engine: str, action: str) -> dict:
    """Explicit Load/Unload for the engines that genuinely expose one.

    The load runs as a workspace job, so a slow first load reports its real
    progress instead of outliving an HTTP request timeout. Engines without a
    retained runtime keep saying so; nothing is faked for them.
    """
    from . import fish_runtime, model_runtime, prepare_api

    if action not in ("load", "unload"):
        raise ProjectError("MODEL_ACTION_INVALID", "Use load or unload.")
    if engine not in ("voxcpm2", "fish_drama3"):
        spec = tts_engines.get(engine)
        if spec is None:
            raise ProjectError("TTS_ENGINE_UNKNOWN", f"Unknown TTS engine: {engine}")
        raise ProjectError(
            "MODEL_LIFECYCLE_UNSUPPORTED",
            f"{spec['display']} has no retained runtime to load or unload.",
            "It starts with Generate and is released when the worker exits.")
    adapter = model_runtime if engine == "voxcpm2" else fish_runtime
    fn = adapter.load if action == "load" else adapter.unload
    job = prepare_api.run_workspace_job(SLUG, f"model.{action}", fn,
                                        meta={"engine": engine})
    return {"job_id": job, "engine": engine, "action": action}


# ---------------------------------------------------------------- export


def export(take_id: str, destination: str) -> dict:
    source = take_audio(take_id)
    if not destination:
        raise ProjectError("EXPORT_PATH_INVALID", "Choose where to save the WAV file.")
    target = Path(destination)
    if not target.is_absolute():
        raise ProjectError("EXPORT_PATH_INVALID", "Choose an absolute path for the WAV file.")
    if target.suffix.lower() != ".wav":
        target = target.with_suffix(".wav")
    if target.resolve() == source.resolve():
        raise ProjectError("EXPORT_PATH_INVALID", "Choose a location outside the take folder.")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".partial")
        shutil.copyfile(source, temp)
        os.replace(temp, target)
    except OSError as exc:
        raise ProjectError("EXPORT_FAILED", f"Could not write the WAV file: {exc}",
                           "Choose a writable folder and retry.") from exc
    return {"ok": True, "path": str(target), "bytes": target.stat().st_size}


# ---------------------------------------------------------------- library


def save_library(name: str, language: str, transcript: str, source_path: str) -> dict:
    _ensure()
    source = _studio_reference(source_path)
    digest = sha256_file(source)
    meta = voice_library.create_reference(
        name, language, source, transcript,
        {"sha256": digest, "source_sha256": digest, "name": source.name})
    _emit({"type": "voice.created", "profile_id": meta["profile_id"]})
    return {"ok": True, "profile": {
        **meta,
        "id": meta["profile_id"],
        "audio_url": f"/api/voice-library/{meta['profile_id']}/audio",
        "reference_revision": voice_library.reference_revision(meta),
    }}
