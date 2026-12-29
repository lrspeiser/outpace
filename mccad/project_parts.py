"""Parts and purchase estimates for the exact CAD result open in a workspace."""

import csv
import io
import json
import re
from collections import defaultdict
from typing import Annotated

from pydantic import Field

from .api import outputs
from .delivery import BundleRef, signed_bytes
from .live_vendor import live_prices
from .packages import sha, verified_manifest
from .revisions import Missing, Read, load, sign
from .validation import Strict

Token = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class ProjectPartsRequest(BundleRef):
    refresh: bool = True


class LocalPartsRequest(Strict):
    run: Token
    refresh: bool = True


def stored_result(run):
    manifest_path = outputs() / "v2" / run / "manifest.json"
    if not manifest_path.is_file():
        raise Missing("CAD result is unavailable")
    return verified_manifest(run + "." + sign(run + ":" + sha(manifest_path)))[:2]


def json_file(root, manifest, name, default=None):
    if name in manifest["sha256"]:
        return json.loads(signed_bytes(root, manifest, name))
    return default


def procurement(root, manifest, project):
    if manifest.get("status") == "preview":
        return (json_file(root, manifest, "command.json", {}).get("metadata") or {}).get(
            "procurement"
        ) or {}
    if project and manifest.get("revision"):
        try:
            return (
                load(
                    Read(
                        project=project,
                        branch=manifest.get("branch", "main"),
                        revision=manifest["revision"],
                    )
                )
                .get("metadata", {})
                .get("procurement")
                or {}
            )
        except Missing:
            pass
    return {}


