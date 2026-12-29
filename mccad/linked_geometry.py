"""Read-only STEP definitions and exact placed interfaces. Runs in the CAD worker."""

import json
import math
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import cadquery as cq
import numpy as np

from . import exchange
from .assembly_assets import glb, summary
from .packages import save, sha
from .solids import extents, location
from .supplier_library import verified


def cylinders(body):
    """Recover the actual axial interval, origin on axis and radius from each cylindrical face."""
    rows = {}
    for f in body.Faces():
        if f.geomType() != "CYLINDER":
            continue
        surface = f._geomAdaptor().Cylinder()
        a = np.array(surface.Axis().Direction().Coord())
        if a[np.argmax(abs(a))] < 0:
            a = -a
        p = np.array(surface.Location().Coord())
        base = p - a * (p @ a)
        t = [np.array(v.toTuple()) @ a for v in f.Vertices()]
        if len(t) < 2 or max(t) - min(t) < 1e-5:
            continue
        radius = surface.Radius()
        row = {
            "axis": a.round(7).tolist(),
            "start": (base + a * min(t)).round(6).tolist(),
            "diameter": round(2 * radius, 6),
            "depth": round(max(t) - min(t), 6),
            "full": bool(abs(f.Area() / (2 * math.pi * radius * (max(t) - min(t))) - 1) < 1e-4),
            "internal": bool(f.wrapped.Orientation().name == "TopAbs_REVERSED"),
        }
        signature = (
            tuple(row["axis"]),
            tuple(row["start"]),
            row["diameter"],
            row["depth"],
            row["internal"],
        )
        existing = rows.setdefault(signature, row)
        existing["fraction"] = existing.get("fraction", 0) + float(
            f.Area() / (2 * math.pi * radius * (max(t) - min(t)))
        )
        existing["full"] = abs(existing["fraction"] - 1) < 1e-4
    return list(rows.values())


def inspect(folder):
    info = {}
    doc = exchange.read(folder / "source.step", info)
    if len(info["source_units"]) != 1:
        raise ValueError("Ambiguous supplier units. Request a single-unit export.")
    tool = exchange.D.ShapeTool_s(doc.Main())
    colors = exchange.D.ColorTool_s(doc.Main())
    labels = exchange.TDF_LabelSequence()
    tool.GetShapes(labels)
    names = {
        labels.Value(i).Tag(): exchange.label(labels.Value(i))
        for i in range(1, labels.Length() + 1)
    }
    rows = []
    repairs = []
    empty = []
    for addr, ref, path, pose, shape in exchange.components(doc):
        solids = shape.Solids()
        if not solids:
            empty.append({"address": addr, "path": path})
            continue
        for original in solids:
            n = len(rows)
            if n >= 1024:
                raise ValueError("Use a smaller supplier subassembly")
            body = original.moved(pose)
            bounds = extents(body)
            if not body.isValid():
                shells = body.Shells()
                if len(shells) < 2:
                    raise ValueError(f"Invalid supplier body {n}")
                skin = cq.Solid.makeSolid(max(shells, key=lambda s: s.Area()))
                delta = skin.Volume() - body.Volume()
                if (
                    not skin.isValid()
                    or abs(delta) > min(100, abs(body.Volume()) * 0.005)
                    or not np.allclose(extents(skin), bounds, atol=1e-5, rtol=0)
                ):
                    raise ValueError(f"Cannot verify exterior of supplier body {n}")
                repairs.append(
                    {
                        "index": n,
                        "omitted_shells": len(shells) - 1,
                        "volume_delta_mm3": delta,
                        "scope": "Exterior only. Internal fit and mass unverified.",
                    }
                )
                body = skin
            if body.Volume() <= 0 or max(map(abs, bounds)) > 50000:
                raise ValueError(f"Unusable supplier scale or volume at {addr}")
            file = folder / f"{n}.bin"
            body.exportBin(str(file))
            finishes = Counter()
            for face in original.Faces():
                if rgba := exchange.color(colors, face):
                    finishes[tuple(rgba)] += face.Area()
            color = (
                exchange.color(colors, original)
                or (list(finishes.most_common(1)[0][0]) if finishes else None)
                or exchange.color(colors, shape)
            )
            rows.append(
                {
                    "index": n,
                    "name": names.get(ref) or path[-1],
                    "path": path,
                    "definition": ref,
                    "address": addr,
                    "bounds": [round(x, 6) for x in bounds],
                    "rgba": color,
                    "finishes": [list(k) for k in finishes],
                    "matrix": exchange.transform(pose),
                    "geometry": sha(file),
                    "cylinders": cylinders(body),
                }
            )
    expected = json.loads((folder / "asset.json").read_bytes()).get("expected_bodies")
    if expected and len(rows) != expected:
        raise ValueError("Unexpected supplier body count")
    if not rows:
        raise ValueError("No supplier bodies")
    b = np.array([r["bounds"] for r in rows])
    save(
        folder,
        "geometry.json",
        {
            "units": info,
            "bodies": rows,
            "repairs": repairs,
            "non_solid_products": empty,
            "bounds": np.r_[b[:, :3].min(0), b[:, 3:].max(0)].tolist(),
        },
    )


