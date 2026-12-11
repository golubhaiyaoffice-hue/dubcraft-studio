"""tts.* — per-line generation through engine workers; take records with fingerprints."""

from __future__ import annotations
import json
import tempfile
import time
import uuid
from pathlib import Path

from ..atomicio import atomic_write_json, read_json
from ..hashing import sha256_bytes, sha256_file
from ..manifest import record, iso_now
from ..paths import package_root
from ..models import paths_cfg, nvidia_smi_free_mb, load_config
from ..project import (
    require_project,
    ProjectError,
    load_project,
    set_stage,
    push_error,
    gpu_lock,
    load_state,
    save_state,
)
from ..worker import spawn
from . import common


def _fingerprint(text: str, voice: dict | None, params: dict, recipe: dict | None = None) -> str:
    import hashlib

    from . import speech_recipe

    voice = voice or {}
    engine = str(params.get("engine") or params.get("provider") or "voxcpm2")
    parts = [
        text,
        str(voice.get("ref_sha256") or ""),
        str(voice.get("ref_text") or ""),
        str(params.get("cfg_value")),
        str(params.get("timesteps")),
        str(params.get("seed")),
        str(params.get("provider") or "voxcpm2"),
    ]
    if engine != "voxcpm2":
        # extended fingerprint for the new engines (they have no legacy takes to preserve)
        parts += [
            engine,
            str(params.get("builtin_voice") or ""),
            str(params.get("voice_mode") or ""),
            json.dumps(params, sort_keys=True),
        ]
    elif params.get("normalize", True) is not True or params.get("control_instr"):
        parts += [json.dumps(params, sort_keys=True)]
    recipe_hash = speech_recipe.fingerprint_hash(recipe)
    if recipe_hash:
        parts += ["recipe:" + recipe_hash]
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _take_path(d: Path, line_id: str) -> Path:
    return d / "takes" / f"{line_id}.json"


def _audio_path(d: Path, line_id: str) -> Path:
    return d / "takes" / "audio" / f"{line_id}.wav"


RETIRED = "takes/retired.json"


def active_take(take, retired):
    if not take:
        return False
    identity = take.get("generation_id") or [take.get("created_at"), take.get("wav_sha256")]
    return retired.get(take.get("line_id")) != identity


def take_is_current(root, lid, text):
    """True when the active take of `lid` already holds usable audio for `text`.

    A TTS engine, voice or generation setting only decides what the *next* take is made
    with. It never invalidates audio that already exists: only the dialogue's own text,
    its audio bytes, a missing file or an explicit regenerate/delete change this answer.
    """
    tp = _take_path(root, lid)
    ap = _audio_path(root, lid)
    take = read_json(tp, default=None) or {}
    if not active_take(take, read_json(root / RETIRED, default={}) or {}):
        return False
    if take.get("status") not in ("generated", "approved", "fitted", "placed") or not ap.is_file():
        return False
    if take.get("text_sha256") != sha256_bytes(text.encode("utf-8")):
        return False
    if not take.get("wav_sha256") or take.get("wav_sha256") != sha256_file(ap):
        return False
    from . import audio_qc

    flags = set(audio_qc.inspect(ap, expected_sample_rate=int(take.get("sample_rate") or 48000)).get("flags", []))
    return not flags & {"EMPTY", "UNREADABLE", "SILENT", "TOO_SHORT"}


def retire_takes(root, line_ids, batch, *, removed_slots=None):
    retired = read_json(root / RETIRED, default={}) or {}
    for lid in line_ids:
        take = read_json(_take_path(root, lid), default={})
        if active_take(take, retired):
            archive_current(root, lid, keep_fitted=True)
            retired[lid] = take.get("generation_id") or [take.get("created_at"), take.get("wav_sha256")]
    if removed_slots:
        slots = retired.setdefault("_removed_narration_slots", {})
        slots.update({lid: start for lid, start in removed_slots.items() if lid in retired})
    batch.write(root / RETIRED, retired)


def _annotation_execution(recipe, engine, apply):
    from . import speech_recipe
    skipped = speech_recipe.unsupported(engine, recipe)
    applied = {axis: bool((recipe or {}).get(axis)) and axis not in skipped for axis in ("emotion", "delivery", "pauses")}
    applied["pauses"] = bool((recipe or {}).get("pauses") or any(u.get("pre_silence_ms") for u in (recipe or {}).get("units", [])))
    return {"annotation_recipe_sha256": speech_recipe.fingerprint_hash(recipe),
            "annotation_apply": apply, "annotations_skipped": skipped, "annotations_applied": applied}


