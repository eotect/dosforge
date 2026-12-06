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

# Unified placeholder grammar (user directive):
#   {[+] [PREFIX>] NAME [:EXT]}
#   "+"    optional join symbol: "+"-joined (tlink object lists) instead
#          of the default space-join
#   P>     optional per-item prefix (literal text, may contain {var}
#          references); ">" separates it from the name
#   :EXT   optional per-item extension rewrite
# {xxx} (all-x name) stays the random-char template — handled before
# lookup. {#name} repeat is unchanged.
PLACEHOLDER_RE = re.compile(
    r"\{(\+)?([a-z0-9_\{\}/]*>)?([a-z_]+)(?::([a-z0-9/]+))?\}")
REPEAT_RE = re.compile(r"\{#([a-z_]+)\}")


_PLAIN_REF_RE = re.compile(r"\{([a-z_]+)\}")  # bare {name} only


def _dos_slash(text: str) -> str:
    """Forward slashes -> backslashes, folded doubles collapsed."""
    out = text.replace("/", "\\")
    while "\\\\" in out:
        out = out.replace("\\\\", "\\")
    return out


def _resolve_item_str(v: str, mapping: dict) -> str:
    """Resolve BARE {name} references inside a value (list elements may
    be definition references: asm_sources = ["{entry}", "liba.asm"]).
    Grammar-marked forms ({+p>name:ext}, $BUILD) belong to their own
    processing and are left untouched."""
    return _PLAIN_REF_RE.sub(
        lambda mm: str(mapping.get(mm.group(1), mm.group(0))), str(v))


