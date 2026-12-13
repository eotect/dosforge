"""Definition evaluation (load time) & phase rendering (run time).

User directive (revised architecture — ALL expansion happens at load
time, in file order, one pass; results are final and never re-parsed):

LOAD TIME (evaluate / expand_defines):
  {name}    -> substitute the already-resolved definition (list values
               stay lists; inside a string value a list joins with " ")
  {+name}   -> same, '+'-joined
  {#name}   -> repeat expansion: the whole value becomes a LIST, one
               entry per item of {name}, with {item}/{item_stem} and
               definitions substituted per entry
  {xxx}     -> random name (len = number of x's, lowercase+digits),
               same template -> same name (write_file + references)
  $BUILD(LISTORSTRING, SEP, PREFIX, FIND, REPLACE)
            -> generic list transform (join / prefix / regex rewrite)
  $DOSPATH(text) -> slash conversion to DOS form
  $SPLIT(text[, SEP]) -> LIST (spliced into the enclosing list value)

RUN TIME (render_command): PURE TEXT substitution only — {name} and
{+name} look up FINAL values (lists join); unknown names render empty.
No macros, no repeats, no recursion.
"""
from __future__ import annotations

import random
import re
import string
from pathlib import Path

from dosforge.errors import CrodevError

# {name} / {+name}: bare name, optional '+' join marker
PLACEHOLDER_RE = re.compile(r"\{([^\w{}]{1,2})?(\w+)\}")
REPEAT_RE = re.compile(r"\{#(\w+)\}")
RANDOM_RE = re.compile(r"\{(x+)\}")
BUILD_RE = re.compile(r"\$BUILD\(([^()]*)\)")
ENV_RE = re.compile(r"\$ENV\(([^()]*)\)")
UNIXPATH_RE = re.compile(r"\$UNIXPATH\(([^()]*)\)")
DOSPATH_RE = re.compile(r"\$DOSPATH\(([^()]*)\)")
# $SPLIT(text[, SEP]): text -> LIST, spliced into the enclosing list.
# Matched by bracket PAIRING (see _split_call), not by regex: the body
# may contain another macro call ($SPLIT($DOSPATH(x))), and [^()]* would
# stop at the inner paren and leave a stray ")" behind.
SPLIT_HEAD = "$SPLIT("


def _split_call(text: str) -> str | None:
    """Body of a value that IS a $SPLIT call, else None.

    Balanced-paren scan so a nested macro call survives intact.
    """
    s = text.strip()
    if not s.startswith(SPLIT_HEAD):
        return None
    depth, start = 0, len(SPLIT_HEAD) - 1
    for i in range(start, len(s)):
        if s[i] == "(":
            depth += 1
        elif s[i] == ")":
            depth -= 1
            if depth == 0:
                if s[i + 1:].strip():
                    return None      # not a bare call — leave it literal
                return s[len(SPLIT_HEAD):i]
    return None                      # unbalanced


def _unix_slash(text: str) -> str:
    """Backslashes -> forward slashes, doubled runs collapsed."""
    out = text.replace("\\", "/")
    while "//" in out:
        out = out.replace("//", "/")
    return out


def _dos_slash(text: str) -> str:
    """Forward slashes -> backslashes, folded doubles collapsed.
    Pure conversion — output is the REAL DOS path (single backslashes);
    no escaping, no marking (user directive 2026-12-13: write_file does
    not split lines, so a path \n pair is safe as-is).
    """
    out = text.replace("/", "\\")
    while "\\\\" in out:
        out = out.replace("\\\\", "\\")
    return out


def extract_placeholders(text: str) -> set[str]:
    """Return the set of placeholder names appearing in text."""
    names = {m.group(2) for m in PLACEHOLDER_RE.finditer(text)}
    names |= set(REPEAT_RE.findall(text))
    return names


def _to_str(v) -> str:
    return v if isinstance(v, str) else " ".join(str(x) for x in v)


def _with_ext(value: str, ext: str) -> str:
    """Rewrite the final path component's extension."""
    base = str(value)
    slash = max(base.rfind("/"), base.rfind("\\"))
    dot = base.rfind(".")
    if dot > slash + 1:
        base = base[:dot]
    return f"{base}.{ext}"


