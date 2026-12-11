"""Managed reusable references; external collection remains strictly read-only."""
from __future__ import annotations
from collections import Counter
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import re
import threading
import wave
from ..atomicio import atomic_write_json, read_json
from ..paths import managed_voice_library_root
from ..project import ProjectError, _pid_alive

_LOCK = threading.RLock()
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
FACETS = ("gender", "age", "accent", "category", "use_case", "style")

def library_root(): return managed_voice_library_root()

def profile_dir(profile_id):
    if not isinstance(profile_id, str) or not ID.fullmatch(profile_id):
        raise ProjectError("VOICE_ID_INVALID", "Invalid voice profile ID.")
    return library_root() / profile_id

def profile(profile_id):
    folder = profile_dir(profile_id)
    value = read_json(folder / "profile.json")
    if not value or not (folder / "audio.wav").is_file():
        raise ProjectError("VOICE_PROFILE_MISSING", f"Voice profile {profile_id} is unavailable.")
    return value

def wav_info(path):
    with wave.open(str(path), "rb") as audio:
        return {"duration_s": round(audio.getnframes() / audio.getframerate(), 4),
                "sample_rate": audio.getframerate(), "channels": audio.getnchannels()}

@lru_cache(maxsize=2)
def _inventory(root, signature):
    result = []
    for pid, *_ in signature:
        folder = Path(root) / pid
        try:
            meta = read_json(folder / "profile.json", {})
            if not meta.get("language") or not meta.get("name"): continue
            result.append({**meta, "id": pid, "audio_url": f"/api/voice-library/{pid}/audio",
                           "duration_s": meta.get("duration_s") or wav_info(folder / "audio.wav")["duration_s"],
                           "favorite": bool(meta.get("favorite"))})
        except (OSError, ValueError, wave.Error): continue
    return tuple(result)

def list_all():
    root, signature = library_root(), []
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            p, wav = folder / "profile.json", folder / "audio.wav"
            if folder.is_dir() and p.is_file() and wav.is_file() and ID.fullmatch(folder.name):
                stat = p.stat(); signature.append((folder.name, stat.st_mtime_ns, stat.st_size))
    return list(_inventory(str(root), tuple(signature)))

def import_status():
    result = read_json(library_root() / "_import/english/checkpoint.json", {})
    entries = result.pop("items", {})
    result["counts"] = dict(Counter(item.get("status", "pending") for item in entries.values()))
    result["counts"]["pending"] = max(0, result.get("eligible_count", 0) - len(entries))
    lock = read_json(library_root() / "_import/english/active.json", {})
    result["running"] = bool(lock and _pid_alive(lock.get("pid", 0)))
    return result

def require_idle():
    if import_status()["running"]:
        raise ProjectError("GPU_BUSY", "English reference transcription is using MOSS. Wait for the library import to finish.", retryable=True)

def search(query="", language=None, model=None):
    rows = list_all()
    facets = {key: sorted({str(p[key]) for p in rows if p.get(key)}) for key in FACETS}
    facets["language"] = sorted({str(p["language"]) for p in rows if p.get("language")})
    model_ids = sorted({str(m) for p in rows for m in (p.get("model_compatibility") or [])})
    facets["model_compatibility"] = model_ids
    tokens = query.lower().split()
    def matches(row):
        if any(token in ("male", "female") and row.get("gender") != token for token in tokens): return False
        hay = " ".join(str(row.get(k) or "") for k in ("name", "description", "language", "locale", "transcript", *FACETS))
        hay += " " + " ".join(row.get("tags") or []) + " " + {"en": "English", "hi": "Hindi", "zh": "Chinese"}.get(row.get("language"), "")
        hay += " " + " ".join(str(m) for m in (row.get("model_compatibility") or []))
        return all(token in hay.lower() for token in tokens)
    def matches_model(row):
        if not model: return True
        return model in (row.get("model_compatibility") or [])
    selected = [dict(p) for p in rows if (not language or p.get("language") == language) and matches_model(p) and matches(p)]
    selected.sort(key=lambda p: (not p.get("favorite"), p["name"].casefold(), p["id"]))
    return {"profiles": selected, "total": len(selected), "facets": facets, "import_status": import_status(), "root": str(library_root())}

def favorite(profile_id, enabled):
    with _LOCK:
        meta = profile(profile_id); meta["favorite"] = bool(enabled)
        atomic_write_json(profile_dir(profile_id) / "profile.json", meta)
    return {"ok": True, "favorite": bool(enabled)}

