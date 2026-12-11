"""crodev.toml loading and three-layer config merge (contracts §4 and §7).

Load-time validation per §11: TOML syntax, JSON schema, schema_version
compatibility. Unknown fields are kept but ignored (§4.3). All paths stay
relative to their base directory; callers resolve them.
"""
from __future__ import annotations

import hashlib
import shlex
import tomllib
from pathlib import Path
from typing import Any

from dosforge.errors import CrodevError
from dosforge.schema import load_schema, validate

SUPPORTED_SCHEMA_MAJOR = 2
PROJECT_FILE = "crodev.toml"
TOOLCHAIN_SCHEMA = "toolchain-1.0.json"
MODEL_SCHEMA = "model-1.0.json"


def program_home() -> "Path":
    """The directory containing dosforge package — the tool's install home."""
    return Path(__file__).resolve().parent


def bundled_sdk_dir() -> "Path":
    """The sdk/ directory shipped INSIDE the package (always exists)."""
    return program_home() / "sdk"


def user_sdk_dir() -> "Path":
    """User-level sdk root (OS convention, user manages the content).

    Resolution follows platform conventions (no third-party deps):
      Windows: %APPDATA%\\dosforge\\sdk
      macOS:   ~/Library/Application Support/dosforge/sdk
      Linux:   $XDG_CONFIG_HOME/dosforge/sdk, else ~/.config/dosforge/sdk
    The directory may NOT exist; callers must check before use.
    """
    import os
    import sys

    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / "dosforge" / "sdk"
        return Path.home() / "AppData" / "Roaming" / "dosforge" / "sdk"
    if sys.platform == "darwin":
        return (Path.home()
                / "Library" / "Application Support" / "dosforge" / "sdk")
    # Linux/other: XDG
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "dosforge" / "sdk"


def default_kit_root() -> "Path":
    """§5.1 kit_root default: USER sdk if present, else the bundled sdk.

    Precedence (single kit_root concept):
      1. --kit-root CLI argument (handled by callers)
      2. user sdk directory (user_sdk_dir), if it exists
      3. bundled in-package sdk (dosforge/sdk) — always exists
    """
    user = user_sdk_dir()
    if (user / "toolchains").is_dir():
        return user
    return bundled_sdk_dir()


def resolve_sdk_dir(kit_root: "Path | str") -> "Path":
    """Normalize a kit root to the directory containing toolchains/.

    Accepts both layouts:
      - a kit root containing toolchains/  (contract §5.1 kit layout)
      - the sdk/ directory itself (contains toolchains/ directly)
      - an absolute path already pointing to the sdk directory
    This function is idempotent - calling it multiple times returns the same result.
    """
    root = Path(kit_root)
    # kit_root 已经是 sdk 目录本身（含 toolchains/）→ 原样返回
    if (root / "toolchains").is_dir():
        return root
    # 否则按 <kit_root>/sdk 布局规范化；若两者都不含 toolchains/，
    # 仍返回 <kit_root>/sdk，让 load_* 报错时显示它查过的路径。
    return root / "sdk"


def _fail(number: int, message: str, file: str = PROJECT_FILE, hint: str = "") -> CrodevError:
    return CrodevError("CFG", number, message, file=file, hint=hint or None)


def _repair_basic_string_escapes(text: str) -> str:
    """Double lone backslashes inside TOML basic strings.

    Windows paths in hand-written TOML are a common footgun: "d:\tools\tcc"
    is invalid (\t is a tab, \l illegal). When tomllib rejects a file, this
    repair pass re-parses with every \\ inside "..."  strings doubled, so
    unescaped single backslashes become literal path separators. Structural
    errors (bad tables, unbalanced quotes) are NOT repaired.
    """
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False      # inside a "..." basic string
    in_ml = False       # inside """...""" multiline
    in_lit = False      # inside '...' literal string (no repairs)
    while i < n:
        ch = text[i]
        if in_lit:
            out.append(ch)
            if ch == "'" :
                in_lit = False
            i += 1
            continue
        if in_ml or in_str:
            if ch == "\\":
                # count consecutive backslashes; pairs pass through,
                # an unpaired trailing backslash gets doubled
                run = 0
                while i + run < n and text[i + run] == "\\":
                    run += 1
                if run % 2 == 0:
                    out.append(text[i:i + run])
                    i += run
                else:
                    # lone backslash: valid escapes \b \t \n \f \r \" \\
                    # \uXXXX \UXXXX pass through; anything else doubles
                    nxt = text[i + run] if i + run < n else ""
                    if in_ml:
                        out.append(text[i:i + run + 1])
                        i += run + 1
                    elif nxt in '"bfnrtuU' and nxt:
                        out.append(text[i:i + run + 1])
                        i += run + 1
                    else:
                        out.append(text[i:i + run] + "\\")
                        i += run
                continue
            out.append(ch)
            if in_ml and text.startswith('"""', i):
                out.append('"""')
                i += 3
                in_ml = False
                continue
            if in_str and ch == '"':
                in_str = False
            i += 1
            continue
        # not in a string
        if ch == '"':
            if text.startswith('"""', i):
                in_ml = True
                out.append('"""')
                i += 3
            else:
                in_str = True
                out.append(ch)
                i += 1
            continue
        if ch == "'":
            in_lit = True
            out.append(ch)
            i += 1
            continue
        if ch == "#":
            # comment: copy to end of line verbatim
            j = text.find("\n", i)
            j = n if j == -1 else j
            out.append(text[i:j])
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        # retry once with lone-backslash repair (Windows path footgun)
        try:
            raw = path.read_text(encoding="utf-8")
            return tomllib.loads(_repair_basic_string_escapes(raw))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            pass
        raise _fail(2, f"TOML syntax error: {exc}", file=str(path),
                    hint="fix the TOML syntax at the reported position; "
                         "unescaped backslashes in \"...\" strings must be "
                         "doubled (\\) for literal Windows paths") from exc


