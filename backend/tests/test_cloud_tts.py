
import math
import struct
import wave

import pytest

from forge.errors import ProjectError
from forge.tools import cloud_tts, tts_config


def test_generic_speech_uses_openai_fields_and_converts_pcm(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE_PROJECTS_ROOT", str(tmp_path / "projects"))
    provider = cloud_tts.save_provider({"kind": "compatible", "name": "QA API",
                                        "base_url": "http://127.0.0.1:8200", "free_only": False})
    cloud_tts.manual_model(provider["id"], {"model": "test-speech", "voices": "sample", "format": "pcm"})
    (engine, model), = cloud_tts.engines()
    assert tts_config.options_for(engine, {})["builtin_voice"] == "sample"
    pcm = b"".join(struct.pack("<h", int(4000 * math.sin(i / 10))) for i in range(18000))

    def send(p, path, payload, **kwargs):
        assert p["kind"] == "compatible"
        assert path == "/audio/speech"
        assert payload == {"model": "test-speech", "input": "नमस्ते, यह एक परीक्षण है।",
                           "response_format": "pcm", "voice": "sample"}
        return pcm, "audio/pcm;rate=24000;channels=1"

    monkeypatch.setattr(cloud_tts, "_send", send)
    target = tmp_path / "sample.wav"
    assert cloud_tts.synthesize(model, "नमस्ते, यह एक परीक्षण है।", {"mode": "builtin", "builtin": "sample"}, {}, target) == 0.75
    with wave.open(str(target), "rb") as audio:
        assert (audio.getframerate(), audio.getnchannels(), audio.getnframes()) == (48000, 1, 36000)
    cloud_tts.remove_provider(provider["id"])
    assert cloud_tts.spec(engine) is None and target.is_file()


def test_free_route_checks_exact_pricing_before_upload(monkeypatch, tmp_path):
    model = {"server": cloud_tts.OPENROUTER, "provider_id": "test", "model_id": "test/speech:free",
             "endpoint": "verified-provider", "available": True, "free": True, "cloning": True,
             "formats": ["pcm"], "settings_schema": {}, "builtin_voices": []}
    provider = {"base_url": cloud_tts.OPENROUTER, "kind": "openrouter", "free_only": True}
    monkeypatch.setattr(cloud_tts, "_provider", lambda _: provider)
    monkeypatch.setattr(cloud_tts, "_priced_endpoints", lambda *args: {"verified-provider": {"prompt": "0.0001"}})
    monkeypatch.setattr(cloud_tts, "_send", lambda *a, **k: pytest.fail("An ineligible route received a synthesis request."))
    with pytest.raises(ProjectError, match="CLOUD_PRICE_CHANGED"):
        cloud_tts.synthesize(model, "hello", {"mode": "clone"}, {}, tmp_path / "unpublished.wav")


def test_endpoint_metadata_uses_inline_reference_capability():
    model = {
        "input_modalities": [{"type": "audio", "supported_inputs": {"references": {"min": 1}}}],
        "output_modalities": [{"type": "speech", "languages": ["hi-IN"],
                               "supported_parameters": {"voice": {"values": ["one", "two"]},
                                                        "response_format": {"values": ["pcm", "flac"]}}}],
    }
    assert cloud_tts._endpoint_sets(model) == (["one", "two"], ["pcm"], True, ["hi-IN"], None)



def test_refresh_persists_discovered_models(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE_PROJECTS_ROOT", str(tmp_path / "projects"))
    p = cloud_tts.save_provider({"kind": "compatible", "name": "QA", "base_url": "http://localhost:8123"})
    monkeypatch.setattr(cloud_tts, "_discover", lambda _: [cloud_tts._model("discovered")])
    assert cloud_tts.refresh(p["id"])["message"] == "Found 1 models."
    (_, entry), = cloud_tts.engines()
    assert entry["model_id"] == "discovered" and not entry["available"]



def test_clean_registry_exposes_openrouter_before_any_models(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE_PROJECTS_ROOT", str(tmp_path / "projects"))
    (provider,) = cloud_tts.providers()
    assert provider["id"] == "openrouter"
    assert provider["base_url"] == cloud_tts.OPENROUTER
    assert not provider["configured"] and provider["model_count"] == 0
    assert list(cloud_tts.engines()) == []


def test_manual_free_fish_verifies_route_without_catalog(monkeypatch, tmp_path):
    monkeypatch.setenv("FORGE_PROJECTS_ROOT", str(tmp_path / "projects"))
    provider = cloud_tts.save_provider(
        {"id": "openrouter", "kind": "openrouter", "base_url": cloud_tts.OPENROUTER,
         "name": "OpenRouter", "free_only": True}
    )
    monkeypatch.setattr(cloud_tts, "_json", lambda *args: {"data": {"endpoints": []}})
    monkeypatch.setattr(cloud_tts, "_priced_endpoints", lambda *args: {"fish-audio": {"prompt": "0"}})
    cloud_tts.manual_model(provider["id"], {"model": "fish-audio/s3-pro:free", "format": "mp3"})
    monkeypatch.setattr(cloud_tts, "_has_key", lambda _: True)
    (_, spec), = cloud_tts.engines()
    assert spec["available"] and spec["free"] and spec["cloning"]
    assert spec["builtin_voices"] == ["Provider default"]
