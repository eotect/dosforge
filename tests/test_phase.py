"""Tests for phase command rendering (contract §7.3 placeholder table).

Placeholders come from dosforge.toml [build] and [model.assets]:
{entry} {obj} {output} {map} {log} {start_obj} {main_obj}
{runtime_lib} {user_lib}

Missing mapping keys fail at config-load time (CRODEV-CFG-003 in plan
terms — here CFG-008); unknown placeholders in commands render as
empty strings at run time (§7.3: 缺失占位符...运行时默认替换为空).
"""
from __future__ import annotations

import pytest

from dosforge.errors import CrodevError
from dosforge.phase import extract_placeholders, render_command


class TestRenderCommand:
    def test_all_contract_placeholders_render(self):
        cmd = "asm {entry} && link {start_obj} {main_obj} {output},{map}, {runtime_lib} {user_lib} {obj} {log}"
        mapping = {
            "entry": "asm_main.asm", "obj": "build/a.obj", "output": "dist/app.exe",
            "map": "dist/app.map", "log": "build/build.log", "start_obj": "s.obj",
            "main_obj": "m.obj", "runtime_lib": "cl.lib", "user_lib": "u.lib",
        }
        out = render_command(cmd, mapping)
        for v in mapping.values():
            assert v in out
        assert "{" not in out

    def test_unknown_placeholder_renders_empty(self):
        # §7.3: 运行时未知占位符默认替换为空；空值吞掉前面的空格，
        # 不产生双空格（user: 空 {tlink_flags} 曾留下双空格）
        assert render_command("tool {bogus}", {"entry": "x"}) == "tool"
        assert render_command("tool {bogus} x", {"entry": "x"}) == "tool x"

    def test_missing_mapping_key_at_load_time_raises(self):
        # plan Task 9: 缺失占位符在配置加载时报 CRODEV-CFG-008
        with pytest.raises(CrodevError) as ei:
            render_command("tool {entry}", {}, at_load_time=True)
        assert ei.value.code == "CRODEV-CFG-008"

    def test_no_placeholders_untouched(self):
        assert render_command("plain command", {}) == "plain command"

    def test_repeated_placeholder_renders_all(self):
        assert render_command("t {entry} {entry}", {"entry": "a"}) == "t a a"


class TestExtractPlaceholders:
    def test_extracts_known_set(self):
        text = "{entry} {obj} {start_obj} {unknown_thing}"
        assert extract_placeholders(text) == {"entry", "obj", "start_obj", "unknown_thing"}

    def test_empty_when_none(self):
        assert extract_placeholders("no placeholders here") == set()