def _validate_doc(data: dict[str, Any], schema_name: str, path: Path) -> None:
    errors = validate(data, load_schema(schema_name))
    if errors:
        raise _fail(4, f"configuration violates {schema_name}: " + "; ".join(errors),
                    file=str(path),
                    hint=f"field requirements are in schema/{schema_name}")


def load_project(root: Path | str) -> "ProjectConfig":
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


def resolve_toolchain_path(kit_root: Path | str, toolchain_id: str) -> "Path":
    """Two-level lookup for toolchain.toml (user directive):
      1. {kit_root}/toolchains/<id>/toolchain.toml
      2. bundled in-package sdk/toolchains/<id>/toolchain.toml (fallback)
    Returns the first existing path; caller raises CFG-005 listing both
    if neither exists."""
    base = resolve_sdk_dir(Path(kit_root))
    primary = base / "toolchains" / toolchain_id / "toolchain.toml"
    if primary.is_file():
        return primary
    bundled = bundled_sdk_dir() / "toolchains" / toolchain_id / "toolchain.toml"
    return bundled


def resolve_model_path(kit_root: Path | str, toolchain_id: str,
                       model_id: str) -> "Path":
    """Two-level lookup for models/<id>.toml (user directive):
      1. {kit_root}/toolchains/<tc>/models/<id>.toml
      2. bundled in-package fallback (same layout as toolchain)
    Returns the first existing path."""
    base = resolve_sdk_dir(Path(kit_root))
    primary = base / "toolchains" / toolchain_id / "models" / f"{model_id}.toml"
    if primary.is_file():
        return primary
    bundled = (bundled_sdk_dir() / "toolchains" / toolchain_id
               / "models" / f"{model_id}.toml")
    return bundled


def load_toolchain(kit_root: Path | str, toolchain_id: str) -> dict[str, Any]:
    """Load sdk/toolchains/<id>/toolchain.toml (contract §7.1 input 2).
    Two-level lookup: kit_root first, bundled sdk as fallback (§5.1)."""
    path = resolve_toolchain_path(kit_root, toolchain_id)
    if not path.is_file():
        bundled = bundled_sdk_dir() / "toolchains" / toolchain_id / "toolchain.toml"
        raise _fail(5, f"toolchain not found: {toolchain_id!r}",
                    file=str(path),
                    hint="searched: " + str(path) +
                         (" and " + str(bundled) if path != bundled else "") +
                         "; run 'crodev list-toolchains' to see available toolchains")
    data = _load_toml(path)
    _validate_doc(data, TOOLCHAIN_SCHEMA, path)
    if data.get("id") != toolchain_id:
        raise _fail(6, f"toolchain id {data.get('id')!r} does not match directory {toolchain_id!r}",
                    file=str(path), hint="keep the id field in sync with its directory name")
    return data


