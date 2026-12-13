#!/usr/bin/env python
"""T-12 zero-hardcoding check (contract §15 / §14 T-12).

Greps the tool source for project-specific literals that MUST come from
configuration: toolchain/model names, asset filenames, default output
paths. Any hit exits 1.

Exemptions: docstrings/comments are still flagged — the contract wants
zero occurrences in source, so keep even comments free of these words
(refer to the kit via configuration when testing).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

BANNED = [
    r"\btc201\b",
    r"\bopenwatcom\b",
    r"\bc0l\.obj\b",
    r"\bmain_l\.obj\b",
    r"\bcl\.lib\b",
    r"\bdist/app\.exe\b",
    r'"small"',
    r'"large"',
    r'"huge"',
    r'"flat"',
]


def main() -> int:
    files: list[Path] = []
    for sub in ("dosforge", "scripts"):
        d = REPO / sub
        if d.is_dir():
            files.extend(d.rglob("*.py"))
    for entry_name in ("dosforge.py", "crodev.py"):
        entry = REPO / entry_name
        if entry.is_file():
            files.append(entry)
    files = [f for f in files if f.resolve() != Path(__file__).resolve()]

    violations: list[str] = []
    for f in sorted(files):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for pattern in BANNED:
                if re.search(pattern, line, re.IGNORECASE):
                    violations.append(f"{f.relative_to(REPO)}:{i}: /{pattern}/ -> {line.strip()[:100]}")

    if violations:
        print("T-12 FAIL: hardcoded project literals in tool source:")
        for v in violations:
            print(" ", v)
        return 1
    print(f"T-12 OK: {len(files)} source files, no hardcoded project literals")
    return 0


if __name__ == "__main__":
    sys.exit(main())
