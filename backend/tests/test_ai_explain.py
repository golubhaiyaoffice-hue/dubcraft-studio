"""AI Visual Explanation: duration planning, staleness, export and narration import.

No model, GPU or ffmpeg is used. Inference paths are exercised through the
observations parser; a planned block is never reported as analysed.
"""
from __future__ import annotations

import json
import re

import pytest

from forge import paths
from forge.atomicio import atomic_write_json, read_json
from forge.project import ProjectError, create_project, load_project
from forge.tools import ai_explain, common, narration, script, tts
from forge.tools import dubbing_workflow as workflow
from support import project

OBSERVATIONS = {"setting": "A train station at dusk.", "actions": "A man runs toward the platform.",
                "sounds": "A horn and crowd noise.", "characters": ["a man in a red coat"],
                "uncertainty": "The far platform is unclear."}


def make(slug: str, duration: float = 93.065, mode: str = "explanation") -> "object":
    root = project(paths.projects_root(), slug)
    document = read_json(root / "project.json")
    document["source"]["duration_s"] = duration
    document["ai_visual_mode"] = mode
    atomic_write_json(root / "project.json", document)
    return root


def explain_ready(slug: str, duration: float = 60.0):
    root = make(slug, duration)
    context = ai_explain._context_inputs(slug)
    plan = ai_explain._ensure_plan(slug, context)
    for block in plan["blocks"]:
        row_context = ai_explain._context(block, context[4], context[1])
        basis = ai_explain._basis(block, context[2], context[3], row_context, context[1])
        atomic_write_json(root / "work/ai_explain/blocks" / block["id"] / "result.json", {
            "block_id": block["id"], "start": block["start"], "end": block["end"],
            "basis": basis, "model": ai_explain.MODEL, "status": "completed",
            "observations": OBSERVATIONS, "attempts": [{"attempt": 1, "status": "completed"}],
            "human_verified": False,
        })
    master, manifest = ai_explain.rebuild(slug)
    return root, master, manifest


def payload_for(master, **overrides):
    payload = {
        "based_on": {"analysis_fingerprint": master["analysis_fingerprint"]},
        "segments": [
            {"external_id": "N0001", "block_id": "B0001", "start": 1.0, "end": 8.0,
             "text": "पहला वाक्य यहाँ है।"},
            {"external_id": "N0002", "block_id": "B0002", "start": 31.0, "end": 38.0,
             "text": "दूसरा वाक्य यहाँ है।"},
        ],
    }
    payload.update(overrides)
    return payload


def codes(result):
    return {error["code"] for error in result["errors"]}


# ----------------------------------------------------------------- planner
def test_default_mode_is_dubbing_and_mode_is_persisted_separately():
    root = make("explain-mode", 30.0, mode="dubbing")
    project_doc = load_project("explain-mode")
    assert ai_explain.mode(project_doc) == "dubbing"
    project_doc["ai_visual_options"] = {"preferred_s": 12.0, "soft_max_s": 20.0}
    atomic_write_json(root / "project.json", project_doc)

    saved = ai_explain.set_mode("explain-mode", "explanation")
    assert saved["mode"] == "explanation"
    reloaded = load_project("explain-mode")
    assert reloaded["ai_visual_mode"] == "explanation"
    assert reloaded["ai_visual_options"] == {"preferred_s": 12.0, "soft_max_s": 20.0}
    assert ai_explain.mode(reloaded) == "explanation"
    with pytest.raises(ProjectError) as error:
        ai_explain.set_mode("explain-mode", "third-mode")
    assert error.value.code == "ANALYSIS_MODE_INVALID"


@pytest.mark.parametrize("duration", [3.0, 12.0, 30.0, 31.0, 32.0, 44.0, 62.0, 65.0, 93.065, 300.0])
def test_planner_covers_the_whole_source_without_gaps(duration):
    options = ai_explain.Options()
    blocks = ai_explain.plan_blocks(duration, options)
    assert blocks[0]["start"] == 0.0
    assert abs(blocks[-1]["end"] - duration) < 1e-6
    assert [block["id"] for block in blocks] == [f"B{index:04d}" for index in range(1, len(blocks) + 1)]
    coverage = ai_explain._coverage(blocks, duration)
    assert coverage["ok"], coverage
    assert abs(coverage["covered_s"] - duration) < 1e-6
    for block in blocks:
        assert block["end"] > block["start"]
        assert block["end"] - block["start"] <= 35.0 + 1e-6


def test_changed_planning_options_require_explicit_replan():
    slug = "explain-options-changed"
    root, _, _ = explain_ready(slug, 65.0)
    old = ai_explain.get_status(slug)
    doc = load_project(slug)
    doc["ai_explain_options"] = {"block_s": 20.0}
    atomic_write_json(root / "project.json", doc)

    assert ai_explain.get_status(slug)["plan_changed"]
    with pytest.raises(ProjectError, match="Plan"):
        ai_explain.run(slug, "resume", fingerprint=old["plan_fingerprint"])
    assert (root / "work/ai_explain/blocks/B0001/result.json").is_file()
    ai_explain.run(slug, "plan")
    revised = ai_explain.get_status(slug)
    assert not revised["plan_changed"]
    assert revised["plan_fingerprint"] != old["plan_fingerprint"]
    assert revised["coverage"]["ok"]


