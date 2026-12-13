"""$SPLIT(text[, SEP]) — turn text into a LIST, spliced into the value.

Useful when a list slot should expand into several items without the
author spelling each one out:

    all_srcs = ["main.c", "$SPLIT({extra_sources})"]

The call must BE the whole value: inside a longer string there is nowhere
to splice, so it stays a literal and the runnability check reports it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.phase import evaluate  # noqa: E402


class TestSplit:
    def test_whitespace_split(self):
        assert evaluate("$SPLIT(c d e)", {}) == ["c", "d", "e"]

    def test_quotes_are_stripped(self):
        """$SPLIT("c d e") means the content, not the quote characters."""
        assert evaluate('$SPLIT("c d e")', {}) == ["c", "d", "e"]

    def test_spliced_into_a_list(self):
        """The headline behaviour: one slot becomes several items."""
        got = evaluate(["a", "b", '$SPLIT("c d e")', "f", "g"], {})
        assert got == ["a", "b", "c", "d", "e", "f", "g"]

    def test_custom_separator(self):
        assert evaluate("$SPLIT(a;b;c, ;)", {}) == ["a", "b", "c"]

    def test_reference_to_scalar_definition(self):
        got = evaluate("$SPLIT({srcs})", {"srcs": "x.asm y.asm"})
        assert got == ["x.asm", "y.asm"]

    def test_reference_to_list_definition(self):
        got = evaluate("$SPLIT({lst})", {"lst": ["p.asm", "q.asm"]})
        assert got == ["p.asm", "q.asm"]

    def test_empty_yields_empty_list(self):
        assert evaluate("$SPLIT()", {}) == []

    def test_single_item(self):
        assert evaluate("$SPLIT(one)", {}) == ["one"]

    def test_embedded_call_is_not_spliced(self):
        """No list context: the call has nowhere to expand into."""
        got = evaluate("nasm $SPLIT(a b) -o x", {})
        assert got == "nasm $SPLIT(a b) -o x", (
            "an embedded call must stay literal so the runnability check "
            "can report it, rather than silently producing a broken command")

    @pytest.mark.parametrize("expr, want", [
        ("$SPLIT($DOSPATH({v}))", ["a", "b"]),
        ("$SPLIT($UNIXPATH({v}))", ["a", "b"]),
        ("$SPLIT($BUILD({lst}))", ["x", "y"]),
    ])
    def test_nested_macro_leaves_no_stray_paren(self, expr, want):
        """A macro call inside $SPLIT must not leave the outer ")" behind.

        The first cut matched the body with [^()]*, which stops at the
        inner paren: $DOSPATH ran, $SPLIT(...) no longer matched, and the
        value came out as the literal "$SPLIT(a b)" — with the paren the
        user saw dangling off the last item.
        """
        got = evaluate(expr, {"v": "a b", "lst": ["x", "y"]})
        assert got == want
        assert ")" not in " ".join(got), "a stray ')' survived the expansion"


class TestSplitInPhaseCommand:
    """$SPLIT must work in a phase command alongside {#repeat}.

    A command carrying {#name} is expanded whole (one command per item),
    which means the tokens get joined into a string and re-split. The
    first cut joined $SPLIT(...) verbatim, so splitting on spaces cut the
    call apart and the arguments came out as "$SPLIT(/nologo" and "/W3)".
    """

    def _eval(self, cmd, defines):
        from dosforge.builder import _evaluate_phase_cmd
        return _evaluate_phase_cmd(cmd, defines, {})[0]

    def test_with_repeat_in_same_command(self):
        got = self._eval(
            ["cl", "$SPLIT({cl_flags})", "{#c_sources}", "/Fo{obj_dir}/"],
            {"cl_flags": "/nologo /O2 /MT /c /W3",
             "c_sources": ["main.c"], "obj_dir": "build"})
        assert got == ["cl", "/nologo", "/O2", "/MT", "/c", "/W3",
                       "main.c", "/Fobuild/"]
        assert not any(")" in t or "$SPLIT" in t for t in got), (
            "a fragment of the call leaked into the arguments")

    def test_without_repeat(self):
        got = self._eval(
            ["cl", "$SPLIT({cl_flags})", "/Fo{obj_dir}/"],
            {"cl_flags": "/nologo /O2", "obj_dir": "build"})
        assert got == ["cl", "/nologo", "/O2", "/Fobuild/"]

    def test_repeat_still_fans_out(self):
        """Two sources must still produce two commands."""
        from dosforge.builder import _evaluate_phase_cmd
        out = _evaluate_phase_cmd(
            ["cl", "$SPLIT({f})", "{#src}"],
            {"f": "/c", "src": ["a.c", "b.c"]}, {})
        assert out == [["cl", "/c", "a.c"], ["cl", "/c", "b.c"]]
