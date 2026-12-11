"""separation.* — UVR/UBR two-stage separation via the proven runner (subprocess).

Runs the repository-local UVR adapter with the configured UVR installation.
Caches: work/separation/{vocals,background}.wav keyed by source sha256.
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ..atomicio import replace_asset
from ..hashing import sha256_file
from ..manifest import record
from ..models import paths_cfg
from ..project import require_project, ProjectError, load_project, save_project, set_stage, gpu_lock
from . import common

DEFAULT_VOCAL_MODEL = "Kim_Vocal_2.onnx"
DEFAULT_BACKGROUND_MODEL = "MDX23C-8KFFT-InstVoc_HQ.ckpt"

def _runner_cfg() -> tuple[Path, Path, Path]:
    cfg = paths_cfg()
    # The runner ships inside the package. paths.uvr_runner may override it; the
    # config loader already made a relative override absolute against the root.
    default_runner = Path(__file__).resolve().parents[1] / "worker/separation_runner.py"
    runner = Path(cfg.get("uvr_runner") or default_runner)
    py = Path(cfg.get("uvr_python") or sys.executable)
    default_root = (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ultimate Vocal Remover") \
        if os.name == "nt" else Path.home() / "Ultimate Vocal Remover"
    uvr_root = Path(cfg.get("uvr_root") or default_root)
    return runner, py, uvr_root

def _stems_of(m: dict) -> list[str]:
    stems = m.get("instruments")
    if stems is None:
        stems = [m.get("primary_stem")]
    if not isinstance(stems, list) or not stems or not all(isinstance(s, str) and s for s in stems):
        raise ValueError("Invalid or missing stems")
    return stems

def discover_models() -> dict:
    """Enumerate locally installed, DubForge-compatible UVR models (read-only).

    Returns {ok, uvr_root, models:[{filename,name,arch,size_mb,stems}], skipped:[{filename,reason}]}.
    Only MDX/MDXC architectures the runner can actually execute are listed as usable.
    """
    runner, py, uvr_root = _runner_cfg()
    if not uvr_root.is_dir():
        return {"ok": False, "error": f"UVR install not found: {uvr_root}",
                "hint": "Install Ultimate Vocal Remover or set paths.uvr_root."}
    if not runner.is_file():
        return {"ok": False, "error": f"UBR runner not found: {runner}"}
    if not py.is_file():
        return {"ok": False, "error": f"separation interpreter not found: {py}"}
    try:
        p = subprocess.run([str(py), str(runner), "--list-models", "--uvr-root", str(uvr_root)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "error": f"model discovery failed: {e}"}
    try:
        data = json.loads(p.stdout.strip().rsplit("\n", 1)[-1])
    except ValueError:
        data = None
    if not isinstance(data, dict) or p.returncode or not data.get("ok"):
        detail = (data.get("error") if isinstance(data, dict) else None)
        detail = detail or p.stderr.strip().rsplit("\n", 1)[-1] or f"invalid runner response (exit {p.returncode})"
        return {"ok": False, "error": f"model discovery failed: {detail}"}
    if not isinstance(data.get("models"), list):
        return {"ok": False, "error": "model discovery failed: missing model list"}
    models = []
    skipped = list(data.get("skipped") or [])
    for m in data["models"]:
        if not isinstance(m, dict) or not m.get("filename"):
            skipped.append({"filename": "(unknown)", "reason": "Invalid model descriptor"})
            continue
        try:
            stems = _stems_of(m)
        except ValueError as e:
            skipped.append({"filename": m["filename"], "reason": str(e)})
            continue
        models.append({**m, "stems": stems,
                       "vocal": "Vocals" in stems,
                       "instrumental": "Instrumental" in stems})
    return {"ok": True, "uvr_root": data.get("uvr_root"), "models": models,
            "skipped": skipped,
            "defaults": {"vocal_model": DEFAULT_VOCAL_MODEL,
                         "background_model": DEFAULT_BACKGROUND_MODEL}}

def selected_models(proj: dict) -> tuple[str, str]:
    sep = proj.get("separation") or {}
    voc = str(sep.get("vocal_model") or DEFAULT_VOCAL_MODEL)
    bg = str(sep.get("background_model") or DEFAULT_BACKGROUND_MODEL)
    return voc, bg

def _validate_choice(models: list[dict], filename: str, role: str) -> None:
    m = next((x for x in models if x.get("filename") == filename), None)
    if m is None:
        raise ProjectError("SEP_MODEL_UNKNOWN",
                           f"separation model not found on disk: {filename}",
                           "Run `forge separation models` to list installed models.")
    need = "Vocals" if role == "vocal" else "Instrumental"
    if need not in (m.get("stems") or []):
        raise ProjectError("SEP_MODEL_ROLE",
                           f"{filename} does not provide a {need} stem",
                           "Choose a model whose stems include the required output.")

def _cache_ok(d: Path, key: str) -> bool:
    marker = d / "work" / "separation" / ".cache_key"
    return marker.is_file() and marker.read_text(encoding="utf-8").strip() == key

def _publish_stem(staged: Path, final: Path) -> None:
    # Windows can briefly deny replacement while the review timeline reads the old WAV.
    for attempt in range(5):
        try:
            replace_asset(staged, final)
            return
        except PermissionError as e:
            if attempt == 4:
                raise ProjectError("SEP_STEM_BUSY", f"Could not replace {final.name} while it was in use.",
                                   "Stop playback and try separation again. The previous stem is still available.",
                                   retryable=True) from e
            time.sleep(0.25 * (attempt + 1))

def run(slug: str, force: bool = False, allow_cpu: bool = False,
        vocal_model: str | None = None, background_model: str | None = None, target: str = "both") -> dict:
    if target not in {"vocals", "background", "both"}:
        raise ProjectError("SEP_TARGET", "Unsupported separation target.")
    d = require_project(slug)
    proj = load_project(slug)
    src = Path(proj["source"]["video_path"])
    runner, py, uvr_root = _runner_cfg()
    sel_voc, sel_bg = selected_models(proj)
    voc = vocal_model or sel_voc
    bg = background_model or sel_bg
    if not runner.is_file():
        raise ProjectError("SEP_RUNNER_MISSING", f"UBR runner not found: {runner}",
                           "Check configs/default.toml [paths].")
    if not py.is_file():
        raise ProjectError("SEP_VENV_MISSING", f"separation interpreter not found: {py}",
                           "Check configs/default.toml [paths].")
    if not uvr_root.is_dir():
        raise ProjectError("UVR_NOT_FOUND", f"UVR install not found: {uvr_root}",
                           "Install Ultimate Vocal Remover or set paths.uvr_root.")
    disc = discover_models()
    if not disc["ok"]:
        raise ProjectError("SEP_DISCOVERY_FAILED", disc["error"], retryable=True)
    if target in ("both", "vocals"):
        _validate_choice(disc["models"], voc, "vocal")
    else:
        voc = sel_voc
    if target in ("both", "background"):
        _validate_choice(disc["models"], bg, "background")
    else:
        bg = sel_bg
    sep_dir = d / "work" / "separation"
    sep_dir.mkdir(parents=True, exist_ok=True)
    vocals = sep_dir / "vocals.wav"
    background = sep_dir / "background.wav"
    key = f"{sha256_file(src)}:{voc}:{bg}:{target}"
    if (target == "both" and not force and (voc, bg) == (sel_voc, sel_bg)
            and vocals.is_file() and background.is_file() and _cache_ok(d, key)):
        return {"vocals": str(vocals), "background": str(background), "cached": True,
                "vocal_model": voc, "background_model": bg}

    # work from extracted 48k stereo (the runner accepts video paths too, but audio is faster)
    audio = d / "work" / "audio" / "source_48k.wav"
    if not audio.is_file():
        from . import media
        media.extract_audio(slug)

    with gpu_lock(slug, "separation"):
        set_stage(slug, "separating", "running", label="Starting UVR and checking the runtime…")
        with tempfile.TemporaryDirectory(prefix="run-", dir=sep_dir) as candidate:
            tmp = Path(candidate)
            staged_vocals = tmp / "vocals.wav"
            staged_background = tmp / "background.wav"
            cmd = [str(py), str(runner), "--input", str(audio),
                   "--vocal-out", str(staged_vocals), "--background-out", str(staged_background),
                   "--work-dir", str(tmp / "scratch"), "--uvr-root", str(uvr_root),
                   "--vocal-model", voc, "--background-model", bg,
                   "--only", {"both": "both", "vocals": "vocal", "background": "background"}[target]]
            if allow_cpu:
                cmd.append("--allow-cpu")
            t0 = time.time()
            def status(line):
                _, marker, message = line.strip().partition("[UVR] [MODEL] ")
                if marker and message.startswith(("Loading ", "Processing with ")):
                    set_stage(slug, "separating", "running", label=message)

            proc = common.run_watched(cmd, slug=slug, poll_s=0.5, timeout=6 * 3600,
                                      cleanup=(staged_vocals, staged_background),
                                      label="Separation", on_stderr=status, guard_worker=True)
            log = sep_dir / "separation.log"
            log.write_text((proc["stdout"] or "") + "\n----- STDERR -----\n" + (proc["stderr"] or ""),
                           encoding="utf-8", errors="replace")
            outputs = [(staged, final) for staged, final, role in
                       ((staged_vocals, vocals, "vocals"), (staged_background, background, "background"))
                       if target in ("both", role)]
            if proc["returncode"]:
                try:
                    failure = json.loads(proc["stdout"].strip().rsplit("\n", 1)[-1]).get("error")
                except (ValueError, AttributeError):
                    failure = None
                failure = failure or proc["stderr"].strip().rsplit("\n", 1)[-1] or f"UVR exited with code {proc['returncode']}."
                raise ProjectError("SEPARATION_FAILED", failure, f"See {log}", retryable=True)
            if any(not path.is_file() or path.stat().st_size <= 44 for path, _ in outputs):
                raise ProjectError("SEPARATION_FAILED", "UVR did not produce the requested valid stems.",
                                   f"See {log}", retryable=True)
            for staged, final in outputs:
                _publish_stem(staged, final)
                record(d, "separation.run", final, inputs=[audio])
        expected = "both" if vocals.is_file() and background.is_file() else target
        if (voc, bg) != (sel_voc, sel_bg) or (proj.get("separation") or {}).get("last_target") != expected:
            proj = load_project(slug)
            proj.setdefault("separation", {}).update(vocal_model=voc, background_model=bg, last_target=expected)
            save_project(slug, proj, expected_revision=proj.get("revision"))
    (sep_dir / ".cache_key").write_text(key, encoding="utf-8")
    set_stage(slug, "separated", "idle",
              label=f"Separation done in {int(time.time()-t0)}s")
    return {"stems": {label: str(path) for label, path in (("vocals", vocals), ("background", background))
                      if target in ("both", label)},
            "vocal_model": voc, "background_model": bg, "log": str(log)}


def leakage_check(slug: str) -> dict:
    """Heuristic: warn if the background stem carries strong speech energy.
    Compares RMS of background vs vocals; not a verdict — a flag for the human."""
    d = require_project(slug)
    voc = d / "work" / "separation" / "vocals.wav"
    bg = d / "work" / "separation" / "background.wav"
    if not voc.is_file() or not bg.is_file():
        return {"checked": False, "reason": "separation not run"}
    rms_voc = _rms(voc)
    rms_bg = _rms(bg)
    ratio = (rms_bg / rms_voc) if rms_voc else 0.0
    return {"checked": True, "rms_vocals": round(rms_voc, 2), "rms_background": round(rms_bg, 2),
            "bg_to_voc_ratio": round(ratio, 3),
            "suspect_leakage": ratio > 0.35,
            "note": "Ratio > 0.35 suggests audible dialogue residue in the bed; review before final render."}

def _rms(path: Path) -> float:
    import struct, math
    with __import__("wave").open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            return 0.0
        frames = w.readframes(w.getnframes())
    vals = struct.unpack("<" + "h" * (len(frames) // 2), frames)
    if not vals:
        return 0.0
    return math.sqrt(sum(v * v for v in vals) / len(vals)) / 32768.0 * 100