def evaluate(text, resolved: dict, random_cache: dict | None = None,
             file: str = "crodev.toml"):
    """Load-time evaluation of ONE definition value (user directive:
    everything expands here — {name}/{+name}/{#name}/{xxx}/$BUILD/
    $DOSPATH/$SPLIT — one pass, top-down, result is final).

    Returns str, or LIST for {#name} repeat expansion.
    """
    if isinstance(text, list):
        # A list ELEMENT evaluating to a list ($SPLIT) is SPLICED IN, not
        # nested: ["a", "$SPLIT(c d)", "e"] -> [a, c, d, e]. That is the
        # whole point of $SPLIT — one slot becomes several items.
        out: list = []
        for v in text:
            ev = evaluate(v, resolved, random_cache, file)
            out.extend(ev if isinstance(ev, list) else [ev])
        return out
    cmd = str(text)

    # ---- $SPLIT(text[, SEP]): text -> LIST ----
    # Runs FIRST, before the other macros: it consumes its own
    # parentheses, so an inner call ($SPLIT($DOSPATH(x))) is then
    # evaluated normally. Running it later would leave the outer paren
    # behind — $DOSPATH's regex would match the inner call only, and the
    # leftover ")" turns the whole thing into an unmatchable literal.
    #
    # The whole value must BE the call: a list slot turns into several
    # slots. Embedded in a longer string there is nowhere to splice, so
    # it stays a literal for the runnability check to report.
    body_raw = _split_call(cmd)
    if body_raw is not None:
        body, *rest = (a.replace("\\,", ",")
                       for a in re.split(r"(?<!\\),", body_raw))
        sep = (rest[0].strip() if rest else "") or None
        # Inner macros first, then {name} refs, then the split.
        inner = evaluate(body.strip(), resolved, random_cache, file)
        inner = inner if isinstance(inner, str) else " ".join(map(str, inner))

        def _join(mm):
            """A {name} in the body: a list joins, a scalar is itself."""
            val = resolved.get(mm.group(2), mm.group(0))
            return " ".join(map(str, val)) if isinstance(val, list) else str(val)

        inner = PLACEHOLDER_RE.sub(_join, inner)
        if inner[:1] in ('"', "'") and inner[:1] == inner[-1:]:
            inner = inner[1:-1]    # quotes are how you write it, not content
        return inner.split(sep) if sep else inner.split()

    # ---- $ENV(NAME) / $ENV(NAME, default): HOST environment read ----
    # load-time only (preprocess contract): the value is frozen from
    # os.environ at evaluation; missing name + no default = CFG-018.
    import os as _os
    from dosforge.errors import CrodevError as _CE
    while True:
        m_env = ENV_RE.search(cmd)
        if not m_env:
            break
        args = [a.strip() for a in m_env.group(1).split(",")]
        name = args[0]
        val = _os.environ.get(name)
        if val is None:
            if len(args) > 1 and args[1]:
                val = args[1]
            else:
                raise _CE("CFG", 18,
                          f"environment variable {name!r} is not set",
                          file=file,
                          hint=f"set it on the host, or give a default: "
                               f"$ENV({name}, <default>)")
        cmd = cmd[:m_env.start()] + val + cmd[m_env.end():]

    # ---- $UNIXPATH(text): backslashes -> forward slashes ----
    # explicit conversion only (user directive): mirrors $DOSPATH
    while True:
        m_up = UNIXPATH_RE.search(cmd)
        if not m_up:
            break
        cmd = cmd[:m_up.start()] + _unix_slash(m_up.group(1)) + cmd[m_up.end():]

    # ---- $BUILD(LISTORSTRING, SEP, PREFIX, FIND, REPLACE) ----
    # innermost-first loop: one $BUILD's arguments may reference
    # another's result
    while True:
        m_build = BUILD_RE.search(cmd)
        if not m_build:
            break
        # split on UNESCAPED commas only: \, is a literal comma
        # (join separator), \, -> , after the split
        raw = m_build.group(1)
        parts = re.split(r"(?<!\\),", raw)
        parts = [p.replace("\\,", ",") for p in parts]
        parts += [""] * (5 - len(parts))  # trailing args optional
        ref, sep, prefix, find, repl = (p.strip() for p in parts[:5])

        ref_name_m = PLACEHOLDER_RE.fullmatch(ref)
        if ref_name_m:
            val = resolved.get(ref_name_m.group(2), "")
            # list ELEMENTS may be definition references
            # (asm_sources = ["{entry}", ...]) — resolve bare {name}
            # inside each item against resolved
            def _res_item(x):
                return PLACEHOLDER_RE.sub(
                    lambda mm: str(resolved.get(mm.group(2), mm.group(0))),
                    str(x))
            items = ([_res_item(x) for x in val] if isinstance(val, list)
                     else [_to_str(val)])
        else:
            items = [_to_str(resolved.get(ref.strip("{}"), ref))]
        if prefix:
            pfx = _to_str(resolved.get(prefix.strip("{}"), prefix))
            if pfx and not pfx.endswith(("/", "\\")):
                pfx += "/"  # prefix is a directory (path semantics)
            items = [pfx + x for x in items]
        if find and repl:
            pat = find.strip("/")
            items = [re.sub(pat, repl, x) for x in items]
        built = (sep if sep else " ").join(items)
        cmd = cmd[:m_build.start()] + built + cmd[m_build.end():]

    # ---- {#name}: repeat expansion -> LIST ----
    m = REPEAT_RE.search(cmd)
    if m:
        name = m.group(1)
        items = resolved.get(name, [])
        if not isinstance(items, list):
            items = [items]
        out = []
        for raw_item in items:
            # a list ELEMENT may itself be a definition reference
            # (asm_sources = ["{entry}", "liba.asm", ...]) — resolve it
            item = PLACEHOLDER_RE.sub(
                lambda mm: str(resolved.get(mm.group(2), mm.group(0))),
                str(raw_item))
            stem = Path(item).stem
            sub = REPEAT_RE.sub(item, cmd)
            sub = sub.replace("{item}", item)
            sub = sub.replace("{item_stem}", stem)
            # resolve remaining references against resolved defs
            sub = PLACEHOLDER_RE.sub(
                lambda mm: str(resolved.get(mm.group(2), mm.group(0))), sub)
            out.append(sub)
        return out

    # ---- {xxx}: random name (same template -> same name) ----
    if random_cache is not None:
        def _rand(mm):
            tpl = mm.group(1)
            if tpl not in random_cache:
                alphabet = string.ascii_lowercase + string.digits
                random_cache[tpl] = "".join(
                    random.choice(alphabet) for _ in range(len(tpl)))
            return random_cache[tpl]
        cmd = RANDOM_RE.sub(_rand, cmd)

    # ---- {name} / {+name}: substitute (list inside a string joins) ----
    def _sub(mm):
        plus, name = mm.group(1), mm.group(2)
        val = resolved.get(name, mm.group(0))
        if isinstance(val, list):
            return (plus or " ").join(str(x) for x in val)
        return str(val)

    cmd = PLACEHOLDER_RE.sub(_sub, cmd)

    # ---- $DOSPATH: slash conversion (content is final here) ----
    while True:
        m_dp = DOSPATH_RE.search(cmd)
        if not m_dp:
            break
        cmd = cmd[:m_dp.start()] + _dos_slash(m_dp.group(1)) + cmd[m_dp.end():]

    return cmd


