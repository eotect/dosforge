"""crodev.toml loading — the single configuration source (contract §4).

Load-time validation per §11: TOML syntax, JSON schema, schema_version
compatibility. Unknown fields are kept but ignored (§4.3). All paths stay
relative to the project root; callers resolve them.
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from crodev.errors import CrodevError
from crodev.schema import load_schema, validate

SUPPORTED_SCHEMA_MAJOR = 2
PROJECT_FILE = "crodev.toml"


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


def _fail(number: int, message: str, hint: str) -> CrodevError:
    return CrodevError("CFG", number, message, file=PROJECT_FILE, hint=hint)


def load_project(root: Path | str) -> ProjectConfig:
    """Load and validate crodev.toml from project root (contract §10.1 steps 1-2)."""
    root = Path(root)
    path = root / PROJECT_FILE
    if not path.is_file():
        raise _fail(1, f"project file not found: {path}",
                    "run 'crodev init <dir>' to create a project, or cd into the project directory")

    # 1) TOML syntax (§11: TOML syntax — load time)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise _fail(2, f"TOML syntax error: {exc}",
                    "fix the TOML syntax at the reported position") from exc

    # 2) schema validation (§11: schema check — load time)
    schema = load_schema("crodev-2.0.json")
    errors = validate(data, schema)
    if errors:
        raise _fail(4, "project file violates schema: " + "; ".join(errors),
                    "fix the listed fields; field requirements are in schema/crodev-2.0.json")

    # 3) schema_version compatibility (§11: schema_version compatibility — load time)
    version = data["schema_version"]
    major = int(version.split(".")[0])
    if major != SUPPORTED_SCHEMA_MAJOR:
        raise _fail(3, f"unsupported schema_version {version!r} (this tool supports 2.x)",
                    "upgrade crodev or migrate the project with 'crodev upgrade-model-config'")

    return ProjectConfig(data, root)
