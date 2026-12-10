"""Error handling per contract §12.

Every error carries: code (CRODEV-<CATEGORY>-<NNN>), human-readable message,
involved file/field (optional), and an actionable hint (optional).
"""
from __future__ import annotations

ERROR_CATEGORIES = frozenset({"CFG", "ASSET", "PATH", "BUILD", "DOSBOX", "MIGRATE"})


class CrodevError(Exception):
    """Base error for all crodev failures with contract-compliant error codes."""

    def __init__(
        self,
        category: str,
        number: int,
        message: str,
        file: str | None = None,
        hint: str | None = None,
    ):
        if category not in ERROR_CATEGORIES:
            raise ValueError(
                f"unknown error category {category!r}; must be one of {sorted(ERROR_CATEGORIES)}"
            )
        self.category = category
        self.number = number
        self.message = message
        self.file = file
        self.hint = hint
        super().__init__(self.format())

    @property
    def code(self) -> str:
        return f"CRODEV-{self.category}-{self.number:03d}"

    def format(self) -> str:
        parts = [self.code, self.message]
        if self.file:
            parts.append(f"location: {self.file}")
        if self.hint:
            parts.append(f"suggestion: {self.hint}")
        return " | ".join(parts)
