"""The Windows publisher can run on a Mac without any AWS SDK on the client."""

import base64
import hashlib
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from desktop.windows import kms_update as kms
from desktop.windows import sign_update as publisher
from mccad import windows_release as updater

ARN = "arn:aws:kms:us-west-2:111111111111:key/12345678-1234-1234-1234-123456789012"


@pytest.fixture
def service(monkeypatch):
    key = Ed25519PrivateKey.generate()
    public = key.public_key()
    info = {
        "KeyId": ARN,
        "KeySpec": "ECC_NIST_EDWARDS25519",
        "KeyUsage": "SIGN_VERIFY",
        "SigningAlgorithms": ["ED25519_SHA_512"],
        "PublicKey": base64.b64encode(
            public.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        ).decode(),
    }
    calls = []
    override = {}

    def run(cmd, **kwargs):
        def arg(name):
            return cmd[cmd.index(name) + 1]

        assert kwargs["check"] and cmd[0] == "aws"
        assert arg("--profile") == "isolated" and arg("--region") == "us-west-2"
        assert arg("--cli-binary-format") == "base64"
        calls.append(arg("kms"))
        if arg("kms") == "get-public-key":
            assert arg("--key-id") == "alias/outpace/windows-update"
            result = info
        else:
            assert arg("kms") == "sign" and arg("--key-id") == ARN
            assert arg("--message-type") == "RAW"
            assert arg("--signing-algorithm") == "ED25519_SHA_512"
            msg = base64.b64decode(arg("--message"), validate=True)
            result = {
                "KeyId": ARN,
                "SigningAlgorithm": "ED25519_SHA_512",
                "Signature": base64.b64encode(key.sign(msg)).decode(),
            } | override
        return SimpleNamespace(stdout=json.dumps(result).encode())

    monkeypatch.setattr(kms.subprocess, "run", run)
    return SimpleNamespace(pin=public.public_bytes_raw(), info=info, override=override, calls=calls)


def test_windows_can_verify_kms_manifest(tmp_path, monkeypatch, service, capsys):
    path = tmp_path / updater.ASSET
    path.write_bytes(b"test installer")
    pin = tmp_path / "update.pub"
    args = ["sign_update.py", "--kms-profile", "isolated"]
    monkeypatch.setattr(sys, "argv", args + ["--show-kms-pin"])
    publisher.main()
    assert capsys.readouterr().out.strip() == service.pin.hex()
    assert service.calls == ["get-public-key"]
    pin.write_text(service.pin.hex())
    monkeypatch.setattr(updater, "PIN", pin)
    monkeypatch.setattr(
        sys, "argv", args + ["--pin", str(pin), "--installer", str(path), "--version", "1.0.1"]
    )
    publisher.main()
    assert service.calls == ["get-public-key", "get-public-key", "sign"]
    data = updater.verified(json.loads((tmp_path / updater.MANIFEST).read_bytes()), "1.0.0")
    assert data["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert data["size"] == path.stat().st_size and data["version"] == "1.0.1"


@pytest.mark.parametrize(
    "bad",
    [
        {"KeySpec": "RSA_3072"},
        {"KeyUsage": "ENCRYPT_DECRYPT"},
        {"SigningAlgorithms": []},
        {"KeyId": "alias/outpace/windows-update"},
        {"KeyId": ARN.replace("west", "east")},
    ],
)
def test_wrong_kms_key_metadata(service, bad):
    service.info.update(bad)
    with pytest.raises(ValueError):
        kms.sign("isolated", service.pin, b"release")
    assert service.calls == ["get-public-key"]


def test_pin_checked_before_signing(service):
    with pytest.raises(ValueError, match="installed update key"):
        kms.sign("isolated", bytes(32), b"release")
    assert service.calls == ["get-public-key"]


@pytest.mark.parametrize(
    "bad",
    [
        {"KeyId": ARN[:-1] + "3"},
        {"SigningAlgorithm": "ED25519_PH_SHA_512"},
        {"Signature": base64.b64encode(bytes(64)).decode()},
    ],
)
def test_reject_unexpected_signing_response(service, bad):
    service.override.update(bad)
    with pytest.raises(ValueError):
        kms.sign("isolated", service.pin, b"release")


def test_kms_failure_never_uses_local_key(monkeypatch, tmp_path):
    key = Ed25519PrivateKey.generate()
    local = tmp_path / "Library/Application Support/Outpace Publisher/windows-update.key"
    local.parent.mkdir(parents=True)
    local.write_bytes(key.private_bytes_raw())
    local.chmod(0o600)
    pin = tmp_path / "pin"
    pin.write_text(key.public_key().public_bytes_raw().hex())
    monkeypatch.setenv("HOME", str(tmp_path))
    installer = tmp_path / updater.ASSET
    installer.write_bytes(b"fake")

    def expired(*args):
        raise subprocess.CalledProcessError(1, "aws")

    monkeypatch.setattr(kms, "request", expired)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sign_update.py",
            "--kms-profile",
            "isolated",
            "--pin",
            str(pin),
            "--installer",
            str(installer),
            "--version",
            "1.0.1",
        ],
    )
    with pytest.raises(subprocess.CalledProcessError):
        publisher.main()
    assert not (tmp_path / updater.MANIFEST).exists()
    assert not installer.with_suffix(".sha256").exists()


def test_release_requires_explicit_kms_profile(monkeypatch, tmp_path):
    local = tmp_path / "test.key"
    pin = tmp_path / "test.pub"
    for args in ([], ["--key", str(local)], ["--key", str(local), "--initialize"]):
        monkeypatch.setattr(sys, "argv", ["sign_update.py", *args])
        with pytest.raises(SystemExit) as error:
            publisher.main()
        assert error.value.code == 2
    assert not local.exists()
    monkeypatch.setattr(
        sys, "argv", ["sign_update.py", "--key", str(local), "--pin", str(pin), "--initialize"]
    )
    publisher.main()
    assert pin.read_bytes() != publisher.PIN.read_bytes()
    assert len(bytes.fromhex(pin.read_text())) == 32
