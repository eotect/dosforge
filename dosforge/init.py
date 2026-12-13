"""dosforge init (contract §10, §4.4, §5.2).

Creates a user project skeleton from the sdk:
  - crodev.toml = deep merge of toolchain.toml ∪ model.toml
    (same-name keys: model WINS), copied verbatim EXCEPT a small
    exclusion table of sdk-internal metadata; identity sections
    ([toolchain]/[model]) plus generation-time values
    (schema_version / project.name). sdk_dir is NOT written — it is a
    CLI concern (--sdk) and may be set by the user in the toml.
  - copies the files listed in [sources] from the sdk into the project
    (flat, basename only) and REWRITES the [sources] lists to the
    project-local names — the copied file IS what the build consumes
  - .crodev/{backups,migrations}/

Refuses to overwrite an existing project (CRODEV-CFG-011).
"""
from __future__ import annotations

import shutil
from pathlib import Path

from dosforge import __version__
from dosforge.config import (
    bundled_sdk_dir,
    default_sdk_dir,
    load_model,
    load_toolchain,
    resolve_model_path,
    resolve_sdk_dir,
    resolve_toolchain_path,
)
from dosforge.errors import CrodevError
from dosforge.writer import write_project

# sdk-INTERNAL metadata: schema-enforced sdk structure or identity
# scalars that do not belong in a project crodev.toml. Everything else
# in the merged configs (path/tools/sources/build/any future section)
# is copied verbatim into the project — zero special-casing per section.
SDK_INTERNAL_KEYS = (
    # identity scalars (regrouped into [toolchain]/[model] below)
    "id", "display_name", "config_version", "toolchain",
    # sdk-internal sections (schema-required in the sdk files, not the project)
    "abi", "template", "assets", "phase_overrides",
    "model_discovery", "skeleton",
    # legacy top-level phases (the project layout uses [build.phases])
    "phases",
)


def run_init(
    project_dir: Path | str,
    *,
    sdk_dir: Path | str | None = None,
    toolchain: str,
    model: str,
) -> Path:
    project_dir = Path(project_dir).resolve()  # "." -> cwd with its real name
    # §5.1 default: the sdk/ directory next to crodev.py
    sdk_dir = Path(sdk_dir) if sdk_dir is not None else default_sdk_dir()

    if (project_dir / "crodev.toml").is_file():
        raise CrodevError("CFG", 11, f"project already initialized: {project_dir}",
                          file=str(project_dir / "crodev.toml"),
                          hint="use 'crodev migrate-model/migrate-toolchain' to change configuration")

    tc = load_toolchain(sdk_dir, toolchain)   # CFG-005 on unknown
    m = load_model(sdk_dir, toolchain, model)  # CFG-005/006 on unknown/mismatch

    sdk_dir = resolve_sdk_dir(sdk_dir)

    project_dir.mkdir(parents=True, exist_ok=True)

    # SIMPLE DEEP MERGE: toolchain.toml ∪ model.toml — model WINS on
    # same-name keys (model > toolchain). No transforms: what the sdk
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
        # 不写 sdk_dir：sdk_dir 由命令行 --sdk 随时切换，写死进
        # crodev.toml 反而干扰。用户想固定可在 toml 里自行加该键。
        "project": {
            "name": project_dir.name,
            "description": "",
            # 生成此配置的工具版本，从单一来源读取（不再硬编码，
            # 否则用户拿到新版本却看到旧 tool_version）。
            "tool_version": __version__,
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
                  and k != "toolchain"},  # sdk-internal back-reference
    }
    # everything not sdk-internal goes verbatim into the project toml —
    # ordered: [path] [tools] [sources] [defines]/[library]/[assets]
    # then the rest, [build] LAST. The de-prefixed definition sections
    # MUST precede [build]: [build.phases] references {c_cmd}/{link_files}
    # and load-time evaluation is single-pass in file order (a forward
    # reference would keep the {name} literal).
    for key in ("path", "tools", "sources",
                "defines", "library", "assets"):
        if key in merged:
            data[key] = merged[key]
    for key, value in merged.items():
        if key in SDK_INTERNAL_KEYS or key in data:
            continue
        data[key] = value
    # [build] always LAST (user directive)
    if "build" in merged:
        data["build"] = merged["build"]

    # [sources]: copy manifest → build manifest. Copy each listed file
    # from the sdk (flat, basename) into the project, then rewrite the
    # lists to the project-local names the build will reference.
    if isinstance(data.get("sources"), dict):
        data["sources"] = _copy_sources(
            project_dir, tc, sdk_dir, data["sources"])

    write_project(project_dir, data, backup=False)  # new file, nothing to back up

    # 打印实际生效的定义路径（用户指令：init 时输出 toolchain/model 定义来源）
    tc_path = resolve_toolchain_path(sdk_dir, toolchain)
    model_path = resolve_model_path(sdk_dir, toolchain, model)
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
    """Copy [sources]-listed files from the sdk into the project (flat,
    basename only) and return the REWRITTEN sources table pointing at
    the project-local names (the build manifest).

    sources: {group_name: [sdk-relative file, ...], ...} — sdk paths are
    resolved against the toolchain's sdk directory. Entries that name a
    file that exists in the sdk are copied + rewritten to the basename;
    entries that already name a project-local file (no sdk copy) pass
    through unchanged. Empty [sources] copies nothing.
    """
    tc_dir = sdk_dir / "toolchains" / tc["id"]
    # bundled sdk fallback (user directive): definitions may live in the
    # package even when sdk_dir points at a user sdk — source files
    # follow the same two-level lookup as toolchain/model definitions.
    bundled_tc_dir = bundled_sdk_dir() / "toolchains" / tc["id"]

    def _sdk_src(rel_path: str) -> Path:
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
            src = _sdk_src(str(rel_path))
            if src.is_file():
                shutil.copy2(src, project_dir / name)
                new_list.append(name)
            else:
                # not a sdk file (or already project-local): keep as-is
                new_list.append(rel_path)
        rewritten[group_name] = new_list
    return rewritten