def binding(profile_id, *, require_transcript=True):
    meta = profile(profile_id)
    reviewed = meta.get("transcript_status") == "completed" and bool((meta.get("ref_text") or "").strip())
    if require_transcript and not reviewed:
        raise ProjectError("REFERENCE_REVIEW_REQUIRED", f'{meta["name"]}: review the machine reference transcript before cloning.')
    return {"profile": meta["name"], "profile_id": profile_id, "ref_wav": str(profile_dir(profile_id) / "audio.wav"),
            "ref_sha256": meta["audio_sha256"], "ref_text": meta.get("ref_text", "") if reviewed else "", "source_dir": str(profile_dir(profile_id)),
            "audio_s": meta["duration_s"], "profile_type": "library_reference", "transcript_source": meta.get("transcript_source", "moss_asr")}

def discover_english(source):
    root = Path(source).resolve()
    if root.name.casefold() != "english" or not root.is_dir():
        raise ProjectError("VOICE_SOURCE_INVALID", "Choose the existing English collection directory only.")
    rows, excluded, seen = [], [], set()
    for meta_path in sorted(root.rglob("metadata.json")):
        folder = meta_path.parent
        try:
            if not folder.resolve().is_relative_to(root): raise ValueError("Reference escapes the English collection")
            meta = read_json(meta_path)
            langs = {v.get("language") if isinstance(v, dict) else v for v in meta.get("verified_languages", [])}
            if meta.get("language") != "en" or "en" not in langs or "en" not in (meta.get("preview_languages") or []):
                raise ValueError("English preview language is not verified in metadata")
            pid = "en_" + meta["voice_id"]
            if not ID.fullmatch(pid) or pid in seen: raise ValueError("Missing, invalid or duplicate source voice ID")
            seen.add(pid)
            audio = folder / "preview_en.mp3"
            if not audio.is_file(): audio = folder / "preview.mp3"
            if not audio.is_file() or not audio.resolve().is_relative_to(root): raise ValueError("No English preview audio")
            rows.append({"id": pid, "folder": str(folder), "audio": str(audio), "meta": meta})
        except (ValueError, KeyError, OSError) as exc:
            excluded.append({"folder": str(folder), "reason": str(exc)})
    return {"source": str(root), "discovered": len(rows) + len(excluded), "eligible": rows, "excluded": excluded}

def validate_transcript(data, duration, allow_multi=False):
    text, segments = str(data.get("text") or "").strip(), data.get("segments") or []
    if len(text) < 5 or not segments: raise ValueError("Empty or too-short MOSS reference transcript")
    if sum(c.isalpha() and ord(c) < 128 for c in text) < sum(c.isalpha() for c in text) * .8:
        raise ValueError("Transcript is not predominantly English Latin text; language review required")
    for seg in segments:
        a, b = seg.get("start"), seg.get("end")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (a, b)) or not 0 <= a < b <= duration + .5 or not str(seg.get("text") or "").strip():
            raise ValueError("MOSS reference contains invalid timestamps or empty text")
    speakers = {str(seg.get("speaker")) for seg in segments if seg.get("speaker") is not None}
    if len(speakers) > 1 and not allow_multi: raise ValueError(f"MOSS detected {len(speakers)} speakers; reference review required")
    return text, len(speakers)

def complete_import(item, folder, result, source_sha, metadata_sha):
    """profile.json is published last, after audio and transcript validation."""
    info = wav_info(folder / "audio.wav")
    text, count = validate_transcript(result, info["duration_s"], allow_multi=True)
    m = item["meta"]
    audio_sha = hashlib.sha256((folder / "audio.wav").read_bytes()).hexdigest()
    previous = read_json(folder / "profile.json", {})
    if previous and previous.get("source_sha256") != source_sha:
        raise ProjectError("VOICE_SOURCE_CHANGED", "Source audio changed. Preserve the old reference and review before replacing it.")
    meta = {"schema_version": 1, "profile_id": item["id"], "name": m.get("voice_name") or Path(item["folder"]).name,
            **{k: m.get(k) or None for k in ("language", "locale", "description", *FACETS)},
            "tags": sorted({str(m[k]) for k in FACETS if m.get(k)}), **info, "ref_text": text, "transcript": text,
            "transcript_source": "moss_asr", "transcript_status": "completed" if count <= 1 else "needs_review", "human_verified": False,
            "review_reason": f"MOSS detected {count} speaker labels. Review the recording; diarization labels are not proof of multiple people." if count > 1 else None,
            "speaker_count": count, "profile_type": "library_reference", "source_path": item["folder"],
            "source_audio": item["audio"], "source_voice_id": m["voice_id"], "source_sha256": source_sha,
            "metadata_sha256": metadata_sha, "audio_sha256": audio_sha, "favorite": previous.get("favorite", False)}
    atomic_write_json(folder / "original-metadata.json", m)
    atomic_write_json(folder / "reference.transcript.json", result)
    atomic_write_json(folder / "profile.json", meta)
    return meta

