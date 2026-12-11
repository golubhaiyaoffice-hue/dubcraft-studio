"""Start the repository-local DubForge service.

Usage: backend.py <ready-file> [data-root] [host-pid]

The service is standalone: it needs only the ``backend`` package and the data
folder. The legacy Agent Workspace is *not* required. Setting the opt-in
``DUBFORGE_LEGACY_SOURCE`` environment variable additionally mounts the unmigrated
legacy workspaces for development; that path is isolated in ``_mount_legacy`` and
can be removed without touching anything else.
"""
import os
import socket
import sys
import threading
import time
from pathlib import Path

root = Path(__file__).resolve().parent.parent
data = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else root / "data"
default = (root / "data").resolve()
qa = (root / "qa").resolve()
explicit = os.environ.get("DUBFORGE_STUDIO_DATA")
# The native app passes its profile folder as argv[2]; that folder is legitimate
# even when it lives outside the repository. Anything else must be the app data
# folder or a disposable QA subfolder, so a typo can never scribble elsewhere.
if data != default and not data.is_relative_to(qa) and not (
        explicit and Path(explicit).resolve() == data):
    raise ValueError(
        "Refusing to use a data folder outside the application folder, a QA "
        "subfolder, or the folder named by DUBFORGE_STUDIO_DATA."
    )
data.mkdir(parents=True, exist_ok=True)
os.environ["FORGE_PROJECTS_ROOT"] = str(data / "projects")
os.environ["FORGE_VOICE_LIBRARY_ROOT"] = str(data / "voices")
# Workers watch this pid (forge/worker/guard.py). The immediate parent is not
# reliable: a venv python.exe runs the interpreter as its own child.
os.environ["DUBFORGE_SERVICE_PID"] = str(os.getpid())
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True
sys.path.insert(0, str(root / "backend"))
os.chdir(root)

import uvicorn
import forge


def _mount_legacy() -> bool:
    """Opt-in development mount of the legacy Agent Workspace.

    Local modules always take precedence, so Prepare works without it. This is
    the only place that touches the legacy tree, and no native route depends on
    it being present.
    """
    source = os.environ.get("DUBFORGE_LEGACY_SOURCE")
    if not source:
        return False
    legacy = Path(source).resolve()
    package = legacy / "src/forge"
    if not package.is_dir():
        raise ValueError(f"DUBFORGE_LEGACY_SOURCE has no src/forge package: {legacy}")
    os.environ["DUBFORGE_LEGACY_SOURCE"] = str(legacy)
    forge.__path__.append(str(package))
    from forge import tools, worker

    tools.__path__.append(str(package / "tools"))
    worker.__path__.append(str(package / "worker"))
    return True


legacy = _mount_legacy()

from forge import prepare_api
from forge.job_control import _process_gone, identity, liveness

app = prepare_api.app
if legacy:
    from forge.server import app as legacy_api

    prepare_api.use_legacy(legacy_api)

ready = Path(sys.argv[1])
stop = ready.with_name("stop")
host_pid = int(sys.argv[3]) if len(sys.argv) > 3 else os.getppid()
def _host_watch():
    # Retain a kernel handle to this exact process. Windows may keep an exited
    # PID around, and querying its exit code is not equivalent to waiting on it.
    if os.name == "nt":
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x00100000, False, host_pid)
        if handle:
            return lambda: kernel.WaitForSingleObject(handle, 0) != 258, lambda: kernel.CloseHandle(handle)
    token = identity(host_pid)
    if token:
        return lambda: liveness(host_pid, token) != "alive", lambda: None
    raise RuntimeError("Unable to verify the owning application process. Relaunch DubCraft Studio.")


def _startup_error(message):
    ready.with_name("startup-error").write_text(message, encoding="utf-8")
    raise SystemExit(message)


try:
    _host_gone, _close_host = _host_watch()
except RuntimeError as exc:
    _startup_error(str(exc))


def _lock(handle) -> None:
    """Exclusive, non-blocking lock that also works off Windows."""
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


with (data / "backend.lock").open("a+b") as lock, socket.socket() as listener:
    if lock.tell() == 0:
        lock.write(b"\0")
        lock.flush()
    deadline = time.monotonic() + 7
    while True:
        if _host_gone() or stop.exists():
            _close_host()
            _startup_error("The owning application closed during backend startup.")
        try:
            _lock(lock)
            break
        except OSError:
            if time.monotonic() >= deadline:
                _close_host()
                _startup_error("Another backend still holds backend.lock in this data folder. "
                               "Close the other DubCraft session and select Reconnect. "
                               "If its window is gone, restart Windows to release the old backend.")
            time.sleep(0.12)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", log_level="warning", timeout_graceful_shutdown=5))

    watcher_finished = threading.Event()

    def observe_shutdown():
        while not watcher_finished.wait(0.12) and not server.should_exit:
            if stop.exists() or not ready.parent.is_dir() or _host_gone():
                server.should_exit = True
                break
        if watcher_finished.is_set():
            return
        # Uvicorn finishes in-flight work before it stops. The desktop app that
        # started this service is gone, so cancel its jobs first: an unwatched
        # service must not keep a GPU worker computing. Then bound the graceful
        # path, because one stuck call would otherwise hold the port, the GPU
        # lock and the data folder with no window to close.
        try:
            stopped = prepare_api.cancel_all()
            if stopped:
                print(f"[shutdown] cancelled {stopped} job(s); the desktop app is gone",
                      file=sys.stderr, flush=True)
        except Exception as exc:  # shutdown must proceed regardless
            print(f"[shutdown] cancel failed: {exc}", file=sys.stderr, flush=True)

        def guard():
            time.sleep(45.0)
            print("[shutdown] graceful stop timed out; forcing exit", file=sys.stderr, flush=True)
            os._exit(0)

        threading.Thread(target=guard, daemon=True).start()

    watcher = threading.Thread(target=observe_shutdown, daemon=True)
    watcher.start()
    ready.write_text(str(listener.getsockname()[1]), encoding="ascii")
    try:
        server.run(sockets=[listener])
    finally:
        watcher_finished.set()
        watcher.join(timeout=0.5)
        _close_host()
        if legacy:
            from forge import model_runtime

            if model_runtime.proc and not model_runtime.busy:
                model_runtime.unload()