def _load_lines(d: Path, line_id: str | None, line_ids: list[str] | None = None) -> list[dict]:
    seg = json.loads(
        (d / "work" / "segments" / "scene_001.json").read_text(encoding="utf-8")
    )
    doc = json.loads(
        (d / "work" / "script" / "dubbed.json").read_text(encoding="utf-8")
    )
    dur = {l["line_id"]: l["duration"] for l in seg["lines"]}
    from . import speakers
    resolved={l["line_id"]:l for l in speakers.enriched(d.name)}
    narrator = load_project(d.name).get("dubbing_workflow") == "single"
    selected = set(line_ids) if line_ids is not None else None
    out = []
    for l in doc["lines"]:
        if line_id and l["line_id"] != line_id:
            continue
        if selected is not None and l["line_id"] not in selected:
            continue
        if resolved.get(l["line_id"],{}).get("text_redistribution_required"):
            raise ProjectError("SPEAKER_TEXT_REVIEW","Resolve split text in Speakers before generating audio.")
        if not l["target_text"].strip():
            continue
        identity = resolved.get(l["line_id"], {})
        if identity.get("speaker_mapping") == "human" and identity.get("speaker_resolution") == "unmapped":
            raise ProjectError(
                "SPEAKER_MAPPING_REQUIRED",
                f'{l["line_id"]} has no published speaker assignment. Review it in Speakers and validate the mapping.',
            )
        speaker = identity.get("speaker_ref")
        out.append(
            {
                "line_id": l["line_id"],
                "text": l["target_text"],
                "target_tagged_text": l.get("target_tagged_text") or l["target_text"],
                "duration": dur.get(l["line_id"], 0.0),
                "speaker_ref": speaker,
                "speaker_voice_key": (
                    None if narrator else f"human:{speaker}" if speaker and identity.get("speaker_mapping") == "human" else speaker
                ),
            }
        )
    return out


def _require_clone_text(engine: str, voice: dict | None) -> None:
    if voice and voice.get("ref_wav") and not (voice.get("ref_text") or "").strip():
        raise ProjectError(
            "REFERENCE_TEXT_REQUIRED",
            f"voice profile bound but has no reference transcript; {engine} cloning requires it",
            "Edit the profile's ref_text in `forge voices` / the voice library, then retry.",
        )


def generate(
    slug: str,
    line_id: str | None = None,
    force: bool = False,
    only_failed: bool = False,
    max_lines: int | None = None,
    line_ids: list[str] | None = None,
) -> dict:
    audio = require_project(slug) / "takes/audio"
    audio.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tts-", dir=audio) as scratch:
        return _generate(slug, line_id, force, only_failed, max_lines, line_ids, Path(scratch))