def test_reset_archives_only_the_target_result_and_preserves_plan():
    slug = "explain-reset"
    root, _, _ = explain_ready(slug)
    before = ai_explain.get_status(slug)
    block = root / "work/ai_explain/blocks/B0001"
    ai_explain.reset_block(slug, "B0001", before["plan_fingerprint"])
    after = ai_explain.get_status(slug)
    assert after["plan_fingerprint"] == before["plan_fingerprint"]
    assert after["coverage"] == before["coverage"]
    assert [row["status"] for row in after["blocks"]] == ["pending", "completed"]
    assert not (block / "result.json").exists()
    assert len(list(block.glob("reset-*/result.json"))) == 1


def test_track_reset_keeps_explanation_ranges_and_dubbing_artifacts():
    slug = "explain-reset-track"
    root, _, _ = explain_ready(slug, 65.0)
    dubbing = root / "work/ai_visual/analysis_manifest.json"
    atomic_write_json(dubbing, {"state": "completed"})
    before = ai_explain.get_status(slug)
    with pytest.raises(ProjectError) as error:
        ai_explain.reset_block(slug, None, "stale-plan")
    assert error.value.code == "ANALYSIS_PLAN_CHANGED"
    assert ai_explain.get_status(slug)["completed"] == 2

    ai_explain.reset_block(slug, None, before["plan_fingerprint"])
    after = ai_explain.get_status(slug)
    assert after["plan_fingerprint"] == before["plan_fingerprint"]
    assert after["coverage"] == before["coverage"]
    assert all(row["status"] == "pending" for row in after["blocks"])
    assert read_json(dubbing) == {"state": "completed"}
    assert len(list((root / "work/ai_explain/blocks").glob("*/reset-*/result.json"))) == 2


def test_boundary_resize_moves_the_neighbour_and_rejects_stale_fingerprints():
    make("explain-range", 93.065)
    ai_explain.run("explain-range", "plan")
    status = ai_explain.get_status("explain-range")
    assert status["state"] == "not_started"
    blocks = status["blocks"]
    first = blocks[1]
    updated = ai_explain.adjust_range("explain-range", first["id"], status["plan_fingerprint"],
                                      first["start"] + 3.0, first["end"])
    moved = {block["id"]: block for block in updated["blocks"]}
    assert abs(moved["B0001"]["end"] - (first["start"] + 3.0)) < 1e-6
    assert abs(moved["B0002"]["start"] - (first["start"] + 3.0)) < 1e-6
    assert ai_explain._coverage(updated["blocks"], 93.065)["ok"]

    with pytest.raises(ProjectError) as error:
        ai_explain.adjust_range("explain-range", "B0002", status["plan_fingerprint"], 12.0, first["end"])
    assert error.value.code == "ANALYSIS_PLAN_CHANGED"

    current = ai_explain.get_status("explain-range")
    with pytest.raises(ProjectError) as error:
        ai_explain.adjust_range("explain-range", "B0001", current["plan_fingerprint"], 1.0,
                                current["blocks"][0]["end"])
    assert error.value.code == "ANALYSIS_RANGE_INVALID"
    with pytest.raises(ProjectError) as error:
        ai_explain.adjust_range("explain-range", current["blocks"][-1]["id"],
                                current["plan_fingerprint"], current["blocks"][-1]["start"], 90.0)
    assert error.value.code == "ANALYSIS_RANGE_INVALID"


def test_only_affected_results_stale_and_failed_is_never_completed():
    root = make("explain-stale", 93.065)
    context = ai_explain._context_inputs("explain-stale")
    plan = ai_explain._ensure_plan("explain-stale", context)
    assert len(plan["blocks"]) == 3
    for index, block in enumerate(plan["blocks"]):
        row_context = ai_explain._context(block, context[4], context[1])
        basis = ai_explain._basis(block, context[2], context[3], row_context, context[1])
        if index == 1:
            result = {"block_id": block["id"], "start": block["start"], "end": block["end"],
                      "basis": basis, "model": ai_explain.MODEL, "status": "failed",
                      "observations": OBSERVATIONS, "last_attempt_error": "runtime timeout",
                      "attempts": [{"attempt": 1, "status": "failed"}]}
        else:
            result = {"block_id": block["id"], "start": block["start"], "end": block["end"],
                      "basis": basis, "model": ai_explain.MODEL, "status": "completed",
                      "observations": OBSERVATIONS, "attempts": [{"attempt": 1, "status": "completed"}]}
        atomic_write_json(root / "work/ai_explain/blocks" / block["id"] / "result.json", result)

    master, _ = ai_explain.rebuild("explain-stale")
    failed = {block["block_id"]: block for block in master["blocks"]}["B0002"]
    assert failed["status"] == "failed"
    assert failed["usable"] is True
    assert master["analysis_state"] == "partial"
    assert master["counts"]["completed"] == 2
    assert master["coverage"]["ok"] is True

    status = ai_explain.get_status("explain-stale")
    target = status["blocks"][1]
    ai_explain.adjust_range("explain-stale", "B0002", status["plan_fingerprint"],
                            target["start"] + 2.0, target["end"])
    after = {block["id"]: block for block in ai_explain.get_status("explain-stale")["blocks"]}
    assert after["B0001"]["status"] == "stale"
    assert after["B0002"]["status"] == "stale"
    assert after["B0003"]["status"] == "completed"
    master, _ = ai_explain.rebuild("explain-stale")
    blocks = {block["block_id"]: block for block in master["blocks"]}
    assert blocks["B0001"]["status"] == "stale"
    assert blocks["B0002"]["status"] == "stale"
    assert blocks["B0003"]["status"] == "completed"


