"""crodev.toml loading and three-layer config merge (contracts §4 and §7).

Load-time validation per §11: TOML syntax, JSON schema, schema_version
compatibility. Unknown fields are kept but ignored (§4.3). All paths stay
relative to their base directory; callers resolve them.

Merge order (§7.2): toolchain defaults -> model phase_overrides -> compare
with frozen [model.phases] from crodev.toml (drift => CRODEV-CFG-007).
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from crodev.errors import CrodevError
from crodev.schema import load_schema, validate

SUPPORTED_SCHEMA_MAJOR = 2
PROJECT_FILE = "crodev.toml"
TOOLCHAIN_SCHEMA = "toolchain-1.0.json"
MODEL_SCHEMA = "model-1.0.json"


def program_home() -> "Path":
    """The directory containing crodev.py — the tool's install home."""
    return Path(__file__).resolve().parent.parent


def default_kit_root() -> "Path":
    """§5.1 SDK default location: <program home>/sdk.

    Used whenever a project's crodev.toml has no kit_root key and no
    explicit --kit-root is given.
    """
    return program_home() / "sdk"


def resolve_sdk_dir(kit_root: "Path | str") -> "Path":
    """Normalize a kit root to the directory containing toolchains/.

    Accepts both layouts:
      - a kit root containing sdk/toolchains/  (contract §5.1 kit layout)
      - the sdk/ directory itself (contains toolchains/ directly)
    """
    root = Path(kit_root)
    if (root / "sdk" / "toolchains").is_dir():
        return root / "sdk"
    if (root / "toolchains").is_dir():
        return root
    # neither layout matches; return kit root as-is so loaders raise CFG-005
    # with a path that shows what was looked for
    return root / "sdk"


class ProjectConfig:
    """Parsed view over one project's crodev.toml."""

    def __init__(self, data: dict[str, Any], root: Path):
        self.data = data
        self.root = root

    @property
    def schema_version(self) -> str:
        return self.data["schema_version"]

    @property
    def toolchain_id(self) -> str:
        return self.data["toolchain"]["id"]

    @property
    def model_id(self) -> str:
        return self.data["model"]["id"]

    def section(self, dotted: str) -> dict[str, Any]:
        """Access a top-level section; dotted names map to literal keys like 'model.assets'."""
        return self.data.get(dotted, {})


def _fail(number: int, message: str, file: str = PROJECT_FILE, hint: str = "") -> CrodevError:
    return CrodevError("CFG", number, message, file=file, hint=hint or None)


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise _fail(2, f"TOML syntax error: {exc}", file=str(path),
                    hint="fix the TOML syntax at the reported position") from exc


def _validate_doc(data: dict[str, Any], schema_name: str, path: Path) -> None:
    errors = validate(data, load_schema(schema_name))
    if errors:
        raise _fail(4, f"configuration violates {schema_name}: " + "; ".join(errors),
                    file=str(path),
                    hint=f"field requirements are in schema/{schema_name}")


def load_project(root: Path | str) -> ProjectConfig:
    """Load and validate crodev.toml from project root (contract §10.1 steps 1-2)."""
    root = Path(root)
    path = root / PROJECT_FILE
    if not path.is_file():
        raise _fail(1, f"project file not found: {path}",
                    "run 'crodev init <dir>' to create a project, or cd into the project directory")

    data = _load_toml(path)                                    # §11: TOML syntax
    _validate_doc(data, "crodev-2.0.json", path)               # §11: schema check

    version = data["schema_version"]                           # §11: version compat
    major = int(version.split(".")[0])
    if major != SUPPORTED_SCHEMA_MAJOR:
        raise _fail(3, f"unsupported schema_version {version!r} (this tool supports 2.x)",
                    hint="upgrade crodev or migrate the project with 'crodev upgrade-model-config'")

    return ProjectConfig(data, root)


def load_toolchain(kit_root: Path | str, toolchain_id: str) -> dict[str, Any]:
    """Load sdk/toolchains/<id>/toolchain.toml (contract §7.1 input 2)."""
    base = resolve_sdk_dir(Path(kit_root))
    path = base / "toolchains" / toolchain_id / "toolchain.toml"
    if not path.is_file():
        raise _fail(5, f"toolchain not found: {toolchain_id!r}", file=str(path),
                    hint="run 'crodev list-toolchains' to see available toolchains")
    data = _load_toml(path)
    _validate_doc(data, TOOLCHAIN_SCHEMA, path)
    if data.get("id") != toolchain_id:
        raise _fail(6, f"toolchain id {data.get('id')!r} does not match directory {toolchain_id!r}",
                    file=str(path), hint="keep the id field in sync with its directory name")
    return data


def load_model(kit_root: Path | str, toolchain_id: str, model_id: str) -> dict[str, Any]:
    """Load sdk/toolchains/<tc>/models/<id>.toml and check its toolchain link (§9.3)."""
    base = resolve_sdk_dir(Path(kit_root))
    path = base / "toolchains" / toolchain_id / "models" / f"{model_id}.toml"
    if not path.is_file():
        raise _fail(5, f"model not found: {model_id!r} (toolchain {toolchain_id!r})", file=str(path),
                    hint="run 'crodev list-models --toolchain " + toolchain_id + "' to see available models")
    data = _load_toml(path)
    _validate_doc(data, MODEL_SCHEMA, path)
    if data.get("toolchain") != toolchain_id:
        raise _fail(6, f"model {model_id!r} declares toolchain {data.get('toolchain')!r}, "
                       f"but was loaded from {toolchain_id!r}",
                    file=str(path), hint="model.toolchain must match its directory's toolchain id (§9.3)")
    return data


def merge_configs(
    toolchain: dict[str, Any],
    model: dict[str, Any],
    frozen_phases: dict[str, list[str]] | None = None,
    tools_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Merge toolchain defaults with model phase_overrides (contract §7.2).

    frozen_phases: the [model.phases] dict loaded from crodev.toml. When
    given, the merged phase commands are compared against it; any drift
    raises CRODEV-CFG-007 pointing at 'crodev upgrade-model-config'.

    tools_map: the [toolchain.tools] name->path mapping. Frozen
    [model.phases] stores EXECUTABLE argv (tool alias expanded, §4.2 "由
    init 合并 toolchain + model 后固化"), so when tools_map is given the
    merged phases are expanded through it before comparing.
    """
    phases: dict[str, Any] = {}
    for name in toolchain.get("phases", {}).get("order", []):
        default = dict(toolchain.get("phases", {}).get(name, {}))
        override = model.get("phase_overrides", {}).get(name, {})
        default.update(override)
        phases[name] = default

    effective = {**toolchain, "phases": phases}

    if frozen_phases is not None:
        # frozen [model.phases] stores flat executable command arrays (§4.2);
        # expand merged {tool, args} through tools_map to the same shape (§7.2)
        frozen_cmds = {k: [str(x) for x in v] for k, v in frozen_phases.items()}
        merged_cmds = {}
        for k, v in phases.items():
            tool = v.get("tool", "")
            tool_path = (tools_map or {}).get(tool, tool)
            argv = ([tool_path] if tool_path else []) + [str(x) for x in v.get("args", [])]
            merged_cmds[k] = argv
        if frozen_cmds != merged_cmds:
            diff = [k for k in set(frozen_cmds) | set(merged_cmds)
                    if frozen_cmds.get(k) != merged_cmds.get(k)]
            raise _fail(7, f"frozen [model.phases] drifted from current configuration (differing: {sorted(diff)})",
                        hint="run 'crodev upgrade-model-config' to re-expand and re-freeze the phase commands")

    return effective
