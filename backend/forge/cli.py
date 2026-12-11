"""`python -m forge` - the operator CLI for the native backend.

Deliberately small (owner decision D-03): this is **not** the legacy `forge`
command set. It is a thin client for the same HTTP API the native UI uses, so
anything it can do, the UI can do, and there is exactly one code path.

Every command prints JSON on stdout so an agent can consume it directly; a
failure prints the structured refusal on stderr and exits 1. Read-only commands
never create, repair or "fix" a project.

Usage:
  python -m forge serve [--host H] [--port P]
  python -m forge doctor
  python -m forge capabilities
  python -m forge hardware
  python -m forge models [--category tts] [--task tts]
  python -m forge projects
  python -m forge project SLUG
  python -m forge state SLUG
  python -m forge script SLUG
  python -m forge takes SLUG
  python -m forge qc SLUG [--verify]
  python -m forge jobs [SLUG]
  python -m forge cancel SLUG | pause SLUG
  python -m forge stage SLUG NAME        (prepare_input, separation, transcribe_review,
                                          final_segments, tts)
  python -m forge tts SLUG [--line L000123]
  python -m forge events SLUG             (stream; Ctrl-C to stop)

The base URL comes from --url, then FORGE_URL, then http://127.0.0.1:<port>.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

STAGES = ("prepare_input", "separation", "transcribe_review", "final_segments", "tts")


def base_url(explicit: str | None) -> str:
    if explicit:
        return explicit.rstrip("/")
    if os.environ.get("FORGE_URL"):
        return os.environ["FORGE_URL"].rstrip("/")
    from .paths import port

    return f"http://127.0.0.1:{port()}"


def headers() -> dict:
    token = (os.environ.get("FORGE_TOKEN") or "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


class Refused(RuntimeError):
    def __init__(self, status: int, payload):
        self.status = status
        self.payload = payload
        code = payload.get("code") if isinstance(payload, dict) else None
        reason = (payload or {}).get("reason") if isinstance(payload, dict) else str(payload)
        super().__init__(f"{code or f'HTTP {status}'}: {reason}")


def call(method: str, path: str, body=None, *, url: str):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", **headers()})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw) if raw else {}
        except ValueError:
            payload = {"reason": raw.decode("utf-8", "replace")}
        raise Refused(exc.code, payload) from None
    except urllib.error.URLError as exc:
        raise Refused(0, {"code": "BACKEND_UNREACHABLE",
                          "reason": f"{url} is not reachable ({exc.reason}).",
                          "next_action": "Start it with `python -m forge serve`."}) from None


def stream(path: str, url: str) -> int:
    request = urllib.request.Request(url + path, headers=headers())
    with urllib.request.urlopen(request, timeout=3600) as response:
        for line in response:
            sys.stdout.write(line.decode("utf-8", "replace"))
            sys.stdout.flush()
    return 0


def serve(args) -> int:
    import uvicorn

    from .prepare_api import app

    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m forge", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="backend base URL (default: FORGE_URL or loopback port)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="run the API on this machine")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--log-level", default="info")

    sub.add_parser("doctor", help="health + setup readiness")
    sub.add_parser("capabilities", help="what this build does and does not do")
    sub.add_parser("hardware", help="machine scan and profiles")

    p = sub.add_parser("models", help="model registry with evaluation")
    p.add_argument("--category")
    p.add_argument("--task", help="print the recommendation for one task")

    sub.add_parser("projects", help="list projects")
    for name in ("project", "state", "script", "takes"):
        p = sub.add_parser(name, help=f"read the project {name}")
        p.add_argument("slug")

    p = sub.add_parser("qc", help="check stored artifacts")
    p.add_argument("slug")
    p.add_argument("--verify", action="store_true", help="write exports/qc.json")

    p = sub.add_parser("jobs", help="job list (all, or one project)")
    p.add_argument("slug", nargs="?")

    for name in ("cancel", "pause"):
        p = sub.add_parser(name, help=f"request {name} of the running stage")
        p.add_argument("slug")

    p = sub.add_parser("stage", help="run one prepare stage")
    p.add_argument("slug")
    p.add_argument("name", choices=STAGES)

    p = sub.add_parser("tts", help="generate speech for missing/failed lines")
    p.add_argument("slug")
    p.add_argument("--line", help="regenerate exactly one line id")
    p.add_argument("--force", action="store_true", help="regenerate approved lines too")

    p = sub.add_parser("events", help="stream project events (SSE)")
    p.add_argument("slug")

    args = parser.parse_args(argv)
    if args.command == "serve":
        if args.port is None:
            from .paths import port

            args.port = port()
        return serve(args)

    url = base_url(args.url)
    try:
        if args.command == "doctor":
            out = {"health": call("GET", "/api/health", url=url),
                   "setup": call("GET", "/api/system/setup", url=url)}
        elif args.command == "capabilities":
            out = call("GET", "/api/capabilities", url=url)
        elif args.command == "hardware":
            out = call("GET", "/api/system/hardware", url=url)
        elif args.command == "models":
            query = ""
            if args.category:
                query = f"?category={args.category}"
            out = call("GET", f"/api/models{query}", url=url)
            if args.task:
                out = call("POST", "/api/models/recommend", {"task": args.task}, url=url)
        elif args.command == "projects":
            out = call("GET", "/api/projects", url=url)
        elif args.command == "project":
            out = call("GET", f"/api/projects/{args.slug}", url=url)
        elif args.command == "state":
            out = call("GET", f"/api/projects/{args.slug}/state", url=url)
        elif args.command == "script":
            out = call("GET", f"/api/projects/{args.slug}/script", url=url)
        elif args.command == "takes":
            out = call("GET", f"/api/projects/{args.slug}/takes", url=url)
        elif args.command == "qc":
            route = "qc/verify" if args.verify else "qc"
            out = call("POST" if args.verify else "GET", f"/api/projects/{args.slug}/{route}", url=url)
        elif args.command == "jobs":
            out = call("GET", f"/api/projects/{args.slug}/jobs" if args.slug else "/api/jobs", url=url)
        elif args.command in ("cancel", "pause"):
            out = call("POST", f"/api/projects/{args.slug}/jobs/control",
                       {"action": args.command}, url=url)
        elif args.command == "stage":
            out = call("POST", f"/api/projects/{args.slug}/stages/{args.name}/run", {}, url=url)
        elif args.command == "tts":
            body = {"force": args.force}
            route = "tts/generate"
            if args.line:
                route = "tts/regenerate"
                body["line_id"] = args.line
            out = call("POST", f"/api/projects/{args.slug}/{route}", body, url=url)
        elif args.command == "events":
            return stream(f"/api/projects/{args.slug}/events", url)
        else:  # pragma: no cover - argparse rejects unknown commands
            parser.error(f"unknown command {args.command}")
            return 2
    except Refused as exc:
        json.dump({"ok": False, "http_status": exc.status, **(
            exc.payload if isinstance(exc.payload, dict) else {"reason": str(exc.payload)})},
            sys.stderr, ensure_ascii=False, indent=2)
        sys.stderr.write("\n")
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
