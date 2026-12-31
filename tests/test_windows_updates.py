"""Exercise the actual update verifier with an ephemeral signing key and local transport."""

import base64
import hashlib
import json
from contextlib import contextmanager

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mccad import windows_release as u


@pytest.fixture
def feed(tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    pin = tmp_path / "pin"
    pin.write_text(key.public_key().public_bytes_raw().hex())
    current = tmp_path / "installed"
    current.write_text("0.19.116-preview.6")
    monkeypatch.setattr(u, "VERSION", current)
    monkeypatch.setattr(u, "PIN", pin)
    monkeypatch.setattr(u, "folder", lambda: tmp_path)
    body = b"Outpace fixture"
    tag = "windows-v0.19.116-preview.8"
    base = f"https://github.com/{u.REPO}/releases/download/{tag}/"
    release = {
        "tag_name": tag,
        "prerelease": True,
        "assets": [{"browser_download_url": base + name} for name in [u.ASSET, u.MANIFEST]],
    }
    msg = {
        "version": tag.removeprefix("windows-v"),
        "product": "outpace-windows-x64-v1",
        "size": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }

    def sign(**changes):
        payload = json.dumps(msg | changes)
        return {
            "payload": payload,
            "signature": base64.b64encode(key.sign(payload.encode())).decode(),
        }

    resources = {base + u.ASSET: body, base + u.MANIFEST: json.dumps(sign()).encode()}

    def serve(request):
        url = str(request.url)
        if url == f"https://api.github.com/repos/{u.REPO}/releases?per_page=100":
            return httpx.Response(200, json=[release])
        return httpx.Response(200, content=resources[url])

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        yield client, sign, resources, base


def test_default_stages_signed_update_once_and_cancel_persists(feed):
    client, *_ = feed
    state = u.check("poll", client)
    assert state["automatic"] and state["pending"] == state["latest"]
    assert u.installer(state).exists()
    assert u.check("cancel", client)["automatic"] is False
    (u.folder() / "checked.json").unlink()
    assert not u.check("poll", client).get("pending")
    assert not u.installer(state).exists()


def test_damaged_settings_do_not_enable_automatic_installation(feed):
    client, *_ = feed
    (u.folder() / "preferences.json").write_text("{")
    assert not u.check("poll", client).get("pending")


def test_automatic_check_explicit_download_and_cancel(feed):
    client, *_ = feed
    u.check("notify", client)
    state = u.check("poll", client)
    assert state["latest"].endswith(".8") and not state.get("pending")
    assert u.check("download", client)["pending"] == state["latest"]
    assert u.installer(state).exists()
    assert not u.check("cancel", client).get("pending") and not u.installer(state).exists()
    assert not u.check("off", client)["checks"]
    assert u.check("poll", client)["automatic"] is False


@pytest.mark.parametrize(
    "changes",
    [
        {"version": "0.19.116-preview.5"},
        {"version": "0.19.116-preview.6"},
        {"version": "0.19.116-preview.9"},
        {"product": "other"},
        {"size": u.MAX_SIZE + 1},
        {"size": 4},
        {"sha256": "0" * 64},
    ],
)
def test_reject_wrong_release(feed, changes):
    client, sign, resources, base = feed
    resources[base + u.MANIFEST] = json.dumps(sign(**changes)).encode()
    with pytest.raises(ValueError):
        u.check("automatic", client)
    assert not u.read("pending.json")


def test_wrong_key_and_tampered_download(feed):
    client, sign, resources, base = feed
    manifest = sign()
    resources[base + u.MANIFEST] = json.dumps(
        manifest | {"payload": manifest["payload"] + " "}
    ).encode()
    with pytest.raises(ValueError, match="signature"):
        u.check("automatic", client)
    resources[base + u.MANIFEST] = json.dumps(manifest).encode()
    resources[base + u.ASSET] = b"X" + resources[base + u.ASSET][1:]
    with pytest.raises(ValueError, match="signature"):
        u.check("automatic", client)
    assert not u.read("pending.json")


def test_recheck_at_exit_and_downgrade_protection(feed, monkeypatch):
    client, *_ = feed
    state = u.check("automatic", client)
    assert state["automatic"] and state["pending"] == state["latest"]
    path = u.installer(state)
    original = path.read_bytes()

    @contextmanager
    def hold(file):
        with file.open("rb") as f:
            yield f

    monkeypatch.setattr(u, "hold", hold)
    installed = [state["installed"]]
    monkeypatch.setattr(u, "installed_version", lambda: installed[-1])

    def install(args, **kw):
        assert args == [str(path), "/S"] and kw["check"]
        installed.append(state["latest"])

    monkeypatch.setattr(u.subprocess, "run", install)
    path.write_bytes(b"?" + original[1:])
    with pytest.raises(ValueError, match="changed"):
        u.apply()
    path.write_bytes(original)
    installed.append("1.0.0")
    assert u.apply() is None
    assert path.exists() and installed.pop() == "1.0.0"
    assert u.apply() == state["latest"]
    assert installed[-1] == state["latest"] and not path.exists() and not u.read("pending.json")


def test_stable_channel_skips_previews(feed):
    client, *_ = feed
    u.VERSION.write_text("0.19.115")
    assert u.discover(client, "0.19.115") is None