# ------------------------------------------------------------------- prompts
def test_prompt_forbids_narration_and_uses_available_transcript_only():
    options = ai_explain.Options()
    block = {"id": "B0001", "start": 0.0, "end": 30.0}
    context = [{"line_id": "L000001", "start": 1.0, "end": 3.0, "text": "source words",
                "speaker_ref": "S1"}]
    prompt = ai_explain._prompt(block, context, options)
    assert "Do not write narration" in prompt
    assert "source words" in prompt
    empty = ai_explain._prompt(block, [], options)
    assert "No timed transcript is available" in empty
    assert ai_explain.Options(block_s=35.0).block_s == 35.0
    with pytest.raises(ValueError):
        ai_explain.Options(block_s=36.0)


def test_parse_observation_rejects_missing_extra_and_narration_shaped_values():
    valid = ai_explain.parse_observation(json.dumps(OBSERVATIONS))
    assert valid["characters"] == ["a man in a red coat"]
    for broken in (
        {key: value for key, value in OBSERVATIONS.items() if key != "actions"},
        {**OBSERVATIONS, "narration": "Once upon a time"},
        {**OBSERVATIONS, "setting": ""},
        {**OBSERVATIONS, "characters": "a man"},
    ):
        with pytest.raises(ValueError):
            ai_explain.parse_observation(json.dumps(broken))


# -------------------------------------------------------------------- export
def test_export_contract_is_ordered_and_honest_about_incomplete_blocks():
    _, master, _ = explain_ready("explain-export", 93.065)
    document = ai_explain.export_contract("explain-export")
    assert document["revision"]["analysis_fingerprint"] == master["analysis_fingerprint"]
    assert document["revision"]["plan_fingerprint"] == master["plan_fingerprint"]
    assert document["complete"] is True
    assert [block["block_id"] for block in document["blocks"]] == \
        [f"B{index:04d}" for index in range(1, len(document["blocks"]) + 1)]
    for block in document["blocks"]:
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2}\.\d{3}", block["timecode"]["start"])
        assert block["observations"]["setting"] == OBSERVATIONS["setting"]
        assert block["observations"]["characters"] == ["a man in a red coat"]
    prompt = document["narration_prompt"]
    assert "7-12" in prompt and "15" in prompt and "three segments" in prompt
    rules = document["response_contract"]["rules"]
    assert any("15" in rule for rule in rules) and any("overlap" in rule for rule in rules)
    assert document["limits"]["max_s"] == 15

    # A single missing result keeps the export honest and excludes no block.
    root = explain_ready("explain-export-partial", 60.0)[0]
    atomic_write_json(root / "work/ai_explain/blocks/B0002/result.json", {})
    ai_explain.rebuild("explain-export-partial")
    partial = ai_explain.export_contract("explain-export-partial")
    assert partial["complete"] is False
    assert [block["usable"] for block in partial["blocks"]] == [True, False]


# -------------------------------------------------------------- narration
def test_narration_validation_reports_each_essential_problem():
    _, master, _ = explain_ready("narration-invalid", 60.0)
    good = payload_for(master)

    def check(candidate, code):
        result = narration.validate_narration("narration-invalid", candidate)
        assert result["ok"] is False, candidate
        assert code in codes(result), (code, result["errors"])

    check([], "SEGMENTS_MISSING")
    check({**good, "segments": [good["segments"][0], good["segments"][0]]}, "DUPLICATE_EXTERNAL_ID")
    check({**good, "segments": [{**good["segments"][0], "end": 60.5}]}, "RANGE_INVALID")
    check({**good, "segments": []}, "SEGMENTS_MISSING")
    check({**good, "segments": [{**good["segments"][0], "text": "   "}]}, "TEXT_MISSING")
    check({**good, "segments": [{**good["segments"][0], "start": -1.0}]}, "RANGE_INVALID")
    check({**good, "segments": [{**good["segments"][0], "start": 5.0, "end": 5.0}]}, "RANGE_INVALID")
    check({**good, "segments": [{**good["segments"][0], "text": "这是中文"}]}, "SOURCE_LANGUAGE_LEAK")
    check({**good, "segments": [
        {**good["segments"][0], "start": 1.0, "end": 10.0},
        {**good["segments"][1], "start": 9.0, "end": 12.0},
    ]}, "OVERLAP_CONFLICT")
    # The accepted response keeps the writer's exact timing.
    accepted = narration.validate_narration("narration-invalid", good)
    assert accepted["ok"] is True
    assert [segment["start"] for segment in accepted["segments"]] == [1.0, 31.0]