def run_reinit(
    project_dir: Path | str,
    *,
    sdk_dir: Path | str | None = None,
) -> tuple[Path, Path]:
    """Regenerate crodev.toml from the toolchain/model it already names.

    Reads [toolchain].id and [model].id out of the project's own
    crodev.toml, backs the file up to .crodev/backups/, deletes it, and
    runs init again with the same pair. User edits to crodev.toml are
    lost by design — that is what the backup is for; the point is to pick
    up sdk-side changes (new template, new phases) without hand-merging.

    Returns (backup_path, new_config_path).
    """
    import tomllib

    from dosforge.writer import backup_project

    project_dir = Path(project_dir).resolve()
    cfg = project_dir / "crodev.toml"
    if not cfg.is_file():
        raise CrodevError(
            "CFG", 1, f"project file not found: {cfg}", file=str(cfg),
            hint="run 'crodev init --toolchain <id> --model <id>' first")

    data = tomllib.loads(cfg.read_text(encoding="utf-8"))
    toolchain = (data.get("toolchain") or {}).get("id")
    model = (data.get("model") or {}).get("id")
    missing = [k for k, v in (("toolchain.id", toolchain),
                              ("model.id", model)) if not v]
    if missing:
        raise CrodevError(
            "CFG", 2, f"crodev.toml is missing {', '.join(missing)}",
            file=str(cfg),
            hint="add the missing [toolchain]/[model] id, or re-init by hand")

    # Pre-check BEFORE touching anything: a bad id must leave the project
    # intact. run_init would fail after we deleted crodev.toml, leaving the
    # project with no config at all (the backup exists, but the user would
    # still have to restore it by hand).
    probe_sdk = Path(sdk_dir) if sdk_dir is not None else default_sdk_dir()
    load_toolchain(probe_sdk, toolchain)      # CFG-005 on unknown
    load_model(probe_sdk, toolchain, model)   # CFG-005/006 on unknown/mismatch

    backup = backup_project(project_dir)
    cfg.unlink()
    run_init(project_dir, sdk_dir=sdk_dir, toolchain=toolchain, model=model)
    return backup, cfg