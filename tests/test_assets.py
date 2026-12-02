"""Tests for asset existence + sha256 verification (contract §11, §9.3).

Runs on every build: assets must exist and hashes must match. The hash
map lives under [assets].hashes keyed by the same names as the asset
paths, values formatted "sha256:<hex>".
"""
from __future__ import annotations

import hashlib

import pytest

from crodev.assets import sha256_file, verify_assets
from crodev.errors import CrodevError


def write_asset(root, rel: str, content: bytes) -> str:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return "sha256:" + hashlib.sha256(content).hexdigest()


@pytest.fixture()
def kit(tmp_path):
    h1 = write_asset(tmp_path, "sdk/mock/lib/start.obj", b"\x00START-OBJ\x00")
    h2 = write_asset(tmp_path, "sdk/mock/lib/rt.lib", b"RUNTIME-LIB")
    assets = {
        "start_obj": "sdk/mock/lib/start.obj",
        "runtime_lib": "sdk/mock/lib/rt.lib",
        "hashes": {"start_obj": h1, "runtime_lib": h2},
    }
    return tmp_path, assets


class TestSha256File:
    def test_known_digest(self, tmp_path):
        p = tmp_path / "f.bin"
        p.write_bytes(b"hello")
        assert sha256_file(p) == "sha256:" + hashlib.sha256(b"hello").hexdigest()


class TestVerifyAssets:
    def test_all_present_and_matching(self, kit):
        root, assets = kit
        verify_assets(root, assets)  # no exception

    def test_missing_asset_raises(self, kit):
        root, assets = kit
        (root / "sdk/mock/lib/rt.lib").unlink()
        with pytest.raises(CrodevError) as ei:
            verify_assets(root, assets)
        assert ei.value.code == "CRODEV-ASSET-001"
        assert "rt.lib" in str(ei.value)

    def test_hash_mismatch_raises(self, kit):
        root, assets = kit
        (root / "sdk/mock/lib/start.obj").write_bytes(b"TAMPERED")
        with pytest.raises(CrodevError) as ei:
            verify_assets(root, assets)
        assert ei.value.code == "CRODEV-ASSET-002"
        assert "start_obj" in str(ei.value)

    def test_missing_hash_entry_raises(self, kit):
        root, assets = kit
        del assets["hashes"]["runtime_lib"]
        with pytest.raises(CrodevError) as ei:
            verify_assets(root, assets)
        assert ei.value.code == "CRODEV-ASSET-003"
        assert "runtime_lib" in str(ei.value)

    def test_config_hash_verification(self, kit):
        # §4.3: config_hash must match the sha256 of the corresponding
        # SDK config file, otherwise build fails.
        root, _ = kit
        cfg_file = root / "sdk" / "toolchains" / "mock" / "models" / "default.toml"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text("id = 'default'\n", encoding="utf-8")
        from crodev.assets import verify_config_hash
        good = "sha256:" + hashlib.sha256(cfg_file.read_bytes()).hexdigest()
        verify_config_hash(cfg_file, good)  # ok
        with pytest.raises(CrodevError) as ei:
            verify_config_hash(cfg_file, "sha256:" + "0" * 64)
        assert ei.value.code == "CRODEV-ASSET-004"