def expand_defines(defines: dict, file: str = "crodev.toml",
                   random_cache: dict | None = None) -> dict:
    """Expand ALL definition tables — ONE PASS, top-down (user
    directive): tables are merged in file order (later tables override
    earlier ones) and each value is evaluated against ALREADY-RESOLVED
    definitions only. Substitution happens once; results are never
    re-parsed. Forward references and cycles are impossible by
    construction — a value referencing a later/undefined name keeps the
    {name} literal (runnability check reports it before anything runs).
    """
    pending = {k: v for k, v in (defines or {}).items()
               if isinstance(v, (str, list))}
    resolved: dict = {}
    for name, value in pending.items():  # top-down, in file order
        resolved[name] = evaluate(value, resolved, random_cache, file)
    return resolved


def render_command(cmd: str, mapping: dict, at_load_time: bool = False):
    """Render one phase command — PURE TEXT substitution (user
    directive: all evaluation happened at load time; this only swaps
    final values into the command text).

    Returns a string; unknown placeholders render as empty strings.
    at_load_time=True: missing mapping keys raise CRODEV-CFG-008 (kept
    for config validation of phases before anything runs).
    """
    found = extract_placeholders(cmd)
    if at_load_time:
        missing = sorted(found - set(mapping))
        if missing:
            raise CrodevError(
                "CFG", 8,
                f"placeholder(s) {missing} missing from configuration mapping",
                file="crodev.toml [build.phases]",
                hint="add the missing [build]/[model.assets]/[sources] fields "
                     "or fix the phase command",
            )

    def _sub(mm):
        plus, name = mm.group(1), mm.group(2)
        if set(name) == {"x"}:
            return mm.group(0)  # {xxx} random template (already final
            # at load time; kept literal here for older callers)
        val = mapping.get(name, "")
        if isinstance(val, list):
            return (plus or " ").join(str(x) for x in val)
        joined = str(val)
        if (not joined and mm.start() > 0
                and cmd[mm.start() - 1] == " " and not plus):
            return "\x00"  # marker: drop the preceding space post-sub
        return joined

    result = PLACEHOLDER_RE.sub(_sub, cmd)
    # "<space><marker>" -> "": exactly the empty-placeholder gap
    return result.replace(" \x00", "").replace("\x00", "")
