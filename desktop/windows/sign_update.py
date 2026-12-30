"""Initialize a private update key or sign final Windows installer bytes on the publisher Mac."""

import argparse
import base64
import hashlib
import json
import os
import re
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY = Path.home() / "Library/Application Support/Outpace Publisher/windows-update.key"
PIN = Path(__file__).with_name("update.pub")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", type=Path, default=KEY)
    parser.add_argument("--pin", type=Path, default=PIN)
    parser.add_argument("--initialize", action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--installer", type=Path)
    a = parser.parse_args()
    if a.initialize:
        if a.pin.exists() or a.key.exists():
            parser.error("Keep the existing signing key and published pin.")
        a.key.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        key = Ed25519PrivateKey.generate()
        with os.fdopen(os.open(a.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(key.private_bytes_raw())
        a.pin.write_text(key.public_key().public_bytes_raw().hex() + "\n")
        return
    if a.key.is_symlink() or a.key.stat().st_mode & 0o077:
        parser.error("Use an owner-only signing key.")
    key = Ed25519PrivateKey.from_private_bytes(a.key.read_bytes())
    if key.public_key().public_bytes_raw().hex() != a.pin.read_text().strip():
        parser.error("Signing key does not match the installed updater.")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-preview\.\d+)?", a.version or ""):
        parser.error("Specify the packaged version.")
    f = a.installer
    if not f or f.name != "Outpace-Setup-x64.exe":
        parser.error("Provide the final installer.")
    with f.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    payload = json.dumps(
        {
            "product": "outpace-windows-x64-v1",
            "version": a.version,
            "size": f.stat().st_size,
            "sha256": digest,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    envelope = {
        "payload": payload.decode(),
        "signature": base64.b64encode(key.sign(payload)).decode(),
    }
    f.with_suffix(".sha256").write_text(f"{digest}  {f.name}\n")
    f.with_suffix(".update.json").write_text(json.dumps(envelope) + "\n")


if __name__ == "__main__":
    main()
