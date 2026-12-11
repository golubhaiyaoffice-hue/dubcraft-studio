"""Spawn a python worker and stream its JSONL events to a callback."""

from __future__ import annotations
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Any

EVENT = Callable[[dict], None]


def run_worker(
    python: str,
    module: str,
    job: dict,
    job_file: Path,
    on_event: EVENT,
    timeout_s: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> int:
    if module == "forge.worker.gpu_worker" and job.get("cmd") == "tts_generate":
        from .. import model_runtime
        def durable_event(ev):
            from ..atomicio import append_jsonl
            append_jsonl(Path(job_file).with_suffix('.events.jsonl'),ev)
            on_event(ev)
        return model_runtime.run(job,durable_event,timeout=timeout_s or 1800)
    job_file = Path(job_file)
    job_file.parent.mkdir(parents=True, exist_ok=True)
    job_file.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    src = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [python, "-m", module, "--job", str(job_file)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    on_event(
        {
            "event": "worker_started",
            "worker_pid": proc.pid,
            "worker_module": module,
            "worker_python": python,
            "job_file": str(job_file),
        }
    )
    # The worker must never outlive this service (see job_control.join_service_job).
    from ..job_control import join_service_job
    join_service_job(proc.pid)
    stderr_lines: list[str] = []

    def _drain():
        import sys as _sys

        for line in proc.stderr:  # keep for diagnostics
            stderr_lines.append(line.rstrip())
            print(f"[worker] {line.rstrip()}", file=_sys.stderr, flush=True)
            if len(stderr_lines) > 400:
                stderr_lines.pop(0)

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    events = queue.Queue()

    def read_output():
        try:
            for line in proc.stdout:
                events.put(line)
        finally:
            events.put(None)

    stdout = threading.Thread(target=read_output, daemon=True)
    stdout.start()
    deadline = time.monotonic() + timeout_s if timeout_s else None

    def stop():
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    try:
        ended = False
        while not ended or proc.poll() is None:
            if cancel_check and cancel_check():
                stop()
                on_event({"event": "error", "ok": False, "code": "CANCELLED", "reason": "cancel requested by user"})
                return 4
            if deadline is not None and time.monotonic() >= deadline:
                stop()
                on_event({"event": "error", "ok": False, "code": "TIMEOUT",
                          "reason": f"worker exceeded {timeout_s}s", "stderr_tail": stderr_lines[-10:]})
                return 3
            try:
                line = events.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                ended = True
                continue
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                on_event({"event": "log", "stream": "stdout", "raw": line[:500]})
                continue
            on_event(obj)
        rc = proc.returncode
    finally:
        stop()
        stdout.join(timeout=2)
        t.join(timeout=2)
    if rc != 0:
        on_event(
            {
                "event": "error",
                "ok": False,
                "code": "WORKER_EXIT",
                "reason": f"worker exited {rc}",
                "stderr_tail": stderr_lines[-20:],
            }
        )
    return rc
