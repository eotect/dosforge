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

from dosforge.assets import sha256_file
from dosforge.config import (
    _freeze_expansion,
    default_kit_root,
    load_model,
    load_toolchain,
    merge_configs,
    resolve_sdk_dir,
)
from dosforge.errors import CrodevError
from dosforge.writer import write_project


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

    # MERGE SEED (user directive): toolchain.toml ∪ model.toml deep
    # merge — model WINS on same-name keys (model > toolchain); the
    # merged sections are written in a FIXED order:
    #   path → toolchain → tools → model → sources → build (last)
    # Generation-time values (project name / kit_root / ids) are
    # injected here; everything else is what the kit defines.

    def _deep_merge(base: dict, override: dict) -> dict:
        out = dict(base)
        for k, v in override.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = _deep_merge(out[k], v)
            else:
                out[k] = v
        return out

    merged = _deep_merge(tc, m)
    defines = {k: v for k, v in m.get("phase_overrides", {}).items()
               if isinstance(v, (str, list))}
    for k, v in tc.get("defines", {}).items():
        defines[k] = v
    model_table = {k: v for k, v in m.items()
                   if isinstance(v, str)
                   and k not in ("id", "toolchain", "template",
                                 "config_version")}
    skeleton = dict(tc.get("skeleton", {}))
    sources_seed = dict(skeleton.get("sources_seed", {}))
    if not sources_seed:
        # legacy [skeleton].sources list: asm entry -> {entry}, C stub
        # -> {main}; anything else seeds EMPTY (the user appends)
        sources_seed = {k: ["{entry}"] if k == "asm_sources"
                        else ["{main}"] if k == "c_sources" else []
                        for k in skeleton.get("sources",
                                              ["asm_sources", "c_sources",
                                               "extra_libs"])}
    entry_name = skeleton.get("entry", "asm_main.asm")
    stub_name = skeleton.get("stub", "main.c")

    data = {
        "schema_version": "2.0",
        "kit_root": kit_root.resolve().as_posix(),
        "project": {
            "name": project_dir.name,
            "description": "",
            "tool_version": "0.1.0",
        },
        # [path]: DEFAULT skeleton ∪ toolchain [path] ∪ model [path]
        # (older toolchains have no [path] and rely on the
        # dos_sdk_drive/dos_sdk_path defaults; a toolchain may carry
        # its own full [path] which overrides the defaults)
        "path": _deep_merge(
            {"dos_sdk_drive": "d",
             "dos_sdk_path": "{dos_sdk_drive}:\\",
             "dos_work_drive": "c",
             "default": {"require_ascii": True, "require_short": False,
                         "forbid_spaces": True},
             "dos": {"require_ascii": True, "require_short": False,
                     "forbid_spaces": True}},
            merged.get("path", {})),
        "toolchain": {
            "id": toolchain,
            "config_version": tc.get("config_version", "1.0.0"),
        },
        "tools": merged.get("tools", {}),
        # [model] = id/config_version + model-level scalars + assets
        "model": {
            "id": model,
            "config_version": m.get("config_version", "1.0.0"),
            **model_table,
            # assets only FILL MISSING keys — a model-level scalar with
            # the same name (user's runtime_lib = "clibs.lib" pure
            # filename form) wins over the asset path form
            **{k: v for k, v in m.get("assets", {}).items()
               if k != "hashes" and isinstance(v, str)
               and k not in model_table},
        },
        # [sources] = toolchain's sources_seed (user-editable growth
        # surface; {name} placeholders resolve at load time)
        "sources": sources_seed,
        # [build] LAST (user directive): obj_dir/output/sentinels/
        # defines/hooks/phases from the toolchain (model wins on
        # same-name build keys too). A kit without [build] (mock kits,
        # old-shape toolchains) falls back to the frozen-phases
        # skeleton so the schema-required fields still exist.
        "build": merged.get("build") or {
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
    }

    write_project(project_dir, data, backup=False)  # new file, nothing to back up

    # template guidance: [sources] is the user's growth surface (§7.3 ext)
    toml_path = project_dir / "crodev.toml"
    toml_text = toml_path.read_text(encoding="utf-8")
    banner = (
        "# [sources] 多文件扩展：往列表里加文件即可，占位符自动展开\n"
        "#   {#name} 每个文件重复一次命令；{item}/{item_stem} 取文件名/去扩展名\n"
        "#   {name} 空格连接；{,name} 逗号连接；{+name} '+' 连接\n"
        "#   $BUILD(列表,分隔符,目录前缀,/正则$/,替换) 通用列表变换\n"
    )
    toml_text = toml_text.replace("[sources]", banner + "\n[sources]", 1)
    toml_path.write_text(toml_text, encoding="utf-8", newline="\n")

    # build/, out/ are NOT created here: they are defined in crodev.toml
    # ([build].obj_dir / out paths) and created on demand at build time.
    return _seed_sources(project_dir, kit_root, tc, m,
                         entry_name, stub_name, sdk_dir)


def _seed_sources(project_dir: Path, kit_root: Path, tc: dict, m: dict,
                  entry_name: str, stub_name: str, sdk_dir: Path) -> Path:
    """Copy the source skeletons into the seeded project. ALL template
    files live under the toolchain's kit directory (user directive:
    only toolchain/model own templates — sdk/tools/<tc>/ is a BINARIES
    pool, never a template source):
      entry   <- model [template].path    (models declare their asm shape)
      stub    <- toolchains/<tc>/[skeleton].stub_src (toolchain-owned)
      extras  <- toolchains/<tc>/[skeleton].extra_sources paths
    """
    toolchain = tc["id"]
    tc_dir = sdk_dir / "toolchains" / toolchain

    # entry: from the MODEL's template (already model-specific)
    template_src = resolve_sdk_dir(kit_root) / m["template"]["path"]
    template_dst = project_dir / entry_name
    if template_src.is_file():
        shutil.copy2(template_src, template_dst)
    else:
        template_dst.write_text(f"; {m['template']['model_marker']}\nbits 16\n",
                                encoding="utf-8")

    skeleton = dict(tc.get("skeleton", {}))
    # stub: toolchain-relative path declared in [skeleton]
    for key in ("stub_src", "stub_path"):
        rel = skeleton.get(key)
        if isinstance(rel, str) and rel:
            src_file = tc_dir / rel
            if src_file.is_file():
                shutil.copy2(src_file, project_dir / stub_name)
            break
    # extras: toolchain-relative paths
    for extra in skeleton.get("extra_sources", []) or []:
        src_file = tc_dir / str(extra)
        if src_file.is_file():
            shutil.copy2(src_file, project_dir / Path(str(extra)).name)
    (project_dir / ".crodev" / "backups").mkdir(parents=True, exist_ok=True)
    (project_dir / ".crodev" / "migrations").mkdir(parents=True, exist_ok=True)
    return project_dir