def validate_assignments(mapping):
    if not isinstance(mapping, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in mapping.items()):
        raise ProjectError("VOICE_ASSIGNMENTS_INVALID", "Assignments must map speaker IDs to profile IDs.")
    known = {p["id"] for p in list_all()}
    return {"assignments": dict(mapping), "missing": sorted(set(mapping.values()) - known)}

def launch_import(source=r"E:\ElevenLabs Audio\English", limit=None, retry_failed=False, profile_ids=None):
    """CLI/script adapter; the worker owns discovery, checkpoints and one model load."""
    import os
    import subprocess
    from ..paths import load_config
    cfg = load_config()["asr"]["moss"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2]), "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1"}
    command = [cfg["python"], "-m", "forge.worker.voice_import", "--source", str(source)]
    if limit is not None: command += ["--limit", str(limit)]
    if retry_failed: command += ["--retry-failed"]
    for pid in profile_ids or []: command += ["--profile", pid]
    return subprocess.call(command, env=env)


def create_reference(name, language, wav, transcript, provenance, *, require_transcript=True):
    """Publish an uploaded reference in the existing managed profile schema."""
    import shutil
    import uuid
    from ..hashing import sha256_file

    name, transcript = name.strip(), transcript.strip()
    if not name or (require_transcript and not transcript):
        raise ProjectError("REFERENCE_TEXT_REQUIRED", "Provide a voice name and reference transcript.")
    if not wav.is_file() or sha256_file(wav) != provenance["sha256"]:
        raise ProjectError("REFERENCE_CHANGED", "Upload the reference again before saving.")
    key = "studio-" + uuid.uuid4().hex
    folder = profile_dir(key)
    with _LOCK:
        folder.mkdir(parents=True)
        shutil.copyfile(wav, folder / "audio.wav")
        meta = {"schema_version": 1, "profile_id": key, "name": name, "language": language,
                **wav_info(wav), "audio_sha256": provenance["sha256"],
                "source_sha256": provenance["source_sha256"], "source_audio": provenance["name"],
                "ref_text": transcript, "transcript": transcript, "transcript_status": "completed" if transcript else "not_provided",
                "transcript_source": "user_supplied" if transcript else "none", "profile_type": "library_reference", "tags": []}
        atomic_write_json(folder / "profile.json", meta)
    return meta


def reference_revision(meta):
    import json
    values = [meta.get(key) for key in ("audio_sha256", "ref_text", "transcript_status", "transcript_source")]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()


def update_reference_text(profile_id, text, expected_revision):
    from ..hashing import sha256_file
    from .studio_store import edit_lock

    folder = profile_dir(profile_id)
    with _LOCK, edit_lock(folder):
        meta = profile(profile_id)
        if reference_revision(meta) != expected_revision:
            raise ProjectError("REVISION_CONFLICT", "This voice profile changed. Re-select it before updating the transcript.")
        if sha256_file(folder / "audio.wav") != meta.get("audio_sha256"):
            raise ProjectError("REFERENCE_CHANGED", "The profile audio no longer matches its saved fingerprint.")
        text = text.strip()
        if not text or len(text) > 4000:
            raise ProjectError("REFERENCE_TEXT_REQUIRED", "Review and enter the complete reference transcript.")
        from ..manifest import iso_now
        import uuid

        atomic_write_json(folder / "reference-history" / (uuid.uuid4().hex + ".json"), meta)
        meta.update(ref_text=text, transcript=text, transcript_status="completed",
                    transcript_source="user_reviewed", reference_updated_at=iso_now())
        meta.pop("review_reason", None)
        atomic_write_json(folder / "profile.json", meta)
        return {**meta, "reference_revision": reference_revision(meta)}
