"""Sign Outpace update metadata with AWS KMS or a local key."""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

if __package__:
    from . import kms_update
else:
    import kms_update

PIN = Path(__file__).with_name("update.pub")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    signer = parser.add_mutually_exclusive_group(required=True)
    signer.add_argument("--key", type=Path, help="Key for isolated local tests")
    signer.add_argument("--kms-profile", help="AWS CLI profile for the Outpace signing key")
    parser.add_argument("--show-kms-pin", action="store_true", help="Print the public key only")
    parser.add_argument("--pin", type=Path, default=PIN)
    parser.add_argument("--initialize", action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--installer", type=Path)
    a = parser.parse_args()
    if a.kms_profile is not None and not a.kms_profile.strip():
        parser.error("An AWS profile name is required.")
    if a.show_kms_pin:
        if not a.kms_profile or a.initialize or a.version or a.installer:
            parser.error("Use --show-kms-pin with --kms-profile only.")
        _, public = kms_update.resolve(a.kms_profile)
        print(public.public_bytes_raw().hex())
        return
    if a.key and a.pin.resolve() == PIN.resolve():
        parser.error("Use --kms-profile for releases. Local tests need a separate --pin.")
    if a.initialize:
        if a.kms_profile:
            parser.error("Initialize KMS keys separately.")
        if a.pin.exists() or a.key.exists():
            parser.error("Keep the existing signing key and published pin.")
        a.key.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        key = Ed25519PrivateKey.generate()
        with os.fdopen(os.open(a.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(key.private_bytes_raw())
        a.pin.write_text(key.public_key().public_bytes_raw().hex() + "\n")
        return
    pin = bytes.fromhex(a.pin.read_text().strip())
    if not a.kms_profile:
        path = a.key
        if path.is_symlink() or path.stat().st_mode & 0o077:
            parser.error("Use an owner-only signing key.")
        key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
        if key.public_key().public_bytes_raw() != pin:
            parser.error("Signing key does not match the installed updater.")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-preview\.\d+)?", a.version or ""):
        parser.error("Specify the packaged version.")
    f = a.installer
    if not f or f.name != "Outpace-Setup-x64.exe":
        parser.error("Provide the final installer.")
    size = f.stat().st_size
    if not 1 <= size <= 2 * 1024**3:
        parser.error("Installer size is outside the Windows updater limits.")
    with f.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    payload = json.dumps(
        {
            "product": "outpace-windows-x64-v1",
            "version": a.version,
            "size": size,
            "sha256": digest,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    signature = kms_update.sign(a.kms_profile, pin, payload) if a.kms_profile else key.sign(payload)
    envelope = {
        "payload": payload.decode(),
        "signature": base64.b64encode(signature).decode(),
    }
    f.with_suffix(".sha256").write_text(f"{digest}  {f.name}\n")
    f.with_suffix(".update.json").write_text(json.dumps(envelope) + "\n")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit("AWS KMS failed. " + exc.stderr.decode(errors="replace").strip()) from exc
    except (ValueError, TypeError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc)) from exc
