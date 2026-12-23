"""scripts/ci/sign_update.py: the release's manifest, built and signed right.

The client only offers a release whose morpheus-update.json parses and
whose signature verifies against the key this build ships, so the
signer's output is checked with those exact production functions. Its
keygen output is checked against the format load_keys reads, its
signature against the reference signer in fake_github.py, and its asset
names against what release.yml uploads.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_github import keygen as ref_keygen  # noqa: E402
from fake_github import sign as ref_sign  # noqa: E402
from morpheus import update  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "sign_update.py"


def load_signer():
    spec = importlib.util.spec_from_file_location("sign_update", SCRIPT)
    assert spec and spec.loader, f"cannot load {SCRIPT}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


signer = load_signer()


def write_dist(tmp_path: Path, *names: str) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names):
        (dist / name).write_bytes(f"installer bytes {i}\n".encode())
    return dist


def make_keys(tmp_path: Path) -> tuple[Path, Path]:
    priv = tmp_path / "signing.b64"
    pub = tmp_path / "update_keys.json"
    signer.keygen(priv, pub)
    return priv, pub


# --------------------------------------------------------------- keygen


def test_keygen_writes_a_pair_the_client_can_read(tmp_path: Path):
    priv_p, pub_p = tmp_path / "k.b64", tmp_path / "keys.json"
    priv, pub = signer.keygen(priv_p, pub_p)
    assert len(priv) == 32 and len(pub) == 32 and priv != pub
    assert base64.b64decode(priv_p.read_bytes()) == priv
    assert update.load_keys(pub_p) == [pub]
    data = json.loads(pub_p.read_text(encoding="utf-8"))
    assert data["schema"] == 1 and data["keys"][0]["id"]


def test_keygen_refuses_to_overwrite_a_private_key(tmp_path: Path):
    priv_p, pub_p = tmp_path / "k.b64", tmp_path / "keys.json"
    signer.keygen(priv_p, pub_p)
    with pytest.raises(SystemExit):
        signer.keygen(priv_p, pub_p)


def test_keygen_refuses_a_key_file_that_already_holds_keys(tmp_path: Path):
    _, pub_p = make_keys(tmp_path)
    with pytest.raises(SystemExit):
        signer.keygen(tmp_path / "other.b64", pub_p)


def test_keygen_refuses_a_file_that_is_not_an_update_key_file(tmp_path: Path):
    junk = tmp_path / "junk.json"
    junk.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit):
        signer.keygen(tmp_path / "x.b64", junk)


# ----------------------------------------------------------------- sign


def test_sign_writes_a_manifest_the_production_parser_accepts(tmp_path: Path):
    dist = write_dist(tmp_path, "Morpheus-windows-x64.msi", "Morpheus-macOS.dmg")
    priv, keys_p = make_keys(tmp_path)
    assert signer.sign(dist, "0.1.0", priv, None, keys_p) == 0
    raw = (dist / update.MANIFEST_NAME).read_bytes()
    sig = (dist / update.SIGNATURE_NAME).read_bytes()
    m = update.parse_manifest(raw)
    assert (m.version, m.tag) == ("0.1.0", "v0.1.0")
    assert m.notes_url == f"https://github.com/{update.FEED_REPO}/releases/tag/v0.1.0"
    # only the installers that exist are offered, under their upload names
    assert set(m.assets) == {"macos-arm64", "windows-x64"}
    assert m.assets["windows-x64"].name == "Morpheus-windows-x64.msi"
    # the per-platform optional fields are present even with no team/publisher
    assert m.assets["macos-arm64"].team_id is None
    assert m.assets["windows-x64"].publisher is None
    update.verify_signature(raw, sig, update.load_keys(keys_p))


def test_the_manifest_hash_and_size_are_the_asset(tmp_path: Path):
    import hashlib

    dist = write_dist(tmp_path, "Morpheus-linux-x86_64.AppImage")
    priv, keys_p = make_keys(tmp_path)
    signer.sign(dist, "0.1.0", priv, None, keys_p)
    m = update.parse_manifest((dist / update.MANIFEST_NAME).read_bytes())
    asset = m.assets["linux-x86_64"]
    data = (dist / asset.name).read_bytes()
    assert asset.sha256 == hashlib.sha256(data).hexdigest()
    assert asset.size == len(data)


def test_sign_matches_the_reference_signer(tmp_path: Path):
    """Ed25519 is deterministic: the same bytes as fake_github.sign."""
    dist = write_dist(tmp_path, "Morpheus-windows-x64.msi")
    priv, keys_p = make_keys(tmp_path)
    signer.sign(dist, "0.1.0", priv, None, keys_p)
    raw = (dist / update.MANIFEST_NAME).read_bytes()
    sig = (dist / update.SIGNATURE_NAME).read_bytes()
    priv_raw = base64.b64decode(priv.read_bytes().strip())
    assert sig.strip() == ref_sign(priv_raw, raw).strip()


def test_sign_refuses_a_key_the_shipped_file_does_not_hold(tmp_path: Path):
    dist = write_dist(tmp_path, "Morpheus-windows-x64.msi")
    _, keys_p = make_keys(tmp_path)  # the shipped key is A...
    other = tmp_path / "other.b64"
    other.write_bytes(base64.b64encode(ref_keygen()[0]))  # ...signing with B
    with pytest.raises(SystemExit):
        signer.sign(dist, "0.1.0", other, None, keys_p)


def test_sign_refuses_when_the_shipped_file_holds_no_keys(tmp_path: Path):
    dist = write_dist(tmp_path, "Morpheus-windows-x64.msi")
    priv = tmp_path / "signing.b64"
    priv.write_bytes(base64.b64encode(ref_keygen()[0]))
    empty = tmp_path / "update_keys.json"
    empty.write_text(json.dumps({"schema": 1, "keys": []}), encoding="utf-8")
    with pytest.raises(SystemExit):
        signer.sign(dist, "0.1.0", priv, None, empty)


def test_sign_needs_an_installer(tmp_path: Path):
    dist = write_dist(tmp_path)  # empty folder
    priv, keys_p = make_keys(tmp_path)
    with pytest.raises(SystemExit):
        signer.sign(dist, "0.1.0", priv, None, keys_p)


def test_sign_rejects_a_version_that_is_not_semver(tmp_path: Path):
    dist = write_dist(tmp_path, "Morpheus-windows-x64.msi")
    priv, keys_p = make_keys(tmp_path)
    with pytest.raises(SystemExit):
        signer.sign(dist, "banana", priv, None, keys_p)


def test_sign_rejects_a_team_id_the_parser_refuses(tmp_path: Path):
    dist = write_dist(tmp_path, "Morpheus-macOS.dmg")
    priv, keys_p = make_keys(tmp_path)
    with pytest.raises(SystemExit):
        signer.sign(dist, "0.1.0", priv, "not-a-team", keys_p)


def test_a_tampered_manifest_fails_the_verifier(tmp_path: Path):
    dist = write_dist(tmp_path, "Morpheus-windows-x64.msi")
    priv, keys_p = make_keys(tmp_path)
    signer.sign(dist, "0.1.0", priv, None, keys_p)
    raw = bytearray((dist / update.MANIFEST_NAME).read_bytes())
    raw[-3] ^= 0x01  # flip a byte of the signed JSON
    sig = (dist / update.SIGNATURE_NAME).read_bytes()
    with pytest.raises(update.UpdateError, match="not signed"):
        update.verify_signature(bytes(raw), sig, update.load_keys(keys_p))


# ------------------------------------------------- release.yml agreement


def test_the_asset_names_are_what_the_release_uploads():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for name in signer.NAMES.values():
        assert name in workflow, f"{name} is not uploaded by release.yml"
