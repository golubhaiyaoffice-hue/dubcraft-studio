"""Real-HTTP harness for the backend contract tests.

``starlette.testclient`` is unavailable in this environment (no ``httpx2``), and
an in-process ASGI call would also skip the lifespan, middleware and streaming
paths that this suite exists to cover. So the app runs on a real loopback socket
in a daemon thread and the tests speak HTTP with the standard library.
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class Server:
    def __init__(self, app, *, timeout: float = 20.0):
        import uvicorn

        self.socket = socket.socket()
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(128)
        self.port = self.socket.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.socket]}, daemon=True)
        self.thread.start()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                status, _ = self.request("GET", "/api/health", timeout=1.0)
                if status == 200:
                    return
            except OSError:
                pass
            time.sleep(0.05)
        raise RuntimeError(f"backend did not become healthy on {self.base}")

    def request(self, method: str, path: str, body=None, *, raw: bool = False,
                timeout: float = 30.0, headers: dict | None = None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read()
                if raw:
                    return response.status, payload
                return response.status, json.loads(payload) if payload else None
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            if raw:
                return exc.code, payload
            try:
                return exc.code, json.loads(payload) if payload else None
            except ValueError:
                return exc.code, {"detail": payload.decode("utf-8", "replace")}

    def get(self, path: str, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path: str, body=None, **kwargs):
        return self.request("POST", path, {} if body is None else body, **kwargs)

    def put(self, path: str, body=None, **kwargs):
        return self.request("PUT", path, {} if body is None else body, **kwargs)

    def delete(self, path: str, **kwargs):
        return self.request("DELETE", path, **kwargs)

    def stream_lines(self, path: str, *, headers: dict | None = None,
                     count: int = 8, timeout: float = 10.0) -> list[str]:
        """Read framed lines from an endless stream (SSE), then disconnect."""
        request = urllib.request.Request(self.base + path, method="GET", headers=headers or {})
        lines = []
        with urllib.request.urlopen(request, timeout=timeout) as response:
            for _ in range(count):
                line = response.readline()
                if not line:
                    break
                lines.append(line.decode("utf-8", "replace").rstrip("\r\n"))
        return lines

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)
        try:
            self.socket.close()
        except OSError:
            pass


def project(root: Path, slug: str, *, overrides: dict | None = None) -> Path:
    """Create a minimal project tree under a projects root (``projects_root()``)."""
    folder = root / slug
    for sub in ("work/audio", "work/asr", "work/segments", "work/script/revisions",
                "work/separation", "work/jobs", "work/locks", "takes/audio",
                "exports", "logs", "voices"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    source = folder / "source.mp4"
    if not source.is_file():
        source.write_bytes(b"contract-test placeholder; never decoded")
    document = {
        "schema_version": "1.0", "revision": 1, "slug": slug, "name": slug,
        "languages": {"source": "zh", "target": "hi"}, "speaker_mode": "single",
        "content_profile": "movie_recap", "sync_mode": "smart_hybrid",
        "asr_engine": "sensevoice", "tts_engine": "voxcpm2", "background": "keep",
        "voice": None,
        "source": {"video_path": str(source), "sha256": None, "size_bytes": source.stat().st_size},
    }
    document.update(overrides or {})
    (folder / "project.json").write_text(json.dumps(document), encoding="utf-8")
    (folder / "state.json").write_text(json.dumps({
        "schema_version": "1.0", "revision": 1, "stage": "imported", "status": "idle",
        "progress": {"done": 0, "total": 0, "label": "Imported"}, "current_line": None,
        "job": {}, "errors": [], "approvals": [],
    }), encoding="utf-8")
    (folder / "artifacts.jsonl").touch()
    return folder


def wav(path: Path, seconds: float = 0.2, rate: int = 16000) -> Path:
    import wave

    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames)
    return path