def _generate(slug, line_id, force, only_failed, max_lines, line_ids, scratch):
    d = require_project(slug)
    proj = load_project(slug)
    from . import voice_library, voice_assignments
    voice_library.require_idle()
    proj = voice_assignments.generation_project(slug, proj)
    if proj.get("dubbing_workflow") == "single":
        proj = {**proj, "speaker_voices": {}}
    engine = proj.get("tts_engine") or "voxcpm2"
    from . import tts_engines
    cloud = tts_engines.is_cloud(engine)
    cast_mode = (engine == "fish_drama3" or cloud) and proj.get("dubbing_workflow") == "multi" and bool(proj.get("voice_assignments"))
    provider_name = "voxcpm2" if engine == "voxcpm2" else engine
    if engine == "voxcpm2":
        model_tag = str(paths_cfg().get("voxcpm_model", package_root() / "models/VoxCPM2"))
    else:
        model_tag = engine
    voice = proj.get("voice")
    if cast_mode:
        # Saved references are resolved per line below; do not require a project-wide narrator voice.
        voice = {"profile": None, "ref_sha256": None, "ref_text": ""}
    if engine == "voxcpm2":
        if not voice:
            # A multi-speaker project with saved assignments cannot be flattened onto one
            # narrator voice: say that, instead of asking for a project reference.
            if proj.get("dubbing_workflow") == "multi" and proj.get("voice_assignments"):
                from . import voice_assignments as _va
                current = _va.view(slug)
                raise ProjectError(
                    "VOICE_ASSIGNMENTS_UNSUPPORTED",
                    current["capabilities"].get("reason")
                    or f"{engine} cannot consume a per-character cast.",
                    "Switch the engine to Drama 3 to generate per speaker, or use a single-narrator project.",
                )
            raise ProjectError(
                "VOICE_NOT_BOUND",
                "no voice profile bound to this project",
                "Run `forge voice use --name YT` first.",
            )
        _require_clone_text(engine, voice)
    else:
        spec = tts_engines.get(engine)
        if spec is None:
            raise ProjectError(
                "TTS_ENGINE_UNKNOWN",
                f"unknown TTS engine: {engine}",
                "Run `forge models list` or the /api/tts/engines endpoint.",
            )
        av = tts_engines.availability(engine)
        blocked = tts_engines.missing_reason(av)
        if blocked:
            raise ProjectError(
                "TTS_ENGINE_UNAVAILABLE",
                blocked,
                "Resolve the reported condition or choose another engine; "
                "DubForge will not silently fall back to another engine.",
            )
    lines = _load_lines(d, line_id, line_ids)
    if not lines:
        raise ProjectError(
            "NOTHING_TO_GENERATE",
            "no dubbed lines found (or the requested line is empty)",
            "Fill the script first (`forge script put`).",
        )

    from . import tts_engines, speech_recipe

    preset_only = tts_engines.uses_presets(engine, proj)
    scope = voice_assignments.preset_scope(slug, proj) if preset_only else None
    preset_map = voice_assignments.require_presets(proj, engine, scope, lines) if preset_only else {}
    expected_rate = (tts_engines.get(engine) or {}).get("sample_rate", 48000)
    annotation_apply = speech_recipe.get(proj)

    if cast_mode:
        resolved = {
            "mode": "clone",
            "builtin": None,
            "profile": None,
            "ref_wav": None,
            "ref_sha256": None,
            "ref_text": "",
        }
        effective_voice = {"ref_sha256": "", "ref_text": "", "profile": None}
    else:
        resolved = tts_engines.voice_for(engine, proj)
        effective_voice = {
            **(voice or {}),
            "ref_sha256": resolved.get("ref_sha256"),
            "ref_text": resolved.get("ref_text"),
        }
    if engine == "voxcpm2":
        params = {
            "provider": "voxcpm2",
            "engine": "voxcpm2",
            **tts_engines.params_for(engine, proj),
        }
    else:
        params = {**tts_engines.params_for(engine, proj), "engine": engine}
        if cast_mode:
            params["voice_mode"] = "clone"
            params["builtin_voice"] = None
        else:
            eff = tts_engines.voice_for(engine, proj)
            if eff.get("mode") == "clone" and voice:
                params["voice_mode"] = "clone"
                params["builtin_voice"] = None
            else:
                params["voice_mode"] = "builtin"
                params["builtin_voice"] = eff.get("builtin")
                effective_voice = {
                    "ref_sha256": "",
                    "ref_text": "",
                    "profile": None,
                    "builtin_voice": eff.get("builtin"),
                }
    if effective_voice is None:  # engines with built-in voices, no library profile
        effective_voice = {
            "ref_sha256": "",
            "ref_text": "",
            "builtin_voice": params.get("builtin_voice"),
        }
    if proj.get("speaker_voices") and engine == "voxcpm2":
        raise ProjectError(
            "SPEAKER_VOICES_UNSUPPORTED",
            "VoxCPM2 uses one cloned reference voice; per-speaker voices are Maya 2 only.",
            "Remove speaker_voices, or switch tts_engine to maya2.",
        )
    smap = (
        tts_engines.speaker_voice_map(engine, proj)
        if engine != "voxcpm2" and not cloud
        else {}
    )
    # decide what to (re)generate
    todo = []
    retired = read_json(d / RETIRED, default={}) or {}
    skipped = 0
    for ln in lines:
        tp = _take_path(d, ln["line_id"])
        ap = _audio_path(d, ln["line_id"])
        if cast_mode:
            binding = voice_assignments.line_binding(proj, ln)
            line_voice = None
            params_i = {
                **params,
                "voice_mode": "clone",
                "builtin_voice": None,
                "reference_sha256": binding["ref_sha256"],
                "reference_text_sha256": sha256_bytes(binding["ref_text"].encode("utf-8")),
            }
            voice_i = binding
            ln["voice_binding"] = binding
            ln["voice"] = binding.get("profile")
            ln["voice_profile_id"] = binding.get("profile_id")
        else:
            if preset_only:
                line_voice = preset_map[voice_assignments.preset_key(proj, scope, ln)]
            else:
                line_voice = smap.get(ln.get("speaker_voice_key", ln.get("speaker_ref"))) or params.get("builtin_voice")
            params_i = {**params, "builtin_voice": line_voice}
            voice_i = effective_voice
            ln["voice"] = line_voice
        recipe = speech_recipe.build(ln.get("target_tagged_text"), annotation_apply)
        ln["_recipe"] = recipe
        ln["_annotation_apply"] = annotation_apply
        fp = _fingerprint(ln["text"], voice_i, params_i, recipe)
        ln["params"] = params_i
        ln["expected_rate"] = expected_rate
        ln["fingerprint"] = fp
        tp = _take_path(d, ln["line_id"])
        if not force and not only_failed and not tp.is_file() and ap.is_file():
            recovered = _recover_existing_take(d, ln, voice, resolved, engine, params_i,
                                               provider_name=provider_name,
                                               model_tag=model_tag)
            if recovered is not None:
                skipped += 1
                continue
        existing = read_json(tp, default=None)
        if not active_take(existing, retired):
            existing = None
        if not force and not only_failed and existing and take_is_current(d, ln["line_id"], ln["text"]):
            skipped += 1
            continue
        if only_failed and existing and existing.get("status") != "failed":
            skipped += 1
            continue
        ln["fingerprint"] = fp
        ln["out_path"] = str(scratch / ap.name)
        todo.append(ln)
    if max_lines:
        todo = todo[:max_lines]
    if not todo:
        set_stage(slug, "tts", "idle", done=len(lines), total=len(lines),
                  label=f"{skipped} take(s) already valid; no generation needed")
        st = load_state(slug)
        st["failed_lines"] = []
        save_state(slug, st)
        return {
            "generated": 0,
            "skipped": skipped,
            "failed": [],
            "total": len(lines),
            "message": "nothing to do — all takes valid (use --force to regenerate)",
        }

    by_id = {l["line_id"]: l for l in todo}

    def publish_candidate(ev, model_tag):
        lid = ev.get("line_id")
        if not ev.get("ok") or lid not in by_id:
            return
        line = by_id[lid]
        candidate = Path(line["out_path"])
        from . import audio_qc
        qc = audio_qc.inspect(candidate, expected_sample_rate=int(ev.get("sample_rate") or 48000))
        if set(qc.get("flags", [])) & {"EMPTY", "UNREADABLE", "SILENT", "TOO_SHORT"}:
            ev.update(ok=False, code="AUDIO_QC_FAILED", reason=", ".join(qc["flags"]))
            return
        archive_current(d, lid)
        current = _audio_path(d, lid)
        candidate.replace(current)
        atomic_write_json(current.with_suffix(".receipt.json"),
                          {"fingerprint": line["fingerprint"], "wav_sha256": sha256_file(current)})
        _recover_existing_take(d, line, voice, resolved, engine, params, engine, model_tag)
    if engine == "voxcpm2":
        cfg = paths_cfg()
        py = Path(cfg.get("voxcpm_python", package_root() / "runtimes/voxcpm/Scripts/python.exe"))
        model_dir = Path(
            cfg.get("voxcpm_model", package_root() / "models/VoxCPM2")
        )
        if not py.is_file() or not model_dir.is_dir():
            raise ProjectError(
                "TTS_RUNTIME_MISSING",
                "VoxCPM runtime/model not found",
                "Check configs/default.toml [paths].",
            )
        from .. import model_runtime
        set_stage(
            slug,
            "tts",
            "running",
            done=0,
            total=len(todo),
            label=f"Generating {len(todo)} line(s)…",
            current_line=todo[0]["line_id"],
        )
        job = {
            "cmd": "tts_generate",
            "control_file": str(d / "work/jobs/control.json"),
            "model_dir": str(model_dir),
            "device": "cuda",
            **params,
            "ref_wav": resolved["ref_wav"],
            "ref_text": resolved["ref_text"],
            "retry_silent": True,
            "lines": [
                {
                    "line_id": l["line_id"], "text": l["text"], "out_path": l["out_path"],
                    "fingerprint": l.get("fingerprint"),
                    **({"units": [{**u, "control_instr": speech_recipe.instruction_for(u) or None}
                                   for u in l["_recipe"]["units"]]}
                       if l.get("_recipe") and (l["_recipe"].get("emotion") or l["_recipe"].get("delivery")
                                                or l["_recipe"].get("pauses") or any(u.get("pre_silence_ms") for u in l["_recipe"]["units"]))
                       else {}),
                }
                for l in todo
            ],
        }
        results: dict[str, dict] = {}

        def on_event(ev: dict) -> None:
            et = ev.get("event")
            if et == "worker_started":
                from .. import job_control
                job_control.worker(slug,ev['worker_pid'])
            if et == "line_done":
                lid = ev.get("line_id")
                publish_candidate(ev, str(model_dir))
                done = ev.get("done", len(results) + 1)
                set_stage(
                    slug,
                    "tts",
                    "running",
                    done=done,
                    total=len(todo),
                    label=f"Line {done}/{len(todo)} ({lid})",
                    current_line=todo[done]["line_id"] if done < len(todo) else None,
                )
                results[lid] = ev
            elif et == "line_retry":
                pass  # logged by worker; keep UI quiet unless failing
            elif et == "progress":
                set_stage(slug, "tts", "running", label=ev.get("label", "…"))
            elif et in ("error", "refusal"):
                results["_fatal"] = ev

        cancel_check = lambda: bool(
            __import__("forge.job_control",fromlist=["control"]).control(slug) in ("pause","cancel")
        )
        with gpu_lock(slug, f"tts:{engine}"), model_runtime.generation_runtime(engine):
            # Judge the free memory after releasing the previous idle engine.
            free = nvidia_smi_free_mb()
            if free is not None and free < 256 and not (model_runtime.proc and model_runtime.proc.poll() is None):
                raise ProjectError("GPU_INSUFFICIENT", f"Only {free} MiB of VRAM is free.",
                                   "Close other GPU applications and retry.", retryable=True)
            rc = spawn.run_worker(str(py), "forge.worker.gpu_worker", job,
                                  d / "work/jobs/tts.json",on_event,timeout_s=8*3600,cancel_check=cancel_check)

        provider_name = "voxcpm2"
        model_tag = str(model_dir)
        take_voice = {
            "profile": voice.get("profile"),
            "ref_sha256": voice.get("ref_sha256"),
            "ref_text_sha256": sha256_bytes(voice.get("ref_text", "").encode("utf-8")),
            "mode": "ultimate",
        }
        # VoxCPM2 writes this path; per-line loops reuse the same base voice.
        _take_voice_base = dict(take_voice)
    else:
        from . import tts_engines

        set_stage(
            slug, "tts", "running", done=0, total=len(todo), label="Connecting to Cloud TTS…" if cloud else f"Loading {engine}…",
            current_line=todo[0]["line_id"],
        )
        cancel_check = lambda: bool(
            __import__("forge.job_control",fromlist=["control"]).control(slug) in ("pause","cancel")
        )

        def on_event(ev: dict) -> None:
            et = ev.get("event")
            if et == "worker_started":
                from .. import job_control
                if ev.get("worker_pid"):
                    job_control.worker(slug, ev["worker_pid"])
            if et == "line_done":
                lid = ev.get("line_id")
                publish_candidate(ev, engine)
                set_stage(
                    slug,
                    "tts",
                    "running",
                    done=ev.get("done", 0),
                    total=ev.get("total", len(todo)),
                    label=f"Line {ev.get('done', 0)}/{ev.get('total', len(todo))} ({lid})",
                    current_line=todo[ev["done"]]["line_id"] if 0 < ev.get("done", 0) < len(todo) else None,
                )
            elif et == "progress":
                set_stage(slug, "tts", "running", label=ev.get("label", "…"))

        try:
            from contextlib import nullcontext
            with (nullcontext() if cloud else gpu_lock(slug, f"tts:{engine}")):
                out = tts_engines.generate_batch(
                    slug, d, engine, todo, voice, proj, on_event, cancel_check
                )
        except ProjectError as e:
            if e.code not in ("PAUSED", "CANCELLED"):
                set_stage(slug, "tts", "failed", label=f"TTS failed: {e.reason}")
                push_error(slug, e.code, e.reason)
            # PAUSED/CANCELLED: durable_runner reconciles the final state from control.json
            raise
        results = out["events"]
        rc = out.get("rc", 0)
        provider_name = engine
        model_tag = out.get("engine_voice") or engine
        params = out.get("params", params)
        if resolved["mode"] == "clone":
            _take_voice_base = {
                "profile": (voice or {}).get("profile"),
                "ref_sha256": (voice or {}).get("ref_sha256"),
                "ref_text_sha256": sha256_bytes(resolved["ref_text"].encode("utf-8")),
                "mode": "clone",
            }
        else:
            _take_voice_base = {
                "profile": None,
                "ref_sha256": None,
                "ref_text_sha256": None,
                "mode": "builtin",
            }
        take_voice = dict(_take_voice_base)  # default; refined per line below
    fatal = results.pop("_fatal", None)
    if fatal:
        push_error(
            slug, fatal.get("code", "TTS_FAILED"), fatal.get("reason", "unknown")
        )

    generated, failed = [], []
    for lid, ev in results.items():
        ln = by_id.get(lid, {})
        if ev.get("ok"):
            from . import audio_qc

            qc = audio_qc.inspect(
                _audio_path(d, lid),
                expected_sample_rate=int(ev.get("sample_rate") or 48000),
            )
            ev["qc"] = qc
            if set(qc.get("flags", [])) & {
                "EMPTY",
                "UNREADABLE",
                "SILENT",
                "TOO_SHORT",
            }:
                ev.update(
                    ok=False, code="AUDIO_QC_FAILED", reason=", ".join(qc["flags"])
                )
        previous = read_json(_take_path(d, lid), default={}) or {}
        line_voice = (
            ev.get("voice")
            or ln.get("voice")
            or (ln.get("params") or {}).get("builtin_voice")
            or params.get("builtin_voice")
        )
        binding = ln.get("voice_binding")
        if binding:
            take_voice = {
                "profile": binding.get("profile"),
                "profile_id": binding.get("profile_id"),
                "ref_sha256": binding.get("ref_sha256"),
                "ref_text_sha256": sha256_bytes(binding["ref_text"].encode("utf-8")),
                "mode": "clone",
                "speaker_ref": ln.get("speaker_ref"),
            }
        else:
            take_voice = {
                **_take_voice_base,
                **(
                    {"builtin_voice": line_voice, "speaker_ref": ln.get("speaker_ref")}
                    if _take_voice_base.get("mode") == "builtin"
                    else {"speaker_ref": ln.get("speaker_ref")}
                ),
            }
        take = {
            "line_id": lid,
            "revision": int(previous.get("revision", 0)) + 1,
            "provider": provider_name,
            "model_dir": model_tag,
            **params,
            "voice": take_voice,
            "text_sha256": sha256_bytes(ln.get("text", "").encode("utf-8")),
            "qc": ev.get("qc"),
            "execution": {"applied_parameters": ev.get("applied_parameters"),
                          **_annotation_execution(ln.get("_recipe"), engine, annotation_apply),
                          "reference_sha256": ev.get("reference_sha256"),
                          "reference_text_sha256": ev.get("reference_text_sha256")},
            "natural_duration_s": ev.get("duration_s"),
            "sample_rate": ev.get("sample_rate"),
            "fingerprint": {"generation": ln.get("fingerprint"), "fit": None},
            "created_at": iso_now(),
            "generation_id": uuid.uuid4().hex,
        }
        if ev.get("ok"):
            ap = _audio_path(d, lid)
            take["status"] = "generated"
            take["wav_path"] = str(ap)
            take["wav_sha256"] = sha256_file(ap) if ap.is_file() else None
            if previous.get("take_identity") and previous.get("wav_sha256") == take["wav_sha256"]:
                for key in ("created_at", "generation_id", "take_identity", "take_number"):
                    take[key] = previous[key]
            else:
                _number_new_take(d, lid, take)
            atomic_write_json(_take_path(d, lid), take)
            record(d, "tts.generate_line", ap, note=f"line {lid}")
            generated.append(lid)
        else:
            take["status"] = "failed"
            take["error"] = {"code": ev.get("code"), "reason": ev.get("reason")}
            if previous.get("status") in ("generated", "approved", "fitted", "placed") and _audio_path(d, lid).is_file():
                atomic_write_json(_take_path(d, lid), {**previous, "regeneration_error": take["error"]})
            else:
                atomic_write_json(_take_path(d, lid), take)
            push_error(
                slug,
                ev.get("code", "TTS_FAILED"),
                f"{lid}: {ev.get('reason')}",
                line_id=lid,
            )
            failed.append(lid)
    # keep failed-lines list discoverable
    st = load_state(slug)
    st["failed_lines"] = failed
    save_state(slug, st)
    set_stage(
        slug,
        "tts",
        "idle",
        done=len(generated),
        total=len(todo),
        label=f"Generated {len(generated)}, failed {len(failed)}, skipped {skipped}",
    )
    return {
        "generated": len(generated),
        "skipped": skipped,
        "failed": failed,
        "total": len(lines),
        "rc": rc,
        "annotations_skipped": sorted(
            {axis for ln in todo for axis in speech_recipe.unsupported(engine, ln.get("_recipe"))}
        ),
    }


