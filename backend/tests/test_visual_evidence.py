"""Regression checks for source frame timing and evidence replacement."""
import json
import shutil
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from forge.tools import ai_explain, visual_evidence as evidence
from forge.project import ProjectError


@pytest.fixture
def source_video(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are required")
    source = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=10", "-t", "6", "-c:v", "libx264", str(source)],
                   check=True, capture_output=True)
    return source


@pytest.mark.parametrize(("end", "counts"), [(3.2, [13]), (5.19, [11, 10])])
def test_contact_sheet_uses_actual_frame_times_and_balanced_pages(source_video, tmp_path, end, counts):
    block = {"block_id": "B0001", "start": 0.081, "end": end}
    sheets = evidence._contact_sheets(source_video, block, tmp_path, 0.25)
    assert sheets[0]["path"] == "contact_sheets/B0001.jpg"
    assert [len(sheet["frames_s"]) for sheet in sheets] == counts
    frames = [frame for row in sheets for frame in row["frames_s"]]
    assert frames[0] == 0.1
    assert all(block["start"] <= frame < block["end"] for frame in frames)
    assert (tmp_path / "B0001.jpg").read_bytes().startswith(bytes.fromhex("ffd8"))
    first = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
                            "-of", "json", str(tmp_path / "B0001.jpg")], check=True, capture_output=True)
    columns, rows = evidence._grid(counts[0])
    dim = json.loads(first.stdout)["streams"][0]
    assert dim == {"width": 384 * columns + 4 * (columns - 1), "height": 240 * rows + 4 * (rows - 1)}


@pytest.mark.parametrize(("count", "grid"), [(1, (1, 1)), (3, (3, 1)), (4, (2, 2)), (5, (4, 2)),
                                              (8, (4, 2)), (9, (4, 3)), (13, (4, 4)), (17, (4, 5))])
def test_grid_sizes(count, grid):
    assert evidence._grid(count) == grid


def test_contact_sheet_for_range_shorter_than_a_frame(source_video, tmp_path):
    block = {"block_id": "B0020", "start": 1.031, "end": 1.047}
    sheets = evidence._contact_sheets(source_video, block, tmp_path, 2.5)
    assert sheets == [{"path": "contact_sheets/B0020.jpg", "frames_s": [1.031], "held_frame_pts_s": 1.0}]


def test_export_uses_portable_members_and_preserves_last_valid_zip(source_video, tmp_path, monkeypatch):
    root = tmp_path / "project"
    monkeypatch.setattr(evidence, "require_project", lambda slug: root)
    block = {"block_id": "B0001", "start": 0., "end": 2., "status": "failed",
             "analysis": "<model text>", "internal_signature": "do not export"}
    transcript = {"source": "fixture", "lines": [{"id": "T7", "start": 0.1, "end": 0.9, "text": "<source text>"}]}
    monkeypatch.setattr(evidence, "_snapshot", lambda slug, mode: (source_video, {
        "workflow": mode, "source": {"name": "clip.mp4", "duration_s": 6}, "target_language": "hi", "analysis_fingerprint": "accepted",
    }, [block], transcript))
    evidence.build("project", "explanation")
    state = evidence.status("project", "explanation")
    zip_path = Path(state["zip_path"])
    assert state["state"] == "ready"
    assert evidence.status("project", "dubbing")["state"] == "missing"
    with ZipFile(zip_path) as archive:
        assert set(archive.namelist()) == {"START_HERE.md", "index.html", "evidence.json", "contact_sheets/Source-0001.jpg"}
        assert archive.testzip() is None
        doc = json.loads(archive.read("evidence.json"))
        assert doc["transcript"] == transcript["lines"]
        assert doc["blocks"][0]["analysis"] == "<model text>"
        assert not doc["analysis_complete"]
        assert "internal_signature" not in doc["blocks"][0]
        assert doc["analysis_fingerprint"] == "accepted"
        assert doc["source_contact_sheets"][0]["frames_s"] == [0., 2.5, 5.]
        assert b"Optional fields include based_on.analysis_fingerprint" in archive.read("START_HERE.md")
        assert b"Use absolute seconds within the source video" in archive.read("START_HERE.md")
        index = archive.read("index.html")
        assert b"&lt;model text&gt;" in index and b"&lt;source text&gt;" in index
        assert b'src="contact_sheets/Source-0001.jpg"' in index and b"failed" in index
    evidence.configure("project", "explanation", evidence.Settings(frame_interval_s=3.0))
    assert evidence.status("project", "explanation")["state"] == "outdated"
    def fail(*args):
        raise ValueError("simulated contact sheet failure")
    monkeypatch.setattr(evidence, "_contact_sheets", fail)
    original = zip_path.read_bytes()
    with pytest.raises(ProjectError, match="simulated contact sheet failure"):
        evidence.build("project", "explanation")
    assert evidence.status("project", "explanation")["zip_path"] == str(zip_path)
    assert zip_path.read_bytes() == original