def test_narration_import_accepts_minimal_but_unambiguous_segments():
    _, master, _ = explain_ready("narration-flex", 60.0)
    payload = {
        "based_on": {"analysis_fingerprint": master["analysis_fingerprint"]},
        "note": "extra top-level fields are ignored",
        "segments": [
            {"start": "00:00:01.000", "end": "00:00:08.000", "text": "पहला।",
             "speaker": "Narrator", "external_id": "N0001", "block_id": "B0001", "mood": "calm"},
            {"start_time": 10, "end_time": "00:12.500", "dialogue": "दूसरा।",
             "speaker": "S1", "external_id": 5},
            {"start": "00:00:20.000", "end": 26.0, "text": "तीसरा।",
             "speaker": None, "block_id": "B9999"},
        ],
    }
    result = narration.validate_narration("narration-flex", payload)
    assert result["ok"] is True, result["errors"]
    assert [(segment["start"], segment["end"]) for segment in result["segments"]] == \
        [(1.0, 8.0), (10.0, 12.5), (20.0, 26.0)]
    assert [segment["external_id"] for segment in result["segments"]] == ["N0001", "N0002", "N0003"]
    assert result["segments"][-1]["block_id"] == "B9999"
    # Speaker labels are normalized to the one narrator: they are absent from the contract.
    assert all("speaker" not in segment for segment in result["segments"])


def test_narration_clamps_only_small_final_source_overrun():
    slug = "narration-source-tail"
    make(slug, 1631.921633)
    tail = {"external_id": "N000165", "start": 1622, "end": 1632, "text": "आखिरी पंक्ति।"}
    result = narration.publish_narration(slug, {"segments": [tail]})
    assert result["adjustments"] == [{"external_id": "N000165", "field": "end", "from": 1632,
                                      "to": 1631.921633, "reason": "source_end_clamped"}]
    final = read_json(paths.projects_root() / slug / narration.FINAL)["lines"][0]
    assert final["end"] == 1631.921633
    assert final["narration"]["imported"]["end"] == 1632
    for segments in ([{**tail, "end": 1632.1}], [{**tail, "start": 1631.8}],
                     [tail, {"start": 1630, "end": 1631, "text": "दूसरी पंक्ति।"}]):
        assert not narration.validate_narration(slug, {"segments": segments})["ok"]


def test_narration_import_trims_only_small_overlaps_and_reports_them():
    _, master, _ = explain_ready("narration-overlap", 60.0)
    based_on = {"analysis_fingerprint": master["analysis_fingerprint"]}

    def check(segments):
        return narration.validate_narration(
            "narration-overlap", {"based_on": based_on, "segments": segments})

    small = check([
        {"start": 1.0, "end": 10.0, "text": "पहला।"},
        {"start": 9.8, "end": 12.0, "text": "दूसरा।"},
    ])
    assert small["ok"] is True, small["errors"]
    assert [(segment["start"], segment["end"]) for segment in small["segments"]] == [(1.0, 9.8), (9.8, 12.0)]
    assert small["segments"][0]["imported"] == {"start": 1.0, "end": 10.0}
    assert small["adjustments"] == [{"external_id": "N0001", "field": "end", "from": 10.0,
                                     "to": 9.8, "reason": "overlap_normalized"}]

    large = check([
        {"start": 1.0, "end": 10.0, "text": "पहला।"},
        {"start": 9.0, "end": 12.0, "text": "दूसरा।"},
    ])
    assert large["ok"] is False and "OVERLAP_CONFLICT" in codes(large)
    contained = check([
        {"start": 1.0, "end": 10.0, "text": "पहला।"},
        {"start": 2.0, "end": 5.0, "text": "दूसरा।"},
    ])
    assert contained["ok"] is False and "OVERLAP_CONFLICT" in codes(contained)
    assert large["segments"] == [] and contained["segments"] == []


def _source_spine(root, line_ids):
    atomic_write_json(root / "work/segments/scene_001.json", {
        "schema_version": "1.0", "scene_id": "scene_001",
        "meta": {"policy": "final_dubbing", "workflow_mode": "single",
                 "workflow_signature": "source-spine",
                 "source_to_final": {"L000001": line_ids}},
        "lines": [{"line_id": line_id, "scene_id": "scene_001",
                   "start": float(index * 10), "end": float(index * 10 + 9), "duration": 9.0,
                   "source_text": "स्रोत पंक्ति", "speaker_ref": "S1",
                   "speaker_mapping": "ai", "speaker_resolution": "source",
                   "included": True, "source_line_ids": ["L000001"]}
                  for index, line_id in enumerate(line_ids)],
    })
    atomic_write_json(root / "work/script/dubbed.json", {
        "schema_version": "1.0", "revision": 1, "based_on": "source-spine",
        "lines": [{"line_id": line_id, "scene_id": "scene_001", "target_text": "",
                   "status": "pending"} for line_id in line_ids],
    })
    atomic_write_json(root / "work/segments/workflow-ids.json",
                      {f"digest-{index}": line_id for index, line_id in enumerate(line_ids)})


