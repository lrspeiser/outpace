"""Content-addressed supplier sources. Chat never receives filesystem access."""

import hashlib
import http.client
import json
import socket
import ssl
import time
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from urllib.parse import quote, urljoin

import certifi
from pydantic import Field, model_validator

from .api import outputs, worker
from .design_research import public_address, public_url
from .validation import Strict

SHA = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Triple = Annotated[list[float], Field(min_length=3, max_length=3)]
Text = Annotated[str, Field(min_length=1, max_length=180)]


class BorePattern(Strict):
    host: ID
    body: int = Field(ge=0, lt=1024)
    cylinders: list[Annotated[int, Field(ge=0, lt=100000)]] = Field(min_length=1, max_length=128)
    clearance_diameter_mm: float = Field(gt=0, le=250)


class SeparateItem(Strict):
    """A sales unit in the manufacturer's assembly that is sold separately."""

    vendor: Text
    sku: Text
    item: Text
    quantity: int = Field(ge=1, le=1000)
    bodies: list[Annotated[int, Field(ge=0, lt=1024)]] = Field(
        default_factory=list, max_length=1024
    )
    source: Annotated[str, Field(min_length=1, max_length=1800)]
    observed: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]

    @model_validator(mode="after")
    def reference(self):
        public_url(self.source)
        date.fromisoformat(self.observed)
        return self


class Mount(Strict):
    """One read-only instance in a named native frame. Distances are mm."""

    sha256: SHA
    frame: ID | None = None
    origin: Triple = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    axis: Triple = Field(default_factory=lambda: [0.0, 0.0, 1.0])
    degrees: float = Field(default=0, ge=-360, le=360)
    replaces: list[ID] = Field(default_factory=list, max_length=256)
    groups: dict[ID, list[Annotated[int, Field(ge=0, lt=1024)]]] = Field(
        default_factory=dict, max_length=32
    )
    drill: list[BorePattern] = Field(default_factory=list, max_length=64)
    threads: dict[ID, Annotated[int, Field(ge=0, lt=1024)]] = Field(
        default_factory=dict,
        max_length=128,
        description="Host fastener occurrence to tapped body index. Requires measured coaxial engagement.",
    )
    separate: list[SeparateItem] = Field(
        default_factory=list,
        max_length=64,
        exclude_if=lambda x: not x,
        description="Documented separately purchased items, per installed unit. Assign only confirmed body indices.",
    )
    included: list[ID] = Field(
        default_factory=list,
        max_length=128,
        description="Host occurrences included in this sales unit",
    )

    @model_validator(mode="after")
    def validate_pose(self):
        import math

        if abs(math.hypot(*self.axis) - 1) > 1e-6 or max(map(abs, self.origin)) > 10000:
            raise ValueError("Use a unit axis and local origin in mm")
        assigned = [i for row in self.separate for i in row.bodies]
        products = {(r.vendor.casefold(), r.sku.casefold()) for r in self.separate}
        if len(set(assigned)) != len(assigned) or len(products) != len(self.separate):
            raise ValueError("Use each supplier body and sales item once per instance")
        members = [i for g in self.groups.values() for i in g]
        if len(set(members)) != len(members):
            raise ValueError("Each supplier body belongs to one group")
        return self


