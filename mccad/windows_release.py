"""Windows desktop updates. Only execute bytes pinned by the release signing key."""

import base64
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

REPO = "lrspeiser/outpace"
ASSET = "Outpace-Setup-x64.exe"
VERSION = Path(__file__).resolve().parents[1] / "windows-version.txt"


def order(version):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-preview\.(\d+))?", version)
    if not match:
        raise ValueError("Unrecognized Windows version")
    return tuple(int(n) if n else float("inf") for n in match.groups())


def latest(current, releases):
    version = current
    digest = None
    for entry in releases:
        tag = entry.get("tag_name", "")
        if entry.get("draft") or not tag.startswith("windows-v"):
            continue
        candidate = tag.removeprefix("windows-v")
        try:
            if order(candidate) <= order(version):
                continue
        except ValueError:
            continue
        url = f"https://github.com/{REPO}/releases/download/{tag}/{ASSET}"
        for asset in entry.get("assets", []):
            checksum = asset.get("digest") or ""
            if (
                asset.get("browser_download_url") == url
                and asset.get("name") == ASSET
                and re.fullmatch("sha256:[0-9a-f]{64}", checksum)
            ):
                version, digest = candidate, checksum[7:]
    return {"installed": current, "latest": version, "sha256": digest}


MANIFEST = "Outpace-Setup-x64.update.json"
PIN = VERSION.with_name("windows-update.pub")
MAX_SIZE = 2 * 1024**3


def folder():
    path = Path(os.environ["LOCALAPPDATA"]).resolve() / "Outpace" / "Updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def read(name):
    try:
        return json.loads((folder() / name).read_bytes())
    except (ValueError, OSError):
        return {}


def write(name, value):
    with tempfile.NamedTemporaryFile(dir=folder(), delete=False) as f:
        f.write(json.dumps(value).encode())
    os.replace(f.name, folder() / name)


@contextmanager
def exclusive():
    import fcntl

    with (folder() / "worker.lock").open("ab") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def verified(envelope, current):
    payload = envelope["payload"].encode()
    pin = Ed25519PublicKey.from_public_bytes(bytes.fromhex(PIN.read_text().strip()))
    try:
        pin.verify(base64.b64decode(envelope["signature"], validate=True), payload)
    except InvalidSignature as exc:
        raise ValueError("Invalid Outpace update signature.") from exc
    data = json.loads(payload)
    if (
        data["product"] != "outpace-windows-x64-v1"
        or order(data["version"]) <= order(current)
        or not 1 <= data["size"] <= MAX_SIZE
        or not re.fullmatch("[0-9a-f]{64}", data["sha256"])
    ):
        raise ValueError("Wrong product, old version or invalid installer details.")
    return data


def stream(client, url, limit):
    with client.stream("GET", url) as response:
        response.raise_for_status()
        if urlparse(str(response.url)).scheme != "https":
            raise ValueError("Update requires HTTPS.")
        for chunk in response.iter_bytes(256 * 1024):
            limit -= len(chunk)
            if limit < 0:
                raise ValueError("Update exceeded its expected size.")
            yield chunk


def discover(client, current):
    api = f"https://api.github.com/repos/{REPO}/releases?per_page=100"
    releases = json.loads(b"".join(stream(client, api, 10_000_000)))
    eligible = []
    for item in releases:
        tag = item.get("tag_name", "")
        if not tag.startswith("windows-v") or item.get("draft"):
            continue
        version = tag.removeprefix("windows-v")
        try:
            if order(version) <= order(current) or (
                "-preview." not in current and (item.get("prerelease") or "-preview." in version)
            ):
                continue
        except ValueError:
            continue
        base = f"https://github.com/{REPO}/releases/download/{tag}/"
        files = {a.get("browser_download_url") for a in item["assets"]}
        if base + ASSET in files and base + MANIFEST in files:
            eligible.append((order(version), version, base))
    if not eligible:
        return None
    _, version, base = max(eligible)
    envelope = json.loads(b"".join(stream(client, base + MANIFEST, 8192)))
    data = verified(envelope, current)
    if version != data["version"]:
        raise ValueError("The signed release does not match its tag.")
    return envelope


def installer(data):
    return folder() / ("Outpace-" + data["sha256"] + ".exe")


def cleanup(keep=None):
    # Antivirus can hold an installer briefly after successful setup. Never
    # let deferred cleanup turn a successful installation into a failure.
    for path in folder().glob("Outpace-*.exe"):
        if path == keep or not re.fullmatch("Outpace-[0-9a-f]{64}[.]exe", path.name):
            continue
        for delay in (0, 0.15, 0.5, 1):
            time.sleep(delay)
            try:
                path.unlink(missing_ok=True)
                break
            except PermissionError:
                continue
            except OSError:
                break