def test_narration_publishes_in_a_managed_project_without_reusing_source_ids():
    root, master, _ = explain_ready("narration-managed", 60.0)
    document = read_json(root / "project.json")
    document["dubbing_workflow"] = "single"
    atomic_write_json(root / "project.json", document)
    source_ids = ["L500001", "L500002", "L500003"]
    _source_spine(root, source_ids)
    source_spine = read_json(root / "work/segments/scene_001.json")
    workflow_ledger = read_json(root / "work/segments/workflow-ids.json")

    result = narration.publish_narration("narration-managed", payload_for(master))
    assert result["published"] == 2
    assert set(result["line_ids"]).isdisjoint(source_ids)
    assert all(int(line_id[1:]) > 500003 for line_id in result["line_ids"])

    final = read_json(root / "work/segments/scene_001.json")
    assert final["meta"]["policy"] == "narration"
    assert final["meta"]["producer"] == "narration"
    assert final["meta"]["replaced"]["policy"] == "final_dubbing"
    assert final["meta"]["replaced"]["line_ids"] == source_ids
    archived = read_json(root / final["meta"]["replaced"]["archive"])
    assert archived == source_spine
    assert read_json(root / "work/segments/workflow-ids.json") == workflow_ledger
    for line in final["lines"]:
        assert line["speaker_ref"] is None and line["speaker_mapping"] is None
        assert line["speaker_resolution"] == "narration" and line["source_text"] == ""
        assert line["narration"]["analysis_fingerprint"] == master["analysis_fingerprint"]

    # The existing Script and TTS pipeline now reads the narration as its authority.
    status = workflow.status("narration-managed")
    assert status["ready"] is True and status["narration"] is True
    assert status["segments"] == 2
    loaded = tts._load_lines(root, None)
    assert [line["line_id"] for line in loaded] == result["line_ids"]
    assert [line["duration"] for line in loaded] == [7.0, 7.0]
    assert script.show("narration-managed")["lines"][0]["target_text"] == "पहला वाक्य यहाँ है।"
    handoff = workflow.handoff("narration-managed")
    assert handoff["narration"] is True and handoff["source_to_final"] == {}
    assert [line["line_id"] for line in handoff["lines"]] == result["line_ids"]

    # Re-importing the same external IDs is idempotent; nothing is reallocated.
    again = narration.publish_narration("narration-managed", payload_for(master))
    assert again["line_ids"] == result["line_ids"]
    assert read_json(root / "work/script/dubbed.json")["revision"] == 3
    assert narration.status("narration-managed")["tts_ready"] is True


def test_narrator_binding_does_not_replace_multispeaker_cast(monkeypatch):
    from forge.tools import voice_assignments

    slug = "narration-voice-scope"
    root, master, _ = explain_ready(slug, 60.0)
    document = load_project(slug)
    document["dubbing_workflow"] = "multi"
    document["voice_assignments"] = {"S01": "original-character"}
    atomic_write_json(root / "project.json", document)
    result = narration.publish_narration(slug, payload_for(master))
    monkeypatch.setattr(voice_assignments, "_bind",
                        lambda project, profile: {**project, "voice": {"profile_id": profile}})

    voice_assignments.save_narrator(slug, "narration-reference", document["revision"])
    project = load_project(slug)
    assert project["dubbing_workflow"] == "multi"
    assert project["voice_assignments"] == {"S01": "original-character"}
    effective = voice_assignments.generation_project(slug, project)
    assert effective["dubbing_workflow"] == "single"
    assert effective["voice"] == {"profile_id": "narration-reference"}
    assert effective["voice_assignments"] == {}
    assert [row["line_id"] for row in tts._load_lines(root, None, result["line_ids"][1:])] == result["line_ids"][1:]
    before = read_json(root / workflow.FINAL)
    assert workflow.build(slug)["narration"] is True
    assert read_json(root / workflow.FINAL) == before


def test_narration_refuses_to_overwrite_an_existing_dubbing_delivery():
    root, master, _ = explain_ready("narration-guard", 60.0)
    atomic_write_json(root / "work/segments/scene_001.json", {
        "scene_id": "scene_001", "meta": {"policy": "final_dubbing"},
        "lines": [{"line_id": "L500001", "start": 0.0, "end": 1.0, "duration": 1.0}],
    })
    atomic_write_json(root / "work/script/dubbed.json", {
        "revision": 3, "lines": [{"line_id": "L500001", "target_text": "मौजूदा डिलीवरी"}]})
    before = read_json(root / "work/segments/scene_001.json")
    with pytest.raises(ProjectError) as error:
        narration.publish_narration("narration-guard", payload_for(master))
    assert error.value.code == "NARRATION_PUBLISH_BLOCKED"
    assert read_json(root / "work/segments/scene_001.json") == before

    (root / "takes" / "L500001.json").write_text("{}", encoding="utf-8")
    atomic_write_json(root / "work/segments/scene_001.json", {"scene_id": "scene_001", "lines": []})
    atomic_write_json(root / "work/script/dubbed.json", {"revision": 0, "lines": []})
    with pytest.raises(ProjectError) as error:
        narration.publish_narration("narration-guard", payload_for(master))
    assert error.value.code == "NARRATION_PUBLISH_BLOCKED"


