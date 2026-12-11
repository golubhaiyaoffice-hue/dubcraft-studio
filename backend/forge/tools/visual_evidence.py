"""Project-owned contact sheets with optional native visual and transcript evidence."""
from __future__ import annotations

import hashlib
import html
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from pydantic import BaseModel, Field

from ..atomicio import atomic_write_json, read_json
from ..paths import ffmpeg_bin, ffprobe_bin
from ..project import ProjectError, load_project, require_project
from . import ai_explain, ai_visual, dubbing_exchange, dubbing_workflow, narration

VERSION = 3
TRANSLATION = (
    "Translate every exported dialogue into the target language. Keep names and meaning, "
    "write spoken dialogue, and use the source durations to guide pacing."
)
NARRATION = (
    "Write chronological narration for the selected target language. Describe only what "
    "is supported by the observed events and audio."
)
TRANSLATION_CONTRACT = (
    "Return one JSON object with target and lines. Copy the target language code and include exactly "
    "one {id, speaker, text} per exported ID. Keep each speaker. Put only the translation in text. "
    "Do not return new timings or source fields. The project preserves its source segment timing."
)
START_HERE = """# Start here

1. Read **evidence.json** and the writing instructions below. Check the workflow, language and analysis status.
2. Open **index.html**, or read each block beside the contact sheets. Inspect every relevant image in chronological order.
3. Use each block's zero-based transcript_refs to find the matching original entries in transcript. A line spanning blocks can be referenced more than once.
4. Treat local model descriptions as preliminary observations. Verify identities, relationships, actions and chronology against the available evidence.
5. Report inaccessible evidence and avoid inventing details. Stale, pending, failed, skipped and partial analysis is not current, complete analysis.

Contact sheets are sampled stills. The source contact sheets cover the full video, including time outside analysis blocks. Use their timestamps to locate the images relevant to each block.
"""
MAX_SHEET_FRAMES = 20
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
log = logging.getLogger(__name__)


class Settings(BaseModel):
    frame_interval_s: float = Field(2.5, ge=0.25, le=60, allow_inf_nan=False)
    writing_prompt: str = Field("", max_length=3000)


def _root(slug, mode):
    return require_project(slug) / "exports" / "visual-evidence" / mode


def _settings(root):
    return Settings.model_validate(read_json(root / "settings.json", {}))


def configure(slug, mode, settings):
    root = _root(slug, mode)
    with dubbing_workflow._lock(slug):
        if settings != _settings(root):
            atomic_write_json(root / "settings.json", settings.model_dump())


def _transcript(root):
    # Raw ASR units preserve acquisition IDs and text, including excluded rows.
    for name, field in (("work/asr/raw_asr_units.json", "source_text"),
                        ("work/asr/transcript.json", "text"),
                        ("work/speakers/review/scene_001.json", "source_text"),
                        ("work/segments/scene_001.json", "source_text")):
        doc = read_json(root / name, {}) or {}
        if (doc.get("meta") or {}).get("policy") == "narration":
            continue
        lines = []
        for row in doc.get("lines") or doc.get("segments") or []:
            if not isinstance(row, dict):
                continue
            start, end, text = row.get("start"), row.get("end"), row.get(field)
            if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (start, end)):
                continue
            if end <= start or not isinstance(text, str):
                continue
            lines.append({"id": row.get("line_id", row.get("id")), "start": start, "end": end, "text": text,
                          **{key: row[key] for key in ("speaker_ref", "speaker", "raw_unit_id", "included")
                             if key in row}})
        if lines:
            return {"source": name, "lines": lines}
    return {"source": None, "lines": []}


def _visual_analysis(raw, observations, reviewed):
    if raw and not reviewed:
        return raw
    if not observations:
        return raw
    if "scene" in observations or "dialogues" in observations:
        scene_fields = ("scene_situation", "visible_actions", "visible_characters", "atmosphere", "uncertainty")
        line_fields = ("line_id", "vocal_emotion", "vocal_delivery", "visual_context", "uncertainty", "observation")
        scene = {key: value for key in scene_fields if (value := (observations.get("scene") or {}).get(key))}
        lines = [{key: row[key] for key in line_fields if row.get(key)}
                 for row in observations.get("dialogues", [])]
        lines = [row for row in lines if set(row) - {"line_id"}]
        return ({"scene": scene} if scene else {}) | ({"dialogues": lines} if lines else {}) or raw
    fields = ("setting", "actions", "sounds", "characters", "uncertainty")
    return {key: observations[key] for key in fields if observations.get(key)} or raw