def definitions(key):
    folder, source = verified(key)
    if sha(folder / "geometry.json") != source["geometry_sha256"]:
        raise ValueError("Supplier index changed")
    data = json.loads((folder / "geometry.json").read_bytes())
    bodies = []
    for i, row in enumerate(data["bodies"]):
        file = folder / f"{i}.bin"
        if row["index"] != i or sha(file) != row["geometry"]:
            raise ValueError("Supplier working geometry changed")
        bodies.append(cq.Shape.importBin(str(file)))
    return source, data, bodies


def placement(plan, spec):
    mount = location(plan["frame_poses"][spec["frame"]]) if spec["frame"] else cq.Location()
    return mount * cq.Location(tuple(spec["origin"]), tuple(spec["axis"]), spec["degrees"])


def drill(plan, name, shape, library):
    for spec in plan["links"].values():
        for pattern in spec["drill"]:
            host = pattern["host"]
            if plan["model"]["occurrences"][host]["part"] != name:
                continue
            pose = location(plan["placements"][host]).inverse * placement(plan, spec)
            for i in pattern["cylinders"]:
                try:
                    row = library[spec["sha256"]][1]["bodies"][pattern["body"]]["cylinders"][i]
                except IndexError as exc:
                    raise ValueError(
                        f"Unknown supplier body {pattern['body']} or axis {i} for {host}. "
                        "Inspect the mounting body with supplier_cad."
                    ) from exc
                if not row["internal"] or not row["full"]:
                    raise ValueError(f"Select a complete bore for {host} axis {i}")
                axis = np.array(row["axis"])
                tool = cq.Solid.makeCylinder(
                    pattern["clearance_diameter_mm"] / 2,
                    40000,
                    tuple(row["start"] - axis * 20000),
                    tuple(axis),
                ).moved(pose)
                cut = shape.cut(tool)
                if (
                    not cut.isValid()
                    or len(cut.Solids()) != 1
                    or shape.Volume() - cut.Volume() < 1e-5
                ):
                    raise ValueError(f"Missing or destructive hole at {host} axis {i}")
                shape = cut.Solids()[0]
    return shape


def engagement(screw, bore, common):
    """No pair exemptions. Require a common volume confined to the measured annulus."""
    for inner in cylinders(bore):
        if not inner["internal"] or not inner["full"]:
            continue
        for outer in cylinders(screw):
            if outer["internal"] or not outer["full"]:
                continue
            a = np.array(inner["axis"])
            d = np.array(outer["start"]) - inner["start"]
            minor, major = inner["diameter"] / 2, outer["diameter"] / 2
            if (
                not minor < major <= minor * 1.35
                or np.linalg.norm(np.cross(d, a)) > 1e-4
                or np.linalg.norm(a - outer["axis"]) > 1e-6
            ):
                continue
            start = max(0, a @ d)
            depth = min(inner["depth"], a @ d + outer["depth"]) - start
            target = math.pi * (major**2 - minor**2) * depth
            if depth <= 0 or abs(common.Volume() - target) > 0.001:
                continue
            origin = tuple(inner["start"] + a * start)

            def cylinder(r, depth=depth, origin=origin, a=a):
                return cq.Solid.makeCylinder(r, depth, origin, tuple(a))

            zone = cylinder(major).cut(cylinder(minor))
            if sum(abs(s.Volume()) for s in common.cut(zone).Solids()) < 1e-5:
                return {
                    "depth_mm": depth,
                    "axis": a.tolist(),
                    "origin": origin,
                    "volume_mm3": target,
                }
    return None


def readback(file, expected):
    seen = set()
    for _, _, names, pose, shape in exchange.components(exchange.read(file, {})):
        key = next((n for n in reversed(names) if n in expected), None)
        bodies = shape.moved(pose).Solids()
        if not key or key in seen or len(bodies) != 1 or not bodies[0].isValid():
            raise ValueError(f"STEP changed identity or structure at {names[-2:]}")
        body = bodies[0]
        if not np.allclose(
            extents(body), expected[key]["bounds"], rtol=0, atol=0.005
        ) or not math.isclose(body.Volume(), expected[key]["volume"], rel_tol=1e-5, abs_tol=1e-5):
            raise ValueError(f"STEP changed placement or volume at {key}")
        seen.add(key)
    if seen != set(expected):
        raise ValueError("STEP did not preserve every instance")
    return {"solids": len(seen), "sha256": sha(file), "bounds_tolerance_mm": 0.005}