def extract_placeholders(text: str) -> set[str]:
    """Return the set of placeholder names appearing in text."""
    names = {m.group(3) for m in PLACEHOLDER_RE.finditer(text)}
    names |= set(REPEAT_RE.findall(text))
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

    # $BUILD(LISTORSTRING, SEP, PREFIX, FIND, REPLACE) (user directive):
    # generic list transform — evaluate BEFORE placeholder substitution
    # so the {name} inside its first argument stays literal for the
    # function to interpret as a list reference
    while True:  # loop: one $BUILD's result may contain another
        m_build = re.search(r"\$BUILD\(([^()]*)\)", cmd)
        if not m_build:
            break
        parts = m_build.group(1).split(",")
        parts += [""] * (5 - len(parts))  # trailing args optional
        ref, sep, prefix, find, repl = (p.strip() for p in parts[:5])

        def _res(v):
            return PLACEHOLDER_RE.sub(
                lambda mm: str(mapping.get(mm.group(3), mm.group(0))),
                str(v))

        ref_name_m = PLACEHOLDER_RE.search(ref)
        if ref_name_m:
            val = mapping.get(ref_name_m.group(3), "")
            items = ([_resolve_item_str(x, mapping) for x in val]
                     if isinstance(val, list) else [_resolve_item_str(val, mapping)])
        else:
            items = [_resolve_item_str(ref, mapping)]
        if prefix:
            pfx = _resolve_item_str(prefix, mapping)
            if pfx and not pfx.endswith(("/", "\\")):
                pfx += "/"  # prefix is a directory (path semantics)
            items = [pfx + x for x in items]
        if find and repl:
            pat = find.strip("/")
            items = [re.sub(pat, repl, x) for x in items]
        built = (sep if sep else " ").join(items)
        cmd = cmd[:m_build.start()] + built + cmd[m_build.end():]

    # {#name}: repeat the element once per item, {item} substituted
    m = REPEAT_RE.search(cmd)
    if m:
        name = m.group(1)
        items = mapping.get(name, mapping.get("#" + name, []))
        if not isinstance(items, list):
            items = [items]
        def _resolve_item(item: str) -> str:
            # a list element may itself be a definition reference
            # (user toml: asm_sources = ["{entry}", "liba.asm", ...]) —
            # resolve it against the mapping first (one level)
            return PLACEHOLDER_RE.sub(
                lambda mm: str(mapping.get(mm.group(3), mm.group(0))),
                str(item))

        out = []
        for raw_item in items:
            item = _resolve_item(raw_item)
            stem = Path(item).stem
            sub = REPEAT_RE.sub(item, cmd)
            sub = sub.replace("{item}", item)
            sub = sub.replace("{item_stem}", stem)
            sub = PLACEHOLDER_RE.sub(
                lambda mm: (mm.group(0)
                            if set(mm.group(3)) == {"x"}
                            else str(mapping.get(mm.group(3), ""))), sub)
            out.append(sub)
        return out


    # {name}: scalar or space-joined list. An EMPTY value also swallows
    # the space in front of it, so "{tlink} {tlink_flags} a.obj" with an
    # empty tlink_flags renders "tlink.exe a.obj" — not "tlink.exe  a.obj"
    # (double spaces break some DOS tools).
    def _with_ext(value: str, ext: str) -> str:
        # rewrite the extension (":obj" -> "liba.obj"); a value with no
        # extension simply gains one. Only the FINAL path component's
        # extension is rewritten ("d:/x.v1/liba.asm" -> "d:/x.v1/liba.obj")
        base = str(value)
        slash = max(base.rfind("/"), base.rfind("\\"))
        dot = base.rfind(".")
        if dot > slash + 1:
            base = base[:dot]
        return f"{base}.{ext}"

    _PLAIN_RE = re.compile(r"\{([a-z_]+)\}")  # bare {name} only

    def _resolve_ref(v):
        # a list ELEMENT may itself be a definition reference
        # (user toml: asm_sources = ["{entry}", "liba.asm", ...]) —
        # resolve BARE references only: grammar-marked forms
        # ({+name:ext}, {p>name}) belong to the outer render pass
        return _PLAIN_RE.sub(
            lambda mm: str(mapping.get(mm.group(1), mm.group(0))),
            str(v))

    def _with_ext(value: str, ext: str) -> str:
        base = str(value)
        slash = max(base.rfind("/"), base.rfind("\\"))
        dot = base.rfind(".")
        if dot > slash + 1:
            base = base[:dot]
        return f"{base}.{ext}"

    def space_join(mm):
        plus, prefix, name, ext = mm.group(1), mm.group(2), mm.group(3), mm.group(4)
        if name and set(name) == {"x"} and not prefix and not ext:
            return mm.group(0)  # {xxx} random template — not a definition
        val = mapping.get(name, "")
        joiner = "+" if plus else " "
        if isinstance(val, list):
            items = [_resolve_ref(x) for x in val]
        else:
            items = [_resolve_ref(val)]
        if ext:
            items = [_with_ext(x, ext) for x in items]
        if prefix:
            pfx = _resolve_ref(prefix[:-1])  # strip the ">" separator
            if pfx and not pfx.endswith(("/", "\\")):
                pfx += "/"  # path semantics: prefix IS a directory
            items = [pfx + x for x in items]
        joined = joiner.join(items)
        if (not joined and mm.start() > 0
                and cmd[mm.start() - 1] == " " and not plus):
            return "\x00"  # marker: drop the preceding space post-sub
        return joined

    # protect $BUILD(...) args from the generic placeholder pass: their
    # FIRST argument is a list REFERENCE ({c_sources}) that must stay
    # a reference until the $BUILD evaluator runs (a plain substitution
    # would collapse it into a space-joined string)
    _protected: list[str] = []

    def _stash(mm):
        _protected.append(mm.group(0))
        return f"\x01{len(_protected) - 1}\x01"

    cmd = re.sub(r"\$BUILD\([^()]*\)", _stash, cmd)
    result = PLACEHOLDER_RE.sub(space_join, cmd)
    for i, seg in enumerate(_protected):
        result = result.replace(f"\x01{i}\x01", seg)
    # $DOSPATH(...) macro at render time too (user directive): a
    # definition's value may carry the macro and only meet the renderer
    # here — strip the shell and convert to DOS path form
    if result.startswith("$DOSPATH(") and result.endswith(")"):
        inner = result[len("$DOSPATH("):-1]
        if "{" not in inner:
            # defer while placeholders remain unexpanded (multi-pass
            # rendering expands them first; converting too early would
            # freeze literal "{...}" into the path)
            # convert OUTSIDE $BUILD(...) segments only: a nested
            # $BUILD's FIND regex (/\.c$/) must keep its slashes
            import re as _re
            pieces: list[str] = []
            pos = 0
            for mb in _re.finditer(r"\$BUILD\([^()]*\)", inner):
                pieces.append(_dos_slash(inner[pos:mb.start()]))
                pieces.append(mb.group(0))  # protected verbatim
                pos = mb.end()
            pieces.append(_dos_slash(inner[pos:]))
            result = "".join(pieces)
    # "<space><marker>" -> "": exactly the empty-placeholder gap; any
    # other whitespace (e.g. inside quoted strings) is left untouched
    return result.replace(" \x00", "").replace("\x00", "")