def _observation(block, folder, result, state, observations):
    raw_path = folder / Path(result.get("response_file") or "response.txt").name
    raw = raw_path.read_text(encoding="utf-8") if raw_path.is_file() and result else None
    reviewed = (result.get("human_review") or {}).get("status") in ("edited", "approved")
    analysis = _visual_analysis(raw, observations, reviewed)
    return {"block_id": block["id"], "start": block["start"], "end": block["end"],
            "status": state, **({"analysis": analysis} if analysis else {})}


def _current_blocks(analysis):
    return sum(block["status"] == "completed" and bool(block.get("analysis")) for block in analysis)


def _snapshot(slug, mode):
    project = load_project(slug)
    if ai_explain.mode(project) != mode:
        raise ProjectError("EVIDENCE_MODE_CHANGED", "Switch to this AI Visual workflow first.")
    source = ai_explain._source(project)
    duration = narration._source_duration(project)
    transcript = _transcript(require_project(slug))
    analysis = []
    plan_id = analysis_id = None
    if mode == "explanation":
        folder = ai_explain._folder(slug)
        plan = read_json(folder / "plan.json", {}) or {}
        if plan.get("blocks"):
            options, warning = ai_explain._load_options(project)
            plan_changed = (plan.get("source_key") != ai_explain._source_key(source, duration)
                            or plan.get("planning", [30., 8.]) != [options.block_s, options.min_block_s])
            context = (project, options, source, duration, ai_explain._transcript(require_project(slug))
                       if options.include_transcript else {"available": False, "source": None, "engine": None, "lines": []},
                       warning)
            plan_id = plan.get("plan_fingerprint")
            master = read_json(folder / "master_explain.json", {}) or {}
            if not plan_changed and plan_id == master.get("plan_fingerprint"):
                analysis_id = master.get("analysis_fingerprint")
            for row in ai_explain._rows(slug, context, plan, plan_changed=plan_changed):
                block, state, result = row["block"], row["state"], row["effective"]
                analysis.append(_observation(block, ai_explain._block_dir(slug, block["id"]),
                                             result if state["status"] == "completed" else {},
                                             state["status"], result.get("observations") if state["status"] == "completed" else None))
    else:
        folder = ai_visual._folder(slug)
        plan = read_json(folder / "blocks_plan.json", {}) or {}
        plan_id = plan.get("fingerprint")
        if plan_id and plan.get("blocks"):
            try:
                plan_changed = plan.get("source") != str(source) or plan_id != ai_visual._inputs(slug)[-1]
            except ProjectError:
                plan_changed = True
            run = folder / "runs" / plan_id
            results = ai_visual._read_results(plan, run) if not plan_changed else {}
            skipped = (read_json(run / "analysis_manifest.json", {}) or {}).get("state") == "skipped"
            for block in plan["blocks"]:
                original = results.get(block["id"]) or {}
                state = "stale" if plan_changed else "skipped" if skipped else original.get("status", "pending")
                result = ai_visual._reviewed_result(slug, block, source, original) if state == "completed" else {}
                observations = {key: result[key] for key in ("scene", "dialogues") if key in result} or None
                analysis.append(_observation(block, ai_visual._checkpoint(run, block), result, state, observations))
        try:
            # This projection requires current Final Segments. Physical source
            # evidence remains useful before a Dubbing script is ready.
            transcript["dubbing_input"] = dubbing_exchange.export(slug)["input"]
        except ProjectError:
            pass
    stat = source.stat()
    language = project.get("languages") or {}
    return source, {
        "workflow": mode, "source": {"name": source.name, "duration_s": duration, "size_bytes": stat.st_size},
        "source_language": language.get("source"), "target_language": language.get("target"),
        "plan_fingerprint": plan_id, "analysis_fingerprint": analysis_id,
    }, sorted(analysis, key=lambda block: (block["start"], block["block_id"])), transcript


def _fingerprint(source, manifest, analysis, transcript, settings):
    inputs = [VERSION, str(source), source.stat().st_mtime_ns, manifest, analysis, transcript, settings.model_dump()]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _current(root):
    doc = read_json(root / "current.json", {}) or {}
    folder = doc.get("folder", "")
    if not re.fullmatch(r"pack-[0-9a-f]{32}", folder):
        return None, doc
    pack = root / folder
    if (pack / "Evidence_Pack.zip").is_file() and (pack / "evidence/index.html").is_file():
        return pack, doc
    return None, doc


