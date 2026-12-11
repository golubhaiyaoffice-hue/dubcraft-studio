"""Drive the fork through FilmCraft's authenticated loopback QA interface."""
import json, os, secrets, socket, subprocess, sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
baseline = "--baseline" in sys.argv
qa_slug = os.environ.get("DUBFORGE_QA_SLUG", "editor-render-qa-20261109")
photo_suffix = "-compact" if "--compact" in sys.argv else os.environ.get("DUBFORGE_QA_SCREENSHOT_SUFFIX", "")
candidates = [root / "target/debug/DubCraft.exe", root / "target/debug/filmcraft.exe"]
exe = (root / "target/qa/baseline.exe" if baseline else
       max((path for path in candidates if path.is_file()), key=lambda path: path.stat().st_mtime, default=candidates[0]))
with socket.socket() as reservation:
    reservation.bind(("127.0.0.1", 0))
    port = reservation.getsockname()[1]
token = secrets.token_hex(32)
proc = subprocess.Popen([str(exe), "--demo" if baseline else "--empty", "--no-recover", "--control", str(port), "--data-dir", str(root/"target/qa"/("baseline-prefs" if baseline else "studio-prefs"))], env={**os.environ,"FILMCRAFT_CONTROL_TOKEN":token})
def call(method, **params):
    with socket.create_connection(("127.0.0.1",port),timeout=180) as s:
        s.sendall((json.dumps(dict(id=1,method=method,params=params,token=token))+"\n").encode())
        reply=json.loads(s.makefile("rb").readline())
        if not reply.get("ok"): raise RuntimeError(reply.get("error"))
        return reply.get("result")
capture_dir = Path(os.environ.get("DUBFORGE_QA_CAPTURE_DIR",root / "docs/dubforge/screenshots"))
capture_dir.mkdir(parents=True,exist_ok=True)
def shot(page):
    for attempt in range(5):
        try:
            call("ui.screenshot",path=str(capture_dir / (page+".png")))
            return
        except RuntimeError as error:
            if "revision changed" not in str(error) or attempt==4:
                raise
            time.sleep(.5)
def click(key):
    call("ui.click",id=key)
    time.sleep(.6)