def test_narration_import_accepts_legacy_provenance_after_plan_changes():
    root, master, _ = explain_ready("narration-stale", 60.0)
    plan = read_json(root / "work/ai_explain/plan.json")
    plan["source_key"] = "different-source"
    plan["plan_fingerprint"] = "different-plan"
    atomic_write_json(root / "work/ai_explain/plan.json", plan)
    payload = payload_for(master, based_on={"analysis_fingerprint": "previous-export",
                                           "plan_fingerprint": "previous-plan"})
    assert narration.publish_narration("narration-stale", payload)["published"] == 2
    metadata = read_json(root / narration.FINAL)["meta"]
    assert metadata["analysis_fingerprint"] == "previous-export"
    assert metadata["plan_fingerprint"] == "previous-plan"
    assert narration.status("narration-stale")["tts_ready"] is True


@pytest.mark.parametrize("analysis", ["absent", "partial", "damaged"])
def test_narration_from_source_duration_remains_ready_for_single_line_tts(analysis):
    slug = f"narration-independent-{analysis}"
    if analysis == "partial":
        root, _, _ = explain_ready(slug, 60.0)
        atomic_write_json(root / "work/ai_explain/blocks/B0002/result.json", {})
        ai_explain.rebuild(slug)
        assert ai_explain.export_contract(slug)["complete"] is False
    else:
        root = make(slug, 60.0)
        if analysis == "damaged":
            path = root / "work/ai_explain/master_explain.json"
            path.parent.mkdir(parents=True)
            path.write_text("{invalid", encoding="utf-8")

    payload = {"segments": [
        {"start": 25, "end": 42, "text": "पहला।"},
        {"external_id": "N0001", "start": 42, "end": 60, "text": "दूसरा।"},
    ]}
    if analysis == "damaged":
        payload["based_on"] = {"analysis_fingerprint": "optional"}
    result = narration.publish_narration(slug, payload)
    assert result["published"] == 2
    assert result["external_ids"] == ["N0001_1", "N0001"]
    assert narration.publish_narration(slug, payload)["line_ids"] == result["line_ids"]
    assert narration.status(slug)["tts_ready"] is True
    assert workflow.status(slug)["narration"] is True
    selected = tts._load_lines(root, result["line_ids"][1])
    assert [row["text"] for row in selected] == ["दूसरा।"]
    if analysis == "absent":
        assert not (root / "work/ai_explain/master_explain.json").exists()


def test_fresh_project_narration_probes_source_without_upstream_processing(tmp_path, monkeypatch):
    source = tmp_path / "fresh.mp4"
    source.touch()
    document = create_project("Fresh Explanation", source, ai_visual_mode="explanation")
    slug = document["slug"]
    root = paths.projects_root() / slug
    assert "duration_s" not in document["source"]
    probed = []

    def probe(path):
        probed.append(path)
        return {"format": {"duration": "6.5"}, "streams": [{"codec_type": "video"}]}

    monkeypatch.setattr(common, "ffprobe_json", probe)
    payload = {"segments": [{"start": 1.25, "end": 6.5, "text": "एक नया दृश्य।"}]}
    assert not narration.validate_narration(
        slug, {"segments": [{**payload["segments"][0], "end": 6.61}]})["ok"]
    result = narration.publish_narration(slug, payload)
    assert probed == [source, source]
    assert narration.status(slug)["tts_ready"]
    assert workflow.status(slug)["narration"]
    assert tts._load_lines(root, result["line_ids"][0])[0]["duration"] == 5.25
    assert load_project(slug)["source"] == document["source"]
    for item in ("audio/media_meta.json", "asr/transcript.json", "ai_explain/plan.json"):
        assert not (root / "work" / item).exists()

    monkeypatch.setattr(common, "ffprobe_json", lambda _: {"format": {"duration": "7"}, "streams": [
        {"codec_type": "video", "disposition": {"attached_pic": 1}}]})
    with pytest.raises(ProjectError) as error:
        narration.publish_narration(slug, payload)
    assert error.value.code == "NARRATION_SOURCE_DURATION_UNAVAILABLE"