def status(slug, mode):
    root = _root(slug, mode)
    settings = _settings(root)
    pack, current = _current(root)
    result = {"mode": mode, "settings": settings.model_dump(),
              "state": "outdated" if pack else "missing", "can_rebuild": False,
              "zip_path": str(pack / "Evidence_Pack.zip") if pack else None,
              "index_path": str(pack / "evidence/index.html") if pack else None}
    try:
        source, metadata, analysis, transcript = _snapshot(slug, mode)
        fingerprint = _fingerprint(source, metadata, analysis, transcript, settings)
        result["current_blocks"] = _current_blocks(analysis)
        result["total_blocks"] = len(analysis)
        result["can_rebuild"] = True
        if pack and current.get("fingerprint") == fingerprint:
            result["state"] = "ready"
        result["error"] = (read_json(root / "error.json", {}) or {}).get("message")
    except (ProjectError, OSError, ValueError) as exc:
        if mode == "explanation" and not pack and isinstance(exc, ProjectError) and exc.code == "ANALYSIS_RANGE_INVALID":
            result["error"] = "AI Visual evidence is optional. You can import narration below."
        else:
            result["error"] = exc.reason if isinstance(exc, ProjectError) else str(exc)
    return result


def _font():
    if os.name != "nt":
        return ""
    # An explicit font works with the Windows FFmpeg builds that lack fontconfig.
    path = (Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts/segoeui.ttf").as_posix()
    return "fontfile='" + path.replace(":", r"\:").replace("'", r"'\''") + "':"


def _page_sizes(frame_count):
    pages = math.ceil(frame_count / MAX_SHEET_FRAMES)
    per_page, extra = divmod(frame_count, pages)
    return [per_page + (index < extra) for index in range(pages)]


def _grid(size):
    columns = 2 if size == 4 else min(4, size)
    return columns, math.ceil(size / columns)


def _contact_sheets(source, block, destination, interval):
    bid, start, end = block["block_id"], float(block["start"]), float(block["end"])
    if not re.fullmatch(r"[A-Za-z0-9_-]+", bid) or not math.isfinite(end) or not 0 <= start < end:
        raise ValueError(f"Invalid source range for {bid}.")
    # Select the first decoded frame at or after each sampling point.
    select = (f"gte(t,{start})*lt(t,{end})*if(isnan(prev_selected_t),1,"
              f"gte(t,{start}+(floor((prev_selected_t-{start})/{interval}+0.00000001)+1)*{interval}))")
    caption = (rf"{bid}  |  Source %{{pts\:hms}}" if block.get("source_coverage")
               else rf"{bid}  |  Block %{{pts\:hms\:{-start}}}  |  Source %{{pts\:hms}}")
    ffmpeg = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-nostats", "-filter_threads", "1"]

    def run(command, timeout=120):
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=NO_WINDOW, check=True)

    def extract(seek, selection, label, path):
        filters = (f"select='{selection}',showinfo,scale=384:trunc(384/dar/2)*2,setsar=1,pad=iw:ih+24,"
                   f"drawtext={_font()}text='{label}':fontsize=12:fontcolor=white:x=5:y=h-19")
        stderr = run([*ffmpeg, "-v", "info", "-copyts", "-start_at_zero", "-ss", str(seek),
                      "-to", str(end + 1), "-i", str(source), "-map", "0:v:0", "-vf", filters,
                      "-fps_mode", "passthrough", "-threads", "1", "-c:v", "png", str(path)]).stderr
        match = re.search(r"config in time_base: (\d+)/(\d+)", stderr)
        if not match:
            return []
        numerator, denominator = map(int, match.groups())
        return [int(point) * numerator / denominator
                for point in re.findall(r"\bpts:\s*(-?\d+)\s+pts_time:", stderr)]

    # Stage lossless frames from just one block and arrange the actual decoded
    # frame count, including variable-rate sources and short blocks.
    with tempfile.TemporaryDirectory(prefix=".frames-", dir=destination.parent) as temp:
        path = Path(temp) / "frame-%04d.png"
        pts = extract(start, select, caption, path)
        held_frame = None
        if not pts:
            # A sub-frame range may have no frame onset. Preserve the actual
            # onset of the frame held on-screen alongside the in-point label.
            probe = run([ffprobe_bin(), "-v", "error", "-read_intervals", f"{max(0, start - 2)}%{end + 1}",
                         "-show_entries", "frame=best_effort_timestamp_time:format=start_time",
                         "-select_streams", "v:0", "-of", "json", str(source)], timeout=30)
            frames = json.loads(probe.stdout)
            origin = float(frames.get("format", {}).get("start_time") or 0)
            choices = [float(f["best_effort_timestamp_time"]) - origin for f in frames.get("frames", [])
                       if f.get("best_effort_timestamp_time") is not None]
            available = [t for t in choices if 0 <= t <= start]
            if not available:
                raise ValueError(f"No source video frame is available for {bid} at {start:.3f}s.")
            preceding = max(available)
            source_timecode = ai_explain._tc(start).replace(":", r"\:")
            label = rf"{bid}  |  Block 00\:00\:00.000  |  Source {source_timecode}"
            pts = extract(max(0, preceding - .001), f"between(t,{preceding - .00001},{preceding + .00001})", label, path)
            if len(pts) == 1:
                held_frame = round(pts[0], 9)
                pts = [start]

        if not pts or len(pts) != len(list(Path(temp).glob("frame-*.png"))):
            raise ValueError(f"Could not map the decoded source frames for {bid} to their sheets.")
        if any(not start <= timestamp < end for timestamp in pts):
            raise ValueError(f"Decoded frame outside the planned source range for {bid}.")

        mapping = []
        offset = 0
        for page, count in enumerate(_page_sizes(len(pts)), start=1):
            columns, rows = _grid(count)
            name = f"{bid}.jpg" if page == 1 else f"{bid}-{page:03d}.jpg"
            tile = f"tile={columns}x{rows}:nb_frames={count}:padding=4:color=0x151515"
            run([*ffmpeg, "-v", "error", "-start_number", str(offset + 1), "-i", str(path), "-vf", tile,
                 "-frames:v", "1", "-update", "1", "-threads", "1", "-c:v", "mjpeg",
                 "-pix_fmt", "yuvj420p", "-q:v", "2", str(destination / name)])
            sheet = {"path": f"contact_sheets/{name}", "frames_s": [round(t, 9) for t in pts[offset:offset + count]]}
            if held_frame is not None:
                sheet["held_frame_pts_s"] = held_frame
            mapping.append(sheet)
            offset += count
        return mapping


