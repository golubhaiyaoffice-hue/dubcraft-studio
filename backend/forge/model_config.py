"""Atomic, comment-preserving edits to the machine configuration.

The application keeps using ``data/prepare.toml`` so existing adapters and user
files stay compatible. The installer writes only the keys named by a registry
entry, preserving every other line, comment and section in the file.

Paths are written as absolute strings. A relative ``models/...`` value is
resolved by ``paths.py`` against the configured model storage, but runtime
interpreters and Maya's local model directory are not in that key list, so
absolute paths are the only safe representation for those.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .paths import projects_root


def config_path() -> Path:
    explicit = os.environ.get("FORGE_CONFIG")
    if explicit:
        return Path(explicit)
    return projects_root().parent / "prepare.toml"


def ensure_config() -> Path:
    target = config_path()
    if target.is_file():
        return target
    default = Path(__file__).resolve().parents[1] / "configs" / "default.toml"
    if default.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(default, target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# DubCraft Studio machine configuration\n", encoding="utf-8")
    return target


def _toml_string(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _split_key(dotted: str) -> tuple[str | None, str]:
    if "." in dotted:
        section, key = dotted.rsplit(".", 1)
        return section, key
    return None, dotted


def _find_section(lines: list[str], section: str | None) -> tuple[int, int] | None:
    """Return (header_index, next_section_index) for a section."""
    if section is None:
        end = next((i for i, line in enumerate(lines) if line.strip().startswith("[")), len(lines))
        return (-1, end)
    header = f"[{section}]"
    start = None
    for i, line in enumerate(lines):
        if line.strip() == header:
            start = i
            break
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    return (start, end)


def _matches_key(line: str, key: str) -> bool:
    stripped = line.lstrip()
    if stripped.startswith("#") or "=" not in stripped:
        return False
    left = stripped.split("=", 1)[0].strip()
    return left == key or left == f'"{key}"' or left == f"'{key}'"


def _set(lines: list[str], section: str | None, key: str, value: str) -> list[str]:
    span = _find_section(lines, section)
    rendered = f"{key} = {_toml_string(value)}"
    if span is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.append(rendered)
        return lines
    start, end = span
    for i in range(start + 1, end):
        if _matches_key(lines[i], key):
            lines[i] = rendered
            return lines
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, rendered)
    return lines


def _remove(lines: list[str], section: str | None, key: str, expected: str | None = None) -> list[str]:
    span = _find_section(lines, section)
    if span is None:
        return lines
    start, end = span
    for i in range(start + 1, end):
        if _matches_key(lines[i], key):
            if expected is not None:
                if "=" not in lines[i]:
                    return lines
                actual = lines[i].split("=", 1)[1].strip().strip('"').strip("'")
                actual = actual.replace("\\\\", "\\").replace('\\"', '"')
                wanted = expected.strip().strip('"').strip("'")
                if actual.replace("\\", "/").casefold() != wanted.replace("\\", "/").casefold():
                    return lines
            del lines[i]
            return lines
    return lines


def apply(bindings: dict[str, str]) -> Path:
    """Apply dotted-key bindings atomically and return the configuration path."""
    target = ensure_config()
    lines = target.read_text(encoding="utf-8").splitlines()
    for dotted, value in (bindings or {}).items():
        section, key = _split_key(dotted)
        lines = _set(lines, section, key, str(value))
    text = "\n".join(lines).rstrip() + "\n"
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(target)
    return target


def remove(bindings: dict[str, str]) -> Path:
    target = config_path()
    if not target.is_file():
        return target
    lines = target.read_text(encoding="utf-8").splitlines()
    for dotted, value in (bindings or {}).items():
        section, key = _split_key(dotted)
        lines = _remove(lines, section, key, value)
    text = "\n".join(lines).rstrip() + "\n"
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(target)
    return target


def value(dotted: str) -> str | None:
    """Read one string value from the active configuration, or None."""
    target = config_path()
    if not target.is_file():
        return None
    import tomllib

    try:
        with target.open("rb") as handle:
            document = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return None
    node = document
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return str(node) if isinstance(node, str) else None