def build(root, plan, parts, objects, refs, library):
    links = plan["links"]
    removed = {name for spec in links.values() for name in spec["replaces"]}
    scene = {}
    shapes = {}
    defs = {}
    sources = {}
    groups = {}
    threads = set()
    graph = {"occurrences": {}, "frames": plan["model"].get("frames", {}).copy()}

    def add(key, ref, part, loc, group, owner=None, detail=None):
        if key in scene or len(scene) >= 2048:
            raise ValueError(f"Duplicate or excessive linked occurrence {key}")
        defs[ref] = (part, detail)
        shape = shapes[key] = part.moved(loc)
        scene[key] = {
            "id": key,
            "ref": ref,
            "matrix": exchange.transform(loc),
            "bounds": extents(shape),
            "volume": shape.Volume(),
            "names": ["Outpace", group or "Product", detail["name"] if detail else key],
            "instance": owner,
        }
        graph["occurrences"][key] = {"frame": group, "role": refs.get(key, "product")}

    for key in sorted(objects.keys() - removed):
        occ = plan["model"]["occurrences"][key]
        add(
            key,
            occ["part"],
            parts[occ["part"]],
            location(plan["placements"][key]),
            occ.get("frame"),
        )
    for name, spec in links.items():
        key = spec["sha256"]
        source, data, bodies = library[key]
        sources[key] = {
            "source": source,
            "repairs": data["repairs"],
            "units": data["units"],
            "bodies": data["bodies"],
        }
        loc = placement(plan, spec)
        members = {idx: g for g, ids in spec["groups"].items() for idx in ids}
        separate = spec.get("separate", [])
        if any(
            (r["vendor"].casefold(), r["sku"].casefold())
            == (source["vendor"].casefold(), source["sku"].casefold())
            for r in separate
        ):
            raise ValueError("This sales unit is already counted by the link")
        sold = [i for row in separate for i in row["bodies"]]
        if any(i >= len(bodies) for i in [*members, *spec["threads"].values(), *sold]):
            raise ValueError("Unknown supplier body. Check indices using supplier_cad.")
        for i, shape in enumerate(bodies):
            label = f"{name}__{i}"
            groups[label] = members.get(i, "fixed")
            add(label, "vendor-" + key + "-" + str(i), shape, loc, name, name, data["bodies"][i])
        threads.update((host, f"{name}__{index}") for host, index in spec["threads"].items())
    hits = []
    contacts = []
    checked = 0
    for key, row in scene.items():
        if not row["instance"]:
            continue
        a = row["bounds"]
        for other, target in scene.items():
            if target["instance"] and target["instance"] >= row["instance"]:
                continue
            b = target["bounds"]
            if any(a[i] >= b[i + 3] + 1e-6 or b[i] >= a[i + 3] + 1e-6 for i in range(3)):
                continue
            common = shapes[key].intersect(shapes[other])
            checked += 1
            if not common.isValid():
                raise ValueError(f"Unresolved supplier intersection {key}, {other}")
            v = sum(abs(s.Volume()) for s in common.Solids())
            pair = [other, key]
            if (
                (other, key) in threads
                and v > 1e-6
                and (measured := engagement(shapes[other], shapes[key], common))
            ):
                contacts.append(dict(pair=pair, **measured))
                threads.remove((other, key))
                continue
            if v > 1e-6:
                hits.append(
                    {
                        "code": "SUPPLIER_INTERFERENCE",
                        "occurrences": pair,
                        "volume_mm3": v,
                        "bounds_mm": extents(common),
                        "edit": plan["model"]["occurrences"].get(other, {}).get("part"),
                    }
                )
    hits.extend(
        {"code": "UNVERIFIED_THREAD", "occurrences": list(pair)} for pair in sorted(threads)
    )
    report = {
        "links": links,
        "sources": sources,
        "instances": scene,
        "groups": groups,
        "removed": sorted(removed),
        "checks": checked,
        "unexpected": hits,
        "contacts": contacts,
        "pose": plan.get("study_pose"),
        "scope": "Exact static outside interfaces. Internal supplier pairs, strength, tolerances, detailed dynamics and mass remain open.",
    }
    save(root, "detail-source.json", {"graph": graph})
    for name, omit in [("product.step", set(refs)), ("scene.step", set())]:
        if name == "scene.step" and not refs:
            report[name] = report["product.step"]
            (root / name).hardlink_to(root / "product.step")
            continue
        assembly = cq.Assembly(name="Outpace")
        for k in sorted(scene.keys() - omit):
            assembly.add(
                defs[scene[k]["ref"]][0], loc=exchange.placement(scene[k]["matrix"]), name=k
            )
        assembly.export(str(root / name))
        report[name] = readback(root / name, {k: v for k, v in scene.items() if k not in omit})
    with TemporaryDirectory(dir=root) as tmp:
        cache = Path(tmp)
        tree = {
            "source": report["scene.step"]["sha256"],
            "instances": list(scene.values()),
            "definitions": {},
        }
        for ref, (part, detail) in defs.items():
            tree["definitions"][ref] = {
                "valid": True,
                "kind": "Solid",
                "rgba": detail["rgba"] if detail else None,
                "triangles": exchange.mesh(cache, ref, part),
            }
        report["display"] = summary(cache, tree)
        if (
            report["display"]["unmeshed_occurrences"]
            or report["display"]["max_mesh_bounds_error_mm"] > 1
        ):
            raise ValueError("Recheck supplier display bounds")
        glb(cache, tree, root / "robot.glb")
    save(root, "linked.json", report)
    return {"checks": checked, "contacts": len(contacts), "unexpected": hits, "solids": len(scene)}


if __name__ == "__main__":
    inspect(Path(sys.argv[1]))