def _source_sheets(source, duration, destination, interval):
    # Bound intermediate PNG storage by rendering balanced batches of the same
    # sampling grid. Batch positions depend solely on duration and interval.
    sheets = []
    frame_index = 0
    for page, count in enumerate(_page_sizes(math.ceil(duration / interval)), start=1):
        start = frame_index * interval
        frame_index += count
        end = min(duration, frame_index * interval)
        sheets.extend(_contact_sheets(source, {"block_id": f"Source-{page:04d}", "start": start,
                                               "end": end, "source_coverage": True}, destination, interval))
    return sheets


def _document(metadata, analysis, transcript, sheets, settings, source_sheets=()):
    # Only these fields are public. Internal checkpoints and script exchange
    # context retain their full schemas.
    original = [{"start": row["start"], "end": row["end"], "text": row["text"],
                 **({"id": row["id"]} if row.get("id") is not None else {}),
                 **({"speaker": speaker} if (speaker := row.get("speaker_ref") or row.get("speaker")) else {})}
                for row in transcript["lines"]]
    dubbing = [{key: line[key] for key in ("id", "speaker", "start", "end", "text")}
               for group in transcript.get("dubbing_input", {}).get("blocks", []) for line in group["lines"]]
    blocks = []
    for record, mapping in zip(analysis, sheets, strict=True):
        start, end = record["start"], record["end"]
        block = {key: record[key] for key in ("block_id", "start", "end", "status", "analysis") if key in record}
        block["contact_sheets"] = mapping
        block["transcript_refs"] = [idx for idx, row in enumerate(original) if row["start"] < end and row["end"] > start]
        if dubbing:
            block["dubbing_ids"] = [line["id"] for line in dubbing if line["start"] < end and line["end"] > start]
        blocks.append(block)
    doc = {"schema_version": VERSION, "mode": metadata["workflow"],
           "source": {"name": metadata["source"]["name"], "duration_s": metadata["source"]["duration_s"]},
           "target_language": metadata["target_language"],
           "timestamp_basis": {"unit": "seconds", "source": "original video timeline normalized to media start",
                               "bounds": "[start,end)", "frames": "frames_s lists source times in sheet reading order",
                               "held_frame_pts_s": "original onset when a frame was already on screen at block start"},
           "frame_interval_s": settings.frame_interval_s,
           "analysis_complete": bool(blocks) and _current_blocks(analysis) == len(blocks),
           "source_contact_sheets": list(source_sheets), "blocks": blocks, "transcript": original}
    if metadata.get("source_language"):
        doc["source_language"] = metadata["source_language"]
    if doc["mode"] == "explanation" and metadata.get("analysis_fingerprint"):
        doc["analysis_fingerprint"] = metadata["analysis_fingerprint"]
    if doc["mode"] == "dubbing":
        doc["dubbing_lines"] = dubbing
    return doc