def priced_row(identifier, title, count, method, occurrences, offer=None):
    row = {
        "id": identifier,
        "item": title,
        "quantity": count,
        "method": method,
        "occurrences": occurrences,
        "basis": "unpriced",
    }
    if offer:
        row.update(
            vendor=offer["vendor"],
            sku=offer["sku"],
            product_url=offer["product_url"],
            ordered_units=(count + offer["pack_qty"] - 1) // offer["pack_qty"]
            if offer["pack_qty"]
            else None,
            units_per_pack=offer["pack_qty"],
            minimum_packs=offer.get("minimum_packs", 1),
            pack_multiple=offer.get("pack_multiple", 1),
            unit_minor=offer["pack_price_minor"],
            currency=offer["currency"],
            basis=offer["basis"],
            observed_at=offer["observed_on"],
        )
        if row["ordered_units"] is not None:
            rounded = max(row["ordered_units"], offer.get("minimum_packs", 1))
            multiple = offer.get("pack_multiple", 1)
            row["ordered_units"] = ((rounded + multiple - 1) // multiple) * multiple
    return row


def generated_purchases(root, manifest, part_occurrences):
    name = "family-buy.csv" if "family-buy.csv" in manifest["sha256"] else "buy.csv"
    if name not in manifest["sha256"]:
        return []
    rows = csv.DictReader(io.StringIO(signed_bytes(root, manifest, name).decode("utf-8")))
    result = []
    for source in rows:
        sku, url = source["sku"], source["reference_url"]
        if not sku or not url:
            continue
        purchased = {
            "vendor": "wcp"
            if re.fullmatch(r"(?:WCP|KIT|BND)-[0-9]+", sku, re.IGNORECASE)
            else "vendor",
            "sku": sku,
            "product_url": url,
            # Family takeoffs specify sales units, which can themselves contain multiple pieces.
            "pack_qty": 1,
            "pack_price_minor": None,
            "currency": None,
            "basis": "unpriced",
            "observed_on": None,
        }
        if manifest.get("swerve", {}).get("vendor") and sku in {"KIT-0093", "KIT-0094"}:
            # Viewer occurrence labels match the nested module meshes.
            model_size = manifest["swerve"]["vendor"]["step_verified_solids"] - sum(
                map(len, part_occurrences.values())
            )
            occurrences = [
                f"{corner}-x2-{index}"
                for corner in ("rl", "rr", "fr", "fl")
                for index in range(model_size // 4)
            ]
        elif sku == "WCP-1315":
            occurrences = part_occurrences.get("gusset", [])
        else:
            occurrences = []
        row = priced_row(
            "purchase:" + str(len(result)),
            source["item"],
            int(source["quantity"]),
            "buy",
            occurrences,
            purchased,
        )
        row["note"] = source.get("note")
        row["configure_url"] = source["order_url"]
        result.append(row)
    return result


def project_parts(request):
    root, manifest, _, _ = verified_manifest(request.handle)
    return result_parts(root, manifest, request.refresh)


def desktop_parts(request):
    root, manifest = stored_result(request.run)
    from .production import production_plan

    if manifest.get("status") == "example":
        from .example_parts import example_estimate

        return example_estimate(root, manifest, request.refresh)
    answer = result_parts(root, manifest, request.refresh)
    answer["production"] = production_plan(root, manifest, answer["items"])
    return answer


def sourcing_defaults(project, manifest):
    """Only published, current instructions can set defaults for unassigned lines."""
    import os

    if (
        not project
        or not manifest.get("revision")
        or os.getenv("MCCAD_TEAM") == "1"
        or os.getenv("MCCAD_PROJECTS")
        or not (outputs() / "workflows.sqlite").exists()
    ):
        return {}
    from .design_workflow import WorkflowProject, store

    request = WorkflowProject(project=project, branch=manifest.get("branch", "main"))
    with store(request) as state:
        record = state.get("make_guides", {}).get(manifest["run"])
        if (
            not record
            or record.get("revision") != manifest["revision"]
            or any(record.get(k) != state.get(k) for k in ("brief_version", "review_version"))
        ):
            return {}
        return {
            key: row["route"]
            for row in record["guide"]["instructions"]
            for key in row["items"]
            if row["route"] in ("buy", "stock", "make")
        }


def stock_hardware(name):
    # A suggestion only, never a SKU or a price. Exclude tools and custom parts.
    words = re.findall("[a-z]+", name.lower())
    if set(words) & {
        "custom",
        "printed",
        "machined",
        "tool",
        "holder",
        "mount",
        "plate",
        "jig",
        "fixture",
        "pocket",
        "hole",
        "boss",
    }:
        return False
    return bool(
        set(words)
        & {
            "washer",
            "washers",
            "nut",
            "nuts",
            "wingnut",
            "bolt",
            "bolts",
            "screw",
            "screws",
            "circlip",
        }
    )


def result_parts(root, manifest, refresh, *, use_guide=True):
    provenance = json_file(root, manifest, "provenance.json", {})
    project = provenance.get("project") or manifest.get("project")
    assignments = procurement(root, manifest, project)
    members = defaultdict(list)
    plan = json_file(root, manifest, "plan.json", {})
    model = plan.get("model", {})
    linked = json_file(root, manifest, "linked.json", {})
    excluded = set(linked.get("removed", []))
    kits = defaultdict(list)
    for key, link in linked.get("links", {}).items():
        excluded.update(link["included"])
        kits[link["sha256"]].append(key)
    for occurrence, value in model.get("occurrences", {}).items():
        if occurrence in excluded:
            continue
        if value.get("role", "product") == "product":
            members[value["part"]].append(occurrence)
    if not members and not kits:
        tree = json_file(root, manifest, "edit-tree.json", {})
        for occurrence in tree.get("instances", []):
            members[occurrence["ref"]].append(occurrence["id"])
    rows = []
    locks = assignments.get("parts", {})
    defaults = sourcing_defaults(project, manifest) if use_guide else {}
    makes = (
        {
            entry["part"]
            for entry in csv.DictReader(
                io.StringIO(signed_bytes(root, manifest, "make.csv").decode("utf-8"))
            )
        }
        if "make.csv" in manifest["sha256"]
        else set()
    )

    for part, occurrences in sorted(members.items()):
        assignment = locks.get(part, {})
        method = assignment.get("method", "make" if part in makes else "unassigned")
        fingerprint = assignment.get("geometry_fingerprint")
        fit = not fingerprint or fingerprint == plan.get("fingerprints", {}).get(f"part.{part}")
        row = priced_row(
            "part:" + part,
            part.replace("_", " ").title(),
            len(occurrences),
            method,
            occurrences,
            assignment.get("offer") if fit else None,
        )
        if method == "unassigned" and row["id"] in defaults:
            row["method"] = defaults[row["id"]]
            row["note"] = "From the saved assembly guide. Confirm sourcing and fit."
        elif method == "unassigned" and stock_hardware(part):
            row["suggested_method"] = "buy"
            row["note"] = "Likely stock hardware. Confirm dimensions and supplier before buying."
        if not fit:
            row["note"] = "Recheck the sourcing assignment after the geometry change."
        rows.append(row)
    for digest, instances in kits.items():
        source = linked["sources"][digest]["source"]
        separate = defaultdict(list)
        remaining = {k for k, r in linked["instances"].items() if r["instance"] in instances}
        for instance in instances:
            for sale in linked["links"][instance].get("separate", []):
                ids = [f"{instance}__{n}" for n in sale["bodies"]]
                remaining.difference_update(ids)
                separate[sale["vendor"].casefold(), sale["sku"].casefold()].append((sale, ids))
        keys = sorted(remaining)
        keys.extend(k for instance in instances for k in linked["links"][instance]["included"])
        row = priced_row("supplier:" + digest, source["variant"], len(instances), "buy", keys)
        row.update(
            vendor=source["vendor"],
            sku=source["sku"],
            ordered_units=len(instances),
            units_per_pack=1,
            instances=instances,
            note="Verify bundle contents, variant and availability. CAD bodies are not purchase lines.",
        )
        if offer := source.get("offer"):
            row.update(
                unit_minor=round(offer["unit_usd"] * 100),
                currency="USD",
                product_url=offer["order_url"],
                basis="catalog",
                observed_at=source["price_date"],
            )
        rows.append(row)
        for index, group in enumerate(separate.values()):
            first = group[0][0]
            count = sum(sale["quantity"] for sale, _ in group)
            line = priced_row(
                f"supplier:{digest}:{index}",
                first["item"],
                count,
                "buy",
                [key for _, ids in group for key in ids],
            )
            line.update(
                vendor=first["vendor"],
                sku=first["sku"],
                ordered_units=count,
                units_per_pack=1,
                observed_at=first["observed"],
                product_url=first["source"],
                sources=[{"url": sale["source"], "date": sale["observed"]} for sale, _ in group],
                note="Separate from the base kit. Confirm variant, quantity, stock and price.",
            )
            rows.append(line)
    for extra in assignments.get("extras", []):
        rows.append(
            priced_row(
                "extra:" + extra["id"],
                extra["offer"]["item"],
                extra["quantity_per_unit"],
                "buy",
                [],
                extra["offer"],
            )
        )
    if manifest.get("swerve"):
        rows.extend(generated_purchases(root, manifest, members))
    if refresh:
        from .store_prices import refresh_rows

        refresh_rows(rows, manifest["run"], live_prices)
    return purchase_summary(manifest, project, rows)


def purchase_summary(manifest, project, rows):
    totals = defaultdict(int)
    for row in rows:
        unit, quantity = row.get("unit_minor"), row.get("ordered_units")
        if unit is not None and quantity is not None and row.get("available") is not False:
            row["total_minor"] = unit * quantity
            totals[row["currency"]] += row["total_minor"]
    return {
        "run": manifest["run"],
        "project": project,
        "revision": manifest.get("revision"),
        "preview": manifest.get("status") == "preview",
        "items": rows,
        "subtotal_minor": dict(totals),
        "unpriced_purchase_lines": sum(
            row["method"] == "buy" and "total_minor" not in row for row in rows
        ),
        "unassigned_lines": sum(row["method"] == "unassigned" for row in rows),
        "scope": "Purchasing estimates in sales units, before shipping, tax and fabrication. Confirm kit configuration and checkout availability.",
    }