def test_default_explanation_prompts_for_prose_and_keeps_review_editable():
    block = {"id": "B0001", "start": 0., "end": 20.}
    prompt = ai_explain._prompt(block, [], ai_explain.Options())
    assert "Pay attention to the final moments" in prompt
    assert "Never quote or transcribe dialogue" in prompt
    assert "JSON" not in prompt
    observations = ai_explain._model_observations("A person enters. Another person stays seated.")
    assert observations["actions"] == "A person enters. Another person stays seated."
    assert ai_explain.validate_observations(observations) == observations


def test_narration_is_never_exported_as_original_transcription(tmp_path):
    final = tmp_path / "work/segments/scene_001.json"
    final.parent.mkdir(parents=True)
    final.write_text(json.dumps({"meta": {"policy": "narration"}, "lines": [
        {"line_id": "N001", "start": 0, "end": 2, "source_text": "Script written after analysis"},
    ]}), encoding="utf-8")
    assert evidence._transcript(tmp_path) == {"source": None, "lines": []}

def test_spanning_transcript_and_dubbing_lines_are_shared_and_review_is_effective(tmp_path):
    (tmp_path / "response.txt").write_text("Unreviewed text", encoding="utf-8")
    blocks = [
        evidence._observation({"id": "B1", "start": 0, "end": 2}, tmp_path,
                              {"human_review": {"status": "edited", "token": "internal"}}, "completed",
                              {"scene": {"scene_situation": "Reviewed scene", "internal": True},
                               "dialogues": [{"line_id": "L05", "vocal_delivery": "Quiet", "internal": True}]}),
        {"block_id": "B2", "start": 2, "end": 4, "status": "completed", "analysis": "Next scene"},
    ]
    original = {"id": "T7", "start": 1.5, "end": 2.4, "text": "Original text", "speaker_ref": "S1"}
    dialogue = {"id": "L05", "start": 1.5, "end": 2.4, "text": "Source dialogue", "speaker": "S1"}
    doc = evidence._document({"workflow": "dubbing", "source": {"name": "source", "duration_s": 4},
                              "target_language": "hi", "analysis_fingerprint": "not needed for dubbing"},
                             blocks, {"lines": [original], "dubbing_input": {"blocks": [{"lines": [dialogue]}]}},
                             [[], []], evidence.Settings())
    assert doc["analysis_complete"]
    assert "analysis_fingerprint" not in doc
    assert [block["transcript_refs"] for block in doc["blocks"]] == [[0], [0]]
    assert [block["dubbing_ids"] for block in doc["blocks"]] == [["L05"], ["L05"]]
    assert doc["transcript"] == [{k: v for k, v in original.items() if k != "speaker_ref"} | {"speaker": "S1"}]
    assert doc["dubbing_lines"] == [dialogue]
    assert doc["blocks"][0]["analysis"] == {"scene": {"scene_situation": "Reviewed scene"},
                                            "dialogues": [{"line_id": "L05", "vocal_delivery": "Quiet"}]}

@pytest.mark.parametrize("mode", ["dubbing", "explanation"])
def test_source_only_export_needs_no_inspection_or_plan(mode, source_video, tmp_path, monkeypatch):
    project = {"source": {"video_path": str(source_video)}, "languages": {"target": "hi"}}
    monkeypatch.setattr(evidence, "require_project", lambda slug: tmp_path)
    monkeypatch.setattr(evidence, "load_project", lambda slug: project)
    monkeypatch.setattr(ai_explain, "mode", lambda project: mode)
    monkeypatch.setattr(ai_explain, "_folder", lambda slug: tmp_path / "work/ai_explain")
    monkeypatch.setattr(evidence.ai_visual, "_folder", lambda slug: tmp_path / "work/ai_visual")
    def no_final_segments(slug):
        raise ProjectError("NOT_READY", "No Final Segments")
    monkeypatch.setattr(evidence.dubbing_exchange, "export", no_final_segments)
    assert evidence.status("project", mode)["can_rebuild"]
    evidence.build("project", mode)
    with ZipFile(evidence.status("project", mode)["zip_path"]) as archive:
        assert archive.testzip() is None
        doc = json.loads(archive.read("evidence.json"))
        assert doc["blocks"] == [] and not doc["analysis_complete"]
        assert doc["source"]["duration_s"] == 6
        assert doc["source_contact_sheets"][0]["frames_s"] == [0, 2.5, 5]
        assert "No AI Visual analysis available." in archive.read("index.html").decode()