# --------------------------------------------------------------- block review
def test_block_review_saves_only_with_the_opened_token_and_marks_approval():
    _, master, _ = explain_ready("explain-review", 60.0)
    detail = ai_explain.get_block("explain-review", "B0001")
    token = detail["review"]["token"]
    edited = {**detail["observations"], "uncertainty": "Reviewed by a human; none."}

    validated = ai_explain.review_block("explain-review", "B0001", "validate", token, edited)
    assert validated["ok"] is True
    saved = ai_explain.review_block("explain-review", "B0001", "save", token, edited)
    assert saved["review"]["status"] == "edited"
    opened = ai_explain.get_block("explain-review", "B0001")
    assert opened["observations"]["uncertainty"] == "Reviewed by a human; none."

    with pytest.raises(ProjectError) as error:
        ai_explain.review_block("explain-review", "B0001", "approve", token, edited)
    assert error.value.code == "REVISION_CONFLICT"

    approved = ai_explain.review_block("explain-review", "B0001", "approve",
                                       opened["review"]["token"], edited)
    assert approved["review"]["status"] == "approved"
    master, _ = ai_explain.rebuild("explain-review")
    block = {row["block_id"]: row for row in master["blocks"]}["B0001"]
    assert block["human_verified"] is True
    assert block["observations"]["uncertainty"] == "Reviewed by a human; none."

    with pytest.raises(ProjectError) as error:
        ai_explain.review_block("explain-review", "B0001", "save",
                                ai_explain.get_block("explain-review", "B0001")["review"]["token"],
                                {**edited, "narration": "Once upon a time"})
    assert error.value.code == "ANALYSIS_REVIEW_INVALID"


def test_export_refuses_a_master_written_for_another_plan():
    root, _, _ = explain_ready("explain-plan-race", 60.0)
    plan = read_json(root / "work/ai_explain/plan.json")
    plan["blocks"] = [{**plan["blocks"][0], "end": 20.0},
                      {**plan["blocks"][1], "start": 20.0}]
    plan["plan_fingerprint"] = "different-plan"
    atomic_write_json(root / "work/ai_explain/plan.json", plan)
    with pytest.raises(ProjectError) as error:
        ai_explain.export_contract("explain-plan-race")
    assert error.value.code == "ANALYSIS_PLAN_CHANGED"


def test_script_reset_restores_original_take_and_allows_new_narration():
    from forge import prepare_history, production_api

    slug = "reset-and-reimport"
    root, master, _ = explain_ready(slug, 60.0)
    publication = narration.publish_narration(slug, payload_for(master))
    line = publication["line_ids"][0]
    atomic_write_json(root / "takes" / f"{line}.json", {"line_id": line, "generation_id": "original"})
    wav = root / "takes/audio" / f"{line}.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    wav.write_bytes(b"test audio")
    analysis = (root / "work/ai_explain/master_explain.json").read_bytes()
    before = prepare_history.capture(slug, "Imported narration")["version"]
    reset = production_api.remove_script(slug, publication["script_revision"])
    after = prepare_history.capture(slug, "Delete script")["version"]
    assert not narration.status(slug)["tts_ready"]
    assert not tts.list_takes(slug)
    assert list((root / "takes/history" / line).glob("*/audio.wav"))[0].read_bytes() == b"test audio"
    assert (root / "work/ai_explain/master_explain.json").read_bytes() == analysis

    prepare_history.checkout(slug, before, after)
    assert narration.status(slug)["tts_ready"]
    assert tts.list_takes(slug)[0]["line_id"] == line
    prepare_history.checkout(slug, after, before)
    published = narration.publish_narration(slug, payload_for(master))
    assert published["script_revision"] > reset["revision"]
    assert published["line_ids"] == publication["line_ids"]
    assert not tts.list_takes(slug)


def test_dubbing_reset_keeps_source_timings_and_refuses_saved_edit():
    from forge import production_api

    slug = "reset-dubbing"
    root = make(slug, mode="dubbing")
    _source_spine(root, ["L500001"])
    final = (root / "work/segments/scene_001.json").read_bytes()
    doc = read_json(root / "work/script/dubbed.json")
    doc["lines"][0]["target_text"] = "Ready to record."
    atomic_write_json(root / "work/script/dubbed.json", doc)
    atomic_write_json(root / "studio.fcproj", {"project": {"dubbing_sequences": [slug, 1, 2], "items": {
        "2": {"kind": {"Sequence": {"audio_tracks": [{"items": [{"item": 3}]}]}}},
        "3": {"kind": {"Media": {"media": {"File": {"path": "work/filmcraft-takes/L500001/take.wav"}}}}}
    }}})
    with pytest.raises(ProjectError, match="saved Edit sequence"):
        production_api.remove_script(slug, doc["revision"])
    assert read_json(root / "work/script/dubbed.json") == doc

    (root / "studio.fcproj").unlink()
    with pytest.raises(ProjectError, match="script changed"):
        production_api.remove_script(slug, doc["revision"] - 1)
    production_api.remove_script(slug, doc["revision"])
    assert (root / "work/segments/scene_001.json").read_bytes() == final
    assert read_json(root / "work/script/dubbed.json")["lines"][0]["target_text"] == ""


