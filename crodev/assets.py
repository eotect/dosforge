"""Asset existence and sha256 verification (contract §11, §9.3).

Checked on every build: asset files must exist, hashes must match, and
crodev.toml config_hash values must equal the sha256 of the
corresponding SDK config file (§4.3).
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from crodev.errors import CrodevError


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


def verify_config_hash(config_path: Path | str, expected: str) -> None:
    """Verify a config_hash value from crodev.toml against the actual SDK file (§4.3)."""
    config_path = Path(config_path)
    if not config_path.is_file():
        raise CrodevError("ASSET", 1, f"config file missing: {config_path}", file=str(config_path),
                          hint="the SDK layout changed; re-run 'crodev upgrade-model-config'")
    actual = sha256_file(config_path)
    if actual != expected:
        raise CrodevError("ASSET", 4, f"config_hash mismatch for {config_path.name} "
                                      f"(expected {expected}, got {actual})",
                          file=str(config_path),
                          hint="crodev.toml was frozen against a different SDK state; "
                               "run 'crodev upgrade-model-config' or 'crodev init'")
