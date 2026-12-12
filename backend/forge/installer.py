"""Model download, verification, runtime provisioning and safe installation.

Lifecycle: resolve -> preflight -> download -> verify -> extract -> runtime ->
configure -> register -> test -> ready.

Safety rules that this module enforces:

* only HTTPS URLs on an explicit allowlist, validated again after every redirect;
* every downloaded byte is written to staging, hashed, then moved into place;
* a previous healthy file is backed up and restored if finalisation fails;
* archives are never extracted (no weights in the manifest are archives today);
* pip runs only inside an app-owned virtual environment, never globally;
* imported installations are recorded but never moved or deleted.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

from . import install_state, model_config
from .manifest import iso_now
from .paths import model_storage, projects_root

USER_AGENT = "DubCraft-Studio/0.1 model-installer"
CHUNK = 1024 * 1024
PROGRESS_INTERVAL_S = 0.4

_ALLOWED_HOSTS = {
    "huggingface.co", "hf.co", "modelscope.cn", "github.com",
    "codeload.github.com", "objects.githubusercontent.com",
    "raw.githubusercontent.com", "pypi.org", "files.pythonhosted.org",
    "download.pytorch.org", "python.org", "www.python.org",
    "gyan.dev", "www.gyan.dev",
}
_ALLOWED_SUFFIXES = (
    "huggingface.co", "hf.co", "modelscope.cn", "githubusercontent.com",
    "pythonhosted.org", "pytorch.org", "python.org", "gyan.dev",
)


class InstallError(Exception):
    def __init__(self, code: str, reason: str, next_action: str = "", retryable: bool = True):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.next_action = next_action
        self.retryable = retryable

    def as_dict(self) -> dict:
        return {"code": self.code, "reason": self.reason,
                "next_action": self.next_action, "retryable": self.retryable}


class Cancelled(Exception):
    pass


class Paused(Exception):
    pass


def _validate_url(url: str) -> urllib.parse.SplitResult:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise InstallError("MODEL_URL_UNSAFE", f"Refusing non-HTTPS URL: {url}", retryable=False)
    if parts.username or parts.password:
        raise InstallError("MODEL_URL_UNSAFE", "Refusing a URL with embedded credentials.", retryable=False)
    try:
        port = parts.port
    except ValueError:
        raise InstallError("MODEL_URL_UNSAFE", f"Invalid port in {url}", retryable=False) from None
    if port not in (None, 443):
        raise InstallError("MODEL_URL_UNSAFE", f"Refusing port {port} in {url}", retryable=False)
    host = (parts.hostname or "").casefold().rstrip(".")
    if not host:
        raise InstallError("MODEL_URL_UNSAFE", f"Missing host in {url}", retryable=False)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise InstallError("MODEL_URL_UNSAFE", f"Refusing IP-literal host {host}", retryable=False)
    allowed = host in _ALLOWED_HOSTS or any(host.endswith("." + suffix) for suffix in _ALLOWED_SUFFIXES)
    if not allowed:
        raise InstallError("MODEL_SOURCE_NOT_ALLOWED",
                           f"{host} is not an approved model source.", retryable=False)
    if ".." in PurePosixPath(parts.path).parts:
        raise InstallError("MODEL_URL_UNSAFE", "Refusing a path with '..'.", retryable=False)
    return parts


class _ValidatedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, headers: dict | None = None):
    _validate_url(url)
    opener = urllib.request.build_opener(_ValidatedRedirect())
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept-Encoding": "identity",
                                                   **(headers or {})})
    response = opener.open(request, timeout=60)
    _validate_url(response.geturl())
    return response


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _rel(dest: str) -> Path:
    parts = PurePosixPath(str(dest).replace("\\", "/")).parts
    if not parts or ".." in parts:
        raise InstallError("MODEL_MANIFEST_INVALID", f"Unsafe destination {dest!r}", retryable=False)
    return Path(*parts)


def preflight(entry: dict, *, license_accepted: bool = False) -> dict:
    status = str(entry.get("status") or "")
    if status != "installable":
        raise InstallError(
            "MODEL_NOT_INSTALLABLE",
            f"{entry.get('display') or entry.get('id')} is {status or 'not installable'}.",
            "Import an existing installation or choose another model." if status == "import-only"
            else "This model has no adapter in this build.", retryable=False)
    if entry.get("license_acceptance") and not license_accepted:
        raise InstallError("MODEL_LICENSE_REQUIRED",
                           f"The {entry.get('license') or 'upstream'} licence must be accepted first.",
                           "Review the licence and accept it to continue.", retryable=False)
    for item in entry.get("files") or []:
        if not item.get("url") or not item.get("sha256") or not item.get("size"):
            raise InstallError("MODEL_MANIFEST_INCOMPLETE",
                               f"{entry['id']} has a file without a pinned URL, size and SHA-256.",
                               "Update the install manifest.", retryable=False)
        _validate_url(str(item["url"]))
    download_bytes = int(entry.get("download_bytes") or sum(int(item["size"]) for item in entry["files"]))
    staging = staging_root(entry)
    try:
        free = shutil.disk_usage(model_storage()).free
    except OSError:
        free = None
    required = download_bytes + int(entry.get("staging_bytes") or download_bytes) + 1024 ** 3
    if free is not None and free < required:
        raise InstallError("MODEL_DISK_FULL",
                           f"{required / 1024 ** 3:.1f} GiB needed, {free / 1024 ** 3:.1f} GiB free.",
                           "Choose a larger model storage folder.", retryable=False)
    runtime = entry.get("runtime") or {}
    return {"download_bytes": download_bytes, "required_bytes": required,
            "free_bytes": free, "staging": str(staging),
            "runtime_kind": runtime.get("kind") or "none",
            "runtime_note": runtime.get("reason") or runtime.get("lock_note")}


def staging_root(entry: dict) -> Path:
    return model_storage() / ".staging" / str(entry["id"])


def _reset_staging(entry: dict) -> Path:
    path = staging_root(entry)
    marker = path / ".dubcraft-staging.json"
    expected = {"model": entry.get("id"), "revision": entry.get("revision")}
    from .atomicio import read_json
    current = read_json(marker, default=None)
    if isinstance(current, dict) and current.get("model") != expected["model"]:
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    from .atomicio import atomic_write_json
    atomic_write_json(marker, {**expected, "started_at": iso_now()})
    return path


def _download_file(item: dict, staging: Path, model: str, state: dict,
                   progress, should_cancel, should_pause) -> None:
    dest = staging / _rel(item["dest"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    want_size = int(item["size"])
    want_hash = str(item["sha256"]).casefold()
    target = install_state.target_path(item["dest"])
    if target.is_file() and target.stat().st_size == want_size and _sha256(target) == want_hash:
        state["done"] += want_size
        state["file_done"] = 0
        return
    if dest.is_file() and dest.stat().st_size == want_size and _sha256(dest) == want_hash:
        state["done"] += want_size
        state["file_done"] = 0
        return
    offset = part.stat().st_size if part.is_file() else 0
    if offset > want_size:
        part.unlink()
        offset = 0
    hasher = hashlib.sha256()
    if offset:
        with part.open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK), b""):
                hasher.update(chunk)
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    try:
        response = _open(str(item["url"]), headers)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise InstallError("MODEL_SOURCE_GATED",
                               f"The source refused access (HTTP {exc.code}).",
                               "Sign in to the provider and configure an access token, then retry.") from None
        if exc.code == 404:
            raise InstallError("MODEL_SOURCE_UNAVAILABLE",
                               f"The pinned file is no longer available (HTTP 404): {item['url']}",
                               "Update the install manifest to a current pinned revision.", retryable=False) from None
        if exc.code == 416 and offset:
            part.unlink()
            return _download_file(item, staging, model, state, progress, should_cancel, should_pause)
        raise InstallError("MODEL_DOWNLOAD_FAILED", f"HTTP {exc.code} for {item['url']}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise InstallError("MODEL_DOWNLOAD_FAILED", f"Network error: {exc}",
                           "Check the connection, then resume the install.") from None
    with response:
        status = getattr(response, "status", 200)
        length = int(response.headers.get("Content-Length") or 0)
        if offset and status != 206:
            offset = 0
            hasher = hashlib.sha256()
            part.unlink(missing_ok=True)
        if status == 206 and length and length != want_size - offset:
            raise InstallError("MODEL_DOWNLOAD_INCOMPLETE",
                               "The server returned an unexpected range length.",
                               "Retry the download.")
        last = 0.0
        with part.open("ab" if offset else "wb") as handle:
            while True:
                if should_cancel():
                    raise Cancelled()
                if should_pause():
                    raise Paused()
                try:
                    chunk = response.read(CHUNK)
                except (TimeoutError, OSError) as exc:
                    raise InstallError("MODEL_DOWNLOAD_FAILED", f"Transfer interrupted: {exc}",
                                       "Resume the install; downloaded bytes are kept.") from None
                if not chunk:
                    break
                handle.write(chunk)
                hasher.update(chunk)
                offset += len(chunk)
                now = time.time()
                if now - last >= PROGRESS_INTERVAL_S:
                    last = now
                    progress({"stage": "download", "file": item["path"],
                              "file_bytes": offset, "file_total": want_size,
                              "bytes": state["done"] + offset,
                              "total": state["total"], "model": model})
    size = part.stat().st_size
    if size != want_size:
        part.unlink(missing_ok=True)
        raise InstallError("MODEL_DOWNLOAD_INCOMPLETE",
                           f"{item['path']}: expected {want_size} bytes, received {size}.",
                           "Resume or retry the download.")
    actual = hasher.hexdigest()
    if actual.casefold() != want_hash:
        part.unlink(missing_ok=True)
        raise InstallError("MODEL_HASH_MISMATCH",
                           f"{item['path']}: SHA-256 does not match the manifest.",
                           "Delete the staging folder and retry.", retryable=False)
    os.replace(part, dest)
    state["done"] += want_size
    state["file_done"] = 0
    progress({"stage": "download", "file": item["path"], "file_bytes": want_size,
              "file_total": want_size, "bytes": state["done"], "total": state["total"],
              "model": model})


def _finalise(entry: dict, staging: Path) -> list[dict]:
    """Move staged files into place; restore backups if anything fails."""
    moved: list[tuple[Path, Path | None]] = []
    installed: list[dict] = []
    try:
        for item in entry["files"]:
            source = staging / _rel(item["dest"])
            target = install_state.target_path(item["dest"])
            target.parent.mkdir(parents=True, exist_ok=True)
            backup = None
            if target.exists():
                backup = target.with_name(target.name + ".dubcraft-backup")
                backup.unlink(missing_ok=True)
                os.replace(target, backup)
            try:
                os.replace(source, target)
            except OSError:
                if backup is not None:
                    os.replace(backup, target)
                raise
            moved.append((target, backup))
            installed.append({"path": str(target), "size": int(item["size"]),
                              "sha256": str(item["sha256"])})
    except OSError as exc:
        for target, backup in reversed(moved):
            try:
                if backup is not None and backup.exists():
                    target.unlink(missing_ok=True)
                    os.replace(backup, target)
            except OSError:
                pass
        raise InstallError("MODEL_FINALISE_FAILED", f"Could not move files into place: {exc}",
                           "Close programs using the model and retry.") from None
    for _target, backup in moved:
        if backup is not None:
            backup.unlink(missing_ok=True)
    return installed


def base_python() -> str:
    for candidate in (os.environ.get("DUBFORGE_BOOTSTRAP_PYTHON"),
                      os.environ.get("DUBFORGE_PYTHON")):
        if candidate and Path(candidate).is_file():
            return candidate
    from .bootstrap import python as private_python

    found = private_python()
    return str(found) if found else sys.executable


def venv_python(name: str) -> Path:
    root = projects_root().parent / "runtimes" / name
    return root / "Scripts" / "python.exe" if os.name == "nt" else root / "bin" / "python"


def _run(cmd: list[str], log, cancel, timeout: int | None = None) -> int:
    log(f"$ {' '.join(cmd)}")
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PIP_NO_INPUT": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                "PIP_NO_WARN_SCRIPT_LOCATION": "1"})
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)
    started = time.monotonic()
    try:
        assert process.stdout is not None
        for line in process.stdout:
            text = line.rstrip()
            if text:
                log(text)
            if cancel():
                process.terminate()
                raise Cancelled()
            if timeout and time.monotonic() - started > timeout:
                process.terminate()
                raise InstallError("MODEL_RUNTIME_TIMEOUT", "The runtime step timed out.",
                                   "Check the network and retry.")
    finally:
        if process.poll() is None:
            process.wait(timeout=30)
    return process.returncode


def _runtime(entry: dict, *, progress, should_cancel, log) -> dict:
    runtime = entry.get("runtime") or {}
    kind = str(runtime.get("kind") or "none")
    name = str(runtime.get("name") or "")
    if kind == "none":
        return {"state": "not-required", "kind": kind}
    if kind == "import-only":
        return {"state": "import-required", "kind": kind,
                "reason": runtime.get("reason") or "This provider runtime must be imported separately."}
    if kind != "venv":
        return {"state": "missing", "kind": kind, "reason": f"Unknown runtime kind {kind!r}."}
    python = venv_python(name)
    marker = projects_root().parent / "runtimes" / name / ".dubcraft-runtime.json"
    packages = [str(item) for item in runtime.get("packages") or []]
    fingerprint = hashlib.sha256("\n".join(packages + [str(i) for i in runtime.get("extra_index") or []]).encode()).hexdigest()
    from .atomicio import read_json
    if python.is_file() and isinstance(read_json(marker, default=None), dict) \
            and read_json(marker, default={}).get("fingerprint") == fingerprint:
        progress({"stage": "runtime", "detail": "Runtime already provisioned."})
        return {"state": "ready", "kind": kind, "name": name, "python": str(python)}
    root = python.parents[1]
    if not python.is_file():
        progress({"stage": "runtime", "detail": "Creating the isolated Python environment…"})
        code = _run([base_python(), "-m", "venv", str(root)], log, should_cancel, timeout=600)
        if code != 0 or not python.is_file():
            raise InstallError("MODEL_RUNTIME_FAILED", "Could not create the model runtime environment.",
                               "Check that the bundled Python is intact, then retry.")
    command = [str(python), "-m", "pip", "install", "--no-input", "--disable-pip-version-check",
               "--index-url", "https://pypi.org/simple"]
    for index in runtime.get("extra_index") or []:
        _validate_url(str(index))
        command += ["--extra-index-url", str(index)]
    command += packages
    progress({"stage": "runtime", "detail": f"Installing {len(packages)} runtime packages…"})
    code = _run(command, log, should_cancel, timeout=3600)
    if code != 0:
        raise InstallError("MODEL_RUNTIME_FAILED",
                           "The runtime package installation failed. See the install log for the last lines.",
                           "Check the network, then retry; the environment is kept for a resume.")
    from .atomicio import atomic_write_json
    atomic_write_json(marker, {"fingerprint": fingerprint, "packages": packages,
                               "installed_at": iso_now()})
    return {"state": "ready", "kind": kind, "name": name, "python": str(python)}


def _binding_value(entry: dict, value: str, *, runtime: dict, roots: dict | None = None) -> str | None:
    if roots is not None and "{models}/" in value:
        prefix = value.split("{models}/", 1)[1].rstrip("/")
        root = roots.get(prefix)
        if root:
            return str(root)
        return None
    expanded = install_state.expand(value)
    if "{data}/runtimes/" in value and runtime.get("state") != "ready":
        return None
    return str(Path(expanded))


def bindings(entry: dict, *, runtime: dict, roots: dict | None = None) -> dict[str, str]:
    out = {}
    for key, value in (entry.get("config") or {}).items():
        resolved = _binding_value(entry, str(value), runtime=runtime, roots=roots)
        if resolved:
            out[str(key)] = resolved
    if runtime.get("python"):
        for key in (entry.get("config") or {}):
            if str(key).endswith("python"):
                out[str(key)] = str(runtime["python"])
    return out


def install(entry: dict, *, license_accepted: bool = False, progress=None,
            should_cancel=None, should_pause=None, log=None) -> dict:
    progress = progress or (lambda _event: None)
    should_cancel = should_cancel or (lambda: False)
    should_pause = should_pause or (lambda: False)
    log = log or (lambda _line: None)
    entry = dict(entry)
    pre = preflight(entry, license_accepted=license_accepted)
    staging = _reset_staging(entry)
    files = list(entry["files"])
    total = sum(int(item["size"]) for item in files)
    state = {"done": 0, "file_done": 0, "total": total}
    progress({"stage": "resolve", "detail": f"{entry.get('display') or entry['id']}: "
                                             f"{len(files)} files, {total / 1048576:.1f} MiB"})
    for index, item in enumerate(files, start=1):
        progress({"stage": "download", "file_index": index, "file_count": len(files),
                  "file": item["path"], "model": entry["id"]})
        _download_file(item, staging, entry["id"], state, progress, should_cancel, should_pause)
    progress({"stage": "verify", "detail": "Verifying downloaded files…"})
    installed = _finalise(entry, staging)
    runtime = _runtime(entry, progress=progress, should_cancel=should_cancel, log=log)
    progress({"stage": "configure", "detail": "Binding the model into the application configuration…"})
    applied = bindings(entry, runtime=runtime)
    if applied:
        try:
            model_config.apply(applied)
        except OSError as exc:
            raise InstallError("MODEL_CONFIG_FAILED",
                               f"The model was installed but its configuration could not be written: {exc}",
                               "Check that the data folder is writable, then retry.") from None
    row = install_state.record(entry["id"], {
        "model": entry["id"], "version": entry.get("revision"),
        "source": entry.get("source"), "source_kind": entry.get("source_kind"),
        "owned": True, "root": str(install_state.root_for(entry) or ""),
        "files": installed, "runtime": runtime, "runtime_state": runtime.get("state"),
        "runtime_owned": runtime.get("kind") == "venv",
        "config": applied, "license": entry.get("license"),
        "license_accepted_at": iso_now() if entry.get("license_acceptance") else None,
        "health": {"state": "files-verified", "at": iso_now(),
                   "detail": "Files match the manifest; no inference test has run."},
        "installed_at": iso_now(),
    })
    shutil.rmtree(staging, ignore_errors=True)
    progress({"stage": "ready", "detail": "Installed. Run a model test before first use."})
    return {"model": entry["id"], "status": "installed-untested" if runtime.get("state") != "import-required"
            else "runtime-required", "row": row, "preflight": pre}


def _scan(root: Path, limit: int = 250_000) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in (".git", "__pycache__")]
        for name in filenames:
            index.setdefault(name.casefold(), []).append(Path(dirpath) / name)
            count += 1
            if count > limit:
                raise InstallError("MODEL_IMPORT_TOO_LARGE",
                                   "The selected folder has too many files to inspect.",
                                   "Select the model folder itself, not a whole drive.", retryable=False)
    return index


def match_import(entry: dict, source: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    if not source.is_dir():
        raise InstallError("MODEL_IMPORT_NOT_FOUND", f"{source} is not a folder.", retryable=False)
    index = _scan(source)
    matches: dict[str, Path] = {}
    missing: list[str] = []
    for item in entry.get("files") or []:
        relative = _rel(item["dest"])
        candidates = [path for path in index.get(relative.name.casefold(), [])
                      if not item.get("size") or path.stat().st_size == int(item["size"])]
        if len(candidates) > 1 and item.get("sha256"):
            candidates = [path for path in candidates if _sha256(path) == str(item["sha256"]).casefold()]
        if len(candidates) == 1:
            matches[str(item["dest"])] = candidates[0]
        else:
            missing.append(str(item["dest"]))
    if missing:
        raise InstallError("MODEL_IMPORT_INCOMPLETE",
                           f"{len(missing)} expected files were not found under {source}.",
                           "Select the folder that contains the complete model, or install it instead.",
                           retryable=False)
    roots: dict[str, Path] = {}
    for key, value in (entry.get("config") or {}).items():
        if "{models}/" not in str(value):
            continue
        prefix = str(value).split("{models}/", 1)[1].rstrip("/")
        found = set()
        for dest, path in matches.items():
            if not dest.startswith(prefix + "/"):
                continue
            relative = PurePosixPath(dest).relative_to(prefix)
            if len(relative.parts) <= len(path.parts):
                found.add(path.parents[len(relative.parts) - 1])
        if len(found) == 1:
            roots[prefix] = found.pop()
    return matches, roots


def import_existing(entry: dict, source: str, *, license_accepted: bool = False,
                    progress=None) -> dict:
    progress = progress or (lambda _event: None)
    entry = dict(entry)
    if entry.get("status") == "catalog-only":
        raise InstallError("MODEL_NOT_INTEGRATED", "This model has no adapter in this build.",
                           retryable=False)
    if entry.get("license_acceptance") and not license_accepted:
        raise InstallError("MODEL_LICENSE_REQUIRED",
                           f"The {entry.get('license') or 'upstream'} licence must be accepted first.",
                           "Review the licence and accept it to continue.", retryable=False)
    source_path = Path(source).expanduser()
    if not source_path.is_absolute():
        raise InstallError("MODEL_IMPORT_PATH", "Choose an absolute folder path.", retryable=False)
    progress({"stage": "verify", "detail": f"Inspecting {source_path}…"})
    matches, roots = match_import(entry, source_path)
    python = next((root / ".venv" / "Scripts" / "python.exe" for root in roots.values()
                   if (root / ".venv" / "Scripts" / "python.exe").is_file()), None)
    kind = (entry.get("runtime") or {}).get("kind") or "none"
    runtime = ({"state": "ready", "kind": kind, "python": str(python)}
               if python and kind == "venv"
               else {"state": "import-required", "kind": kind,
                     "reason": (entry.get("runtime") or {}).get("reason")})
    applied = bindings(entry, runtime=runtime, roots=roots)
    if applied:
        model_config.apply(applied)
    private = projects_root().parent / "model-imports" / str(entry["id"])
    from .atomicio import atomic_write_json
    atomic_write_json(private / "paths.json", {"source": str(source_path),
                                               "files": {k: str(v) for k, v in matches.items()}})
    files = [{"path": str(path), "size": path.stat().st_size} for path in matches.values()]
    row = install_state.record(entry["id"], {
        "model": entry["id"], "version": entry.get("revision"), "source": str(source_path),
        "source_kind": "import", "owned": False, "imported": True,
        "root": str(next((root for root in roots.values()
                          if (root / ".venv" / "Scripts" / "python.exe").is_file()), source_path)),
        "files": files, "runtime": runtime,
        "runtime_state": runtime.get("state") if runtime.get("kind") in ("venv", "import-only") else "external",
        "runtime_owned": False, "config": applied, "license": entry.get("license"),
        "license_accepted_at": iso_now() if entry.get("license_acceptance") else None,
        "health": {"state": "files-verified", "at": iso_now(),
                   "detail": "Files match the manifest at their original location."},
        "installed_at": iso_now(),
    })
    progress({"stage": "ready", "detail": "Imported. Run a model test before first use."})
    return {"model": entry["id"], "status": "detected", "row": row,
            "imported_from": str(source_path), "matched": len(matches), "roots": {k: str(v) for k, v in roots.items()}}


def verify(entry: dict, *, deep: bool = True) -> dict:
    result = install_state.verify(entry, deep=deep)
    return {**result, "model": entry.get("id")}


def uninstall(entry: dict) -> dict:
    result = install_state.remove_owned(entry)
    recorded = install_state.row(entry["id"]) or {}
    applied = recorded.get("config") or {}
    if applied:
        model_config.remove(applied)
    return result
