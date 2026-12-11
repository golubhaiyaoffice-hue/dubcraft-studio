"""media.* tools — inspect, extract_audio, peaks."""
from __future__ import annotations
from pathlib import Path
from typing import Any

from ..atomicio import atomic_write_json, read_json
from ..hashing import sha256_file
from ..manifest import record, iso_now
from ..project import require_project, ProjectError, load_project, save_project, set_stage, load_state
from . import common

def inspect(slug: str) -> dict:
    d = require_project(slug)
    proj = load_project(slug)
    src = Path(proj["source"]["video_path"])
    if not src.is_file():
        raise ProjectError("MEDIA_NOT_FOUND", f"source video missing: {src}",
                           "Re-import or restore the file.")
    summary = common.media_summary(src)
    if proj.get("source", {}).get("sha256") and sha256_file(src) != proj["source"]["sha256"]:
        summary["warning"] = "SOURCE_CHANGED: video sha256 differs from import time — re-import to rebind identity."
    atomic_write_json(d / "work" / "audio" / "media_meta.json", summary)
    record(d, "media.inspect", d / "work" / "audio" / "media_meta.json", inputs=[src])
    proj["source"]["duration_s"] = summary["duration_s"]
    proj["source"]["fps"] = (summary.get("video") or {}).get("fps")
    proj["source"]["width"] = (summary.get("video") or {}).get("width")
    proj["source"]["height"] = (summary.get("video") or {}).get("height")
    proj["source"]["audio"] = summary.get("audio")
    save_project(slug, proj, expected_revision=proj.get("revision"))
    return summary

def extract_audio(slug: str) -> dict:
    d = require_project(slug)
    proj = load_project(slug)
    src = Path(proj["source"]["video_path"])
    out16 = d / "work" / "audio" / "source_16k.wav"
    out48 = d / "work" / "audio" / "source_48k.wav"
    common.ensure_audio_16k_mono(src, out16)
    common.ensure_audio_48k_stereo(src, out48)
    peaks = common.compute_peaks(out48, d / "work" / "audio" / "peaks.json")
    record(d, "media.extract_audio", out16, inputs=[src])
    record(d, "media.extract_audio", out48, inputs=[src])
    set_stage(slug, "imported", "idle", label="Audio extracted")
    return {"source_16k": str(out16), "source_48k": str(out48), "peaks": str(peaks),
            "duration_s": common.audio_duration_s(out48)}

def peaks(slug: str) -> dict:
    d = require_project(slug)
    p = d / "work" / "audio" / "peaks.json"
    if not p.is_file():
        extract_audio(slug)
    return read_json(p, default={"buckets": 0, "peaks": []})