def _recover_existing_take(d: Path, ln: dict, voice: dict | None, resolved: dict,
                           engine: str, params: dict, provider_name: str,
                           model_tag: str) -> dict | None:
    """Adopt an on-disk WAV whose normal take-record write was interrupted.

    This is deliberately conservative: only WAV files with no hard structural
    QC failure are adopted. A recovered record is marked as recovered and is
    not an approval. Anything else is left for the normal regeneration path.
    """
    ap = _audio_path(d, ln["line_id"])
    if not ap.is_file():
        return None
    from . import audio_qc
    receipt=read_json(ap.with_suffix('.receipt.json'),{}) or {}
    if receipt.get('fingerprint') != ln.get('fingerprint') or receipt.get('wav_sha256') != sha256_file(ap):
        return None

    qc = audio_qc.inspect(ap, expected_sample_rate=int(ln.get("expected_rate") or 48000))
    hard = {"EMPTY", "UNREADABLE", "SILENT", "TOO_SHORT", "WRONG_RATE", "WRONG_CHANNELS"}
    failed = bool(hard & set(qc.get("flags") or []))
    if failed:return None
    metrics = qc.get("metrics") or {}
    binding = ln.get("voice_binding")
    speaker_ref = ln.get("speaker_ref")
    if binding:
        voice_record = {
            "profile": binding.get("profile"),
            "profile_id": binding.get("profile_id"),
            "ref_sha256": binding.get("ref_sha256"),
            "ref_text_sha256": sha256_bytes(binding["ref_text"].encode("utf-8")),
            "mode": "clone",
            "speaker_ref": speaker_ref,
        }
    elif engine == "voxcpm2":
        voice_record = {
            "profile": (voice or {}).get("profile"),
            "ref_sha256": (voice or {}).get("ref_sha256"),
            "ref_text_sha256": sha256_bytes(str((voice or {}).get("ref_text", "")).encode("utf-8")),
            "mode": "ultimate",
            "speaker_ref": speaker_ref,
        }
    elif resolved.get("mode") == "clone":
        voice_record = {
            "profile": (voice or {}).get("profile"),
            "ref_sha256": resolved.get("ref_sha256"),
            "ref_text_sha256": sha256_bytes(resolved["ref_text"].encode("utf-8")),
            "mode": "clone",
            "speaker_ref": speaker_ref,
        }
    else:
        voice_record = {
            "profile": None,
            "ref_sha256": None,
            "ref_text_sha256": None,
            "mode": "builtin",
            "builtin_voice": ln.get("voice") or (voice or {}).get("builtin_voice") or resolved.get("builtin"),
            "speaker_ref": speaker_ref,
        }
    take = {
        "line_id": ln["line_id"],
        "revision": 1,
        "provider": provider_name,
        "model_dir": model_tag,
        **params,
        "voice": voice_record,
        "text_sha256": sha256_bytes(ln.get("text", "").encode("utf-8")),
        "qc": qc,
        "execution": {"recovered": "existing-wav-after-missing-take-metadata",
                      **_annotation_execution(ln.get("_recipe"), engine, ln.get("_annotation_apply", {}))},
        "natural_duration_s": metrics.get("duration_s"),
        "sample_rate": metrics.get("sample_rate"),
        "fingerprint": {"generation": ln.get("fingerprint"), "fit": None},
        "created_at": iso_now(),
        "generation_id": uuid.uuid4().hex,
        "wav_path": str(ap),
        "wav_sha256": sha256_file(ap),
        "status": "failed" if failed else "generated",
    }
    if failed:
        take["error"] = {"code": "AUDIO_QC_FAILED", "reason": ", ".join(qc.get("flags") or [])}

    if not failed:
        _number_new_take(d, ln["line_id"], take)
    atomic_write_json(_take_path(d, ln["line_id"]), take)
    record(d, "tts.recover_take", ap, note=f"line {ln['line_id']} recovered")
    return take



