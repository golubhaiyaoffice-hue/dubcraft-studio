"""Stop a worker when the service that spawned it is gone.

A worker is a plain child process: separation, ASR, synthesis and the model
daemon all run in one. If the service dies without cancelling them (a crash, a
Task Manager kill, a lost desktop window) the worker keeps computing with no
owner. That is the reported runaway CPU: a Python or model process at full tilt
with no window to explain it.

The Windows job object assigned in `job_control.join_service_job` is the primary
defence. This guard is the portable one, and it still works where a job object
cannot be used - for example when an outer harness already owns a job that
forbids nested assignment.
"""

import os
import sys
import threading
import time

if __package__:
    from ..job_control import _process_gone
else:
    # The model interpreters also launch these workers by file path.
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    try:
        from forge.job_control import _process_gone
    finally:
        sys.path.pop(0)


def install(parent_pid=None, interval=1.0):
    """Exit this process when its parent disappears. Returns True if watching.

    `DUBFORGE_SERVICE_PID` names the service that owns the worker. It is needed
    because the immediate parent can be a launcher: a venv's python.exe starts
    the real interpreter as its own child and waits for it, so watching
    `getppid()` alone misses a service crash. For directly watched jobs, also
    check the launcher so terminating it cancels the real interpreter.
    """
    try:
        declared = os.environ.get("DUBFORGE_SERVICE_PID")
        parent = int(declared) if declared else int(parent_pid if parent_pid is not None else os.getppid())
    except (TypeError, ValueError):
        return False
    if parent <= 0 or parent == os.getpid():
        return False
    parents = {parent}
    if os.environ.get("DUBFORGE_WATCH_WORKER_PARENT") == "1":
        immediate = os.getppid()
        if immediate > 0 and immediate != os.getpid():
            parents.add(immediate)

    def watch():
        while True:
            time.sleep(interval)
            for pid in parents:
                if _process_gone(pid):
                    print(f"[guard] owner pid {pid} is gone; stopping worker {os.getpid()}",
                          file=sys.stderr, flush=True)
                    os._exit(3)

    threading.Thread(target=watch, name="parent-guard", daemon=True).start()
    return True
