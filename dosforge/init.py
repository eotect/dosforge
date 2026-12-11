"""dosforge init (contract §10, §4.4, §5.2).

Creates a user project skeleton from a kit:
  - crodev.toml = deep merge of toolchain.toml ∪ model.toml
    (same-name keys: model WINS), copied verbatim EXCEPT a small
    exclusion table of kit-internal metadata; identity sections
    ([toolchain]/[model]) plus generation-time values
    (schema_version / kit_root / project.name)
  - copies the files listed in [sources] from the kit into the project
    (flat, basename only) and REWRITES the [sources] lists to the
    project-local names — the copied file IS what the build consumes
  - .crodev/{backups,migrations}/

Refuses to overwrite an existing project (CRODEV-CFG-011).
"""
from __future__ import annotations

import shutil
from pathlib import Path

from dosforge.config import (
    bundled_sdk_dir,
    default_kit_root,
    load_model,
    load_toolchain,
    resolve_model_path,
    resolve_sdk_dir,
    resolve_toolchain_path,
)
from dosforge.errors import CrodevError
from dosforge.writer import write_project

# kit-INTERNAL metadata: schema-enforced kit structure or identity
# scalars that do not belong in a project crodev.toml. Everything else
# in the merged configs (path/tools/sources/build/any future section)
# is copied verbatim into the project — zero special-casing per section.
KIT_INTERNAL_KEYS = (
    # identity scalars (regrouped into [toolchain]/[model] below)
    "id", "display_name", "config_version", "toolchain",
    # kit-internal sections (schema-required in the kit files, not the project)
    "abi", "template", "assets", "phase_overrides",
    "model_discovery", "skeleton",
    # legacy top-level phases (the project layout uses [build.phases])
    "phases",
)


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

    sdk_dir = resolve_sdk_dir(kit_root)

    project_dir.mkdir(parents=True, exist_ok=True)

    # SIMPLE DEEP MERGE: toolchain.toml ∪ model.toml — model WINS on
    # same-name keys (model > toolchain). No transforms: what the kit
    # defines is what the user gets.
    def _deep_merge(base: dict, override: dict) -> dict:
        out = dict(base)
        for k, v in override.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = _deep_merge(out[k], v)
            else:
                out[k] = v
        return out

    merged = _deep_merge(tc, m)

    data = {
        "schema_version": "2.0",
        "kit_root": kit_root.resolve().as_posix(),
        "project": {
            "name": project_dir.name,
            "description": "",
            "tool_version": "0.1.0",
        },
        # identity sections first (fixed order). [toolchain] = what init
        # was invoked with; [model].id is the SINGLE source of truth for
        # the model — no [toolchain].model duplicate (it would drift on
        # migrate-model and nothing ever read it)
        "toolchain": {
            "id": toolchain,
            "config_version": tc.get("config_version", "1.0.0"),
        },
        "model": {k: v for k, v in m.items() if isinstance(v, str)
                  and k != "toolchain"},  # kit-internal back-reference
    }
    # everything not kit-internal goes verbatim into the project toml —
    # ordered: [path] [tools] [sources] then the rest, [build] LAST
    for key in ("path", "tools", "sources"):
        if key in merged:
            data[key] = merged[key]
    for key, value in merged.items():
        if key in KIT_INTERNAL_KEYS or key in data:
            continue
        data[key] = value
    # [build] always LAST (user directive)
    if "build" in merged:
        data["build"] = merged["build"]

    # [sources]: copy manifest → build manifest. Copy each listed file
    # from the kit (flat, basename) into the project, then rewrite the
    # lists to the project-local names the build will reference.
    if isinstance(data.get("sources"), dict):
        data["sources"] = _copy_sources(
            project_dir, tc, sdk_dir, data["sources"])

    write_project(project_dir, data, backup=False)  # new file, nothing to back up

    # 打印实际生效的定义路径（用户指令：init 时输出 toolchain/model 定义来源）
    tc_path = resolve_toolchain_path(kit_root, toolchain)
    model_path = resolve_model_path(kit_root, toolchain, model)
    print(f"toolchain 定义: {tc_path}")
    print(f"model 定义:     {model_path}")

    # template guidance: [sources] is the user's growth surface (§7.3 ext)
    toml_path = project_dir / "crodev.toml"
    toml_text = toml_path.read_text(encoding="utf-8")
    banner = (
        "# [sources] 多文件扩展：往列表里加文件即可，占位符自动展开\n"
        "#   {#name} 每个文件重复一次命令；{item}/{item_stem} 取文件名/去扩展名\n"
        "#   {name} 空格连接；{,name} 逗号连接；{+name} '+' 连接\n"
        "#   $BUILD(列表,分隔符,目录前缀,/正则$/,替换) 通用列表变换\n"
    )
    if "[sources]" in toml_text:
        toml_text = toml_text.replace("[sources]", banner + "\n[sources]", 1)
        toml_path.write_text(toml_text, encoding="utf-8", newline="\n")

    (project_dir / ".crodev" / "backups").mkdir(parents=True, exist_ok=True)
    (project_dir / ".crodev" / "migrations").mkdir(parents=True, exist_ok=True)
    return project_dir


def _copy_sources(project_dir: Path, tc: dict, sdk_dir: Path,
                  sources: dict) -> dict:
    """Copy [sources]-listed files from the kit into the project (flat,
    basename only) and return the REWRITTEN sources table pointing at
    the project-local names (the build manifest).

    sources: {group_name: [kit-relative file, ...], ...} — kit paths are
    resolved against the toolchain's kit directory. Entries that name a
    file that exists in the kit are copied + rewritten to the basename;
    entries that already name a project-local file (no kit copy) pass
    through unchanged. Empty [sources] copies nothing.
    """
    tc_dir = sdk_dir / "toolchains" / tc["id"]
    # bundled sdk fallback (user directive): definitions may live in the
    # package even when kit_root points at a user sdk — source files
    # follow the same two-level lookup as toolchain/model definitions.
    bundled_tc_dir = bundled_sdk_dir() / "toolchains" / tc["id"]

    def _kit_src(rel_path: str) -> Path:
        primary = tc_dir / rel_path
        if primary.is_file():
            return primary
        return bundled_tc_dir / rel_path

    rewritten: dict = {}
    for group_name, file_list in sources.items():
        if not isinstance(file_list, list):
            rewritten[group_name] = file_list
            continue
        new_list: list = []
        for rel_path in file_list:
            name = Path(str(rel_path)).name
            src = _kit_src(str(rel_path))
            if src.is_file():
                shutil.copy2(src, project_dir / name)
                new_list.append(name)
            else:
                # not a kit file (or already project-local): keep as-is
                new_list.append(rel_path)
        rewritten[group_name] = new_list
    return rewritten