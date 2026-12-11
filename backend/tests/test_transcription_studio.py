"""Focused contracts for the standalone transcript boundary."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge import transcription_studio
from forge.atomicio import atomic_write_json
from forge.project import ProjectError


def test_file_start_does_not_publish_an_empty_success(tmp_path, monkeypatch):
    attempt = SimpleNamespace(folder=tmp_path)
    monkeypatch.setattr(transcription_studio, "_normalize", lambda *args: None)

    def transcribe(*args, **kwargs):
        atomic_write_json(args[6], {"segments": []})

    monkeypatch.setattr(transcription_studio.asr, "_transcribe_audio", transcribe)
    body = transcription_studio.Start(mode="file", engine="moss", language="hi")
    with pytest.raises(ProjectError, match="did not return timestamped speech"):
        transcription_studio._file(attempt, body, Path("fixture.wav"))
    assert not (tmp_path / "result.json").exists()


def test_moss_registry_allows_auto_hindi_and_english():
    for code in ("auto", "hi", "en", "zh"):
        assert transcription_studio.asr_engines.compatible("moss", "single", code)["id"] == "moss"
    with pytest.raises(ProjectError, match="does not support hi"):
        transcription_studio.asr_engines.compatible("sensevoice", "single", "hi")
