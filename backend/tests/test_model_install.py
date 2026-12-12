"""Model install manifest, downloader, import and job lifecycle.

No test downloads from the internet: the transport is replaced with an
in-memory response, while hashing, resume offsets and staging rules run for real.
"""
from __future__ import annotations

import hashlib
import io
import time
from pathlib import Path

import pytest

from forge import install_jobs, install_state, installer, model_config, model_registry

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    (tmp_path / "projects").mkdir()
    (tmp_path / "models").mkdir()
    (tmp_path / "configs").mkdir()
    config = tmp_path / "configs" / "prepare.toml"
    config.write_text((BACKEND / "configs" / "default.toml").read_text(encoding="utf-8"),
                      encoding="utf-8")
    monkeypatch.setenv("FORGE_PACKAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("FORGE_PROJECTS_ROOT", str(tmp_path / "projects"))
    monkeypatch.setenv("FORGE_CONFIG", str(config))
    monkeypatch.setattr(install_jobs, "_JOBS", {})
    monkeypatch.setattr(install_jobs, "_LOADED", True)
    return tmp_path


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, *, status: int = 200, url: str = "https://huggingface.co/x"):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))}
        self._url = url

    def geturl(self) -> str:
        return self._url


def _manifest_entries() -> list[dict]:
    return model_registry.manifest_models()


def test_manifest_is_pinned_and_complete():
    entries = _manifest_entries()
    assert len(entries) >= 10
    assert len({entry["id"] for entry in entries}) == len(entries)
    for entry in entries:
        status = entry.get("status")
        assert status in ("installable", "import-only", "catalog-only"), entry["id"]
        if status == "installable":
            files = entry.get("files") or []
            assert files, f"{entry['id']} is installable without files"
            total = 0
            for item in files:
                assert item.get("size", 0) > 0, item
                assert len(str(item.get("sha256") or "")) == 64, item
                installer._validate_url(str(item["url"]))
                total += int(item["size"])
            assert int(entry.get("download_bytes") or total) == total
        else:
            assert not (entry.get("files") or []), f"{entry['id']} must not fake files"
        assert entry.get("license"), entry["id"]


