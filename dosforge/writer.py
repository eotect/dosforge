"""Guarded writes to crodev.toml (contract §4.4).

Only these commands may write the project file: init,
upgrade-model-config, migrate-model, migrate-toolchain, set. Every write
must: back up the previous file to .crodev/backups/, apply the edit,
validate the result against the schema, and roll back on failure.
"""
from __future__ import annotations

import shutil
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Callable

from dosforge.errors import CrodevError
from dosforge.schema import validate, load_schema


def backup_project(root: Path) -> Path:
    """Copy crodev.toml to .crodev/backups/ with a timestamped name."""
    src = Path(root) / "crodev.toml"
    if not src.is_file():
        raise CrodevError("CFG", 1, f"project file not found: {src}", file=str(src),
                          hint="run 'crodev init' first")
    backups = Path(root) / ".crodev" / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dst = backups / f"crodev_{stamp}.toml"
    shutil.copy2(src, dst)
    return dst


def _render_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        # Check if this is an array of arrays (nested lists)
        if v and all(isinstance(x, list) for x in v):
            items = ", ".join(_render_value(x) for x in v)
            return f"[{items}]"
        # Regular flat list
        items = ", ".join(_render_value(x) for x in v)
        return f"[{items}]"
    s = str(v)
    # TOML basic-string escape: backslashes/quotes AND control chars
    # (newline/tab/CR) must be escaped so values round-trip byte-exact
    # — a bare newline inside quotes is ILLEGAL TOML.
    s = (s.replace("\\", "\\\\").replace('"', '\\"')
          .replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r"))
    return '"' + s + '"'


def _render_phases(phases: dict) -> str:
    """Render model.phases as inline table with array of arrays."""
    parts = []
    for phase_name, commands in phases.items():
        if isinstance(commands, list):
            # Render each phase as array of commands (each command is array of strings)
            if commands and all(isinstance(c, list) for c in commands):
                cmd_strs = ", ".join(_render_value(c) for c in commands)
                parts.append(f'{phase_name} = [{cmd_strs}]')
            else:
                # Convert flat list to array of arrays (single command)
                parts.append(f'{phase_name} = [{_render_value(commands)}]')
    return "{" + ", ".join(parts) + "}"


def _render_table(lines: list[str], table: dict, prefix: str = "") -> None:
    # model.phases renders as an inline table after the scalar keys; work on
    # a copy so the caller's data dict is never mutated (write_project may
    # receive a live config that callers keep using afterwards)
    phases_data = table.get("phases") if prefix == "model" else None
    phases_str = _render_phases(phases_data) if isinstance(phases_data, dict) else None

    scalars = {k: v for k, v in table.items()
               if not isinstance(v, dict) and v is not phases_data}
    subs = {k: v for k, v in table.items() if isinstance(v, dict)}

    for k, v in scalars.items():
        lines.append(f"{k} = {_render_value(v)}")

    # Add phases as inline table after other scalars
    if phases_str is not None:
        lines.append(f"phases = {phases_str}")

    for k, v in subs.items():
        if v is phases_data:
            continue
        full = f"{prefix}.{k}" if prefix else k
        lines.append("")
        lines.append(f"[{full}]")
        _render_table(lines, v, full)


def _render_toml(data: dict) -> str:
    lines: list[str] = []
    # top-level scalars first (schema_version, kit_root)
    _render_table(lines, {k: v for k, v in data.items() if not isinstance(v, dict)})
    for k, v in data.items():
        if isinstance(v, dict):
            lines.append("")
            lines.append(f"[{k}]")
            _render_table(lines, v, k)
    return "\n".join(lines) + "\n"


def write_project(root: Path, data: dict, *, backup: bool = True) -> Path:
    """Serialize data back to crodev.toml with schema validation + rollback.

    Backup-before-write and schema-validate-after-write per §4.4. On any
    failure the previous file is restored.
    """
    root = Path(root)
    path = root / "crodev.toml"
    backup_path = backup_project(root) if backup else None
    original = path.read_text(encoding="utf-8") if path.is_file() else None

    try:
        # render: nested dicts -> TOML via a minimal writer (tomli_w may not
        # be vendored; write only the shapes the contract §4.2 uses)
        text = _render_toml(data)
        path.write_text(text, encoding="utf-8", newline="\n")
        # validate the round-trip: parse back + schema check
        with open(path, "rb") as f:
            parsed = tomllib.load(f)
        errors = validate(parsed, load_schema("crodev-2.0.json"))
        if errors:
            raise CrodevError("CFG", 4, "write would violate schema: " + "; ".join(errors),
                              file=str(path),
                              hint="report this as a bug: the writer produced an invalid file")
        return path
    except Exception:
        if original is not None:
            path.write_text(original, encoding="utf-8", newline="\n")
        elif path.exists():
            path.unlink()
        raise


SETTABLE_FIELDS = {
    "build.timeout_seconds", "build.entry", "build.obj", "build.output",
    "build.map", "build.log", "build.timeout_seconds",
    "hooks.pre_build", "hooks.post_build",
}


def set_project_field(root: Path, key: str, value) -> dict:
    """`crodev set <key> <value>`: only whitelisted fields are settable (§4.4).

    Frozen fields ([toolchain].*, [model].*) must go through migrate commands.
    """
    if key not in SETTABLE_FIELDS:
        raise CrodevError("CFG", 12, f"field {key!r} is not settable",
                          file=f"crodev.toml [{key.replace('.', '].', 1) if '.' in key else key}]",
                          hint="settable fields: " + ", ".join(sorted(SETTABLE_FIELDS)) +
                               "; toolchain/model ids are frozen at init — use migrate commands")
    parts = key.split(".")

    def edit(data: dict) -> dict:
        node = data
        for p in parts[:-1]:
            node = node[p]
        node[parts[-1]] = value
        return data

    return apply_edit(root, edit)


def apply_edit(root: Path, edit_fn: Callable[[dict], dict | None]) -> dict:
    """Load crodev.toml, apply edit_fn to the parsed data, write back guarded.

    edit_fn returns the new data dict (or None to abort). Raises on failure
    with the project file restored.
    """
    root = Path(root)
    with open(root / "crodev.toml", "rb") as f:
        data = tomllib.load(f)
    new_data = edit_fn(dict(data))
    if new_data is None:
        return data
    write_project(root, new_data)
    return new_data