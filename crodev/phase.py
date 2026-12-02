"""Phase command rendering (contract §7.3).

Phase command arrays may contain {placeholder} tokens drawn from a fixed
contract table. render_command substitutes mapping values; unknown
placeholders render as empty strings at run time, but at config-load
time (at_load_time=True) any placeholder missing from the mapping is a
hard error (CRODEV-CFG-008) so broken configs never reach a build.
"""
from __future__ import annotations

import re

from crodev.errors import CrodevError

PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")


def extract_placeholders(text: str) -> set[str]:
    """Return the set of placeholder names appearing in text."""
    return set(PLACEHOLDER_RE.findall(text))


def render_command(cmd: str, mapping: dict[str, str], at_load_time: bool = False) -> str:
    """Render {placeholders} in one phase command.

    at_load_time=True: missing mapping keys raise CRODEV-CFG-008 (config
    validation, contract §11 占位符齐全 — load time).
    at_load_time=False: missing keys render as empty (§7.3 run-time default).
    """
    found = extract_placeholders(cmd)
    if at_load_time:
        missing = sorted(found - set(mapping))
        if missing:
            raise CrodevError(
                "CFG", 8,
                f"placeholder(s) {missing} missing from configuration mapping",
                file="crodev.toml [model.phases]",
                hint="add the missing [build]/[model.assets] fields or fix the phase command",
            )
    return PLACEHOLDER_RE.sub(lambda m: mapping.get(m.group(1), ""), cmd)
