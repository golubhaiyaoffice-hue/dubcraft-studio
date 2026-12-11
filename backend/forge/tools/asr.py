"""asr.* — transcription via an external worker process (VoxCPM venv has CUDA funasr).

SenseVoice path: VAD + SenseVoice in the VoxCPM venv, then forced word-level
alignment via WhisperX in the system Python interpreter (has whisperx + cached
zh Wav2Vec2 model). MOSS path: subprocess runner, segments carry speakers.

Both engines end as the canonical transcript contract (schema 1.1):
  {schema_version, engine, source, granularity, timestamps{aligned,method},
   language, full_text, segments[{id,start,end,text,speaker_id,words?}]}
"""
from __future__ import annotations
import hashlib
import json
import math
import sys
import time
from pathlib import Path

from ..atomicio import atomic_write_json
from ..manifest import record, iso_now
from ..models import paths_cfg, nvidia_smi_free_mb
from ..project import require_project, ProjectError, load_project, set_stage, push_error, gpu_lock, mutate_state, load_state, save_state
from ..worker import spawn
from . import media, common
from .smart_chunk import CANONICAL_SCHEMA, canonical_from_raw, validate_canonical

CANONICAL_SCHEMA_MARKER = CANONICAL_SCHEMA

def _asr_quality(raw):
    """Measure recognized-text yield before alignment is allowed to mark ASR healthy."""
    segments = raw.get("segments") or []
    speech_span = 0.0
    recognized_span = 0.0
    punct_only = 0
    alnum_chars = 0
    for row in segments:
        try:
            duration = max(0.0, float(row["end"]) - float(row["start"]))
        except (KeyError, TypeError, ValueError):
            duration = 0.0
        text = str(row.get("text") or "")
        chars = sum(char.isalnum() for char in text)
        speech_span += duration
        alnum_chars += chars
        if chars:
            recognized_span += duration
        else:
            punct_only += 1
    chars_per_second = alnum_chars / speech_span if speech_span else 0.0
    recognized_span_ratio = recognized_span / speech_span if speech_span else 0.0
    return {"speech_span_s": round(speech_span, 3),
            "recognized_span_s": round(recognized_span, 3),
            "recognized_span_ratio": round(recognized_span_ratio, 4),
            "alnum_chars": alnum_chars,
            "chars_per_speech_second": round(chars_per_second, 4),
            "segments": len(segments),
            "punct_only_segments": punct_only}

def _require_asr_quality(raw, *, source=""):
    report = _asr_quality(raw)
    # Chinese narration normally yields far more than 0.5 alphanumeric/CJK
    # characters per second. The threshold is intentionally conservative so
    # normal quiet speech is not blocked, but empty SenseVoice output is.
    degenerate = report["speech_span_s"] >= 30 and report["chars_per_speech_second"] < 0.5
    if degenerate:
        raise ProjectError(
            "ASR_DEGENERATE_OUTPUT",
            f"ASR output has too little recognized speech for {source or 'this audio'}: "
            f"{report['alnum_chars']} recognized characters across "
            f"{report['speech_span_s']:.1f}s of VAD/ASR spans; "
            f"{report['punct_only_segments']} punctuation-only chunks.",
            "Keep this evidence, choose the Original audio source or rerun with MOSS in a new project; do not build final dialogue from it.",
            retryable=True,
        )
    return report


def _align_sensevoice(slug: str, d: Path, audio: Path, transcript: Path) -> dict | None:
    """Run WhisperX forced alignment with the system Python interpreter.

    Returns the canonical aligned transcript dict, or None if alignment is
    unavailable. Never mutates the input transcript in place.
    """
    cfg = paths_cfg()
    py = Path(cfg.get("whisperx_python") or sys.executable)
    if not py.is_file():
        return None
    aligned = transcript.with_suffix(".aligned.json")
    job = {
        "audio": str(audio),
        "segments": json.loads(transcript.read_text(encoding="utf-8")).get("segments") or [],
        "language": "zh",
        "out": str(aligned),
    }
    if not job["segments"]:
        return None
    job_path = d / "work" / "jobs" / "align.json"
    job_path.parent.mkdir(parents=True, exist_ok=True)
    job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    runner = Path(__file__).resolve().parents[1] / "worker" / "whisperx_align.py"
    proc = common.run_watched([str(py), str(runner), "--job", str(job_path)], slug=slug,
                              cleanup=(aligned,), label="WhisperX alignment", timeout=6 * 3600, guard_worker=True)
    log = d / "work" / "asr" / "align.log"
    log.write_text(proc["stdout"] + "\n----- STDERR -----\n" + proc["stderr"],
                   encoding="utf-8", errors="replace")
    if proc["returncode"] != 0 or not aligned.is_file():
        return None
    try:
        return json.loads(aligned.read_text(encoding="utf-8"))
    except Exception:
        return None