def validate_links(plan, links):
    from .study import digest

    occurrences = plan["model"]["occurrences"]
    claimed = set()
    removed = {k for m in links.values() for k in m.replaces}
    for name, link in links.items():
        if link.frame and link.frame not in plan.get("frame_poses", {}):
            raise ValueError(f"{name} needs a named, used mount frame")
        for key in [*link.replaces, *link.included, *link.threads]:
            if key not in occurrences or occurrences[key].get("role", "product") != "product":
                raise ValueError(f"{name} needs a product occurrence for {key}")
        for pattern in link.drill:
            if (
                pattern.host not in occurrences
                or pattern.host in removed
                or occurrences[pattern.host].get("role", "product") != "product"
            ):
                raise ValueError("Use a retained host occurrence for the drill pattern")
            part = occurrences[pattern.host]["part"]
            if sum(o["part"] == part for o in occurrences.values()) != 1:
                raise ValueError("Give the drilled host its own part definition")
            if plan["model"]["features"][plan["model"]["parts"][part]["body"]]["op"] not in (
                "box",
                "extrude",
                "extrude_xz",
                "extrude_yz",
                "cut",
                "fuse",
                "rectangle_extrude",
            ):
                raise ValueError("Apply linked drilling to solid stock only")
        for key in link.replaces + link.included:
            if key in claimed:
                raise ValueError(f"{key} already belongs to a linked assembly")
            claimed.add(key)
    if any(set(link.threads) & removed for link in links.values()):
        raise ValueError("Cannot remove threaded hardware from the fit check")
    plan["links"] = {k: v.model_dump(mode="json") for k, v in links.items()}
    plan["fingerprints"]["supplier.links"] = digest(
        [plan["links"], plan.get("frame_poses"), plan["placements"]]
    )


def retrieve(url, target, limit):
    """Bounded public HTTPS. Never forward local credentials or follow unvalidated redirects."""
    deadline = time.monotonic() + 120
    for _ in range(5):
        parsed = public_url(url)
        host = parsed.hostname
        family, kind, proto, _, address = public_address(host)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("Reference download timed out")
        conn = http.client.HTTPSConnection(host)
        try:
            with socket.socket(family, kind, proto) as sock:
                sock.settimeout(min(25, remaining))
                sock.connect(address)
                conn.sock = ssl.create_default_context(cafile=certifi.where()).wrap_socket(
                    sock, server_hostname=host
                )
                path = quote(parsed.path or "/", safe="/%+,:@!$&'()*=-._~")
                if parsed.query:
                    path += "?" + quote(parsed.query, safe="/?%+,:@!$&'()*=-._~")
                conn.request(
                    "GET", path, headers={"User-Agent": "Outpace/1.0 public reference reader"}
                )
                with conn.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308) and response.getheader(
                        "Location"
                    ):
                        url = urljoin(url, response.getheader("Location"))
                        continue
                    if response.status != 200:
                        raise ValueError(
                            f"Public source returned HTTP {response.status}. Use the publisher's direct file URL."
                        )
                    with target.open("wb") as dest:
                        while chunk := response.read1(65536):
                            if time.monotonic() > deadline or dest.tell() + len(chunk) > limit:
                                raise ValueError("Reference exceeded download limits")
                            dest.write(chunk)
                        if response.length:
                            raise ValueError("Incomplete download")
                    return url
        finally:
            conn.close()
    raise ValueError("Too many redirects")


class Supplier(Strict):
    vendor: Text
    sku: Text
    variant: Text
    url: Annotated[str, Field(max_length=1800)]
    expected_sha256: SHA | None = None


def catalog_assets():
    from .wcp import catalog_assets as existing

    return existing()


def directory():
    return outputs() / "supplier-library"


