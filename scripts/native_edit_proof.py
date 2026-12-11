"""Check real native clip replacement and final output in an isolated scratch copy."""
import hashlib
import json
import os
import time
import sys
import urllib.request
from pathlib import Path

import psutil


def verify(root, proc, call, click):
    data = Path(os.environ["DUBFORGE_STUDIO_DATA"]).resolve()
    if not data.is_relative_to((root / "qa").resolve()):
        raise RuntimeError("This test writes to a disposable QA project only")
    slug = "editor-render-qa-20261109"
    proj = data / "projects" / slug / "studio.fcproj"
    def state():
        return json.loads(proj.read_text(encoding="utf-8"))["project"]
    def run(command, **params):
        return call("engine.execute", command=command, params=params)
    def clip_state():
        p = state()
        items = p["items"]
        seq = items[str(p["dubbing_sequences"][2])]["kind"]["Sequence"]
        for track in seq["audio_tracks"]:
            for clip in track["items"]:
                media = items[str(clip["item"])]["kind"]["Media"]["media"]["File"]["path"]
                if Path(media).parent.name == "L500002":
                    return track["id"], clip, media
        raise AssertionError("Fixture has no linked take")

    run("sequence.open",item=state()["dubbing_sequences"][2])
    track, clip, initial = clip_state()
    cid = clip["id"]
    if "--fit-proof" in sys.argv:
        run("timeline.select", clips=[cid], linked=False)
        click("studio.take.fitted")
        run("file.save")
        _, after, linked=clip_state()
        reference=proj.parent/"takes/audio/fitted/L500002.wav"
        assert Path(linked).stem==hashlib.sha256(reference.read_bytes()).hexdigest()
        assert after==clip, "Fitted replacement changed placement or clip parameters"
        result=run("file.exportMedia",path=str(root/"target/qa/fitted-dialogue.mp4"),
            format="h264",range="custom",startSeconds=4,endSeconds=8,wait=True)
        print("Fitted WAV linked at original clip placement", Path(linked).stem, result, flush=True)
        return
    tick = 254016000000
    base = min(clip["start"], 1160006400000)
    dest = base + tick // 2
    run("timeline.select", clips=[cid], linked=False)
    run("timeline.move", moves=[dict(clip=cid, track=track, time=dest)], linked=False)
    run("clip.audioGain", clips=[cid], mode="set", db=-6)
    run("file.save", **{})
    track, edited, _ = clip_state()
    print("Manual edit", cid, clip["start"], edited["start"], flush=True)
    assert edited["start"] == dest
    child = next(c for c in psutil.Process(proc.pid).children(recursive=True)
                 if any(Path(x).name == "backend.py" for x in c.cmdline()))
    args = child.cmdline()
    port = Path(args[args.index(next(x for x in args if Path(x).name == "backend.py"))+1]).read_text()
    def api(suffix, body=None):
        req = urllib.request.Request("http://127.0.0.1:"+port+"/api/projects/"+slug+("/"+suffix if suffix else ""),
            data=None if body is None else json.dumps(body).encode(),headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=45) as r:
            return json.load(r)
    line="L500002"
    original_hash=Path(initial).stem
    if "--regenerate" in sys.argv:
        settings=api("")
        assert settings["project"]["tts_engine"] == "kitten_tts2", "Expected isolated Kitten QA project"
        job=api("tts/regenerate",{"line_id":line})["job_id"]
        for _ in range(180):
            with urllib.request.urlopen("http://127.0.0.1:"+port+"/api/jobs", timeout=3) as reply:
                row=next((r for r in json.load(reply)["jobs"] if r.get("job_id")==job or r.get("id")==job),{})
            if row.get("status") in ("done","completed","success"):
                break
            if row.get("status") in ("failed","error","cancelled"):
                raise AssertionError(row.get("error") or row)
            time.sleep(1)
        print("Regeneration job",row.get("status"),job,flush=True)
        assert next(t for t in api("takes")["takes"] if t["line_id"]==line)["wav_sha256"]!=original_hash
    else:
        history=api("takes/"+line+"/history")["takes"]
        for old in history:
            api("takes/"+line+"/history/"+old["id"]+"/restore",{})
            archived=api("takes")["takes"]
            if next(t for t in archived if t["line_id"]==line)["wav_sha256"]!=original_hash:
                break
        else:
            raise AssertionError("Fixture needs two distinct archived takes")
    # Re-open the saved project through Home to fetch the authoritative take.
    click("studio.Prepare")
    click("studio.Edit")
    # Project selection through the dock refreshes all five views together.
    click("studio.Home")
    click("studio.project."+slug)
    time.sleep(2)
    click("studio.Edit")
    run("sequence.open",item=state()["dubbing_sequences"][2])
    run("timeline.select",clips=[cid],linked=False)
    time.sleep(1)
    click("studio.take.place")
    run("file.save")
    _, after, updated=clip_state()
    print("Updated take", original_hash, Path(updated).stem,flush=True)
    assert initial != updated and after==edited, "Replacement changed clip properties or left original media"
    output=root/"target/qa"/("regenerated-dialogue.mp4" if "--regenerate" in sys.argv else "edited-dialogue.mp4")
    print(run("file.exportMedia",path=str(output),format="h264",range="custom",
        startSeconds=4,endSeconds=8,wait=True),flush=True)
    assert output.is_file() and output.stat().st_size>1024
    print("Edit persistence and native sequence export passed",flush=True)