def take_identity(take):
    # Historic restores changed generation_id but retained the creation time and WAV checksum.
    return take.get("take_identity") or sha256_bytes(
        json.dumps([take.get("created_at"), take.get("wav_sha256")]).encode("utf-8")
    )


def take_catalog(root, lid, active=None):
    """Stable per-line order, sharing the existing archived and active WAVs."""
    history = root / "takes/history" / lid
    archived = [(path.name, read_json(path / "take.json", {}), path / "audio.wav")
                for path in sorted(history.glob("*")) if path.is_dir() and path.name.isascii() and path.name.isdigit()]
    sources = archived + [(None, active, _audio_path(root, lid))] if active else archived
    entries = {}
    for restore_id, meta, audio in sources:
        if not meta or meta.get("line_id") != lid or not meta.get("wav_sha256"):
            continue
        identity = take_identity(meta)
        prior = entries.get(identity)
        if prior and restore_id is not None and prior["audio"].is_file():
            continue
        entries[identity] = {"take_identity": identity, "restore_id": restore_id, "audio": audio, "meta": meta}
    ordered = sorted(entries.values(), key=lambda row: row["meta"].get("created_at") or "")
    used = {row["meta"]["take_number"] for row in ordered
            if isinstance(row["meta"].get("take_number"), int) and row["meta"]["take_number"] > 0}
    next_number = 1
    for row in ordered:
        number = row["meta"].get("take_number")
        if not isinstance(number, int) or number < 1:
            while next_number in used:
                next_number += 1
            number = next_number
            used.add(number)
        row["take_number"] = number
    return sorted(ordered, key=lambda row: row["take_number"])