def checksum(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(key):
    from pydantic import TypeAdapter

    TypeAdapter(SHA).validate_python(key)
    folder = directory() / key
    if not (folder / "source.step").is_file() or checksum(folder / "source.step") != key:
        raise ValueError(
            "Supplier STEP missing or changed. Re-fetch the original digest or keep fit open."
        )
    row = json.loads((folder / "asset.json").read_bytes())
    if row["sha256"] != key:
        raise ValueError("Supplier identity changed")
    return folder, row


def fetch(asset, source, online):
    from .packages import save

    registry = catalog_assets()
    if source:
        public_url(source.url)
        if asset:
            raise ValueError("Use either a catalog asset or a public STEP source")
        item = source.model_dump()
        expected = item.pop("expected_sha256")
    elif asset in registry:
        item = registry[asset][0].copy()
        expected = item["sha256"]
    else:
        raise ValueError("Choose an asset from supplier_cad() or provide source")

    def matching(digest):
        folder, existing = verified(digest)
        if any(item[k] != existing[k] for k in ("vendor", "sku", "variant")):
            raise ValueError(
                "The selected digest belongs to a different variant. Verify the source."
            )
        return folder, existing

    if expected and (directory() / expected).exists():
        return matching(expected)
    directory().mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory()) as tmp:
        dest = Path(tmp)
        step = dest / "source.step"
        if source:
            if not online:
                raise ValueError(
                    "Public research is disabled. Supply a cached SHA or use an explicit approximation."
                )
            item["resolved"] = retrieve(source.url, step, 128 * 1024**2)
        else:
            from shutil import copyfile

            copyfile(registry[asset][1](online), step)
        key = checksum(step)
        if expected and expected != key:
            raise ValueError("Supplier digest mismatch. Keep the original and review the revision.")
        if (directory() / key).exists():
            return matching(key)
        with step.open("rb") as f:
            if b"ISO-10303-21" not in f.read(1024):
                raise ValueError("Use a direct STEP file. HTML and archives cannot establish fit.")
        item.update(
            sha256=key,
            observed=date.today().isoformat(),
            pinned=bool(expected),
            distribution="Local review only. Confirm supplier permission before redistribution.",
        )
        save(dest, "asset.json", item)
        worker("linked_geometry", dest, "inspect", timeout_s=300)
        item["geometry_sha256"] = checksum(dest / "geometry.json")
        save(dest, "asset.json", item)
        try:
            dest.rename(directory() / key)
        except OSError:
            if not (directory() / key).is_dir():
                raise
    return matching(key)


def supply(action, asset, source, online, body, cursor):
    registry = catalog_assets()
    if action == "list":
        return {
            "catalog": [
                {"asset": k, **v[0], "cached": (directory() / v[0]["sha256"]).is_dir()}
                for k, v in registry.items()
            ],
            "next": "Use fetch with one asset, or source for any other public manufacturer STEP. Verify current availability and what the sales unit includes.",
        }
    if action == "fetch":
        folder, item = fetch(asset, source, online)
    else:
        folder, item = verified(registry[asset][0]["sha256"] if asset in registry else asset)
    if checksum(folder / "geometry.json") != item["geometry_sha256"]:
        raise ValueError("Changed supplier measurements. Refresh the asset.")
    data = json.loads((folder / "geometry.json").read_bytes())
    rows = data.pop("bodies")
    if body is not None and body >= len(rows):
        raise ValueError(f"Use body 0 through {len(rows) - 1}")
    page = rows[cursor : cursor + 24]
    if body is not None:
        selected = rows[body]
        axes = selected.pop("cylinders")
        selected["axis_count"] = len(axes)
        selected["cylinders"] = [
            dict(index=i, **{k: v for k, v in row.items() if k != "fraction"})
            for i, row in enumerate(axes)
            if row["full"]
        ]
        selected["axis_scope"] = (
            "Complete cylindrical faces only, in supplier coordinates. Indices address the original pattern."
        )
    return {
        "source": item,
        **data,
        "count": len(rows),
        "bodies": [rows[body]]
        if body is not None
        else [{k: r[k] for k in ("index", "name", "bounds")} for r in page],
        "next_cursor": cursor + 24 if body is None and len(rows) > cursor + 24 else None,
        "usage": "Choose body to see local axes. In source.links use a unique instance ID as key and {sha256,frame,origin,axis,degrees,replaces,threads,groups} as value. With frame use a local offset from that frame, without it use world coordinates. Never add a frame origin twice. Body ID is instance__index. List only simplified proxies in replaces. Put retained hardware occurrence IDs in included only with evidence the kit supplies them. Use separate:[{vendor,sku,item,quantity,bodies,source,observed}] per instance for separately sold components, with body indices, public HTTPS source and YYYY-MM-DD observation. Never count integrated items twice. Threads maps host screws to tapped body indices. Group body indices by moving or fixed function. For a unique solid stock host use drill:[{host,body,cylinders:[indices of complete bores],clearance_diameter_mm}] to drive holes from measured axes.",
    }