def _cancel_check(slug, activity=None):
    """Cooperative cancellation for ASR.

    Two sources: a Studio attempt's own control file (``activity``), or the job
    control channel the API writes when a user cancels. The job channel is what
    makes "cancel" real for transcription; without it the button would only
    change a label (audit B-04).
    """
    if activity is not None:
        return activity.cancelled

    from .. import job_control

    def check():
        try:
            return job_control.control(slug) == "cancel"
        except Exception:
            return False

    return check


def _check_cancelled(slug, activity=None):
    if activity is not None:
        activity.check_cancel()
        return
    if _cancel_check(slug)():
        raise ProjectError("CANCELLED",
                           "Transcription was cancelled before this step started. Earlier results are kept.",
                           "Run the stage again when ready; completed work is reused.",
                           retryable=True)


def transcribe(slug: str, engine: str | None = None, force: bool = False, align: bool = True) -> dict:
    d = require_project(slug)
    proj = load_project(slug)
    cfg = paths_cfg()
    from .asr_engines import DEFAULTS, compatible, source_language
    mode = proj.get("dubbing_workflow") or proj.get("speaker_mode") or "single"
    engine = engine or proj.get("asr_engine") or DEFAULTS.get(mode, "sensevoice")
    language = source_language(proj)
    compatible(engine, mode, language, installed=True)
    vocals = d / "work" / "separation" / "vocals.wav"
    source = proj.get("asr_audio_source", "auto")
    has_vocals = vocals.is_file() and vocals.stat().st_size > 44
    if source == "vocals" and not has_vocals:
        raise ProjectError("VOCALS_MISSING", "Separated vocals are unavailable. Select Original audio or generate vocals.")
    use_vocals = source == "vocals" or (source == "auto" and has_vocals)
    audio = vocals if use_vocals else d / "work/audio/source_16k.wav"
    if not audio.is_file():
        media.extract_audio(slug)
    out = d / "work/asr/transcript.json"
    selection = {"engine": engine, "language": language, "audio_source": "vocals" if use_vocals else "original",
                 "audio_path": str(audio), "source_video_sha256": proj.get("source", {}).get("sha256"), "align": align,
                 "processing": proj.get("asr_processing", "full"),
                 "window_seconds": proj.get("asr_window_seconds", 300),
                 "search_seconds": proj.get("asr_search_seconds", 120),
                 "audio_size": audio.stat().st_size, "audio_mtime": audio.stat().st_mtime_ns}
    metadata = d / "work/asr/input.json"
    previous = json.loads(metadata.read_text(encoding="utf-8")) if metadata.is_file() else None
    if out.is_file() and not force and previous == selection:
        return {"transcript": str(out), "cached": True, "input": previous}
    if any((d / rel).is_file() for rel in ("work/segments/scene_001.json", "work/speakers/review/scene_001.json")):
        raise ProjectError("ASR_REVIEW_EXISTS", "Use a new project to change the input for an existing review.")
    # Runners write to a candidate path so a failed run leaves the previous transcript usable.
    canonical_path = out
    out = out.with_name("engine-output.json")
    if out.exists():
        out = out.with_name(f"engine-output-{time.time_ns()}.json")

    def publish_transcript():
        atomic_write_json(canonical_path, json.loads(out.read_text(encoding="utf-8")))
        atomic_write_json(metadata, selection)

    if proj.get("asr_processing", "full") == "windows":
        return _windowed(slug, d, proj, cfg, engine, align, audio, canonical_path, selection, metadata)
    return _transcribe_audio(slug, d, proj, cfg, engine, align, audio, out, canonical_path, publish_transcript)