def _number_new_take(root, lid, take):
    take["take_identity"] = take["generation_id"]
    take["take_number"] = max((row["take_number"] for row in take_catalog(root, lid)), default=0) + 1


def archive_current(d: Path, lid: str, *, keep_fitted=False):
    """Shared CLI/UI invalidation. Only requested, non-cached lines reach this path."""
    import shutil

    src = _audio_path(d, lid)
    meta = _take_path(d, lid)
    if src.is_file() and meta.is_file():
        current = read_json(meta, {}) or {}
        identity = take_identity(current)
        archived = take_catalog(d, lid)
        if not any(row["take_identity"] == identity and row["audio"].is_file() for row in archived):
            numbered = next((row for row in take_catalog(d, lid, current) if row["take_identity"] == identity), None)
            if numbered:
                current = {**current, "take_identity": identity, "take_number": numbered["take_number"]}
            dest = d / "takes/history" / lid / str(time.time_ns())
            dest.mkdir(parents=True)
            shutil.copy2(src, dest / "audio.wav")
            atomic_write_json(dest / "take.json", current)
    if not keep_fitted:
        (d / "takes/audio/fitted" / f"{lid}.wav").unlink(missing_ok=True)


def preview_fingerprint(proj):
    from .tts_config import options_for

    engine = proj.get("tts_engine") or "voxcpm2"
    opt = options_for(engine, proj)
    v = proj.get("voice") or {}
    binding = {
        "engine": engine,
        "options": opt,
        "language": (proj.get("languages") or {}).get("target"),
        "profile": v.get("profile") if opt["voice_mode"] == "clone" else None,
        "reference_sha256": v.get("ref_sha256")
        if opt["voice_mode"] == "clone"
        else None,
        "reference_text": v.get("ref_text") if opt["voice_mode"] == "clone" else None,
    }
    return sha256_bytes(
        json.dumps(binding, sort_keys=True, ensure_ascii=False).encode("utf-8")
    )