try:
    for attempt in range(100):
        if proc.poll() is not None: raise RuntimeError("App exited before QA")
        try:
            call("ui.elements",prefix="header"); break
        except OSError: time.sleep(.25)
        except RuntimeError as error:
            if "still starting" not in str(error):raise
            time.sleep(.25)
    time.sleep(1)
    if baseline:
        shot("baseline")
        print(call("engine.execute",command="playhead.set",params={"seconds":3}))
        print(call("engine.execute",command="sequence.addEdit",params={"seconds":3}))
        click("program.transport.playback.toggle")
        time.sleep(1)
        click("program.transport.playback.toggle")
    else:
        for attempt in range(70):
            found=call("ui.elements",prefix="studio.project")
            if qa_slug in str(found) or "--drop-proof" in sys.argv: break
            time.sleep(.2)
        resolution = next((arg.split("=", 1)[1] for arg in sys.argv if arg.startswith("--resolution=")), None)
        if resolution:
            qa_width, qa_height = map(int, resolution.split("x", 1))
            call("ui.resize", width=qa_width, height=qa_height)
            time.sleep(.6)
        elif "--desktop" in sys.argv:
            call("ui.resize",width=1920,height=1080)
            time.sleep(.6)
        if "--compact" in sys.argv:
            call("ui.resize",width=1366,height=768)
            time.sleep(.6)
        if not os.environ.get("DUBFORGE_QA_PAGES"):
            shot("home"+photo_suffix)
        if "--refinement" in sys.argv:
            assert not call("ui.elements",prefix="header.mode")
            assert not call("ui.elements",prefix="studio.Prepare")
            click("studio.launch.0")
            assert call("ui.elements",prefix="studio.import")
            shot("empty-prepare"+photo_suffix)
            if "--drop-proof" in sys.argv:
                import shutil
                fixture=Path(os.environ["DUBFORGE_QA_SOURCE"]).resolve(strict=True)
                dest=root/"target/qa"/("import-"+str(time.time_ns())+".mp4")
                shutil.copyfile(fixture,dest)
                qa_slug=dest.stem
                call("ui.focus")
                subprocess.run(["powershell","-NoProfile","-STA","-ExecutionPolicy","Bypass","-File",
                                str(root/"scripts/drop-qa-video.ps1"),str(proc.pid),str(dest)],check=True,timeout=18)
                print("Windows file drop",dest,flush=True)
            else:
                click("studio.Home")
        if "--home-screenshot-only" not in sys.argv:
            if "--drop-proof" not in sys.argv:
                click("studio.project."+qa_slug)
            for _ in range(100):
                window=call("ui.inspect")
                if window["activeSequence"] and call("ui.elements",prefix="program.transport.playback.toggle"):
                    break
                time.sleep(.25)
            else:
                print("Project-open inspection",window,call("ui.elements",prefix="studio."),call("ui.elements",prefix="status.text"),flush=True)
                raise AssertionError(call("ui.elements",prefix="status.text"))
            print("Project state",window["activeSequence"],window["window"],flush=True)
        pages = [] if "--home-only" in sys.argv else os.environ.get("DUBFORGE_QA_PAGES","Prepare,Casting,AI Visual,Script & Dub,Edit").split(",")
        for page in pages:
            click("studio."+page)
            if "--refinement" in sys.argv:
                assert not call("ui.elements",prefix="header.discord")
                # One navigation row: FilmCraft's Import / Edit / Export strip is gone, Export sits
                # in the row, and the menu expander exists in the Edit workspace only.
                assert not call("ui.elements",prefix="header.mode")
                assert bool(call("ui.elements",prefix="studio.menu.toggle")) == (page=="Edit")
                assert call("ui.elements",prefix="studio.Export")
                if page=="Prepare":
                    for _ in range(80):
                        waves=call("ui.elements",prefix="studio.waveform.")
                        if waves: break
                        time.sleep(.15)
                    assert waves,"Source waveform missing"
                    print("Decoded waveform rows",waves,flush=True)
                    click("studio.track.0.muted")
                    click("studio.track.0.muted")
                    if "--drop-proof" in sys.argv:
                        doc=Path(os.environ["DUBFORGE_STUDIO_DATA"])/"projects"/qa_slug/"project.json"
                        assert Path(json.loads(doc.read_text(encoding="utf8"))["source"]["video_path"]).resolve()==dest.resolve()
                        assert len(waves)==1
                    if "--refinement" in sys.argv:
                        click("studio.tab.Transcript")
                        shot("transcript"+photo_suffix)
                        click("studio.tab.Separation")
                if page=="Script & Dub":
                    lines=call("ui.elements",prefix="studio.line.")
                    if lines:click(lines[0]["id"])
                if page=="AI Visual":
                    lines=call("ui.elements",prefix="studio.line.")
                    if lines:click(lines[0]["id"])
                if page=="Casting" and "--wire-proof" in sys.argv:
                    nodes=call("ui.elements",prefix="studio.node.")
                    print("Canvas nodes",nodes,flush=True)
                    assert len(nodes)>=2
                    line="L000002"
                    doc=Path(os.environ["DUBFORGE_STUDIO_DATA"])/"projects"/qa_slug/"work/speakers/human-mapping.json"
                    before=json.loads(doc.read_text(encoding="utf8"))
                    target="S02" if before["assignments"][line]!="S02" else "S03"
                    call("ui.drag",**{"from":{"id":"studio.line."+line},"to":{"id":"studio.node."+target},"steps":24})
                    for _ in range(50):
                        updated=json.loads(doc.read_text(encoding="utf8"))
                        if updated["revision"]>before["revision"]:break
                        time.sleep(.2)
                    assert updated["assignments"][line]==target,(target,updated["assignments"][line],call("ui.elements",prefix="status.text"))
                    print("Wire saved",line,target,"revision",updated["revision"],flush=True)
                    node=nodes[0]
                    x,y,w,h=node["rect"]
                    call("ui.drag",**{"from":{"id":node["id"]},"to":{"x":x+w/2+32,"y":y+h/2+26},"steps":12})
                    moved=call("ui.elements",prefix=node["id"])[0]["rect"]
                    assert moved[0]>x+10 and moved[1]>y+10,(moved,node)
                    print("Node moved",node["id"],node["rect"],moved,flush=True)
                print(page,"UI counters",call("perf.stats").get("ui"),flush=True)
            shot(page.lower().replace(" & ","-").replace(" ","-")+photo_suffix)
        if "--playback-proof" in sys.argv:
            def inspect():
                return call("ui.inspect")
            call("engine.execute",command="playhead.set",params={"seconds":5})
            for page in ["Prepare", "Casting", "AI Visual", "Script & Dub", "Edit", "Prepare"]:
                before=inspect()["playhead"]
                click("studio."+page)
                assert abs(inspect()["playhead"]-before)<254016000000//30, page
                click("program.transport.playback.toggle")
                for _ in range(12):
                    during=inspect()
                    if during["playhead"]>before:
                        break
                    time.sleep(.25)
                call("ui.playback",action="stop")
                assert during["playhead"]>before,(page,during["activeSequence"],during["playback"],call("ui.elements",prefix="status.text"))
                print(page,"playback",before,during["playhead"],flush=True)
            action={"ResizeSplit":{"path":[],"size":{"Ratio":0.52}}}
            call("engine.execute",command="window.dockAction",params={"action":action})
            before=call("ui.docking")["layout"]
            click("studio.Casting")
            click("studio.Prepare")
            assert before==call("ui.docking")["layout"]
            print("Dock resize persisted",flush=True)
        if "--edit-proof" in sys.argv:
            from native_edit_proof import verify
            verify(root,proc,call,click)
finally:
    # Close only this disposable, test-owned child.
    if proc.poll() is None and "--refinement" in sys.argv:
        if "window" in locals() and window.get("activeSequence"):
            call("engine.execute",command="file.save",params={})
        # WM_CLOSE follows the normal shutdown path once the QA project is saved.
    if proc.poll() is None:
        import ctypes
        from ctypes import wintypes
        def close(hwnd, lp):
            pid=wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if pid.value==proc.pid: ctypes.windll.user32.PostMessageW(hwnd,16,0,0)
            return True
        ctypes.windll.user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)(close),0)
        try: proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            call("app.quit")
            proc.wait(timeout=12)
