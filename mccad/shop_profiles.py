"""Read an explicitly chosen workshop as bounded, declarative data. No installer or toolpaths."""

import hashlib
import json
from contextlib import closing
from typing import Literal
from urllib.parse import quote

from pydantic import Field, model_validator

from .validation import Strict
from .workshop import EquipmentSuggestion

LIMIT = 16384


class Entry(EquipmentSuggestion):
    handoff: Literal["step"] | None = None

    @model_validator(mode="after")
    def check(self):
        if self.handoff and self.process != "router":
            raise ValueError("STEP handoff requires a router.")
        if (
            (self.width is None) != (self.depth is None)
            or self.process == "print"
            and self.width is None
        ):
            raise ValueError("Include bed width and depth in mm for printers.")
        if any(
            ord(c) in range(0x202A, 0x202F) or ord(c) in range(0x2066, 0x206A) for c in self.name
        ):
            raise ValueError("Check the machine name.")
        return self


class Workshop(Strict):
    version: Literal[1]
    machines: list[Entry] = Field(min_length=1, max_length=16)


def parse_profile(raw, source="Local file", revision=None):
    if len(raw) > LIMIT:
        raise ValueError("Choose a workshop JSON file up to 16 KiB.")
    try:
        spec = Workshop.model_validate(json.loads(raw))
    except (ValueError, RecursionError):
        raise ValueError(
            "Use workshop version 1 with a name and process for each machine. Include width and depth in mm for printers. Scripts and extra fields are not allowed."
        ) from None
    machines = []
    for entry in spec.machines:
        value = entry.model_dump(exclude_none=True)
        digest = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:24]
        machines.append({"id": "shop-" + digest, **value})
    if len({m["name"].casefold() for m in machines}) != len(machines):
        raise ValueError("Use different names for each machine.")
    return {"machines": machines, "source": source, "revision": revision}


def preview(request):
    if "data" in request:
        return parse_profile(request["data"].encode("utf-8"))
    from .project_sources import find_git, git_id, github_client, parse_github

    repo, ref, path, single = parse_github(request["url"])
    if not single:
        path += [".outpace", "workshop.json"]
    if not path or not path[-1].endswith(".json") or len(path) > 10:
        raise ValueError("Paste a GitHub repository or a link to a workshop JSON file.")
    client, _ = github_client()
    with closing(client):
        if not ref:
            ref = client.api("/repos/" + repo)["default_branch"]
        commit = client.api(f"/repos/{repo}/commits/{quote(ref, safe='')}")
        folder, node, size = find_git(client, repo, commit["commit"]["tree"]["sha"], path)
        if folder or not isinstance(size, int) or size > LIMIT:
            raise ValueError("Choose a workshop JSON file up to 16 KiB.")
        data = client.api(f"/repos/{repo}/git/blobs/{git_id(node)}", raw=True)
        return parse_profile(data, "/".join([repo, *path]), git_id(commit["sha"]))
