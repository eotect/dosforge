"""Phase command rendering (contract §7.3 + multi-source extensions).

Phase command arrays may contain {placeholder} tokens drawn from a fixed
contract table. render_command substitutes mapping values; unknown
placeholders render as empty strings at run time, but at config-load
time (at_load_time=True) any placeholder missing from the mapping is a
hard error (CRODEV-CFG-008) so broken configs never reach a build.

Multi-source extensions (user scenario: N asm + M C files + K libs,
growing over time — all config-driven via crodev.toml [sources]):
  {name}    -> space-joined list (tcc-style multi-file commands)
  {+name}   -> '+'-joined list (tlink object lists)
  {#name}   -> repeat the whole argv element once per item of the list,
               substituting {item} inside (nasm one-file-per-command)
List values in the mapping are Python lists; scalar values behave as
before.
"""
from __future__ import annotations

import re
from pathlib import Path

from crodev.errors import CrodevError

PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
REPEAT_RE = re.compile(r"\{#([a-z_]+)\}")
JOIN_RE = re.compile(r"\{\+([a-z_]+)\}")


def extract_placeholders(text: str) -> set[str]:
    """Return the set of placeholder names appearing in text."""
    names = set(PLACEHOLDER_RE.findall(text))
    names |= set(REPEAT_RE.findall(text))
    names |= set(JOIN_RE.findall(text))
    return names


def render_command(cmd: str, mapping: dict, at_load_time: bool = False):
    """Render {placeholders} in one phase command.

    Returns a string normally; returns a LIST of strings when the command
    contains a {#name} repeat placeholder (one element per list item).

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
                hint="add the missing [build]/[model.assets]/[sources] fields "
                     "or fix the phase command",
            )

    # {#name}: repeat the element once per item, {item} substituted
    m = REPEAT_RE.search(cmd)
    if m:
        name = m.group(1)
        items = mapping.get(name, mapping.get("#" + name, []))
        if not isinstance(items, list):
            items = [items]
        out = []
        for item in items:
            sub = REPEAT_RE.sub(str(item), cmd)
            sub = sub.replace("{item}", str(item))
            sub = sub.replace("{item_stem}", Path(str(item)).stem)
            sub = PLACEHOLDER_RE.sub(
                lambda mm: (mm.group(0)
                            if set(mm.group(1)) == {"x"}
                            else str(mapping.get(mm.group(1), ""))), sub)
            out.append(sub)
        return out

    # {+name}: '+'-joined; empty lists vanish together with their joining
    # '+' (post-collapse), so "a+{+empty}+b" renders "a+b" not "a++b"
    def plus_join(mm):
        val = mapping.get(mm.group(1), [])
        if isinstance(val, list):
            return "+".join(str(x) for x in val)
        return str(val)

    cmd = JOIN_RE.sub(plus_join, cmd)
    while "++" in cmd:
        cmd = cmd.replace("++", "+")
    cmd = cmd.replace("+,", ",").replace(",+", ",")

    # {name}: scalar or space-joined list. An EMPTY value also swallows
    # the space in front of it, so "{tlink} {tlink_flags} a.obj" with an
    # empty tlink_flags renders "tlink.exe a.obj" — not "tlink.exe  a.obj"
    # (double spaces break some DOS tools).
    def space_join(mm):
        if mm.group(1) and set(mm.group(1)) == {"x"}:
            return mm.group(0)  # {xxx} random template — not a definition
        val = mapping.get(mm.group(1), "")
        if isinstance(val, list):
            joined = " ".join(str(x) for x in val)
        else:
            joined = str(val)
        if not joined and mm.start() > 0 and cmd[mm.start() - 1] == " ":
            return "\x00"  # marker: drop the preceding space post-sub
        return joined

    result = PLACEHOLDER_RE.sub(space_join, cmd)
    # "<space><marker>" -> "": exactly the empty-placeholder gap; any
    # other whitespace (e.g. inside quoted strings) is left untouched
    return result.replace(" \x00", "").replace("\x00", "")
