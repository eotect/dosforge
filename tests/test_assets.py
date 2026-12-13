"""Tests for asset existence + sha256 verification (contract §11, §9.3).

Runs on every build: assets must exist and hashes must match. The hash
map lives under [assets].hashes keyed by the same names as the asset
paths, values formatted "sha256:<hex>".
"""
from __future__ import annotations

import hashlib

from dosforge.assets import sha256_file, verify_assets
from dosforge.errors import CrodevError


class TestSha256File:
    def test_known_digest(self, tmp_path):
        p = tmp_path / "f.bin"
        p.write_bytes(b"hello")
        assert sha256_file(p) == "sha256:" + hashlib.sha256(b"hello").hexdigest()


class TestVerifyAssets:
    pass
