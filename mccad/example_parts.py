"""Read example inventory and print meshes from the exact downloaded archive."""

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from urllib.parse import urlsplit

from .example_gallery import MAX_FILES, MAX_ZIP, cache
from .project_parts import json_file, priced_row, purchase_summary

# Example files are untrusted. Never fetch their URLs. Offer only known storefronts
# as explicit user links, separate from any live price lookup.
STORES = {
    "www.digikey.com",
    "www.adafruit.com",
    "www.sparkfun.com",
    "www.revrobotics.com",
    "andymark.com",
    "wcproducts.com",
    "www.mcmaster.com",
    "www.onlinemetals.com",
    "www.thefoamfactory.com",
    "www.eaton.com",
}


def listing(value):
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    if url.scheme == "https" and url.netloc in STORES and len(value) <= 2048:
        return value
    return None


def kit(root, manifest):
    source = json_file(root, manifest, "source.json", {})
    digest = source.get("archive_sha256", "")
    if source.get("kind") != "example" or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Reopen the example from the catalog.")
    path = cache() / (digest + ".zip")
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_ZIP:
        raise ValueError("Reopen the example to restore its cached files.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("The example archive changed. Download a new copy.")
    return zipfile.ZipFile(io.BytesIO(data))


def inventory(archive):
    # Native scene keys are the first token of each mesh node's name. Group
    # identical definitions using the kit BOM, never by similar display names.
    files = set(archive.namelist())
    if sum(f.file_size for f in archive.infolist()) > MAX_FILES:
        raise ValueError("Example archive exceeds its size limit.")
    # Use the same optional enclosing folder and scene priority as gallery.extract.
    roots = {n.split("/", 1)[0] for n in files}
    prefix = next(iter(roots)) + "/" if len(roots) == 1 else ""
    scene = next((prefix + n for n in ("assembly.glb", "robot.glb") if prefix + n in files), None)
    if not scene:
        raise ValueError("Example needs a GLB preview.")

    def table(name):
        if prefix + name in files:
            raw = archive.read(prefix + name).decode("utf-8-sig")
            yield from csv.DictReader(io.StringIO(raw))

    names = {r.get("occurrence"): r.get("part") for r in table("bom.csv")}
    makes = {r.get("part") for r in table("make.csv")}
    glb = archive.read(scene)
    model = json.loads(glb[20 : 20 + int.from_bytes(glb[12:16], "little")])
    groups = defaultdict(list)
    for i, node in enumerate(model["nodes"]):
        if "mesh" not in node:
            continue
        key = (node.get("name") or f"part-{i}").split(" ")[0]
        part = names.get(key) or key
        if re.fullmatch(r"[a-zA-Z0-9_.-]{1,150}", part):
            groups[part].append(key)

    rows, meshes = [], {}
    for part, keys in groups.items():
        method = "make" if part in makes else "unassigned"
        rows.append(
            priced_row("part:" + part, part.replace("_", " ").title(), len(keys), method, keys)
        )
        for file in (f"print/{part}.stl", f"part-{part}.stl"):
            if prefix + file in files:
                meshes.update(dict.fromkeys(keys, prefix + file))
                break
    for i, record in enumerate(table("buy.csv")):
        title = record.get("item") or record.get("Specification")
        qty = record.get("quantity") or record.get("Quantity") or ""
        if not title or not re.fullmatch(r"[1-9][0-9]{0,5}", qty):
            continue
        row = priced_row(f"purchase:{i}", title, int(qty), "buy", [])
        url = listing(record.get("Supplier URL") or record.get("reference_url") or "")
        row.update(
            product_url=url,
            configure_url=listing(record.get("order_url") or ""),
            sku=record.get("sku") or record.get("Manufacturer part number") or None,
            vendor=urlsplit(url).netloc.removeprefix("www.") if url else None,
            note=record.get("note") or record.get("Reference"),
        )
        rows.append(row)
    return rows, meshes


def example_estimate(root, manifest, refresh):
    from .production import production_plan

    with kit(root, manifest) as archive:
        rows, meshes = inventory(archive)
    if refresh:
        from .live_vendor import live_prices
        from .store_prices import refresh_rows

        refresh_rows(rows, manifest["run"], live_prices)
    estimate = purchase_summary(manifest, manifest["project"], rows)
    plan = production_plan(root, manifest, rows)
    for part in plan["parts"]:
        part["has_stl"] = all(key in meshes for key in part["occurrences"])
    return {
        **estimate,
        "production": plan,
        "scope": "Reference assembly. Confirm supplier quantities and use meshes for fit studies only.",
    }