def stage(client, envelope, current):
    data = verified(envelope, current)
    url = f"https://github.com/{REPO}/releases/download/windows-v{data['version']}/{ASSET}"
    digest = hashlib.sha256()
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder(), delete=False) as f:
            temp = Path(f.name)
            for chunk in stream(client, url, data["size"]):
                digest.update(chunk)
                f.write(chunk)
            if f.tell() != data["size"] or digest.hexdigest() != data["sha256"]:
                raise ValueError("Downloaded installer does not match its signature.")
        os.replace(temp, installer(data))
        write("pending.json", envelope)
        cleanup(keep=installer(data))
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def state():
    current = VERSION.read_text().strip()
    prefs = read("preferences.json")
    result = {
        "installed": current,
        # Only default to installing when no preference was saved. A damaged
        # preference file must never override an explicit opt-out.
        "automatic": prefs.get("checks", True) is True
        and prefs.get("automatic", not (folder() / "preferences.json").exists()) is True,
        "checks": prefs.get("checks", True),
        "latest": current,
    }
    failure = read("failure.json")
    if failure.get("version") == current:
        result["error"] = (
            "Installation did not finish. Your previous version is still available. Check disk space and try again."
            if failure.get("action") == "apply"
            else "Couldn't check for updates. Check the connection and retry."
        )
    for name in ("available.json", "pending.json"):
        try:
            data = verified(read(name), current)
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            continue
        if name == "pending.json":
            if not installer(data).is_file():
                continue
            result["pending"] = data["version"]
        if order(data["version"]) >= order(result["latest"]):
            result.update(latest=data["version"], size=data["size"], sha256=data["sha256"])
    return result


def check(mode="check", client=None):
    if mode == "state":
        return state()
    with exclusive():
        current = VERSION.read_text().strip()
        status = state()
        if mode in ("automatic", "notify", "off", "cancel"):
            write("preferences.json", {"automatic": mode == "automatic", "checks": mode != "off"})
            if mode != "automatic":
                (folder() / "pending.json").unlink(missing_ok=True)
                cleanup()
                return state()
        if mode == "poll" and not status.get("pending"):
            (folder() / "pending.json").unlink(missing_ok=True)
            cleanup()
        if mode == "poll" and (
            not status["checks"] or time.time() - read("checked.json").get("time", 0) < 21600
        ):
            return status
        if mode not in ("automatic", "check", "poll", "download"):
            raise ValueError("Unknown update action")

        def fetch(http):
            envelope = discover(http, current)
            if envelope:
                data = verified(envelope, current)
                write("available.json", envelope)
                if (
                    mode in ("automatic", "download") or (mode == "poll" and status["automatic"])
                ) and status.get("pending") != data["version"]:
                    stage(http, envelope, current)
            else:
                (folder() / "available.json").unlink(missing_ok=True)
            write("checked.json", {"time": time.time()})
            (folder() / "failure.json").unlink(missing_ok=True)
            return state()

        if client is not None:
            return fetch(client)
        with httpx.Client(follow_redirects=True, timeout=30) as http:
            return fetch(http)


def installed_version():
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Outpace"
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY
    ) as h:
        return winreg.QueryValueEx(h, "DisplayVersion")[0]


def apply():
    with exclusive():
        pending = read("pending.json")
        if not pending:
            return
        current = VERSION.read_text().strip()
        if installed_version() != current:
            return
        data = verified(pending, current)
        file = installer(data)
        # Keep a Windows read-only sharing handle through process creation.
        with hold(file) as source:
            if (
                os.fstat(source.fileno()).st_size != data["size"]
                or hashlib.file_digest(source, "sha256").hexdigest() != data["sha256"]
            ):
                raise ValueError("The staged installer has changed.")
            subprocess.run([str(file), "/S"], cwd=folder(), check=True, timeout=600)
        if installed_version() != data["version"]:
            raise ValueError("The installer did not register the expected version.")
        (folder() / "pending.json").unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            cleanup()
        return data["version"]


@contextmanager
def hold(path):
    from contextlib import ExitStack

    from .windows_sources import hold as open_handle

    with ExitStack() as stack:
        fd = open_handle(stack, path)
        with os.fdopen(fd, "rb", closefd=False) as source:
            yield source


if __name__ == "__main__":
    try:
        if sys.argv[1] in ("apply", "restart"):
            version = apply()
            if version and sys.argv[1] == "restart":
                app = VERSION.parent.parent / ("App-" + version) / "Outpace.exe"
                subprocess.Popen([str(app)], cwd=app.parent)
        elif sys.argv[1] == "poll":
            check("poll")
    except BlockingIOError:
        pass
    except Exception:
        # Keep the current version usable even when the network or setup fails.
        write(
            "failure.json",
            {"time": time.time(), "action": sys.argv[1], "version": VERSION.read_text().strip()},
        )
        raise