def _transcribe_audio(slug, d, proj, cfg, engine, align, audio, out, canonical_path, publish_transcript, *, activity=None, report_stage=True):
    detected_language = None
    def stage(stage_name, status, **details):
        if activity:
            activity.update(details.get("label", stage_name), details.get("done"), details.get("total"))
        elif report_stage:
            set_stage(slug, stage_name, status, **details)

    def error(code, message):
        if not activity:
            push_error(slug, code, message)

    def publication(kind, inputs):
        document = json.loads(out.read_text(encoding="utf-8"))
        document.update(requested_language=language, detected_language=detected_language)
        atomic_write_json(out, document)
        publish_transcript()
        record(d, kind, canonical_path, inputs=inputs)

    from .asr_engines import source_language
    language = source_language(proj)
    _check_cancelled(slug, activity)
    free = nvidia_smi_free_mb()
    if activity and free is not None and free < 2500:
        raise ProjectError("GPU_INSUFFICIENT", f"ASR needs about 2500 MiB free (available: {free} MiB).")

    if engine == "sensevoice":
        from ..models import load_config
        _sv = (load_config().get("asr") or {}).get("sensevoice") or {}
        py = Path(cfg.get("voxcpm_python") or sys.executable)
        model = _sv.get("model")
        vad = _sv.get("vad_model")
        if not model or not vad:
            raise ProjectError("ASR_RUNTIME_MISSING", "Configure the installed SenseVoice and VAD models.")
        job = {"cmd": "transcribe", "audio": str(audio), "model": model,
               "vad_model": vad,
               "language": language,
               "use_itn": True, "device": "cuda", "out": str(out)}
    elif engine == "moss":
        from ..models import load_config
        _moss = (load_config().get("asr") or {}).get("moss") or {}
        py = Path(_moss.get("python") or sys.executable)
        runner = Path(__file__).resolve().parents[1] / "worker/moss_runner.py"
        model_dir = Path(_moss["model_dir"]) if _moss.get("model_dir") else None
        if not py.is_file() or not runner.is_file() or model_dir is None or not model_dir.is_dir():
            raise ProjectError("MOSS_RUNTIME_MISSING",
                               "The MOSS interpreter or installed model is unavailable.",
                               "Check configs/default.toml [asr.moss].", retryable=False)
        from .asr_engines import MOSS_LANGUAGES
        stage("transcribing", "running", label="Starting MOSS runtime…")
        cmd = [str(py), str(runner), "--input", str(audio), "--out", str(out),
               "--model-dir", str(model_dir), "--chunk-seconds", "300"]
        # Keep Prepare's existing prompt. In the standalone workspace, the
        # operator's explicit language is an optional model hint.
        if activity:
            cmd.extend(["--language", language, "--language-name", MOSS_LANGUAGES[language]])

        def model_status(line):
            if "[MOSS] Loading model" in line:
                stage("transcribing", "running", label="Loading MOSS…")
            elif "[MOSS] Model loaded" in line:
                stage("transcribing", "running", label="Transcribing with MOSS…")
            elif "[MOSS] Progress " in line:
                stage("transcribing", "running", label=line.split("[MOSS] Progress ", 1)[1].strip())
            elif match := re.search(r"\[MOSS\] Chunk (\d+)/(\d+):", line):
                done, total = map(int, match.groups())
                stage("transcribing", "running", label=f"MOSS chunks processed {done}/{total}", done=done, total=total)

        import re
        proc = common.run_watched(cmd, slug=None if activity else slug, cleanup=(out,), label="MOSS",
                                  timeout=6 * 3600, on_stderr=model_status, guard_worker=True,
                                  cancel_check=activity.cancelled if activity else None)
        rc = proc["returncode"]
        log = d / "work" / "asr" / "moss.log"
        log.write_text(proc["stdout"] + "\n----- STDERR -----\n" + proc["stderr"],
                       encoding="utf-8", errors="replace")
        if rc != 0 or not out.is_file():
            error("MOSS_FAILED", f"exit {rc}; see {log}")
            stage("asr_failed", "failed", label="Transcription failed")
            detail = next((line.strip() for line in reversed(proc["stderr"].splitlines()) if "Error:" in line), "")
            raise ProjectError("MOSS_FAILED",
                               f"MOSS runner failed (exit {rc}). {detail} See {log}",
                               "Inspect the log; check VRAM and model integrity.",
                               retryable=False)
        atomic_write_json(out.with_suffix(".raw.json"), json.loads(out.read_text(encoding="utf-8")))
        # normalize MOSS schema -> DubForge canonical transcript.json (schema 1.1)
        import json as _json
        data = _json.loads(out.read_text(encoding="utf-8"))
        raw_segments = []
        for i, s in enumerate(data.get("segments") or []):
            try:
                t0_, t1_ = float(s.get("start", 0)), float(s.get("end", 0))
            except (TypeError, ValueError):
                continue
            raw_segments.append({"id": i + 1, "start": round(t0_, 3), "end": round(t1_, 3),
                                 "text": str(s.get("text") or "").strip(),
                                 "speaker": s.get("speaker")})
        canonical = canonical_from_raw("moss", {
            "segments": raw_segments,
            "language": language if language != "auto" else None,
            "align_method": "moss-nll",
            "provenance": {"tool": "moss_runner", "runner": str(runner)},
        }, source=str(audio))
        if activity and language == "auto":
            # MOSS does not report a detected code. Avoid the legacy normalizer's Chinese fallback.
            canonical["language"] = None
        canonical["timestamps"] = {"aligned": False, "method": "moss-nll"}
        canonical["granularity"] = "segment"
        out.write_text(_json.dumps(canonical, ensure_ascii=False, indent=2), encoding="utf-8")
        publication("asr.transcribe", [audio])
        stage("transcribed", "idle", total=len(canonical["segments"]),
                  done=len(canonical["segments"]),
                  label=f"MOSS: {len(canonical['segments'])} segments")
        return {"transcript": str(canonical_path), "engine": "moss",
                "segments": len(canonical["segments"]),
                "speakers": canonical["speakers"], "cached": False}
    else:
        raise ProjectError("ASR_UNKNOWN", f"unknown ASR engine: {engine!r}",
                           "Use sensevoice (default) or moss.")

    if not py.is_file():
        raise ProjectError("ASR_VENV_MISSING", f"ASR interpreter not found: {py}",
                           "Check configs/default.toml [paths].voxcpm_python.")
    st = load_state(slug) if not activity else {}
    st_job = {"id": f"asr-{int(time.time())}", "tool": f"asr.transcribe:{engine}",
              "pid": None, "started_at": iso_now(), "heartbeat_at": iso_now(), "lease_expires": None}
    st["job"] = st_job
    if not activity: save_state(slug, st)
    stage("transcribing", "running", label=f"Transcribing with {engine}…")

    result: dict = {}
    def on_event(ev: dict) -> None:
        nonlocal result
        et = ev.get("event")
        if et == "worker_started" and activity:
            activity.worker(ev.get("worker_pid"))
        if et == "progress":
            stage("transcribing", "running",
                      done=ev.get("done", 0), total=ev.get("total", 1),
                      label=ev.get("label", "Transcribing…"))
        elif et == "result":
            result = ev
        elif et in ("error", "refusal"):
            result = ev
    from contextlib import nullcontext
    with (nullcontext() if activity else gpu_lock(slug, f"asr:{engine}")):
        rc = spawn.run_worker(str(py), "forge.worker.gpu_worker", job,
                              d / "work" / "jobs" / "asr.json", on_event,
                              timeout_s=4 * 3600, cancel_check=_cancel_check(slug, activity))
    _check_cancelled(slug, activity)
    if result.get("event") in ("refusal", "error") or rc not in (0, None):
        stderr_tail = result.get("stderr_tail") or []
        tail = " | ".join(str(x) for x in stderr_tail[-6:])
        msg = result.get("reason", f"worker exit {rc}")
        if tail:
            msg = f"{msg} :: {tail}"
        error(result.get("code", "ASR_FAILED"), msg)
        stage("asr_failed", "failed", label="Transcription failed")
        raise ProjectError(result.get("code", "ASR_FAILED"), msg,
                           result.get("next_action", "See logs/; retry with --force."),
                           retryable=bool(result.get("retryable", False)))
    raw_output = json.loads(out.read_text(encoding="utf-8"))
    detected_language = raw_output.get("detected_language")
    _require_asr_quality(raw_output, source=audio.name)
    atomic_write_json(out.with_suffix(".raw.json"), raw_output)
    # This installation's forced-alignment worker uses the Chinese model.
    if align and raw_output.get("language") == "zh":
        stage("transcribing", "running", done=0, total=0, label="Aligning timestamps with WhisperX…")
        aligned = _align_sensevoice(slug, d, audio, out)
        if aligned is not None:
            canonical = canonical_from_raw("sensevoice", {
                "segments": aligned.get("segments") or [],
                "language": aligned.get("language") or "zh",
                "align_method": "whisperx-wav2vec2-zh",
                "provenance": {"tool": "sensevoice+whisperx_align",
                               "word_count": aligned.get("word_count"),
                               "align_seconds": aligned.get("align_seconds")},
            }, source=str(audio))
            canonical["timestamps"] = {"aligned": True, "method": "whisperx-wav2vec2-zh"}
            canonical["granularity"] = "word"
            out.write_text(json.dumps(canonical, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            publication("asr.align", [out.with_suffix(".aligned.json")])
            validation = validate_canonical(canonical)
            stage("transcribed", "idle",
                      total=len(canonical["segments"]),
                      done=len(canonical["segments"]),
                      label=f"SenseVoice+align: {len(canonical['segments'])} segments\n")
            return {"transcript": str(canonical_path), "engine": engine,
                    "segments": len(canonical["segments"]),
                    "words": aligned.get("word_count"),
                    "aligned": True, "cached": False,
                    "problems": validation["problems"]}
        # alignment unavailable — normalize existing segment-level transcript
        raw = json.loads(out.read_text(encoding="utf-8"))
        if raw.get("schema_version") != CANONICAL_SCHEMA_MARKER:
            segs = raw.get("segments") or []
            norm = []
            for i, s in enumerate(segs):
                try:
                    t0_, t1_ = float(s.get("start", 0)), float(s.get("end", 0))
                except (TypeError, ValueError):
                    continue
                norm.append({"id": i + 1, "start": round(t0_, 3), "end": round(t1_, 3),
                             "text": str(s.get("text") or "").strip(),
                             "speaker": None})
            canonical = canonical_from_raw("sensevoice", {
                "segments": norm, "language": raw.get("language") or language,
                "align_method": "sensevoice-vad-only",
            }, source=str(audio))
            canonical["timestamps"] = {"aligned": False, "method": "sensevoice-vad-only"}
            canonical["granularity"] = "segment"
            out.write_text(json.dumps(canonical, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    else:
        raw = json.loads(out.read_text(encoding="utf-8"))
        if raw.get("schema_version") != CANONICAL_SCHEMA_MARKER:
            segs = raw.get("segments") or []
            norm = []
            for i, s in enumerate(segs):
                try:
                    t0_, t1_ = float(s.get("start", 0)), float(s.get("end", 0))
                except (TypeError, ValueError):
                    continue
                norm.append({"id": i + 1, "start": round(t0_, 3), "end": round(t1_, 3),
                             "text": str(s.get("text") or "").strip(),
                             "speaker": None})
            canonical = canonical_from_raw("sensevoice", {
                "segments": norm, "language": raw.get("language") or language,
                "align_method": "sensevoice-vad-only",
            }, source=str(audio))
            canonical["timestamps"] = {"aligned": False, "method": "sensevoice-vad-only"}
            canonical["granularity"] = "segment"
            out.write_text(json.dumps(canonical, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    publication("asr.transcribe", [audio])
    stage("transcribed", "idle", label="Transcription done")
    return {"transcript": str(canonical_path), "engine": engine,
            "segments": result.get("segments"), "elapsed_s": result.get("elapsed_s"),
            "cached": False}

def pause_boundaries(duration, target, search, silences):
    """Return absolute cuts and evidence. Avoid tiny trailing processing windows."""
    cursor = 0.0
    plan = []
    while duration - cursor > target * 1.25:
        ideal = cursor + target
        low = max(cursor + target * .55, ideal - search)
        high = min(duration - target * .25, ideal + search)
        candidates = [((max(a, low) + min(b, high)) / 2)
                      for a, b in silences if min(b, high) - max(a, low) >= .32]
        cut = min(candidates, key=lambda t: abs(t - ideal)) if candidates else ideal
        cut = round(cut, 3)
        plan.append({"start": cursor, "end": cut, "boundary": "speech_gap" if candidates else "nominal_fallback"})
        cursor = cut
    plan.append({"start": cursor, "end": duration, "boundary": "source_end"})
    return plan


def _absolute_window(doc, window, index):
    start, end = window["read_start"], window["read_end"]
    for row in doc["segments"]:
        a = max(start, start + float(row["start"]))
        b = min(end, start + float(row["end"]))
        if b <= a:
            continue
        unit = {**row, "start": round(a, 6), "end": round(b, 6),
                "window_index": index, "window_unit_id": row.get("id"),
                "window_owned": window["start"] <= (a + b) / 2 < window["end"]}
        if row.get("speaker_id"):
            unit["speaker_id"] = f"W{index:04d}:{row['speaker_id']}"
        unit["words"] = [
            {**word, "start": round(start + word["start"], 6), "end": round(start + word["end"], 6)}
            for word in row.get("words") or []
            if word.get("start") is not None and word.get("end") is not None
            and a <= start + word["start"] < start + word["end"] <= b
        ]
        yield unit


def reconcile_windows(rows):
    """Collapse clearly repeated seam evidence. Keep ambiguous speech for review."""
    accepted = []
    for row in sorted(rows, key=lambda r: (r["start"], r["end"], r["window_index"])):
        text = "".join(c.casefold() for c in row["text"] if c.isalnum())
        duplicate = None
        for prior in reversed(accepted):
            if prior["end"] <= row["start"] or abs(prior["window_index"] - row["window_index"]) != 1:
                continue
            other = "".join(c.casefold() for c in prior["text"] if c.isalnum())
            overlap = min(prior["end"], row["end"]) - max(prior["start"], row["start"])
            shorter = min(prior["end"] - prior["start"], row["end"] - row["start"])
            same = text and (text == other or min(len(text), len(other)) >= 4
                             and (text in other or other in text))
            if same and overlap >= shorter * .6:
                duplicate = prior
                break
            if overlap > .05:
                prior["window_boundary_review"] = row["window_boundary_review"] = True
        if duplicate is None:
            accepted.append(row)
        else:
            # A complete turn wins over a clipped duplicate. On ties prefer its owning core window.
            score = lambda value: (sum(c.isalnum() for c in value["text"]), value["window_owned"],
                                   value["end"] - value["start"])
            if score(row) > score(duplicate):
                accepted[accepted.index(duplicate)] = row
    return [{**row, "id": i} for i, row in enumerate(
        sorted(accepted, key=lambda r: (r["start"], r["end"])), 1)]


def _windowed(slug, d, proj, cfg, engine, align, audio, canonical_path, selection, metadata, *, activity=None):
    import re
    import subprocess
    from ..paths import ffmpeg_bin

    activity_source = audio
    duration = common.audio_duration_s(audio)
    if not duration or not math.isfinite(duration):
        raise ProjectError("ASR_AUDIO_INVALID", "Cannot measure transcription audio.")
    media_duration = (proj.get("source") or {}).get("duration_s")
    if media_duration:
        duration = min(duration, media_duration)
    detection = subprocess.run([
        ffmpeg_bin(), "-nostdin", "-hide_banner", "-i", str(activity_source), "-vn",
        "-af", "silencedetect=noise=-38dB:d=0.32", "-f", "null", "-",
    ], capture_output=True, text=True, check=True, timeout=1800)
    starts = re.findall(r"silence_start: ([0-9.]+)", detection.stderr)
    ends = re.findall(r"silence_end: ([0-9.]+)", detection.stderr)
    plan = pause_boundaries(duration, int(selection["window_seconds"]), int(selection["search_seconds"]),
                            [(float(a), float(b)) for a, b in zip(starts, ends)])
    for index, window in enumerate(plan):
        window["read_start"] = max(0, window["start"] - (2 if index and
            plan[index - 1]["boundary"] == "nominal_fallback" else 0))
        window["read_end"] = min(duration, window["end"] + (2 if window["boundary"] == "nominal_fallback" else 0))
    key = hashlib.sha256(json.dumps([2, selection, plan], sort_keys=True).encode()).hexdigest()
    folder = d / "work/asr/windows" / key
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_json(folder / "plan.json", {"activity_source": str(activity_source), "windows": plan, "fingerprint": key})
    units = []
    documents = []
    for index, window in enumerate(plan, 1):
        _check_cancelled(slug, activity)
        if activity:
            activity.update(f"Transcribing window {index} of {len(plan)}", index - 1, len(plan))
        else:
            set_stage(slug, "transcribing", "running", label=f"Transcribing window {index} of {len(plan)}",
                      done=index - 1, total=len(plan))
        start, end = window["read_start"], window["read_end"]
        wav = folder / f"{index:04d}.wav"
        checkpoint = folder / f"{index:04d}.checkpoint.json"
        doc = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.is_file() else None
        if doc is None:
            candidate = folder / f"{index:04d}-{time.time_ns()}.json"
            subprocess.run([
                ffmpeg_bin(), "-nostdin", "-y", "-v", "error", "-ss", str(start), "-i", str(audio),
                "-t", str(end - start), "-vn", "-ar", "16000", "-ac", "1", str(wav),
            ], check=True, timeout=180)
            _transcribe_audio(slug, d, proj, cfg, engine, align, wav, candidate, candidate, lambda: None,
                              activity=activity, report_stage=False)
            doc = json.loads(candidate.read_text(encoding="utf-8"))
            if doc.get("schema_version") != CANONICAL_SCHEMA or not isinstance(doc.get("segments"), list):
                raise ProjectError("ASR_WINDOW_INVALID", f"Invalid transcription checkpoint in window {index}.")
            atomic_write_json(checkpoint, doc)
        documents.append(doc)
        units.extend(_absolute_window(doc, window, index))
    units = reconcile_windows(units)
    canonical = {**documents[0], "source": str(audio), "segments": units,
                 "full_text": "".join(row["text"] for row in units),
                 "speakers": sorted({row["speaker_id"] for row in units if row.get("speaker_id")}),
                 "window_plan": str(folder / "plan.json")}
    detected = {doc.get("detected_language") for doc in documents}
    canonical["detected_language"] = detected.pop() if len(detected) == 1 else None
    canonical["requested_language"] = selection["language"]
    if selection["language"] == "auto" and engine != "moss":
        canonical["language"] = canonical["detected_language"] or "auto"
    if not all((doc.get("timestamps") or {}).get("aligned") for doc in documents):
        canonical["timestamps"] = {"aligned": False, "method": "per-window"}
        canonical["granularity"] = "segment"
    check = validate_canonical(canonical, allow_overlap=bool(proj.get("dubbing_workflow")))
    if not check["ok"]:
        raise ProjectError("ASR_WINDOWS_INVALID", str(check["problems"][:6]))
    atomic_write_json(canonical_path, canonical)
    atomic_write_json(metadata, selection)
    record(d, "asr.transcribe_windows", canonical_path, inputs=[audio])
    if activity:
        activity.update(f"{len(units)} segments", len(plan), len(plan))
    else:
        set_stage(slug, "transcribed", "idle", total=len(plan), done=len(plan),
                  label=f"{len(units)} units from {len(plan)} windows")
    return {"transcript": str(canonical_path), "windows": len(plan), "segments": len(units)}


def validate(slug: str) -> dict:
    """Deterministic transcript validation; refuses to call broken output 'success'."""
    d = require_project(slug)
    p = d / "work" / "asr" / "transcript.json"
    if not p.is_file():
        raise ProjectError("ASR_MISSING", "transcript.json not found", "Run `forge asr transcribe`.")
    data = json.loads(p.read_text(encoding="utf-8"))
    res = validate_canonical(data, allow_overlap=bool(load_project(slug).get("dubbing_workflow")))
    segs = data.get("segments") or []
    res["segments"] = len(segs)
    res["duration_s"] = round(segs[-1]["end"] - segs[0]["start"], 2) if segs else 0.0
    import re
    total_text = "".join((s.get("text") or "") for s in segs)
    res["cjk_chars"] = len(re.findall(r"[\u4e00-\u9fff]", total_text))
    res["granularity"] = data.get("granularity")
    res["aligned"] = (data.get("timestamps") or {}).get("aligned")
    (d / "work" / "asr" / "validation.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res
