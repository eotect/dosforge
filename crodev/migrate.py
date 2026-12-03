"""Configuration upgrade and model/toolchain migration (contract §10.2).

upgrade_model_config: re-expand the frozen [toolchain.tools] /
[model.assets] / [model.phases] from the current SDK configs and
refresh config hashes — the approved re-freeze write (§4.4).

migrate_model / migrate_toolchain (§10.2, §15 迁移诚实):
  1. backup project to .crodev/backups/
  2. write a porting checklist (ABI diffs, manual steps) — the tool
     NEVER converts assembly source
  3. re-freeze the new model's expansion, keep old template as *.old
  4. write a migration record to .crodev/migrations/
  5. completion still requires the user's port + a passing build
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from crodev.assets import sha256_file
from crodev.config import load_model, load_toolchain, merge_configs, resolve_sdk_dir
from crodev.errors import CrodevError
from crodev.writer import backup_project, write_project


def _freeze_expansion(kit_root: Path, toolchain: dict, model: dict) -> tuple[dict, dict, dict]:
    """Return (tools, assets_resolved, frozen_phases) for a kit config pair."""
    effective = merge_configs(toolchain, model)
    tools = dict(toolchain.get("tools", {}))
    frozen = {}
    for name, phase in effective["phases"].items():
        alias = phase.get("tool", "")
        tool_path = tools.get(alias, alias)
        frozen[name] = ([tool_path] if tool_path else []) + list(phase.get("args", []))
    assets = {k: str((kit_root / v).as_posix()) if not Path(v).is_absolute() else str(Path(v).as_posix())
              for k, v in model.get("assets", {}).items() if k != "hashes"}
    return tools, assets, frozen


def upgrade_model_config(root: Path | str, *, kit_root: Path | str) -> None:
    """Re-expand frozen fields from current SDK configs + refresh hashes (§4.4)."""
    root = Path(root)
    kit_root = Path(kit_root)

    import tomllib
    with open(root / "crodev.toml", "rb") as f:
        data = tomllib.load(f)

    toolchain_id = data["toolchain"]["id"]
    model_id = data["model"]["id"]
    tc = load_toolchain(kit_root, toolchain_id)
    m = load_model(kit_root, toolchain_id, model_id)

    tools, assets, frozen = _freeze_expansion(kit_root, tc, m)
    sdk_dir = resolve_sdk_dir(kit_root)
    tc_path = sdk_dir / "toolchains" / toolchain_id / "toolchain.toml"
    m_path = sdk_dir / "toolchains" / toolchain_id / "models" / f"{model_id}.toml"

    def edit(d: dict) -> dict:
        d["toolchain"]["tools"] = tools
        d["toolchain"]["config_hash"] = sha256_file(tc_path)
        d["model"]["assets"] = assets
        # [model.phases] is USER-OWNED build composition (§4.3): init seeds
        # it from the kit; upgrade never overwrites user phase edits
        d["model"]["config_hash"] = sha256_file(m_path)
        return d

    write_project(root, edit(data))


def _abi_diff(old_model: dict, new_model: dict) -> list[str]:
    """Human-readable ABI differences for the porting checklist (§10.2)."""
    old_abi = old_model.get("abi", {})
    new_abi = new_model.get("abi", {})
    lines = []
    for key in sorted(set(old_abi) | set(new_abi)):
        if key == "notes":
            continue
        o, n = old_abi.get(key, "<absent>"), new_abi.get(key, "<absent>")
        marker = "same" if o == n else "CHANGED"
        lines.append(f"  {key}: {o!r} -> {n!r} [{marker}]")
    return lines


def _write_migration_record(root: Path, kind: str, from_id: str, to_id: str, checklist: str) -> Path:
    rec_dir = Path(root) / ".crodev" / "migrations"
    rec_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    rec = rec_dir / f"{stamp}_{kind}_{from_id}_to_{to_id}.md"
    rec.write_text(
        f"# migration {kind}: {from_id} -> {to_id}\n"
        f"date: {datetime.now().isoformat()}\n\n"
        f"## porting checklist (manual work required, §10.2)\n\n{checklist}\n\n"
        "Completion requires the user to finish the port and pass a build.\n",
        encoding="utf-8",
    )
    return rec


def migrate_model(root: Path | str, *, kit_root: Path | str, to_model: str) -> str:
    """Switch the frozen model (§10.2). Returns the checklist text."""
    root = Path(root)
    kit_root = Path(kit_root)

    import tomllib
    with open(root / "crodev.toml", "rb") as f:
        data = tomllib.load(f)

    toolchain_id = data["toolchain"]["id"]
    from_model = data["model"]["id"]
    if to_model == from_model:
        raise CrodevError("MIGRATE", 1, f"already on model {to_model!r}",
                          file="crodev.toml [model].id",
                          hint="choose a different model or nothing to do")

    tc = load_toolchain(kit_root, toolchain_id)
    old_m = load_model(kit_root, toolchain_id, from_model)
    new_m = load_model(kit_root, toolchain_id, to_model)  # CFG-005 unknown

    backup_project(root)

    # keep the old template as *.old (§10.2 骨架, 旧文件保留)
    template_rel = old_m["template"]["path"]
    old_template = resolve_sdk_dir(kit_root) / template_rel
    project_template = root / "asm_main.asm"
    if project_template.is_file() and old_template.is_file():
        shutil.copy2(project_template, project_template.with_suffix(project_template.suffix + ".old"))

    # copy the new model's template as the working skeleton
    new_template = resolve_sdk_dir(kit_root) / new_m["template"]["path"]
    if new_template.is_file():
        shutil.copy2(new_template, project_template)

    checklist = "\n".join(
        ["ABI differences (review each before building):"]
        + _abi_diff(old_m, new_m)
        + ["", "Manual steps:",
           f"  1. port assembly code from asm_main.asm.old to the new model's conventions",
           f"  2. review section/segment names against the new model's ABI notes",
           "  3. run 'crodev verify' then 'crodev build' to smoke-test"]
    )

    tools, assets, frozen = _freeze_expansion(kit_root, tc, new_m)
    sdk_dir = resolve_sdk_dir(kit_root)
    m_path = sdk_dir / "toolchains" / toolchain_id / "models" / f"{to_model}.toml"

    def edit(d: dict) -> dict:
        d["model"]["id"] = to_model
        d["model"]["config_version"] = new_m.get("config_version", "1.0.0")
        d["model"]["config_hash"] = sha256_file(m_path)
        d["model"]["assets"] = assets
        d["model"]["phases"] = frozen
        d["toolchain"]["tools"] = tools
        return d

    write_project(root, edit(data))
    _write_migration_record(root, "model", from_model, to_model, checklist)
    return checklist


def migrate_toolchain(root: Path | str, *, kit_root: Path | str, to_toolchain: str) -> str:
    """Switch the frozen toolchain (§10.2). Same honest-migration protocol."""
    root = Path(root)
    kit_root = Path(kit_root)

    import tomllib
    with open(root / "crodev.toml", "rb") as f:
        data = tomllib.load(f)

    from_toolchain = data["toolchain"]["id"]
    model_id = data["model"]["id"]
    if to_toolchain == from_toolchain:
        raise CrodevError("MIGRATE", 1, f"already on toolchain {to_toolchain!r}",
                          file="crodev.toml [toolchain].id",
                          hint="choose a different toolchain or nothing to do")

    # the new toolchain must expose the same model id (or migration stops here)
    old_tc = load_toolchain(kit_root, from_toolchain)
    old_m = load_model(kit_root, from_toolchain, model_id)
    new_tc = load_toolchain(kit_root, to_toolchain)  # CFG-005 unknown
    try:
        new_m = load_model(kit_root, to_toolchain, model_id)
    except CrodevError:
        raise CrodevError("MIGRATE", 2,
                          f"toolchain {to_toolchain!r} has no model {model_id!r}",
                          file=str(kit_root / "sdk" / "toolchains" / to_toolchain / "models"),
                          hint="pick an existing model of the target toolchain with --model")

    backup_project(root)

    project_template = root / "asm_main.asm"
    if project_template.is_file():
        shutil.copy2(project_template, project_template.with_suffix(project_template.suffix + ".old"))
    new_template = resolve_sdk_dir(kit_root) / new_m["template"]["path"]
    if new_template.is_file():
        shutil.copy2(new_template, project_template)

    checklist = "\n".join(
        [f"toolchain change {from_toolchain!r} -> {to_toolchain!r} (major port):"]
        + _abi_diff(old_m, new_m)
        + ["", "Manual steps:",
           "  1. re-port all assembly (different assembler dialect/ABI)",
           "  2. verify tool paths in the new toolchain.toml",
           "  3. 'crodev verify' + smoke build"]
    )

    tools, assets, frozen = _freeze_expansion(kit_root, new_tc, new_m)
    sdk_dir = resolve_sdk_dir(kit_root)
    tc_path = sdk_dir / "toolchains" / to_toolchain / "toolchain.toml"
    m_path = sdk_dir / "toolchains" / to_toolchain / "models" / f"{model_id}.toml"

    def edit(d: dict) -> dict:
        d["toolchain"]["id"] = to_toolchain
        d["toolchain"]["config_version"] = new_tc.get("config_version", "1.0.0")
        d["toolchain"]["config_hash"] = sha256_file(tc_path)
        d["toolchain"]["tools"] = tools
        d["model"]["toolchain"] = to_toolchain
        d["model"]["config_hash"] = sha256_file(m_path)
        d["model"]["assets"] = assets
        d["model"]["phases"] = frozen
        return d

    write_project(root, edit(data))
    _write_migration_record(root, "toolchain", from_toolchain, to_toolchain, checklist)
    return checklist
