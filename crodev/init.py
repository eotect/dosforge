"""crodev init (contract §10, §4.4, §5.2).

Creates a user project skeleton from a kit:
  - crodev.toml with [toolchain.tools]/[model.assets]/[model.phases]
    frozen from the merged SDK configuration (hashes included) — the
    §4.2 "由 init 合并 toolchain + model 后固化" expansion
  - asm_main.asm from the model's template
  - build/, output dir, .crodev/{backups,migrations}/

Refuses to overwrite an existing project (CRODEV-CFG-011).
"""
from __future__ import annotations

import shutil
from pathlib import Path

from crodev.assets import sha256_file
from crodev.config import (
    _freeze_expansion,
    default_kit_root,
    load_model,
    load_toolchain,
    merge_configs,
    resolve_sdk_dir,
)
from crodev.errors import CrodevError
from crodev.writer import write_project


def _frozen_phases_text(frozen: dict) -> str:
    """Concatenate all frozen phase tokens for a substring check."""
    return " ".join(str(t) for cmd in frozen.values() for t in cmd)


def run_init(
    project_dir: Path | str,
    *,
    kit_root: Path | str | None = None,
    toolchain: str,
    model: str,
) -> Path:
    project_dir = Path(project_dir).resolve()  # "." -> cwd with its real name
    # §5.1 default: the sdk/ directory next to crodev.py
    kit_root = Path(kit_root) if kit_root is not None else default_kit_root()

    if (project_dir / "crodev.toml").is_file():
        raise CrodevError("CFG", 11, f"project already initialized: {project_dir}",
                          file=str(project_dir / "crodev.toml"),
                          hint="use 'crodev migrate-model/migrate-toolchain' to change configuration")

    tc = load_toolchain(kit_root, toolchain)   # CFG-005 on unknown
    m = load_model(kit_root, toolchain, model)  # CFG-005/006 on unknown/mismatch

    # build the frozen expansion (§4.2): executable argv-of-argv — each
    # phase holds a LIST of commands (multi-command phases), each command
    # an argv array with the tool alias resolved to its path
    tools, assets_pre, frozen_phases = _freeze_expansion(kit_root, tc, m)

    # asset paths stay sdk-root RELATIVE (user directive: load-time
    # evaluation bakes values into defines — the build resolves
    # sdk-relative paths to d:\ DOS form via the sdk check)
    assets = {k: v for k, v in m.get("assets", {}).items()
              if k != "hashes" and isinstance(v, str)}

    sdk_dir = resolve_sdk_dir(kit_root)
    tc_path = sdk_dir / "toolchains" / toolchain / "toolchain.toml"
    m_path = sdk_dir / "toolchains" / toolchain / "models" / f"{model}.toml"

    project_dir.mkdir(parents=True, exist_ok=True)
    # build/, out/ NOT pre-created: they are defined in crodev.toml
    # ([build].obj_dir / output) and created on demand at build time.

    # NEW-LAYOUT seed (user directive): [tools] table verbatim (type/
    # path/args + scalar definitions), [build] with phases, defines from
    # the kit, [sources] empty for the user to grow. No config_hash —
    # the user owns crodev.toml after init.
    # entry/stub names come from the toolchain's [skeleton] section
    # (asm entry file, C stub file) — tools without an asm entry (qb71)
    # declare their own
    skeleton = dict(tc.get("skeleton", {}))
    entry_name = skeleton.get("entry", "asm_main.asm")
    stub_name = skeleton.get("stub", "main.c")

    def _dos_ref(rel: str) -> str:
        """sdk-root-relative path -> {dos_sdk_path}/<rel> definition;
        kit-absolute paths pass through verbatim."""
        if not rel:
            return ""
        if Path(rel).is_absolute():
            return rel
        return "{dos_sdk_path}/" + rel

    # phase_overrides FIRST: evaluation order = file order, and
    # [phases]/[defines] reference them (e.g. bc_cmd uses
    # {strings_flag}) — the referenced must be defined before use
    defines = {k: v for k, v in m.get("phase_overrides", {}).items()
               if isinstance(v, (str, list))}
    for k, v in tc.get("defines", {}).items():
        defines[k] = v
    data = {
        "schema_version": "2.0",
        "kit_root": str(kit_root.resolve().as_posix()),
        "project": {
            "name": project_dir.name,
            "description": "",
            "tool_version": "0.1.0",
        },
        "path": {
            "dos_sdk_drive": "d",
            "dos_sdk_path": "{dos_sdk_drive}:/",
            "dos_work_drive": "c",
            "default": {"require_ascii": True, "require_short": False,
                        "forbid_spaces": True},
            "dos": {"require_ascii": True, "require_short": False,
                    "forbid_spaces": True},
        },
        "toolchain": {
            "id": toolchain,
            "config_version": tc.get("config_version", "1.0.0"),
        },
        "tools": tools,
        "model": {
            "id": model,
            "config_version": m.get("config_version", "1.0.0"),
            # assets as DEFINITIONS verbatim (sdk-root-relative) —
            # the build's dos_defs maps them to d:\ DOS form via the
            # sdk-candidate check. Seed the model's FULL assets table
            # (toolchains differ: start_obj/runtime_lib for TC,
            # standalone_lib/runtime_lib for QB) — no hardcoded keys.
            **{k: v for k, v in assets.items() if isinstance(v, str)},
        },
        "build": {
            "entry": entry_name,
            "main": stub_name,
            "obj_dir": "build",
            "out_dir": "out",
            "output": "{out_dir}/app.exe",
            "log": "{obj_dir}/build.log",
            "timeout_seconds": 60,
            "sentinels": {"ok": "build.ok", "err": "build.err",
                          "exitcode": "exitcode.txt"},
            "defines": defines,
            "hooks": {"pre_build": "", "post_build": ""},
            "phases": frozen_phases,
        },
        # user-editable source lists (§7.3 ext): {name}/{+name}/{#name}
        # placeholders resolve these at load time; grow by appending files.
        # The KEYS must match what [build.phases] references — toolchains
        # declare them in [skeleton].sources (TC: asm_sources/c_sources;
        # QB: bas_sources), each seeded with a single {entry} reference.
        "sources": {k: ["{entry}"] for k in
                    skeleton.get("sources",
                                 ["asm_sources", "c_sources", "extra_libs"])},
    }

    write_project(project_dir, data, backup=False)  # new file, nothing to back up

    # template guidance: [sources] is the user's growth surface (§7.3 ext)
    toml_path = project_dir / "crodev.toml"
    toml_text = toml_path.read_text(encoding="utf-8")
    banner = (
        "# [sources] 多文件扩展：往列表里加文件即可，占位符自动展开\n"
        "#   {#asm_sources} 每个文件重复一次命令；{item}/{item_stem} 取文件名/去扩展名\n"
        "#   {asm_sources}/{c_objs} 空格连接；{+name} '+' 连接（tlink 目标列表）\n"
        "#   例：[sources] asm_sources = [\"a.asm\", \"b.asm\"] 后在 [model.phases]\n"
        "#   的 assemble 改用 {#asm_sources}，link 里插入 {+asm_objs}\n"
    )
    toml_text = toml_text.replace("[sources]", banner + "\n[sources]", 1)
    toml_path.write_text(toml_text, encoding="utf-8", newline="\n")

    # copy the template as the entry source (§5.2 skeleton); the entry
    # FILENAME comes from [build].entry (asm_main.asm / hello.bas / …)
    template_src = resolve_sdk_dir(kit_root) / m["template"]["path"]
    template_dst = project_dir / entry_name
    if template_src.is_file():
        shutil.copy2(template_src, template_dst)
    else:
        template_dst.write_text(f"; {m['template']['model_marker']}\nbits 16\n", encoding="utf-8")

    # copy the C-side launch stub source (§8.1) when the toolchain ships
    # one — the seeded [sources].c_sources references {main}
    sdk_dir = resolve_sdk_dir(kit_root)
    stub_src = sdk_dir / "tools" / toolchain / stub_name
    if stub_src.is_file():
        shutil.copy2(stub_src, project_dir / stub_name)

    # build/, out/ are NOT created here: they are defined in crodev.toml
    # ([build].obj_dir / out paths) and created on demand at build time.

    (project_dir / ".crodev" / "backups").mkdir(parents=True, exist_ok=True)
    (project_dir / ".crodev" / "migrations").mkdir(parents=True, exist_ok=True)

    return project_dir
