"""Copy saved legacy references to the local managed voice format.

Run with explicit source roots and application data. The default only inventories
and validates. Audio conversion requires FFmpeg; the application reads PCM WAV.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from forge.atomicio import atomic_write_json, read_json
from forge.hashing import sha256_file
from forge.tools import voice_library


def migrate(sources, data, apply):
    library = data / "voices"
    os.environ["FORGE_VOICE_LIBRARY_ROOT"] = str(library)
    library = library.resolve()
    if any(library.is_relative_to(source) or source.is_relative_to(library) for source in sources):
        raise ValueError("Source and destination libraries must be separate.")
    counts = dict(discovered=0, imported=0, duplicate=0, unavailable=0)
    known = set()
    for profile in voice_library.list_all():
        known.add(sha256_file(voice_library.profile_dir(profile["id"]) / "audio.wav"))
        if profile.get("source_sha256"):
            known.add(profile["source_sha256"])

    for source in sources:
        if not source.is_dir():
            print(f"Source directory unavailable: {source}", file=sys.stderr)
            continue
        for folder in sorted(source.iterdir()):
            if not folder.is_dir() or not ((folder / "profile.json").exists() or (folder / "audio.wav").exists()):
                continue
            counts["discovered"] += 1
            try:
                audio = (folder / "audio.wav").resolve(strict=True)
                metadata = (folder / "profile.json").resolve(strict=True)
                if not audio.is_relative_to(source) or not metadata.is_relative_to(source):
                    raise ValueError("Reference files must be inside the source library.")
                original = read_json(metadata)
                if not isinstance(original, dict):
                    raise ValueError("Invalid voice metadata.")
                name = original.get("name") or folder.name
                transcript = original.get("ref_text") or original.get("transcript")
                if not isinstance(name, str) or not name.strip() or not isinstance(transcript, str) or not transcript.strip():
                    raise ValueError("Missing profile name or saved reference transcript.")
                source_hash = sha256_file(audio)
                if source_hash in known:
                    counts["duplicate"] += 1
                    continue
                if apply:
                    library.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=library if apply else None) as temp:
                    stage = Path(temp) / "profile"
                    stage.mkdir()
                    wav = stage / "audio.wav"
                    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(audio),
                                    "-map", "0:a:0", "-c:a", "pcm_s16le", str(wav)],
                                   check=True, capture_output=True)
                    info = voice_library.wav_info(wav)
                    if not info["duration_s"]:
                        raise ValueError("Empty reference audio.")
                    audio_hash = sha256_file(wav)
                    if audio_hash in known:
                        counts["duplicate"] += 1
                        continue
                    key = "legacy-" + source_hash
                    target = voice_library.profile_dir(key)
                    fields = ("locale", "description", "created_at", "tags", *voice_library.FACETS)
                    profile = {field: original[field] for field in fields if field in original}
                    language = original.get("language")
                    profile.update(info, schema_version=1, profile_id=key, name=name.strip(),
                                   language=language if isinstance(language, str) and language.strip() else "und",
                                   ref_text=transcript, transcript=transcript,
                                   transcript_status=original.get("transcript_status") or "completed",
                                   transcript_source=original.get("transcript_source") or "legacy_saved",
                                   profile_type="library_reference", source_audio=audio.name,
                                   source_sha256=source_hash, audio_sha256=audio_hash,
                                   favorite=bool(original.get("favorite")))
                    if target.exists():
                        raise ValueError("Destination profile ID already exists with different or unavailable audio.")
                    if apply:
                        atomic_write_json(stage / "original-metadata.json", original)
                        atomic_write_json(stage / "profile.json", profile)
                        # Publish a complete profile at once. On Windows rename refuses to replace an existing directory.
                        stage.rename(target)
                    known.update((source_hash, audio_hash))
                    counts["imported"] += 1
            except (OSError, ValueError, wave.Error, subprocess.CalledProcessError) as exc:
                counts["unavailable"] += 1
                print(f"Reference {counts['discovered']} unavailable ({type(exc).__name__}).", file=sys.stderr)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    if not shutil.which("ffmpeg"):
        parser.error("FFmpeg is required to validate and normalize reference audio.")
    counts = migrate(list(dict.fromkeys(p.resolve() for p in options.source)), options.data.resolve(), options.apply)
    if not options.apply:
        counts["would_import"] = counts.pop("imported")
    print(json.dumps(counts))
