"""Public teaching projects. Only the native client may open a local copy."""

import hashlib
import io
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import Field, ValidationError, model_validator

from .api import outputs
from .packages import publish_files, save
from .project_sources import configure
from .validation import Strict

ROOT = Path(__file__).resolve().parents[1]
INDEX = "examples/gallery/catalog.json"
BASE = "https://raw.githubusercontent.com/lrspeiser/outpace/main/"
MAX_INDEX = 256 * 1024
MAX_ZIP = 32 * 1024 * 1024
MAX_FILES = 128 * 1024 * 1024


class Example(Strict):
    id: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,47}$")
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=320)
    tags: list[str] = Field(min_length=1, max_length=24)
    lessons: list[str] = Field(min_length=1, max_length=6)
    prompt: str = Field(min_length=1, max_length=500)
    archive: str = Field(
        max_length=256, pattern=r"^(examples|website/assets)/([a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.zip$"
    )
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    size: int = Field(ge=1, le=MAX_ZIP)

    @model_validator(mode="after")
    def plain(self):
        for text in [self.title, self.description, self.prompt, *self.tags, *self.lessons]:
            if not text.strip() or len(text) > 500 or not text.isprintable():
                raise ValueError("Use short, plain text for example lessons.")
        return self


class Catalog(Strict):
    version: Literal[1]
    projects: list[Example] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique(self):
        if len({item.id for item in self.projects}) != len(self.projects):
            raise ValueError("Duplicate example project.")
        return self


def fetch(path, maximum):
    # No account, prompt, local project details, redirects or repository tokens.
    with httpx.stream(
        "GET",
        BASE + path,
        timeout=10,
        follow_redirects=False,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(data) + len(chunk) > maximum:
                raise ValueError("Example download exceeds its size limit.")
            data.extend(chunk)
    return bytes(data)


def cache():
    folder = outputs() / "desktop" / "example-cache"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def remember(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
    os.replace(temp.name, path)


def load_index(refresh):
    cached = cache() / "catalog.json"
    if refresh:
        try:
            data = fetch(INDEX, MAX_INDEX)
            catalog = Catalog.model_validate_json(data)
            remember(cached, data)
            return catalog, "GitHub"
        except (httpx.HTTPError, ValueError, OSError):
            pass
    for path, source in ((cached, "Saved catalog"), (ROOT / INDEX, "Bundled catalog")):
        try:
            if path.stat().st_size <= MAX_INDEX:
                return Catalog.model_validate_json(path.read_bytes()), source
        except (OSError, ValidationError):
            continue
    raise ValueError("Examples are unavailable. Reconnect and refresh the catalog.")


def verified(item, data):
    return len(data) == item.size and hashlib.sha256(data).hexdigest() == item.sha256


def archive(item):
    path = cache() / (item.sha256 + ".zip")
    if path.is_file() and path.stat().st_size == item.size:
        data = path.read_bytes()
        if verified(item, data):
            return data, "Saved copy"
    try:
        data = fetch(item.archive, item.size)
    except (httpx.HTTPError, OSError) as exc:
        # Only use an exact matching package from this release when offline.
        bundled = ROOT / item.archive
        if not bundled.is_file() or bundled.stat().st_size != item.size:
            raise ValueError("Reconnect to download this example.") from exc
        data = bundled.read_bytes()
        source = "Bundled copy"
    else:
        source = "GitHub"
    if not verified(item, data):
        raise ValueError("This example changed. Refresh the catalog before opening it.")
    remember(path, data)
    return data, source


def extract(data, folder):
    """Expand data files into a fresh private directory, never into the working project."""
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        entries = package.infolist()
        if len(entries) > 512 or sum(f.file_size for f in entries) > MAX_FILES:
            raise ValueError("Example archive is too large.")
        seen = set()
        for entry in entries:
            name = entry.filename.rstrip("/")
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if (
                mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                or len(name) > 256
                or entry.flag_bits & 1
                or name.lower() in seen
                or entry.filename != entry.orig_filename
                or not all(
                    re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_. -]*", part) for part in name.split("/")
                )
            ):
                raise ValueError("Unexpected path or type in example archive.")
            seen.add(name.lower())
            if entry.is_dir():
                continue
            target = folder / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Never restore executable bits or open scripts and nested archives.
            with target.open("xb") as out:
                out.write(package.read(entry))
            target.chmod(0o600)
    first = list(folder.iterdir())
    root = first[0] if len(first) == 1 and first[0].is_dir() else folder
    scene = next((root / f for f in ("assembly.glb", "robot.glb") if (root / f).is_file()), None)
    if not scene or not (root / "assembly.step").is_file():
        raise ValueError("Example needs an assembly STEP and a GLB preview.")
    return root, scene


def open_example(item, project):
    data, source = archive(item)
    parent = outputs().parent / "Outpace Examples"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if parent.is_symlink():
        raise ValueError("Choose a regular example storage directory.")
    folder = Path(tempfile.mkdtemp(dir=parent, prefix=item.id + "-"))
    try:
        root, scene = extract(data, folder)
        result = {"folder": str(root), "scene": str(scene), "source": source}
        if project:
            key = "example-" + uuid4().hex[:16]
            runs = outputs() / "v2"
            runs.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Never install downloaded history, manifests, commands or project identities.
            with tempfile.TemporaryDirectory(dir=runs) as temp:
                work = Path(temp)
                for file in (scene, root / "assembly.step"):
                    (work / file.name).write_bytes(file.read_bytes())
                save(work, "provenance.json", {"title": item.title})
                save(
                    work,
                    "source.json",
                    {"kind": "example", "example": item.id, "archive_sha256": item.sha256},
                )
                record = publish_files(work, {"project": key, "status": "example"})
            configure(
                {
                    "scope": {"project": key, "branch": "main"},
                    "operation": "connect",
                    "provider": "Local folder",
                },
                str(root),
            )
            result.update(project=key, run=record["run"])
        return result
    except Exception:
        shutil.rmtree(folder)
        raise


def gallery(request):
    operation = request.get("operation")
    catalog, source = load_index(operation == "list")
    if operation == "list":
        return {"projects": catalog.model_dump()["projects"], "source": source}
    if operation in ("download", "open"):
        for item in catalog.projects:
            if item.id == request.get("id") and item.sha256 == request.get("sha256"):
                return open_example(item, operation == "open")
    raise ValueError("Refresh the examples and choose a current project.")
