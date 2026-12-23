"""Build and sign the update manifest a release must carry.

update.pick_release only offers a release that ships morpheus-update.json
and its Ed25519 signature, and update.verify_signature only accepts a
signature made by a key in this build's update_keys.json. This script is
the production half of that loop (tests/fake_github.py is the test
half): keygen the keypair once, then sign each release's manifest from
the built installers.

    .venv\\Scripts\\python scripts\\ci\\sign_update.py keygen --private KEY.b64 --public src/morpheus/update_keys.json
    .venv\\Scripts\\python scripts\\ci\\sign_update.py sign --dist dist --version 0.1.0 --private KEY.b64

keygen refuses to overwrite an existing private key or a key file that
already holds keys (rotation is a manual edit). The private key is the
update identity: move it to a password manager and keep an offline
copy; it never goes in the repo, a log or a chat. sign writes
morpheus-update.json and its .sig into --dist, checks both with the
production parser and verifier before returning, and refuses to sign
with a key that update_keys.json does not ship, so a client can always
verify what this build offers.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from morpheus import update

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KEYS = ROOT / "src" / "morpheus" / "update_keys.json"

# The names release.yml uploads (and fake_github serves): the manifest
# must name the files exactly as the release carries them.
NAMES = {
    "macos-arm64": "Morpheus-macOS.dmg",
    "windows-x64": "Morpheus-windows-x64.msi",
    "linux-x86_64": "Morpheus-linux-x86_64.AppImage",
}


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(2)


def _key_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def keygen(private_path: Path, public_path: Path) -> tuple[bytes, bytes]:
    """A fresh Ed25519 keypair: raw private (base64 file) + update_keys.json."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if private_path.exists():
        die(f"{private_path} already exists; refusing to overwrite a signing key")
    if public_path.exists():
        try:
            shipped = json.loads(public_path.read_text(encoding="utf-8"))
            entries = shipped.get("keys") if isinstance(shipped, dict) else None
        except ValueError:
            entries = None
        if not isinstance(entries, list):
            die(f"{public_path} is not an update_keys.json file; refusing to overwrite it")
        if entries:
            die(f"{public_path} already holds {len(entries)} key(s); rotation is a manual edit")
    k = Ed25519PrivateKey.generate()
    raw = serialization.Encoding.Raw
    priv = k.private_bytes(raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    pub = k.public_key().public_bytes(raw, serialization.PublicFormat.Raw)
    private_path.write_bytes(base64.b64encode(priv))
    public_path.write_text(
        json.dumps({"schema": 1, "keys": [{"id": _key_id(), "ed25519": base64.b64encode(pub).decode()}]}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return priv, pub


def _load_private(path: Path) -> bytes:
    if not path.is_file():
        die(f"no signing key at {path}")
    try:
        raw = base64.b64decode(path.read_bytes().strip(), validate=True)
    except (ValueError, OSError):
        die(f"{path} is not a base64 key file")
    if len(raw) != 32:
        die(f"{path} does not hold a 32-byte Ed25519 key")
    return raw


def build_manifest(dist: Path, version: str, team_id: str | None) -> bytes:
    """The manifest bytes for whatever known installers dist/ holds (one at least)."""
    files = {plat: dist / name for plat, name in NAMES.items() if (dist / name).is_file()}
    if not files:
        die(f"{dist} holds none of: {', '.join(NAMES.values())}")
    assets: dict[str, dict] = {}
    for plat, path in files.items():
        data = path.read_bytes()
        a: dict = {"name": NAMES[plat], "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        if plat == "macos-arm64":
            a["team_id"] = team_id
        if plat == "windows-x64":
            a["publisher"] = None
        assets[plat] = a
    manifest = {
        "schema": 1,
        "version": version,
        "tag": f"v{version}",
        "published": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notes_url": f"https://github.com/{update.FEED_REPO}/releases/tag/v{version}",
        "assets": assets,
    }
    raw = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    try:
        update.parse_manifest(raw)  # the production parser must accept it before we sign it
    except update.UpdateError as exc:
        die(str(exc))
    return raw


def sign(dist: Path, version: str, private_path: Path, team_id: str | None, keys_file: Path) -> int:
    try:
        update.parse_version(version)
    except Exception:
        die(f"version {version!r} is not MAJOR.MINOR.PATCH")
    priv = _load_private(private_path)

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.from_private_bytes(priv)
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    if not keys_file.is_file():
        die(f"{keys_file} is missing: clients could not verify this update")
    try:
        shipped = update.load_keys(keys_file)
    except update.UpdateError as exc:
        die(str(exc))
    if not shipped:
        die(f"{keys_file} holds no keys: clients would refuse this update")
    if pub not in shipped:
        die(f"the signing key is not in {keys_file}: clients would refuse this update")

    raw = build_manifest(dist, version, team_id)
    sig = base64.b64encode(key.sign(raw)) + b"\n"
    update.verify_signature(raw, sig, [pub])  # the production verifier, before anything is written
    (dist / update.MANIFEST_NAME).write_bytes(raw)
    (dist / update.SIGNATURE_NAME).write_bytes(sig)

    parsed = update.parse_manifest(raw)
    print(f"wrote {dist / update.MANIFEST_NAME} and its .sig, signed with the key in {keys_file}")
    for plat, asset in sorted(parsed.assets.items()):
        print(f"  {plat}: {asset.name} ({asset.size} bytes, sha256 {asset.sha256[:12]}...)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sign_update", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen", help="make a new Ed25519 update keypair")
    k.add_argument(
        "--private", required=True, type=Path, help="where the secret key is written (keep it out of the repo)"
    )
    k.add_argument("--public", type=Path, default=DEFAULT_KEYS, help="update_keys.json to write the public key into")
    s = sub.add_parser("sign", help="build and sign the update manifest for an installer folder")
    s.add_argument("--dist", required=True, type=Path, help="folder holding the release installers")
    s.add_argument("--version", required=True, help="the release version, without the v")
    s.add_argument("--private", required=True, type=Path, help="the private key file from keygen")
    s.add_argument("--team-id", default=None, help="Apple Developer Team ID for the macOS asset, when signed")
    s.add_argument("--keys", type=Path, default=DEFAULT_KEYS, help="the shipped update_keys.json to check against")
    a = p.parse_args(argv)
    if a.cmd == "keygen":
        priv, pub = keygen(a.private, a.public)
        print(f"private key: {a.private}  (secret - move it to a password manager now)")
        print(f"public key:  {a.public}  (ships in every build)")
        print(f"public b64:  {base64.b64encode(pub).decode()}")
        return 0
    return sign(a.dist, a.version, a.private, a.team_id, a.keys)


if __name__ == "__main__":
    sys.exit(main())