def _index(doc):
    def escape(value):
        return html.escape(str(value))
    body = []
    for block in doc["blocks"]:
        images = "".join(
            f'<figure><a href="{sheet["path"]}"><img loading="lazy" src="{sheet["path"]}" '
            f'alt="Contact sheet for {escape(block["block_id"])}"></a></figure>'
            for sheet in block["contact_sheets"])
        lines = []
        for ref in block["transcript_refs"]:
            row = doc["transcript"][ref]
            speaker = f' · {escape(row["speaker"])}' if row.get("speaker") else ""
            lines.append(f'<li><time>{ai_explain._tc(row["start"])}–{ai_explain._tc(row["end"])}</time> '
                         f'{escape(row.get("id", ""))}{speaker} · {escape(row["text"])}</li>')
        text = "<ul>" + "".join(lines) + "</ul>" if lines else "<p>No timed transcription in this block.</p>"
        analysis = block.get("analysis")
        if isinstance(analysis, dict):
            analysis = json.dumps(analysis, indent=2, ensure_ascii=False)
        body.append(
            f'<section id="{escape(block["block_id"])}"><h2>{escape(block["block_id"])} · '
            f'{ai_explain._tc(block["start"])}–{ai_explain._tc(block["end"])}</h2>'
            f'{images}<h3>Visual analysis · {escape(block["status"])}</h3>'
            f'<pre>{escape(analysis or "No observations available.")}</pre>'
            f'<h3>Source transcription</h3>{text}</section>')
    mode = doc["mode"].title()
    if not doc["blocks"]:
        coverage = "No AI Visual analysis available."
    else:
        coverage = "Analysis complete" if doc["analysis_complete"] else "Analysis incomplete. See each block’s status."
    source_images = "".join(
        f'<figure id="{sheet["path"]}"><a href="{sheet["path"]}"><img loading="lazy" src="{sheet["path"]}" '
        f'alt="Source contact sheet at {ai_explain._tc(sheet["frames_s"][0])}"></a></figure>'
        for sheet in doc["source_contact_sheets"]
    )
    timed_transcript = "<p>No timed source transcription available.</p>"
    if doc["transcript"]:
        timed_transcript = "<details><summary>Full source transcription</summary><ul>" + "".join(
            f'<li><time>{ai_explain._tc(row["start"])}–{ai_explain._tc(row["end"])}</time> '
            f'{escape(row.get("id", ""))} · {escape(row.get("speaker", ""))} · {escape(row["text"])}</li>'
            for row in doc["transcript"]
        ) + "</ul></details>"
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{mode} Visual Evidence</title>
<style>
  body {{ max-width:1180px;margin:32px auto;padding:0 16px;background:#171719;color:#e2e2e2;
          font:16px/1.5 system-ui,sans-serif }} a {{ color:#a6c6ff }} nav a {{ margin-right:16px }}
  section {{ background:#232326;border:1px solid #39393c;border-radius:8px;margin:24px 0;padding:20px }}
  figure {{ margin:12px 0 }} img {{ display:block;max-width:100%;height:auto }}
  pre {{ font:inherit;white-space:pre-wrap;overflow-wrap:anywhere }} time {{ color:#aaa }}
  h1,h2,h3 {{ line-height:1.25 }}
</style>
<h1>{mode} Visual Evidence</h1><p>{escape(doc["source"]["name"])} · {len(doc["blocks"])} planned blocks</p>
<p>{coverage}</p><nav><a href="START_HERE.md">Reading guide and task prompt</a><a href="evidence.json">Evidence data</a></nav>
<section><h2>Full source contact sheets</h2>{source_images}</section>
{timed_transcript}
{"".join(body)}
</html>
"""


def _start_here(doc, settings):
    explanation = doc["mode"] == "explanation"
    writing = settings.writing_prompt or (NARRATION if explanation else TRANSLATION)
    language = doc.get("target_language") or "the target language configured in the project"
    if explanation:
        contract = ai_explain.NARRATION_PROMPT
    else:
        contract = ("Use the top-level dubbing_lines in evidence.json as the authoritative ordered dialogue list. "
                    "Return every ID exactly once. Block references and original transcript rows are context only. "
                    "Do not add, omit, split or merge lines. "
                    f"{TRANSLATION_CONTRACT}")
    return (f"{START_HERE}\n## {doc['mode'].title()} script instructions\n\n{writing}\n\n"
            f"Target language: {language}\n\n{contract}\n")


def _build(slug, mode, root):
    with dubbing_workflow._lock(slug):
        settings = _settings(root)
        source, metadata, analysis, transcript = _snapshot(slug, mode)
        fingerprint = _fingerprint(source, metadata, analysis, transcript, settings)
        root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".build-", dir=root) as temp:
        staged = Path(temp)
        evidence = staged / "evidence"
        sheets = evidence / "contact_sheets"
        sheets.mkdir(parents=True)
        source_sheets = _source_sheets(source, metadata["source"]["duration_s"], sheets, settings.frame_interval_s)
        mappings = [[sheet for sheet in source_sheets
                     if any(record["start"] <= frame < record["end"] for frame in sheet["frames_s"])]
                    for record in analysis]
        doc = _document(metadata, analysis, transcript, mappings, settings, source_sheets)
        (evidence / "evidence.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n",
                                                encoding="utf-8")
        (evidence / "START_HERE.md").write_text(_start_here(doc, settings), encoding="utf-8")
        (evidence / "index.html").write_text(_index(doc), encoding="utf-8")
        with ZipFile(staged / "Evidence_Pack.zip", "w", compression=ZIP_DEFLATED) as archive:
            for path in sorted(evidence.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(evidence).as_posix(),
                                  compress_type=ZIP_STORED if path.suffix == ".jpg" else ZIP_DEFLATED)
        with dubbing_workflow._lock(slug):
            if fingerprint != _fingerprint(*_snapshot(slug, mode), _settings(root)):
                raise ProjectError("EVIDENCE_INPUTS_CHANGED", "Evidence inputs changed during export. Rebuild the ZIP.")
            previous, _ = _current(root)
            pack = root / f"pack-{uuid.uuid4().hex}"
            staged.rename(pack)
            try:
                atomic_write_json(root / "current.json", {"folder": pack.name, "fingerprint": fingerprint})
            except OSError:
                shutil.rmtree(pack, ignore_errors=True)
                raise
            if previous:
                shutil.rmtree(previous, ignore_errors=True)
            (root / "error.json").unlink(missing_ok=True)
    return {"mode": mode, "blocks": len(analysis), "analysis_complete": doc["analysis_complete"]}


def build(slug, mode):
    root = _root(slug, mode)
    try:
        return _build(slug, mode, root)
    except (OSError, ValueError, subprocess.SubprocessError, ProjectError) as exc:
        message = exc.reason if isinstance(exc, ProjectError) else str(exc)
        if isinstance(exc, subprocess.CalledProcessError):
            message = "FFmpeg could not generate the contact sheet. " + (exc.stderr or "")[-700:].strip()
        # Keep the last published pack available after a failed rebuild.
        if root.is_dir():
            try:
                atomic_write_json(root / "error.json", {"message": message})
            except OSError:
                log.warning("Could not store the Visual Evidence error for %s", slug, exc_info=True)
        raise ProjectError("EVIDENCE_EXPORT_FAILED", message) from exc


def after_analysis(slug, mode, action, result):
    if action == "plan" or result.get("paused"):
        return
    try:
        result["evidence"] = build(slug, mode)
    except ProjectError as exc:
        # A failed packaging operation must never change the analysis outcome.
        result["evidence_error"] = str(exc)

