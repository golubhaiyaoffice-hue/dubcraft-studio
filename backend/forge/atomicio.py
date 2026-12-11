"""Atomic file writes (Windows-safe): temp file + fsync + os.replace with retries."""
from __future__ import annotations
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

class FileLocked(RuntimeError):
    """Raised when os.replace cannot win after retries (e.g. Premiere/VLC holds the file)."""
    def __init__(self, path: str, cause: Exception):
        super().__init__(f"FILE_LOCKED: {path} ({cause})")
        self.path = path

def replace_asset(source: Path, target: Path) -> None:
    """Publish a generated asset while existing Windows review readers finish."""
    try:
        source.replace(target)
        return
    except PermissionError:
        if os.name != "nt":
            raise

    import ctypes
    from ctypes import wintypes as win

    class RenameInfo(ctypes.Structure):
        _fields_ = [("flags", win.DWORD), ("root", win.HANDLE),
                    ("length", win.DWORD), ("name", win.WCHAR * 1)]

    path = os.path.abspath(target).encode("utf-16-le", errors="surrogatepass")
    buffer = ctypes.create_string_buffer(max(ctypes.sizeof(RenameInfo), RenameInfo.name.offset + len(path) + 2))
    info = RenameInfo.from_buffer(buffer)
    info.flags = 0x1 | 0x2  # REPLACE_IF_EXISTS | POSIX_SEMANTICS
    info.length = len(path)
    ctypes.memmove(ctypes.addressof(buffer) + RenameInfo.name.offset, path, len(path))

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE]
    kernel.CreateFileW.restype = win.HANDLE
    kernel.SetFileInformationByHandle.argtypes = [win.HANDLE, ctypes.c_int, win.LPVOID, win.DWORD]
    kernel.CloseHandle.argtypes = [win.HANDLE]
    handle = kernel.CreateFileW(os.path.abspath(source), 0x10000, 7, None, 3, 0, None)  # DELETE, share all, OPEN_EXISTING
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.SetFileInformationByHandle(handle, 22, buffer, len(buffer)):  # FileRenameInfoEx
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)

def atomic_write_bytes(path: Path, data: bytes, retries: int = 4) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}-{int(time.time()*1000)}-{uuid.uuid4().hex[:8]}")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    last: Exception | None = None
    for attempt in range(retries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last = e
            time.sleep(0.25 * (attempt + 1))
        except OSError as e:
            last = e
            time.sleep(0.25 * (attempt + 1))
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise FileLocked(str(path), last or PermissionError("os.replace failed"))

def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))

def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))

def read_json(path: Path, default: Any = None) -> Any:
    path = Path(path)
    if not path.is_file():
        return default
    # utf-8-sig transparently accepts a UTF-8 BOM (Windows PowerShell writes one);
    # a stray BOM must not turn one sidecar file into a project-wide 500.
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)

def append_jsonl(path: Path, obj: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
