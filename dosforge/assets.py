"""Asset existence and sha256 verification (contract §11, §9.3).

Checked on every build: asset files must exist and declared hashes
must match (§11). (config_hash vs SDK config files was removed: the
user owns crodev.toml after init.)
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from dosforge.errors import CrodevError


def sha256_file(path: Path) -> str:
    """Return "sha256:<hex>" of a file's contents."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def verify_assets(base: Path | str, assets: dict[str, Any]) -> None:
    """Verify [assets] table: every non-'hashes' entry exists and its hash matches.

    Error codes: ASSET-001 missing file, ASSET-002 hash mismatch,
    ASSET-003 hash entry missing from [assets].hashes.
    """
    base = Path(base)
    hashes: dict[str, str] = assets.get("hashes", {})
    for name, rel in assets.items():
        if name == "hashes" or not isinstance(rel, str):
            continue
        path = base / rel
        if not path.is_file():
            raise CrodevError("ASSET", 1, f"asset {name!r} missing: {rel}", file=str(path),
                              hint="restore the file or fix [assets]." + name)
        if name not in hashes:
            raise CrodevError("ASSET", 3, f"no hash recorded for asset {name!r}",
                              file="[assets].hashes",
                              hint="add a sha256:<hex> entry for " + name)
        actual = sha256_file(path)
        if actual != hashes[name]:
            raise CrodevError("ASSET", 2, f"asset {name!r} hash mismatch (expected {hashes[name]}, got {actual})",
                              file=str(path),
                              hint="the file changed since the config was frozen; refresh hashes with 'crodev upgrade-model-config'")


