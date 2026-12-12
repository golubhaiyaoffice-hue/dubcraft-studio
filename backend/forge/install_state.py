"""Installation state, ledger and file verification for model bundles.

The registry decides what *could* be installed. This module records what *was*
installed, where it lives, and whether the files still match the manifest. It is
deliberately independent of the downloader so status can be read without network
or model loads.

Rules:

* a ledger row is evidence of an install attempt, never proof of health;
* app-managed files live under the configured model storage;
* imported files keep their external location and are never deleted by the app;
* unknown values stay unknown (``None``), never guessed.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from .atomicio import atomic_write_json, read_json
from .manifest import iso_now
from .paths import model_storage, projects_root

LEDGER_NAME = "model-install-state.json"


class InstallStateError(Exception):
    def __init__(self, code: str, reason: str, next_action: str = ""):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.next_action = next_action

    def as_dict(self) -> dict:
        return {"code": self.code, "reason": self.reason, "next_action": self.next_action}


def data_root() -> Path:
    return projects_root().parent


def ledger_path() -> Path:
    return data_root() / LEDGER_NAME


def _ledger() -> dict:
    value = read_json(ledger_path(), default={}) or {}
    if not isinstance(value, dict):
        return {"schema": 1, "models": {}}
    value.setdefault("schema", 1)
    value.setdefault("models", {})
    return value


def ledger_rows() -> dict:
    return dict(_ledger().get("models") or {})


def row(model_id: str) -> dict | None:
    value = _ledger()["models"].get(model_id)
    return dict(value) if isinstance(value, dict) else None


def record(model_id: str, payload: dict) -> dict:
    current = _ledger()
    row_value = dict(payload)
    row_value.setdefault("model", model_id)
    row_value.setdefault("updated_at", iso_now())
    current["models"][model_id] = row_value
    atomic_write_json(ledger_path(), current)
    return row_value


def remove(model_id: str) -> bool:
    current = _ledger()
    if model_id not in current["models"]:
        return False
    del current["models"][model_id]
    atomic_write_json(ledger_path(), current)
    return True


def expand(value: str, *, data: Path | None = None, models: Path | None = None) -> str:
    """Expand ``{data}`` and ``{models}`` in a manifest path."""
    data = data or data_root()
    models = models or model_storage()
    return str(value).replace("{data}", str(data)).replace("{models}", str(models))


def target_path(dest: str) -> Path:
    """Resolve a manifest ``dest`` to an absolute path."""
    value = expand(dest)
    path = Path(value)
    return path if path.is_absolute() else model_storage() / path


def files(entry: dict) -> list[dict]:
    """Files to verify: the ledger's recorded paths, else manifest destinations.

    An imported installation lives outside model storage, so its recorded paths
    are authoritative. Using manifest destinations would report every imported
    file as missing.
    """
    recorded = row(str(entry.get("id") or ""))
    if recorded and recorded.get("files"):
        out = []
        for item in recorded["files"]:
            if isinstance(item, dict) and item.get("path"):
                out.append({**item, "target": Path(str(item["path"]))})
        return out
    out = []
    for item in entry.get("files") or []:
        if not isinstance(item, dict):
            continue
        out.append({**item, "target": target_path(str(item.get("dest") or item.get("path") or ""))})
    return out


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify(entry: dict, *, deep: bool = False) -> dict:
    """Check required files by presence/size, and SHA-256 when ``deep``."""
    missing: list[str] = []
    wrong_size: list[dict] = []
    corrupt: list[dict] = []
    checked_bytes = 0
    for item in files(entry):
        path = Path(item["target"])
        want_size = int(item.get("size") or 0)
        if not path.is_file():
            missing.append(str(path))
            continue
        try:
            size = path.stat().st_size
        except OSError:
            missing.append(str(path))
            continue
        checked_bytes += size
        if want_size and size != want_size:
            wrong_size.append({"path": str(path), "expected": want_size, "actual": size})
            continue
        if deep and item.get("sha256"):
            actual = _sha256_file(path)
            if actual.casefold() != str(item["sha256"]).casefold():
                corrupt.append({"path": str(path), "expected": item["sha256"], "actual": actual})
    ok = not missing and not wrong_size and not corrupt
    return {
        "ok": ok,
        "deep": bool(deep),
        "files": len(files(entry)),
        "checked_bytes": checked_bytes,
        "missing": missing,
        "wrong_size": wrong_size,
        "corrupt": corrupt,
    }


def state(entry: dict) -> dict:
    """Install state from the ledger + files. Never loads a model."""
    model_id = str(entry.get("id") or "")
    manifest_status = str(entry.get("status") or "catalog-only")
    ledger = row(model_id)
    if manifest_status == "catalog-only":
        return {"status": "not-integrated", "owned": False, "ledger": ledger,
                "reason": (entry.get("runtime") or {}).get("reason") or "No adapter in this build."}
    if manifest_status == "import-only":
        return {"status": "import-only", "owned": False, "ledger": ledger,
                "reason": (entry.get("runtime") or {}).get("reason") or "Import an existing installation."}
    check = verify(entry, deep=False)
    if ledger:
        owned = bool(ledger.get("owned"))
        if not check["ok"]:
            return {"status": "needs-repair", "owned": owned, "ledger": ledger,
                    "reason": "The recorded installation is missing or has the wrong size.",
                    "missing": check["missing"], "wrong_size": check["wrong_size"]}
        runtime_state = ledger.get("runtime_state")
        health = ledger.get("health") or {}
        if runtime_state in ("import-required", "missing"):
            return {"status": "runtime-required", "owned": owned, "ledger": ledger,
                    "reason": ledger.get("runtime_reason") or "The model files are installed; the provider runtime is not."}
        if health.get("state") == "passed":
            return {"status": "ready", "owned": owned, "ledger": ledger,
                    "reason": None, "device": health.get("device"), "health_at": health.get("at")}
        return {"status": "installed-untested", "owned": owned, "ledger": ledger,
                "reason": "Files are installed; no inference test has passed yet."}
    if check["ok"] and check["files"]:
        return {"status": "detected", "owned": False, "ledger": None,
                "reason": "Files are present but were not installed by DubCraft."}
    return {"status": "not-installed", "owned": False, "ledger": None,
            "reason": None, "missing": check["missing"]}


def root_for(entry: dict) -> Path | None:
    recorded = row(str(entry.get("id") or ""))
    if recorded and recorded.get("root"):
        return Path(str(recorded["root"]))
    files_list = files(entry)
    if not files_list:
        return None
    try:
        return Path(os.path.commonpath([str(item["target"].parent) for item in files_list]))
    except ValueError:
        return None


def remove_owned(entry: dict) -> dict:
    """Remove only files recorded as app-managed. Never touches external imports."""
    model_id = str(entry.get("id") or "")
    ledger = row(model_id)
    if not ledger:
        raise InstallStateError("MODEL_NOT_INSTALLED", f"{model_id} has no installation record.",
                                "Nothing was removed.")
    if not ledger.get("owned"):
        raise InstallStateError("MODEL_IMPORTED", f"{model_id} is an external import.",
                                "Delete it from its original location; DubCraft does not own it.")
    storage = model_storage().resolve()
    removed: list[str] = []
    errors: list[str] = []
    for item in files(entry):
        path = Path(item["target"])
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if storage not in resolved.parents and resolved != storage:
            errors.append(f"refused outside model storage: {resolved}")
            continue
        try:
            if path.is_file():
                path.unlink()
                removed.append(str(path))
        except OSError as exc:
            errors.append(f"{path}: {exc}")
    runtime_name = str((entry.get("runtime") or {}).get("name") or "")
    if runtime_name:
        runtime = (data_root() / "runtimes" / runtime_name).resolve()
        runtimes_root = (data_root() / "runtimes").resolve()
        if runtimes_root in runtime.parents and runtime.is_dir() and ledger.get("runtime_owned", True):
            try:
                shutil.rmtree(runtime)
                removed.append(str(runtime))
            except OSError as exc:
                errors.append(f"{runtime}: {exc}")
    installation = root_for(entry)
    if installation and installation.is_dir() and storage in installation.resolve().parents:
        for folder in sorted(installation.rglob("*"), reverse=True):
            if folder.is_dir():
                try:
                    folder.rmdir()
                except OSError:
                    pass
    if not errors:
        remove(model_id)
    return {"removed": removed, "errors": errors, "model": model_id}


def read_installation(entry: dict) -> dict | None:
    root = root_for(entry)
    if not root:
        return None
    value = read_json(root / "installation.json", default=None)
    return value if isinstance(value, dict) else None