def test_download_writes_hashes_and_resumes(env, monkeypatch):
    payload = b"dubcraft-model-test" * 5000
    item = {"path": "model.bin", "dest": "Demo/model.bin", "url": "https://huggingface.co/x",
            "size": len(payload), "sha256": _sha(payload)}
    staging = env / "models" / ".staging" / "demo"
    staging.mkdir(parents=True)
    calls: list[dict] = []

    def fake_open(_url, headers=None):
        calls.append(dict(headers or {}))
        offset = 0
        value = (headers or {}).get("Range")
        if value:
            offset = int(value.split("=")[1].rstrip("-"))
        return FakeResponse(payload[offset:], status=206 if offset else 200)

    monkeypatch.setattr(installer, "_open", fake_open)
    state = {"done": 0, "file_done": 0, "total": len(payload)}
    installer._download_file(item, staging, "demo", state, lambda _event: None,
                             lambda: False, lambda: False)
    target = staging / "Demo" / "model.bin"
    assert target.read_bytes() == payload
    assert state["done"] == len(payload)

    # A truncated .part resumes with a Range header and finishes correctly.
    target.replace(target.with_name(target.name + ".part"))
    with target.with_name(target.name + ".part").open("r+b") as handle:
        handle.truncate(len(payload) // 3)
    calls.clear()
    installer._download_file(item, staging, "demo", {"done": 0, "file_done": 0, "total": len(payload)},
                             lambda _event: None, lambda: False, lambda: False)
    assert target.read_bytes() == payload
    assert calls and calls[0].get("Range")


def test_download_rejects_a_bad_hash_and_keeps_nothing(env, monkeypatch):
    payload = b"correct bytes"
    item = {"path": "model.bin", "dest": "Demo/model.bin", "url": "https://huggingface.co/x",
            "size": len(payload), "sha256": _sha(b"different")}
    staging = env / "models" / ".staging" / "demo"
    staging.mkdir(parents=True)
    monkeypatch.setattr(installer, "_open", lambda *_a, **_k: FakeResponse(payload))
    with pytest.raises(installer.InstallError) as caught:
        installer._download_file(item, staging, "demo", {"done": 0, "file_done": 0, "total": len(payload)},
                                 lambda _event: None, lambda: False, lambda: False)
    assert caught.value.code == "MODEL_HASH_MISMATCH"
    assert not (staging / "Demo" / "model.bin").exists()
    assert not (staging / "Demo" / "model.bin.part").exists()


def test_download_skips_a_target_that_already_matches(env, monkeypatch):
    payload = b"already installed"
    item = {"path": "model.bin", "dest": "Demo/model.bin", "url": "https://huggingface.co/x",
            "size": len(payload), "sha256": _sha(payload)}
    target = env / "models" / "Demo" / "model.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(payload)
    staging = env / "models" / ".staging" / "demo"
    staging.mkdir(parents=True)
    monkeypatch.setattr(installer, "_open", lambda *_a, **_k: pytest.fail("must not download"))

    def cancel():
        return False

    installer._download_file(item, staging, "demo", {"done": 0, "file_done": 0, "total": len(payload)},
                             lambda _event: None, cancel, cancel)
    assert target.read_bytes() == payload


def test_install_state_ledger_and_integrity(env):
    data = b"weights"
    entry = {"id": "demo", "status": "installable", "display": "Demo",
             "files": [{"path": "model.bin", "dest": "Demo/model.bin", "size": len(data),
                        "sha256": _sha(data)}],
             "config": {"paths.demo_model": "{models}/Demo"},
             "runtime": {"kind": "none"}}
    target = env / "models" / "Demo" / "model.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    assert install_state.state(entry)["status"] == "detected"
    install_state.record("demo", {"owned": True, "runtime_state": "not-required",
                                  "files": [{"path": str(target), "size": len(data),
                                             "sha256": _sha(data)}],
                                  "health": {"state": "files-verified"}})
    assert install_state.state(entry)["status"] == "installed-untested"
    assert install_state.verify(entry, deep=True)["ok"]
    target.write_bytes(b"x")
    assert install_state.state(entry)["status"] == "needs-repair"
    assert not install_state.verify(entry, deep=True)["ok"]


def test_import_matches_an_existing_folder_and_writes_config(env):
    data = b"alpha"
    nested = b"beta"
    entry = {"id": "demo", "status": "installable", "display": "Demo",
             "files": [
                 {"path": "a.txt", "dest": "Demo/a.txt", "size": len(data), "sha256": _sha(data)},
                 {"path": "b.txt", "dest": "Demo/sub/b.txt", "size": len(nested), "sha256": _sha(nested)},
             ],
             "config": {"paths.demo_model": "{models}/Demo",
                        "paths.demo_python": "{data}/runtimes/demo/Scripts/python.exe"},
             "runtime": {"kind": "venv", "name": "demo"}}
    source = env / "external" / "Demo"
    (source / "sub").mkdir(parents=True)
    (source / ".venv" / "Scripts").mkdir(parents=True)
    (source / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (source / "a.txt").write_bytes(data)
    (source / "sub" / "b.txt").write_bytes(nested)
    result = installer.import_existing(entry, str(source))
    assert result["matched"] == 2
    assert result["roots"] == {"Demo": str(source)}
    assert model_config.value("paths.demo_model") == str(source)
    python = source / ".venv" / "Scripts" / "python.exe"
    assert model_config.value("paths.demo_python") == str(python)
    row = install_state.row("demo")
    assert row["owned"] is False and row["imported"] is True
    assert row["runtime_state"] == "ready" and row["runtime"]["python"] == str(python)


def test_imported_files_are_verified_from_the_ledger(env):
    data = b"external weights"
    source = env / "external-model" / "model.bin"
    source.parent.mkdir(parents=True)
    source.write_bytes(data)
    entry = {"id": "demo", "status": "installable", "display": "Demo",
             "files": [{"path": "model.bin", "dest": "Demo/model.bin", "size": len(data),
                        "sha256": _sha(data)}],
             "config": {}, "runtime": {"kind": "none"}}
    install_state.record("demo", {"owned": False, "imported": True, "root": str(source.parent),
                                  "files": [{"path": str(source), "size": len(data),
                                             "sha256": _sha(data)}],
                                  "runtime_state": "external",
                                  "health": {"state": "files-verified"}})
    assert install_state.verify(entry, deep=True)["ok"]
    assert install_state.state(entry)["status"] == "installed-untested"
    source.unlink()
    assert install_state.state(entry)["status"] == "needs-repair"


def test_import_refuses_an_incomplete_folder(env):
    entry = {"id": "demo", "status": "installable", "display": "Demo",
             "files": [{"path": "a.bin", "dest": "Demo/a.bin", "size": 3, "sha256": _sha(b"abc")}],
             "config": {}, "runtime": {"kind": "none"}}
    source = env / "external"
    source.mkdir()
    with pytest.raises(installer.InstallError) as caught:
        installer.import_existing(entry, str(source))
    assert caught.value.code == "MODEL_IMPORT_INCOMPLETE"


def test_install_rejects_unaccepted_licences(env):
    entry = {"id": "demo", "status": "installable", "display": "Demo",
             "license": "Other", "license_acceptance": True, "files": [], "runtime": {}}
    with pytest.raises(installer.InstallError) as caught:
        installer.preflight(entry, license_accepted=False)
    assert caught.value.code == "MODEL_LICENSE_REQUIRED"


def test_url_allowlist_and_scheme():
    for url in ("http://huggingface.co/x", "https://127.0.0.1/x",
                "https://huggingface.co:8443/x", "https://example.com/x"):
        with pytest.raises(installer.InstallError):
            installer._validate_url(url)
    installer._validate_url("https://huggingface.co/Ekam/Libra-TTS/resolve/main/config.json")
    installer._validate_url("https://cdn-lfs-us-1.hf.co/x")


def test_config_edits_preserve_comments_and_other_sections(env):
    config = Path(model_config.config_path())
    config.write_text("# keep me\n[paths]\n# a comment\nother = \"x\"\n\n[asr.sensevoice]\nmodel = \"old\"\n",
                      encoding="utf-8")
    model_config.apply({"paths.demo": "C:\\Models\\Demo", "asr.sensevoice.model": "C:\\New"})
    text = config.read_text(encoding="utf-8")
    assert "# keep me" in text and "# a comment" in text
    assert 'other = "x"' in text
    assert model_config.value("paths.demo") == "C:\\Models\\Demo"
    assert model_config.value("asr.sensevoice.model") == "C:\\New"
    model_config.remove({"asr.sensevoice.model": "C:\\New"})
    assert model_config.value("asr.sensevoice.model") is None
    assert model_config.value("paths.demo") == "C:\\Models\\Demo"


def test_install_job_runs_and_records_progress(env, monkeypatch):
    def fake_install(entry, *, license_accepted=False, progress=None, should_cancel=None,
                     should_pause=None, log=None):
        progress({"stage": "download", "bytes": 5, "total": 10, "file": "model.bin"})
        return {"model": entry["id"], "status": "installed-untested"}

    monkeypatch.setattr(installer, "install", fake_install)
    job = install_jobs.start("libra")
    deadline = time.time() + 10
    while time.time() < deadline:
        current = install_jobs.job(job["id"])
        if current["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert current["status"] == "completed"
    assert current["percent"] == 100.0
    assert current["result"]["status"] == "installed-untested"


def test_install_job_rejects_unknown_and_non_installable(env):
    with pytest.raises(install_jobs.JobError):
        install_jobs.start("nope")
    with pytest.raises(install_jobs.JobError):
        install_jobs.start("omnivoice")


def test_install_api_routes(env, monkeypatch):
    from forge import prepare_api
    from support import Server

    monkeypatch.setattr(installer, "install", lambda entry, **kwargs: {
        "model": entry["id"], "status": "installed-untested"})
    server = Server(prepare_api.app)
    status, body = server.get("/api/models/install/status")
    assert status == 200, body
    assert body["counts"], body
    assert body["storage"] == str(env / "models")
    assert body["manifest"]["count"] >= 10

    status, body = server.post("/api/models/libra/install", {"license_accepted": False})
    assert status == 200, body
    job_id = body["job"]["id"]
    deadline = time.time() + 10
    while time.time() < deadline:
        status, body = server.get(f"/api/models/install/jobs/{job_id}")
        if body["job"]["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert body["job"]["status"] == "completed", body

    status, body = server.post("/api/models/omnivoice/install", {})
    assert status == 409, body
    status, body = server.post("/api/models/not-a-model/install", {})
    assert status == 404, body
    status, body = server.delete("/api/models/not-a-model/install")
    assert status == 404, body


def test_maya2_model_id_is_not_treated_as_a_path(env):
    from forge.paths import load_config

    config = Path(model_config.config_path())
    config.write_text('[paths]\nmaya2_model_id = "maya-research/maya2-native"\n', encoding="utf-8")
    assert load_config()["paths"]["maya2_model_id"] == "maya-research/maya2-native"
    config.write_text('[paths]\nmaya2_model_id = "D:/Models/Maya2Native/model"\n', encoding="utf-8")
    assert load_config()["paths"]["maya2_model_id"] == "D:/Models/Maya2Native/model"