def load_model(kit_root: Path | str, toolchain_id: str, model_id: str) -> dict[str, Any]:
    """Load sdk/toolchains/<tc>/models/<id>.toml and check its toolchain link (§9.3).
    Two-level lookup: kit_root first, bundled sdk as fallback (§5.1)."""
    path = resolve_model_path(kit_root, toolchain_id, model_id)
    if not path.is_file():
        bundled = (bundled_sdk_dir() / "toolchains" / toolchain_id
                   / "models" / f"{model_id}.toml")
        raise _fail(5, f"model not found: {model_id!r} (toolchain {toolchain_id!r})",
                    file=str(path),
                    hint="searched: " + str(path) +
                         (" and " + str(bundled) if path != bundled else "") +
                         "; run 'crodev list-models --toolchain " + toolchain_id + "' to see available models")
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
    frozen_phases: dict[str, list[list[str]]] | None = None,
    tools_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Merge toolchain defaults with model phase_overrides (contract §7.2).

    frozen_phases: the [model.phases] dict loaded from dosforge.toml. When
    given, the merged phase commands are compared against it; any drift
    raises CRODEV-CFG-007 pointing at 'crodev upgrade-model-config'.

    tools_map: the [toolchain.tools] name->path mapping. Frozen
    [model.phases] stores EXECUTABLE argv arrays (tool alias expanded, §4.2),
    so when tools_map is given the merged phases are expanded through it
    before comparing.
    """
    phases: dict[str, Any] = {}
    for name in toolchain.get("phases", {}).get("order", []):
        default = dict(toolchain.get("phases", {}).get(name, {}))
        override = model.get("phase_overrides", {}).get(name, {})
        default.update(override)
        phases[name] = default

    # Convert tool/args format to commands format for comparison with frozen_phases:
    # every phase becomes ONE command (argv array with the tool alias first);
    # multi-command phases are expressed in crodev.toml [model.phases] (§4.2)
    for name, phase in phases.items():
        if "tool" in phase and "args" in phase:
            tool = phase["tool"]
            args = phase["args"]
            phases[name] = {"commands": [[tool] + list(args)]}

    effective = {**toolchain, "phases": phases}

    if frozen_phases is not None:
        # frozen [model.phases] stores flat executable command arrays (§4.2);
        # expand merged {commands} through tools_map to the same shape (§7.2)
        frozen_cmds = {k: [list(x) for x in v] for k, v in frozen_phases.items()}
        merged_cmds = {}
        for k, v in phases.items():
            commands = v.get("commands", [])
            expanded_commands = []
            for cmd in commands:
                if cmd:
                    tool = cmd[0]
                    tool_path = (tools_map or {}).get(tool, tool)
                    # Replace tool alias with full path
                    new_cmd = [tool_path] + cmd[1:]
                    expanded_commands.append(new_cmd)
            merged_cmds[k] = expanded_commands
        if frozen_cmds != merged_cmds:
            diff = [k for k in set(frozen_cmds) | set(merged_cmds)
                    if frozen_cmds.get(k) != merged_cmds.get(k)]
            raise _fail(7, f"frozen [model.phases] drifted from current configuration (differing: {sorted(diff)})",
                        hint="run 'crodev upgrade-model-config' to re-expand and re-freeze the phase commands")

    return effective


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


def _freeze_expansion(kit_root: Path, toolchain: dict, model: dict) -> tuple[dict, dict, dict]:
    """Seed a NEW-LAYOUT crodev.toml from a kit config pair (§4.2).

    Returns (tools, assets_resolved, frozen_phases):
      tools   — the [tools] table verbatim (scalar definitions keep their
                {references}; they resolve at the project's load time)
      assets  — [model.assets] paths resolved to kit-root-absolute POSIX
      frozen  — [phases] commands verbatim (token arrays / strings, with
                {placeholders} unresolved — the project evaluates them
                at ITS load time; nothing is frozen to concrete paths
                anymore, user directive)
    """
    kit_root = Path(kit_root)
    tools = dict(toolchain.get("tools", {}))
    assets = {}
    for k, v in model.get("assets", {}).items():
        if k == "hashes" or not isinstance(v, str):
            continue
        # keep sdk-root RELATIVE (user directive: load-time evaluation
        # bakes values in — the build resolves sdk-relative paths to
        # d:\ DOS form via the sdk check; baking kit-absolute paths
        # would freeze F:\ into RSP files)
        assets[k] = v
    frozen = {}
    for name, phase in toolchain.get("phases", {}).items():
        if name == "order":
            continue
        cmds = phase.get("commands", []) if isinstance(phase, dict) else []
        frozen[name] = [list(cmd) if isinstance(cmd, (list, tuple)) else cmd
                        for cmd in cmds]
    return tools, assets, frozen


def upgrade_model_config(root: Path | str, *, kit_root: Path | str) -> None:
    """Re-expand frozen fields from current SDK configs + refresh hashes (§4.4)."""
    root = Path(root)
    kit_root = Path(kit_root)

    import tomllib
    with open(root / "crodev.toml", "rb") as f:
        data = tomllib.load(f)

    tc = load_toolchain(kit_root, data["toolchain"]["id"])
    m = load_model(kit_root, data["toolchain"]["id"], data["model"]["id"])

    # freeze with current configs
    tools, assets, frozen = _freeze_expansion(kit_root, tc, m)

    # refresh hashes for assets
    import hashlib
    def sha256_file(p: Path) -> str:
        h = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return "sha256:" + h.hexdigest()

    asset_hashes = {}
    for k, v in assets.items():
        p = Path(v)
        if p.is_file():
            asset_hashes[k] = sha256_file(p)

    # update data. [model.phases] is USER-OWNED build composition (§4.3):
    # upgrade re-freezes tools/assets/hashes but never overwrites the
    # user's phase edits (same semantics as migrate.upgrade_model_config)
    data["toolchain"]["config_hash"] = sha256_file(kit_root / "toolchains" / data["toolchain"]["id"] / "toolchain.toml")
    data["model"]["config_hash"] = sha256_file(kit_root / "toolchains" / data["toolchain"]["id"] / "models" / f"{data['model']['id']}.toml")
    data["toolchain"]["tools"] = tools
    data["model"]["assets"] = assets
    data["model"]["assets"]["hashes"] = asset_hashes

    from dosforge.writer import write_project
    write_project(root, data, backup=True)
    print("model configuration re-expanded and hashes refreshed")