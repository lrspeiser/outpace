"""Windows preview update discovery. Only offer a manual, checksum-verifiable download."""

import re
from pathlib import Path

import httpx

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


def check():
    response = httpx.get(f"https://api.github.com/repos/{REPO}/releases?per_page=100", timeout=12)
    response.raise_for_status()
    return latest(VERSION.read_text().strip(), response.json())
