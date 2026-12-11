from forge import fish_runtime, model_runtime, prepare_api, production_api
from forge.atomicio import atomic_write_json
from forge.hashing import sha256_file
from forge.tools import tts


def test_take_numbers_survive_archive_and_restore(tmp_path):
    line = "L500003"
    wave = tts._audio_path(tmp_path, line)
    wave.parent.mkdir(parents=True)
    source = b"valid fixture bytes" * 10
    wave.write_bytes(source)
    first = {"line_id": line, "created_at": "2026-01-01T00:00:00",
             "wav_sha256": sha256_file(wave), "text_sha256": "script", "status": "generated"}
    atomic_write_json(tts._take_path(tmp_path, line), first)
    tts.archive_current(tmp_path, line)
    wave.write_bytes(source + b"take two")
    second = {**first, "created_at": "2026-01-01T00:00:01",
              "wav_sha256": sha256_file(wave), "generation_id": "second"}
    tts._number_new_take(tmp_path, line, second)
    atomic_write_json(tts._take_path(tmp_path, line), second)
    catalog = tts.take_catalog(tmp_path, line, second)
    assert [entry["take_number"] for entry in catalog] == [1, 2]
    assert all(production_api._usable_take(entry, "script") for entry in catalog)
    assert not production_api._usable_take(catalog[0], "changed script")
    tts.archive_current(tmp_path, line)
    wave.write_bytes(source)
    restored = {**catalog[0]["meta"], "generation_id": "restored-new-run"}
    atomic_write_json(tts._take_path(tmp_path, line), restored)
    tts.archive_current(tmp_path, line)
    assert len(list((tmp_path / "takes/history" / line).iterdir())) == 2
    catalog = tts.take_catalog(tmp_path, line, restored)
    assert [(entry["take_number"], entry["restore_id"] is None) for entry in catalog] == [(1, True), (2, False)]
    catalog[1]["audio"].write_bytes(b"corrupted" * 20)
    assert not production_api._usable_take(catalog[1], "script")


def test_batch_releases_only_the_incompatible_owned_runtime(monkeypatch):
    released = []
    monkeypatch.setattr(model_runtime, "unload", lambda: released.append("vox"))
    monkeypatch.setattr(fish_runtime, "unload", lambda: released.append("fish"))
    monkeypatch.setattr(model_runtime, "owned_tts", lambda: {"voxcpm2": {"pid": 10}})
    with model_runtime.generation_runtime("voxcpm2"):
        assert released == []
    with model_runtime.generation_runtime("libra"):
        assert released == ["vox"]
    assert released == ["vox"]

def test_cleanup_ignores_plain_media_preparation(monkeypatch):
    from forge import hardware

    monkeypatch.setattr(prepare_api, "_running_jobs", lambda: [
        {"job_id": "media", "slug": "fixture", "tool": "stage.prepare_input"}
    ])
    def wrong_job(_job):
        raise AssertionError("Force Cleanup targeted a non-AI job")

    monkeypatch.setattr(prepare_api, "_cancel_owned", wrong_job)
    monkeypatch.setattr(model_runtime, "owned_tts", dict)
    monkeypatch.setattr(hardware, "resource_usage", dict)
    result = prepare_api.force_cleanup()
    assert result["cancel_requested"] == 0 and result["jobs_remaining"] == []