def test_libra_preset_scopes_preserve_cloning_and_reject_partial_batches(monkeypatch):
    from forge.tools import tts_config, voice_assignments

    slug = "libra-preset-scope"
    root, master, _ = explain_ready(slug, 60.0)
    narration.publish_narration(slug, payload_for(master))
    project = read_json(root / "project.json")
    project.update(tts_engine="libra", dubbing_workflow="multi",
                   voice_assignments={"S01": "saved-ref"}, narration_voice_profile="saved-narrator")
    atomic_write_json(root / "project.json", project)
    voice_assignments.save_presets(slug, "libra", {"NARRATOR": "omar"}, project["revision"])
    saved = load_project(slug)
    assert saved["voice_assignments"] == {"S01": "saved-ref"}
    assert saved["narration_voice_profile"] == "saved-narrator"
    assert voice_assignments.presets_for(saved, "libra", "explanation") == {"NARRATOR": "omar"}
    assert voice_assignments.presets_for(saved, "libra", "dubbing") == {}
    assert voice_assignments.generation_project(slug, saved)["voice"] is None
    assert tts_config.options_for("libra", {**saved, "voice": {"ref_wav": "saved-reference"}})["voice_mode"] == "builtin"

    rows = [{"speaker_ref": "S01"}, {"speaker_ref": "S02"}]
    monkeypatch.setattr(workflow, "final_lines", lambda slug: rows)
    atomic_write_json(root / "project.json", {**saved, "ai_visual_mode": "dubbing"})
    with pytest.raises(ProjectError, match="outside this model"):
        voice_assignments.save_presets(slug, "libra", {"S01": "missing"}, saved["revision"])
    voice_assignments.save_presets(slug, "libra", {"S01": "nina"}, saved["revision"])
    saved = load_project(slug)
    with pytest.raises(ProjectError, match="S02"):
        voice_assignments.require_presets(saved, "libra", "dubbing", rows)
    assert voice_assignments.require_presets(saved, "libra", "dubbing", rows[:1]) == {"S01": "nina"}
    voice_assignments.save_presets(slug, "libra", {"S01": "nina", "S02": "jon"}, saved["revision"])
    saved = load_project(slug)
    assert voice_assignments.require_presets(saved, "libra", "dubbing", rows) == {"S01": "nina", "S02": "jon"}
    assert voice_assignments.presets_for(saved, "libra", "explanation") == {"NARRATOR": "omar"}


def test_libra_pace_requires_a_named_style_and_invalid_saved_settings_can_be_repaired():
    from forge.tools import tts_config, tts_engines

    project = {"tts_options": {"libra": {"params": {"style": "default", "pace": "slow"}}}}
    assert tts_config.options_for("libra", project)["params"]["pace"] == "slow"
    with pytest.raises(ProjectError, match="Choose a speaking style"):
        tts_engines.params_for("libra", project)
    with pytest.raises(ProjectError, match="Choose a speaking style"):
        tts_config.update_options("libra", {}, {"params": {"pace": "fast"}})
    for patch in ({"style": "calm"}, {"pace": "normal"}):
        fixed = tts_config.update_options("libra", project, {"params": patch})
        effective = tts_engines.params_for("libra", {"tts_options": fixed})
        assert all(effective[key] == value for key, value in patch.items())

def test_explanation_replacement_preserves_media_and_selective_delete():
    from forge import production_api

    slug = "replace-narration-after-take"
    root, _, _ = explain_ready(slug, 60.0)
    payload = {"segments": [
        {"external_id": "A", "start": 0, "end": 2, "text": "First"},
        {"external_id": "B", "start": 2, "end": 4, "text": "Second"},
    ]}
    published = narration.publish_narration(slug, payload)
    first, second = published["line_ids"]
    for lid in (first, second):
        atomic_write_json(root / "takes" / f"{lid}.json", {"line_id": lid, "generation_id": lid})
        wave = root / "takes/audio" / f"{lid}.wav"
        wave.parent.mkdir(parents=True, exist_ok=True)
        wave.write_bytes(b"original take")
    before = (root / workflow.SCRIPT).read_bytes()
    with pytest.raises(ProjectError):
        narration.publish_narration(slug, {"segments": [{"start": 2, "end": 1, "text": "Bad"}]})
    assert (root / workflow.SCRIPT).read_bytes() == before
    payload["segments"][0]["text"] = "A different line using the same external ID"
    replacement = narration.publish_narration(slug, payload, published["script_revision"])
    assert replacement["line_ids"][0] not in (first, second)
    assert replacement["line_ids"][1] == second
    assert {row["line_id"] for row in tts.list_takes(slug)} == {second}
    assert (root / "takes/audio" / f"{first}.wav").read_bytes() == b"original take"
    assert first in read_json(root / tts.RETIRED)["_removed_narration_slots"]
    production_api.remove_script(slug, replacement["script_revision"], [second])
    assert [line["line_id"] for line in tts._load_lines(root, None)] == replacement["line_ids"][:1]
    assert not tts.list_takes(slug)
    assert (root / "takes/audio" / f"{second}.wav").read_bytes() == b"original take"
