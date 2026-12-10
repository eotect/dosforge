"""Path policy validation (contract §4.2 [path], §11 — checked every build).

Policy flags from dosforge.toml [path]:
    require_ascii  — every path component must be ASCII
    require_short  — advisory: warn about >8.3 components (NTFS may not
                     generate short names; not enforced as an error)
    forbid_spaces  — no spaces in the path

Violations raise CRODEV-PATH-001; a nonexistent path raises
CRODEV-PATH-002.
"""
from __future__ import annotations

from pathlib import Path

from dosforge.errors import CrodevError


def check_path_policy(
    path: Path | str,
    require_ascii: bool = True,
    require_short: bool = True,
    forbid_spaces: bool = True,
) -> None:
    path = Path(path)
    if not path.exists():
        raise CrodevError("PATH", 2, f"path does not exist: {path}", file=str(path),
                          hint="check the project location; paths are relative to the project root")

    text = str(path.resolve())
    problems: list[str] = []

    if forbid_spaces and " " in text:
        problems.append("path contains spaces (forbidden by [path].forbid_spaces)")
    if require_ascii and not text.isascii():
        problems.append("path contains non-ASCII characters (forbidden by [path].require_ascii)")

    if problems:
        raise CrodevError(
            "PATH", 1,
            "; ".join(problems),
            file=text,
            hint="move the project to a space-free ASCII directory (DOS tools require it)",
        )

    if require_short:
        long_parts = [p for p in path.resolve().parts if len(p) > 12 and not p.isascii() is False]
        # advisory only (§10.1 校验路径策略); NTFS 8.3 name generation is often disabled,
        # so long component names cannot be treated as hard failures
        if long_parts:
            import sys
            print(f"warning: path components exceed 8.3 convention: {long_parts[:1]}...",
                  file=sys.stderr)
