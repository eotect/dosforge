"""Template model_marker validation (contract §9.2, §9.3, §11).

template.model_marker must appear in the template file header; the
marker ties a user's asm template to the frozen memory model. Mismatch
or missing template raises CRODEV-CFG-009 (build-blocking).
"""
from __future__ import annotations

from pathlib import Path

from dosforge.errors import CrodevError

DEFAULT_HEADER_LINES = 10


def check_model_marker(
    template_path: Path | str,
    model_marker: str,
    header_lines: int = DEFAULT_HEADER_LINES,
) -> None:
    template_path = Path(template_path)
    if not template_path.is_file():
        raise CrodevError("CFG", 9, f"template file missing: {template_path}",
                          file=str(template_path),
                          hint="check [template].path in the model configuration")
    head = template_path.read_text(encoding="utf-8", errors="replace").splitlines()[:header_lines]
    if model_marker not in "\n".join(head):
        raise CrodevError(
            "CFG", 9,
            f"model_marker {model_marker!r} not found in the first {header_lines} lines of the template",
            file=str(template_path),
            hint="the template must declare its memory model, e.g. '; " + model_marker + "'",
        )
