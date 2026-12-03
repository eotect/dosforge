"""Multi-source builds: user-editable [sources] lists in crodev.toml
(user scenario: 3 asm + 4 C files + 2 extra libs, growing over time).

Placeholder extensions (contract §7.3 generalization, config-driven):
  - [sources] table in crodev.toml: arbitrary named lists of files
  - {name}           -> space-joined list (for tcc-style multi-file cmds)
  - {+name}          -> '+'-joined list (for tlink obj lists)
  - {#name}          -> REPEAT the whole argv element once per item with
                        {item} substituted (for nasm one-file-per-command)

Derived object convention: each source <dir>/<stem>.<ext> produces
[obj_dir]/<stem>.obj (configurable via [build].obj_dir, default "build").
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from crodev.phase import render_command  # noqa: E402
from crodev.builder import expand_sources  # noqa: E402


class TestSourceListExpansion:
    def test_expand_sources_derives_object_paths(self):
        sources = {"asm_sources": ["src/a.asm", "src/b.asm", "src/c.asm"],
                   "c_sources": ["lib/x.c", "lib/y.c", "lib/z.c", "lib/w.c"],
                   "extra_libs": ["libs/foo.lib", "libs/bar.lib"]}
        out = expand_sources(sources, obj_dir="build")
        assert out["asm_objs"] == ["build/a.obj", "build/b.obj", "build/c.obj"]
        assert out["c_objs"] == ["build/x.obj", "build/y.obj", "build/z.obj", "build/w.obj"]
        assert out["asm_sources"] == sources["asm_sources"]
        assert out["extra_libs"] == sources["extra_libs"]

    def test_expand_sources_empty_lists(self):
        out = expand_sources({}, obj_dir="build")
        assert out["asm_objs"] == []
        assert out["c_objs"] == []


class TestJoinPlaceholders:
    def test_space_joined_list(self):
        mapping = {"asm_sources": ["build/a.obj", "build/b.obj", "build/c.obj"]}
        cmd = render_command("tcc -ms {asm_sources}", mapping)
        assert cmd == "tcc -ms build/a.obj build/b.obj build/c.obj"

    def test_plus_joined_list(self):
        mapping = {"asm_objs": ["a.obj", "b.obj", "c.obj"]}
        cmd = render_command("tlink {+asm_objs},out.exe", mapping)
        assert cmd == "tlink a.obj+b.obj+c.obj,out.exe"

    def test_repeat_element_per_item(self):
        mapping = {"asm_sources": ["a.asm", "b.asm", "c.asm"]}
        cmds = render_command("nasm -f obj {#asm_sources} -o build/{item_stem}.obj",
                              mapping)
        assert cmds == [
            "nasm -f obj a.asm -o build/a.obj",
            "nasm -f obj b.asm -o build/b.obj",
            "nasm -f obj c.asm -o build/c.obj",
        ]

    def test_repeat_unknown_at_load_time_raises(self):
        with pytest.raises(Exception) as ei:
            render_command("nasm {#nope}", {}, at_load_time=True)
        assert "nope" in str(ei.value)
