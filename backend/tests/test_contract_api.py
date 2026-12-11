"""Contract tests for the native DubForge API (audit Q-01, B-02..B-07, B-11).

The suite runs the real application on a loopback socket, against a temporary
project store (see ``conftest.py``). Nothing here needs model weights, a GPU or
the legacy workspace. Inference is never invoked; where the audit asked for
behaviour that needs a model, the test asserts the structured refusal instead.

Coverage:
* every literal route the native UI calls exists;
* the OpenAPI route inventory matches a committed snapshot;
* the error vocabulary is machine-readable (400/404/409/422/501, no 500);
* ``/editor`` is honest about the deferred fit plan;
* QC inspects real stored artifacts and writes a report;
* jobs survive a restart and interrupted jobs are not reported as successful;
* script edit -> revisions -> restore works on an unmanaged project;
* take approval and metadata are persisted;
* voice library create/update/favorite/usage/safe-delete;
* cooperative cancellation terminates the child process.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path

import pytest

from forge import events, job_control, job_history
from forge.paths import projects_root
from forge.prepare_api import app
from forge.tools import common
from forge.project import ProjectError

from support import REPO, Server, project, wav

SNAPSHOT = Path(__file__).with_name("openapi_snapshot.json")


@pytest.fixture(scope="session")
def server():
    running = Server(app)
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture
def slug() -> str:
    import uuid

    return f"contract-{uuid.uuid4().hex[:10]}"


def openapi_paths() -> dict[str, set[str]]:
    schema = app.openapi()
    return {path: {method.upper() for method in methods}
            for path, methods in schema["paths"].items()}


# --------------------------------------------------------------- route parity
def test_every_ui_route_literal_is_registered():
    sources = [path for path in (REPO / "crates/ui-egui/src").rglob("*.rs")
               if "dubforge" in path.name or "dubforge" in path.parent.name]
    assert sources, "DubForge UI sources not found"
    literals = set()
    for path in sources:
        text = path.read_text(encoding="utf-8", errors="replace")
        literals.update(re.findall(r'"(/api/[^"{}]+)"', text))
    literals.discard("/api/")
    registered = openapi_paths()
    missing = sorted(literal for literal in literals if literal not in registered)
    assert not missing, f"UI calls routes the backend does not serve: {missing}"

    # Dynamic suffixes assembled at runtime (`format!("/api/projects/{slug}/{suffix}")`).
    dynamic = [
        ("/api/projects/{slug}/editor", "GET"),
        ("/api/projects/{slug}/segments", "GET"),
        ("/api/projects/{slug}/speakers", "GET"),
        ("/api/projects/{slug}/voice-assignments", "GET"),
        ("/api/projects/{slug}/voice-assignments", "POST"),
        ("/api/projects/{slug}/analysis/visual", "GET"),
        ("/api/projects/{slug}/analysis/visual", "POST"),
        ("/api/projects/{slug}/analysis/visual/{block_id}/range", "PUT"),
        ("/api/projects/{slug}/analysis/cancel", "POST"),
        ("/api/projects/{slug}/script", "GET"),
        ("/api/projects/{slug}/takes", "GET"),
        ("/api/projects/{slug}/takes/{lid}/history", "GET"),
        ("/api/projects/{slug}/takes/{lid}/history/{take_id}/restore", "POST"),
        ("/api/projects/{slug}/tts/config", "GET"),
        ("/api/projects/{slug}/tts/generate", "POST"),
        ("/api/projects/{slug}/tts/regenerate", "POST"),
        ("/api/projects/{slug}/settings", "POST"),
        ("/api/projects/{slug}/prepare/settings", "POST"),
        ("/api/projects/{slug}/prepare/transcript/{line_id}", "PUT"),
        ("/api/projects/{slug}/prepare/remove-stem/{role}", "POST"),
        ("/api/projects/{slug}/stages/prepare_input/run", "POST"),
        ("/api/projects/{slug}/stages/separation/run", "POST"),
        ("/api/projects/{slug}/stages/transcribe_review/run", "POST"),
        ("/api/projects/{slug}/stages/final_segments/run", "POST"),
        ("/api/projects/{slug}/script/exchange/export", "POST"),
        ("/api/projects/{slug}/script/exchange/validate", "POST"),
        ("/api/projects/{slug}/script/exchange/save", "POST"),
        # Audit B-03: the UI renders these buttons, so they must answer.
        ("/api/projects/{slug}/stages/timing_validate/run", "POST"),
        ("/api/projects/{slug}/stages/timing_apply/run", "POST"),
    ]
    for path, method in dynamic:
        assert method in registered.get(path, set()), f"missing {method} {path}"


def test_openapi_route_snapshot():
    """A changed route inventory must be an explicit, reviewable change.

    Regenerate with ``DUBFORGE_UPDATE_OPENAPI=1 python -m pytest -k openapi``
    and commit the snapshot with the change that caused it.
    """
    import os

    current = {path: sorted(methods) for path, methods in sorted(openapi_paths().items())}
    if os.environ.get("DUBFORGE_UPDATE_OPENAPI") == "1":
        SNAPSHOT.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
        return
    if not SNAPSHOT.is_file():
        SNAPSHOT.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
        pytest.fail("openapi_snapshot.json was missing and has been created; review and commit it")
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    added = sorted(set(current) - set(expected))
    removed = sorted(set(expected) - set(current))
    changed = sorted(path for path in set(current) & set(expected) if current[path] != expected[path])
    assert not (added or removed or changed), (
        "route inventory changed; update openapi_snapshot.json in the same commit\n"
        f"added={added}\nremoved={removed}\nchanged={changed}")


# ------------------------------------------------------------------- system
def test_health_and_capabilities(server):
    status, body = server.get("/api/health")
    assert status == 200 and body["ok"] is True and body["service"] == "dubforge-studio"

    status, manifest = server.get("/api/capabilities")
    assert status == 200
    assert "fit.validate" in manifest["deferred"]
    assert manifest["deferred"]["export.premiere"]["deferred"] is True
    # Nothing may be advertised as implemented and deferred at once.
    assert not set(manifest["implemented"]) & set(manifest["deferred"])


def test_capability_manifest_is_self_consistent(server):
    from forge.capabilities import DEFERRED, DeferredError

    status, manifest = server.get("/api/capabilities")
    assert status == 200
    for key in manifest["deferred"]:
        assert key in DEFERRED, f"{key} is described but not declared"
        error = DeferredError(key)
        assert error.http_status == 501 and error.code == "CAPABILITY_DEFERRED"
        assert error.as_dict()["milestone"], f"{key} must name its milestone"
    # Every deferred entry must carry a reason a user can act on.
    for key, spec in DEFERRED.items():
        assert spec.get("reason") and spec.get("milestone"), key


def test_deferred_export_and_mix_routes_are_explicit(server, slug):
    project(projects_root(), slug)
    for route in ("render/settings", "export/settings"):
        status, body = server.get(f"/api/projects/{slug}/{route}")
        assert status == 501 and body["code"] == "CAPABILITY_DEFERRED", route
    status, body = server.post(f"/api/projects/{slug}/render/settings")
    assert status == 501


def test_integrity_and_qc_agree_on_scope(server, slug):
    folder = project(projects_root(), slug)
    status, report = server.get(f"/api/projects/{slug}/integrity")
    assert status == 200 and report["scope"] == "stored-artifacts"
    assert report["deferred"]["capability"] == "qc.verify"
    checks = {check["id"] for check in report["checks"]}
    assert {"artifacts.manifest", "source.video", "takes.audio", "state.job"} <= checks


def test_models_registry_and_parameter_validation(server):
    status, body = server.get("/api/models")
    assert status == 200 and body["count"] == len(body["models"])
    for row in body["models"]:
        assert {"id", "category", "capabilities", "state", "evaluation"} <= set(row)

    status, body = server.post("/api/models/recommend",
                               {"task": "not-a-task", "profile": "balanced"})
    assert status == 200 and "error" in body

    status, body = server.post("/api/models/validate",
                               {"model_id": "voxcpm2", "values": {"seed": 5, "bogus": 1}})
    assert status == 200 and body["ok"] is False and body["code"] == "MODEL_PARAMETER_UNKNOWN"

    status, body = server.get("/api/system/setup")
    assert status == 200 and "checks" in body and "hardware" in body


def test_model_storage_directory_keeps_existing_files(server, tmp_path):
    from forge.paths import _normalise_paths

    directory = tmp_path / "共享 models"
    directory.mkdir()
    weights = directory / "voice.onnx"
    weights.write_bytes(b"fixtures stay where the user stored them")
    status, body = server.put("/api/system/model-storage", {"directory": str(directory)})
    assert status == 200 and Path(body["directory"]) == directory
    try:
        assert Path(_normalise_paths({"models": [{"path": "models/voice.onnx"}]})["models"][0]["path"]) == weights
        absolute = str(tmp_path / "external.onnx")
        assert _normalise_paths({"models": [{"path": absolute}]})["models"][0]["path"] == absolute
        status, body = server.put("/api/system/model-storage", {"directory": "relative"})
        assert status == 400 and body["code"] == "MODEL_STORAGE_INVALID"
    finally:
        status, body = server.put("/api/system/model-storage", {"directory": None})
    assert status == 200 and Path(body["directory"]) != directory
    assert weights.is_file()


def test_custom_descriptor_cannot_advertise_runnable_model(monkeypatch, tmp_path):
    from forge import model_registry

    monkeypatch.setattr(model_registry, "package_root", lambda: tmp_path)
    directory = tmp_path / "models.d"
    directory.mkdir()
    (directory / "catalog.toml").write_text(
        '[[model]]\nid="copied-label"\nadapter="tts_engines"\ninstalled=true\npath="not-installed"\n', encoding="utf-8")
    row, = model_registry._custom_descriptors()
    assert row["installation"]["installed"] is False
    assert row["state"]["status"] == "catalog-only"
    assert row["state"]["selectable"] is False


# ------------------------------------------------------------------- project
def test_missing_project_is_a_real_404(server, slug):
    status, body = server.get(f"/api/projects/{slug}")
    assert status == 404 and body["code"] == "PROJECT_NOT_FOUND" and body["next_action"]

    status, body = server.get("/api/projects/Not%20A%20Slug")
    assert status in (400, 404) and body.get("code") in {"PROJECT_SLUG_INVALID", "PROJECT_NOT_FOUND"}


def test_editor_declares_deferred_fit(server, slug):
    project(projects_root(), slug)
    status, body = server.get(f"/api/projects/{slug}/editor")
    assert status == 200
    assert body["available"] is False and body["owner"] == "FilmCraft"
    assert body["fit"]["deferred"] is True and body["fit"]["segments"] == []
    assert "fit" in body["fit"]["capability"]


def test_deferred_stages_answer_501_not_404(server, slug):
    project(projects_root(), slug)
    for route in ("stages/timing_validate/run", "stages/timing_apply/run"):
        status, body = server.post(f"/api/projects/{slug}/{route}")
        assert status == 501, route
        assert body["code"] == "CAPABILITY_DEFERRED" and body["deferred"] is True
        assert body["milestone"] and body["next_action"]


def test_qc_checks_artifacts_and_writes_report(server, slug):
    folder = project(projects_root(), slug)
    wav(folder / "takes" / "audio" / "L000001.wav")
    (folder / "takes" / "L000001.json").write_text(json.dumps({
        "line_id": "L000001", "status": "generated", "wav_sha256": None}), encoding="utf-8")
    status, report = server.get(f"/api/projects/{slug}/qc")
    assert status == 200 and report["ok"] is True
    checks = {check["id"]: check for check in report["checks"]}
    assert checks["takes.audio"]["status"] == "pass"
    assert report["deferred"]["deferred"] is True
    status, written = server.post(f"/api/projects/{slug}/qc/verify")
    assert status == 200 and written["ok"] is True
    assert (folder / "exports" / "qc.json").is_file()


def test_job_control_refuses_idle_and_unsupported_pause(server, slug):
    folder = project(projects_root(), slug)
    status, body = server.post(f"/api/projects/{slug}/jobs/control", {"action": "cancel"})
    assert status == 400 and body["code"] == "JOB_NOT_RUNNING"
    status, _ = server.post(f"/api/projects/{slug}/jobs/control", {"action": "explode"})
    assert status == 422  # schema validation, not a silent no-op

    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    state.update(stage="separating", status="running")
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    status, body = server.post(f"/api/projects/{slug}/jobs/control",
                               {"action": "cancel", "job_id": "older-job"})
    assert status == 400 and body["code"] == "JOB_NOT_RUNNING"
    assert not (folder / "work/jobs/control.json").is_file()
    status, body = server.post(f"/api/projects/{slug}/jobs/control", {"action": "pause"})
    assert status == 400 and body["code"] == "JOB_CONTROL_UNSUPPORTED"
    status, body = server.post(f"/api/projects/{slug}/jobs/control", {"action": "cancel"})
    assert status == 200 and body["requested"] == "cancel"
    assert job_control.control(slug) == "cancel"


def test_job_history_survives_and_is_not_optimistic(server, slug):
    project(projects_root(), slug)
    job_id = f"contract-job-{slug}"
    job_history.record({"job_id": job_id, "slug": slug, "tool": "stage.separation",
                        "status": "running", "started_at": "2026-01-01T00:00:00"})
    # A record still marked running cannot have survived a restart: it is
    # reported as interrupted with an explicit reason, never as success.
    changed = job_history.reconcile_interrupted()
    assert job_id in changed
    status, body = server.get("/api/jobs/history")
    row = next(row for row in body["jobs"] if row["job_id"] == job_id)
    assert row["status"] == "interrupted" and row["error"]["code"] == "INTERRUPTED"
    status, body = server.get("/api/jobs")
    assert any(row["job_id"] == job_id for row in body["jobs"])
    status, body = server.get(f"/api/projects/{slug}/jobs")
    assert status == 200 and any(row["job_id"] == job_id for row in body["jobs"])
    # Unknown projects stay a structured 404 rather than an empty list.
    status, body = server.get(f"/api/projects/{slug}-missing/jobs")
    assert status == 404 and body["code"] == "PROJECT_NOT_FOUND"


def test_script_edit_revisions_and_restore(server, slug):
    folder = project(projects_root(), slug)
    (folder / "work" / "segments" / "scene_001.json").write_text(json.dumps({
        "scene_id": "scene_001",
        "lines": [{"line_id": "L000001", "scene_id": "scene_001", "speaker_ref": "S1",
                   "source_text": "hello", "start": 0.0, "end": 1.0, "duration": 1.0}],
    }, ensure_ascii=False), encoding="utf-8")
    (folder / "work" / "script" / "revisions" / "0.json").write_text(
        json.dumps({"schema_version": "1.0", "revision": 0, "lines": []}), encoding="utf-8")

    status, body = server.put(f"/api/projects/{slug}/script/line/L000001",
                              {"target_text": "नमस्ते", "expected_revision": 0})
    assert status == 200, body
    assert body["revision"] == 1

    status, body = server.get(f"/api/projects/{slug}/script")
    assert status == 200 and body["script"]["lines"][0]["target_text"] == "नमस्ते"

    status, body = server.get(f"/api/projects/{slug}/script/revisions")
    assert status == 200 and body["current"] == 1

    status, body = server.post(f"/api/projects/{slug}/script/revisions/0/restore",
                               {"expected_revision": 1})
    assert status == 200 and body["revision"] == 2

    status, body = server.get(f"/api/projects/{slug}/script/export")
    assert status == 200 and body["lines"][0]["line_id"] == "L000001"


def test_recovery_from_a_failed_separation_the_project_is_not_stuck(server, slug):
    """Audit Q-06: the real project is stuck in exactly this state.

    A stale owner lock plus a ``running`` state from a dead process must be
    reported as interrupted, keep the original error, and be reclaimable by the
    next run. Nothing here infers success from stale files.
    """
    folder = project(projects_root(), slug)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    state.update(stage="separating", status="running")
    state["errors"] = [{"code": "SEPARATION_FAILED", "reason": "UVR exited 2",
                        "at": "2026-01-01T00:00:00", "resolved": False}]
    state["job"] = {"run_id": "dead-run", "tool": "stage.separation", "pid": 999_999}
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    jobs = folder / "work" / "jobs"
    (jobs / "active-run.json").write_text(json.dumps({
        "run_id": "dead-run", "tool": "stage.separation", "status": "running",
        "owner": {"pid": 999_999, "token": "0"}}), encoding="utf-8")
    (jobs / "owner.lock").write_text(json.dumps({"pid": 999_999, "token": "0"}), encoding="utf-8")

    # Reading the state is what reconciles a dead owner: the API never presents a
    # dead process as a live job.
    status, body = server.get(f"/api/projects/{slug}/state")
    assert status == 200 and body["state"]["status"] == "interrupted"
    assert [error["code"] for error in body["state"]["errors"]] == ["SEPARATION_FAILED"]

    reconciled = job_control.reconcile(folder)
    assert reconciled["status"] == "interrupted"

    # The dead owner must not lock the project forever.
    run = job_control.begin(slug, "stage.separation")
    assert run["tool"] == "stage.separation" and run["status"] == "running"
    recorded = json.loads((folder / "state.json").read_text(encoding="utf-8"))["job"]
    assert recorded["tool"] == "stage.separation" and recorded["pid"] and recorded["started_at"]
    job_control.finish(slug, "cancelled")

    status, body = server.get(f"/api/projects/{slug}/qc")
    checks = {check["id"]: check for check in body["checks"]}
    assert checks["state.errors"]["status"] == "warn"


def test_asr_cancel_channel_is_real_and_stale_cancels_are_cleared(server, slug):
    """Audit B-04: transcription must observe the same cancel channel as TTS.

    The model is never invoked here; what is asserted is that the signal the API
    writes is the signal ASR reads, and that a finished/aborted job cannot poison
    the next run.
    """
    from forge.tools import asr

    folder = project(projects_root(), slug)
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    state.update(stage="transcribing", status="running")
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    assert asr._cancel_check(slug)() is False

    status, body = server.post(f"/api/projects/{slug}/jobs/control", {"action": "cancel"})
    assert status == 200
    assert asr._cancel_check(slug)() is True
    with pytest.raises(ProjectError) as raised:
        asr._check_cancelled(slug)
    assert raised.value.code == "CANCELLED"

    # Starting a new job clears the stale request, so a cancel cannot leak forward.
    job_control.begin(slug, "stage.transcribe_review")
    assert asr._cancel_check(slug)() is False
    job_control.finish(slug, "cancelled")


def test_operator_cli_speaks_the_same_api(server, slug):
    """Audit A-02: the native backend has an operator surface, and it is thin.

    The CLI is a client of the same HTTP API the UI uses; it must not reach into
    project files behind the service's back.
    """
    import contextlib
    import io

    from forge import cli

    project(projects_root(), slug)

    def run(*argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--url", server.base, *argv])
        return code, out.getvalue() or err.getvalue()

    code, text = run("projects")
    slugs = {row["slug"] for row in json.loads(text)["projects"]}
    assert code == 0 and slug in slugs
    code, text = run("state", slug)
    assert code == 0 and json.loads(text)["state"]["stage"] == "imported"
    code, text = run("capabilities")
    assert code == 0 and "deferred" in json.loads(text)
    code, text = run("qc", slug)
    assert code == 0 and json.loads(text)["checks"]

    # A refusal is a structured failure on stderr, with a non-zero exit.
    code, text = run("project", "no-such-project-here")
    assert code == 1 and json.loads(text)["code"] == "PROJECT_NOT_FOUND"

    code, text = run("cancel", slug)
    assert code == 1 and json.loads(text)["code"] == "JOB_NOT_RUNNING"

    # An unreachable backend is named as such rather than reported as empty data.
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["--url", "http://127.0.0.1:9", "projects"])
    assert code == 1 and json.loads(err.getvalue())["code"] == "BACKEND_UNREACHABLE"


def test_take_ids_are_validated_before_touching_disk(server, slug):
    project(projects_root(), slug)
    for bad in ("..%5C..%5Csecret", "L1", "L000001.wav"):
        status, body = server.get(f"/api/projects/{slug}/takes/{bad}")
        assert status in (404, 422), (bad, status)
        if status == 422:
            assert body["code"] == "TAKE_ID_INVALID"


def test_take_approval_and_metadata(server, slug):
    folder = project(projects_root(), slug)
    wav(folder / "takes" / "audio" / "L000001.wav")
    (folder / "takes" / "L000001.json").write_text(json.dumps({
        "line_id": "L000001", "status": "generated", "engine": "voxcpm2"}), encoding="utf-8")

    status, body = server.post(f"/api/projects/{slug}/takes/L000001/approve",
                               {"approved": True})
    assert status == 200 and body["status"] == "approved"
    status, body = server.put(f"/api/projects/{slug}/takes/L000001/metadata",
                              {"note": "breath too long"})
    assert status == 200 and body["note"] == "breath too long"
    status, body = server.get(f"/api/projects/{slug}/takes/L000001")
    assert status == 200 and body["take"]["status"] == "approved"
    assert body["take"]["note"] == "breath too long" and body["take"]["audio_missing"] is False


# -------------------------------------------------------------------- voices
def test_voice_library_crud_and_safe_delete(server, slug):
    from forge.paths import managed_voice_library_root

    library = managed_voice_library_root()
    imports = library.parent / "imports"
    imports.mkdir(parents=True, exist_ok=True)
    source = wav(imports / f"{slug}.wav")

    status, body = server.post("/api/voice-library/reference", {
        "name": "Contract Voice", "language": "hi",
        "source_path": str(source), "transcript": "namaste doston"})
    assert status == 200, body
    profile = body["profile"]
    assert profile["language"] == "hi" and profile["reference_revision"]

    status, body = server.get(f"/api/voice-library/{profile['id']}")
    assert status == 200 and body["profile"]["name"] == "Contract Voice"

    status, body = server.put(f"/api/voice-library/{profile['id']}/reference",
                              {"text": "namaste doston, swagat", "expected_revision": profile["reference_revision"]})
    assert status == 200 and body["profile"]["ref_text"].endswith("swagat")

    status, body = server.post(f"/api/voice-library/{profile['id']}/favorite", {"enabled": True})
    assert status == 200 and body["favorite"] is True

    status, body = server.get(f"/api/voice-library/{profile['id']}/usage")
    assert status == 200 and body["projects"] == []

    # A reference that a project assigns must neither be deleted nor reported free.
    folder = project(projects_root(), f"uses-{slug}")
    document = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    document["voice"] = {"profile_id": profile["id"], "profile": "Contract Voice"}
    (folder / "project.json").write_text(json.dumps(document), encoding="utf-8")
    status, body = server.get(f"/api/voice-library/{profile['id']}/usage")
    assert status == 200 and body["projects"] == [f"uses-{slug}"]
    status, body = server.delete(f"/api/voice-library/{profile['id']}")
    assert status == 400 and body["code"] == "VOICE_IN_USE"

    document["voice"] = None
    (folder / "project.json").write_text(json.dumps(document), encoding="utf-8")
    status, body = server.delete(f"/api/voice-library/{profile['id']}")
    assert status == 200 and Path(body["moved_to"]).exists()


def test_reference_cannot_read_arbitrary_paths(server):
    status, body = server.post("/api/voice-library/reference", {
        "name": "Nope", "language": "hi",
        "source_path": str(Path(REPO) / "README.md"), "transcript": "irrelevant text"})
    assert status == 400 and body["code"] == "REFERENCE_PATH_INVALID"


# -------------------------------------------------------------------- events
def test_events_stream_replays_published_event(server, slug):
    project(projects_root(), slug)
    events.publish({"type": "contract.test", "slug": slug}, slug)
    lines = server.stream_lines(f"/api/projects/{slug}/events",
                                headers={"Last-Event-ID": "0"}, count=4)
    text = "\n".join(lines)
    assert "contract.test" in text and "id:" in text


# ------------------------------------------------------------ cancellation
def test_run_watched_cancels_child_and_removes_partials(slug):
    folder = project(projects_root(), slug)
    partial = folder / "partial.wav"
    partial.write_bytes(b"half-written")
    outcome = {}

    def run():
        try:
            common.run_watched(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                slug=slug, cleanup=(partial,), poll_s=0.1, timeout=20,
                label="Separation")
        except ProjectError as exc:
            outcome["code"] = exc.code

    worker = threading.Thread(target=run)
    worker.start()
    time.sleep(0.5)
    job_control_at = folder / "work" / "jobs" / "control.json"
    job_control_at.write_text(json.dumps({"action": "cancel"}), encoding="utf-8")
    worker.join(timeout=15)
    assert not worker.is_alive()
    assert outcome.get("code") == "CANCELLED"
    assert not partial.exists()

# ------------------------------------------------- AI Visual Explanation
def test_explanation_mode_and_contract_routes(server, slug):
    folder = project(projects_root(), slug)
    document = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    document["source"]["duration_s"] = 60.0
    (folder / "project.json").write_text(json.dumps(document), encoding="utf-8")

    status, body = server.get(f"/api/projects/{slug}/analysis/visual/mode")
    assert status == 200, body
    assert body["mode"] == "dubbing" and "explanation" in body["available"]

    status, body = server.post(f"/api/projects/{slug}/analysis/visual/mode",
                               {"mode": "explanation"})
    assert status == 200, body
    assert body["mode"] == "explanation"

    status, body = server.get(f"/api/projects/{slug}/analysis/explain")
    assert status == 200, body
    assert body["mode"] == "explanation" and body["state"] == "not_started"
    assert body["options"]["block_s"] == 30.0

    status, body = server.get(f"/api/projects/{slug}/analysis/narration")
    assert status == 200, body
    assert body["final"]["present"] is False

    status, body = server.post(f"/api/projects/{slug}/analysis/narration", {"segments": []})
    assert status == 409, body
    assert body["code"] == "ANALYSIS_MASTER_MISSING"

    status, body = server.get(f"/api/projects/{slug}/analysis/explain/blocks/B0001")
    assert status == 400, body
    assert body["code"] == "ANALYSIS_BLOCK_MISSING"

    status, body = server.post(f"/api/projects/{slug}/analysis/explain", {"action": "plan"})
    assert status == 200, body
    assert body["job_id"]