def test_engine(
    slug: str,
    engine: str | None,
    text: str,
    builtin_voice: str | None,
    on_event=None,
    voice_mode=None,
    project_override=None,
    preview_context=None,
) -> dict:
    """Short isolated preview with durable worker-originated execution evidence."""
    from . import tts_engines, tts_config, audio_qc

    d = require_project(slug)
    from . import voice_library, voice_assignments
    voice_library.require_idle()
    proj = project_override or voice_assignments.generation_project(slug, load_project(slug))
    eng = engine or proj.get("tts_engine") or "voxcpm2"
    p2 = {**proj, "tts_engine": eng}
    patch = {}
    if voice_mode:
        patch["voice_mode"] = voice_mode
    if builtin_voice:
        if voice_mode == "clone":
            raise ProjectError(
                "VOICE_CONFLICT", "Clone mode cannot also specify a built-in voice"
            )
        patch.update(voice_mode="builtin", builtin_voice=builtin_voice)
    if patch:
        p2["tts_options"] = tts_config.update_options(eng, p2, patch)
    resolved = tts_engines.voice_for(eng, p2)
    params = tts_engines.params_for(eng, p2)
    av = tts_engines.availability(eng)
    blocked = tts_engines.missing_reason(av)
    if blocked:
        raise ProjectError(
            "TTS_ENGINE_UNAVAILABLE",
            blocked,
        )
    folder = d / "work/tts-tests" / str(time.time_ns())
    folder.mkdir(parents=True)
    out_wav = folder / "preview.wav"
    diag = {
        "test_id": folder.name,
        "requested_engine": eng,
        "actual_engine": None,
        "voice_mode": resolved["mode"],
        "requested_profile": resolved.get("profile"),
        "builtin_voice": resolved.get("builtin"),
        "requested_reference_sha256": resolved.get("ref_sha256"),
        "reference_sha256": resolved.get("ref_sha256"),
        "reference_text_sha256": sha256_bytes(resolved["ref_text"].encode("utf-8"))
        if resolved.get("ref_wav")
        else None,
        "parameters": params,
        "model_load_status": "not_started",
        "generation_status": "running",
        "output_wav": str(out_wav),
        "settings_fingerprint": preview_fingerprint(p2),
        "started_at": iso_now(),
        "warnings": [],
        "fallbacks": [],
        "voice_assignment_test": preview_context,
    }
    path = folder / "execution.json"
    atomic_write_json(path, diag)
    events = []

    def pub(ev):
        events.append(ev)
        with (folder / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        if ev.get("event") in ("worker_started", "model_loaded", "server_ready"):
            diag.update(
                {k: v for k, v in ev.items() if k not in ("event", "parameters")}
            )
            if ev.get("event") == "model_loaded":
                diag["worker_parameters"] = ev.get("parameters")
        if ev.get("event") == "line_done":
            diag["generation_event"] = ev
        atomic_write_json(path, diag)
        if on_event:
            on_event(ev)

    from ..model_runtime import generation_runtime
    start = time.perf_counter()
    try:
        with gpu_lock(slug, f"tts:{eng}"), generation_runtime(eng):
            if eng == "voxcpm2":
                cfg = paths_cfg()
                job = {
                    "cmd": "tts_generate",
                    "model_dir": cfg["voxcpm_model"],
                    "device": "cuda",
                    **params,
                    "ref_wav": resolved["ref_wav"],
                    "ref_text": resolved["ref_text"],
                    "retry_silent": True,
                    "lines": [
                        {"line_id": "preview", "text": text, "out_path": str(out_wav)}
                    ],
                }
                rc = spawn.run_worker(
                    cfg["voxcpm_python"],
                    "forge.worker.gpu_worker",
                    job,
                    folder / "job.json",
                    pub,
                    timeout_s=900,
                )
                ev = next(
                    (e for e in reversed(events) if e.get("event") == "line_done"), {}
                )
                if rc or not ev.get("ok"):
                    raise ProjectError(
                        "TTS_TEST_FAILED", "VoxCPM2 worker failed; see execution events"
                    )
            else:
                # Isolated candidate test: pin the candidate reference on the preview line.
                # In multi-cast projects the batch binding comes from per-line assignments;
                # the preview line has no line_assignment, so without this the fish engine
                # would synthesize with NO reference and verification would fail after
                # generation with REFERENCE_EXECUTION_MISMATCH (as it did, diagnosed from
                # the 2026-11-12 production acceptance run).
                preview_line = {"line_id": "preview", "text": text, "out_path": str(out_wav)}
                vb = p2.get("voice")
                if eng == "fish_drama3" and vb:
                    preview_line["voice_binding"] = {**vb, "mode": "clone", "builtin": None}
                out = tts_engines.generate_batch(
                    slug,
                    d,
                    eng,
                    [preview_line],
                    p2.get("voice"),
                    p2,
                    pub,
                    lambda: False,
                )
                ev = out["events"].get("preview") or {}
                if out.get("rc") or not ev.get("ok"):
                    raise ProjectError(
                        ev.get("code", "TTS_TEST_FAILED"),
                        ev.get("reason", "Worker failed"),
                    )
        qc = audio_qc.inspect(
            out_wav, expected_sample_rate=int(ev.get("sample_rate") or 48000)
        )
        diag["audio_qc"] = qc
        diag["duration_s"] = qc["metrics"].get("duration_s")
        diag["sample_rate"] = qc["metrics"].get("sample_rate")
        diag["output_sha256"] = sha256_file(out_wav)
        if set(qc["flags"]) & {"EMPTY", "UNREADABLE", "SILENT", "TOO_SHORT"}:
            raise ProjectError("AUDIO_QC_FAILED", ", ".join(qc["flags"]))
        if resolved.get("ref_wav") and diag.get(
            "reference_text_sha256"
        ) != sha256_bytes(resolved["ref_text"].encode("utf-8")):
            raise ProjectError(
                "REFERENCE_EXECUTION_MISMATCH",
                "Worker transcript fingerprint differs from selected transcript",
            )
        if diag["actual_engine"] != eng:
            raise ProjectError(
                "ENGINE_EXECUTION_UNVERIFIED",
                "Worker did not confirm the requested engine",
            )
        if (
            diag.get("voice_mode") != resolved["mode"]
            or diag.get("builtin_voice") != resolved.get("builtin")
            or diag.get("reference_sha256") != resolved.get("ref_sha256")
        ):
            raise ProjectError(
                "REFERENCE_EXECUTION_MISMATCH",
                "Worker reference fingerprint differs from selected profile",
            )
        diag["warnings"] += qc["flags"]
        if resolved["mode"] == "clone":
            diag["warnings"].append(
                "Clone reference bound; voice identity similarity has not been evaluated."
            )
        diag.update(
            generation_status="succeeded",
            finished_at=iso_now(),
            total_seconds=round(time.perf_counter() - start, 3),
        )
        atomic_write_json(path, diag)
        return {
            "test_id": folder.name,
            "engine": eng,
            "text": text,
            "wav": str(out_wav),
            "diagnostics": diag,
        }
    except Exception as exc:
        diag.update(
            generation_status="failed",
            error=str(exc),
            finished_at=iso_now(),
            total_seconds=round(time.perf_counter() - start, 3),
        )
        atomic_write_json(path, diag)
        raise


def measure(slug: str, line_id: str) -> dict:
    d = require_project(slug)
    ap = _audio_path(d, line_id)
    if not ap.is_file():
        raise ProjectError(
            "TAKE_MISSING", f"no take for {line_id}", "Run `forge tts generate`."
        )
    dur = common.audio_duration_s(ap)
    seg = json.loads(
        (d / "work" / "segments" / "scene_001.json").read_text(encoding="utf-8")
    )
    slot = next((l["duration"] for l in seg["lines"] if l["line_id"] == line_id), 0.0)
    return {
        "line_id": line_id,
        "natural_duration_s": round(dur, 3),
        "slot_duration_s": round(slot, 3),
        "need_ratio": round(dur / slot, 4) if slot else None,
    }


def list_takes(slug: str) -> list[dict]:
    d = require_project(slug)
    out = []
    retired = read_json(d / RETIRED, default={}) or {}
    for p in sorted((d / "takes").glob("L*.json")):
        t = read_json(p, default={})
        if active_take(t, retired):
            out.append(t)
    return out


def set_approval(slug: str, line_id: str, approved: bool) -> dict:
    d = require_project(slug)
    tp = _take_path(d, line_id)
    t = read_json(tp, default=None)
    if t is None:
        raise ProjectError(
            "TAKE_MISSING", f"no take for {line_id}", "Generate it first."
        )
    t["status"] = "approved" if approved else "generated"
    t["approved_at"] = iso_now() if approved else None
    atomic_write_json(tp, t)
    return {"line_id": line_id, "status": t["status"]}
