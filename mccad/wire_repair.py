"""Local rerouting on a checked pin harness. Keep the source and other runs intact."""

import math
from itertools import product

from pydantic import Field

from .validation import Strict


class Reroute(Strict):
    run: str = Field(pattern=r"^[0-9a-f]{32}$")
    wire: str = Field(pattern=r"^wire_[0-9]{3}$")
    trace_index: int = Field(
        ge=0, le=69, description="Point on the displayed trace nearest the marked trouble spot"
    )
    report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def reroute_wire(request: Reroute) -> dict[str, object]:
    """Try to clear a marked bend on a saved harness, repeat fit and motion checks and return a new review. Keep all pins and fit targets fixed."""
    from .assembly_edit import run_exchange

    return run_exchange(request, "reroute")


def alternatives(path, point, radius, gap):
    """Move one elbow or its adjacent pair, leaving the terminal directions fixed."""
    import numpy as np

    xyz = np.array(path, dtype=float)
    if len(xyz) < 4 or len(xyz) > 100:
        return
    bends = range(1, len(xyz) - 1)
    near = sorted(bends, key=lambda j: np.linalg.norm(xyz[j] - point))[:5]
    # Before a sweep both tangency lengths must fit on each straight.
    for mult in (1, 1.2, 1.5):
        fresh = xyz.copy()
        for j, k in [(1, 0), (-2, -1)]:
            ray = xyz[j] - xyz[k]
            size = np.linalg.norm(ray)
            if size < 1e-6:
                return
            fresh[j] = xyz[k] + ray * (max(size, mult * radius + 0.2) / size)
        sets = (
            [()]
            + [(i,) for i in near if 1 < i < len(xyz) - 2]
            + [(i, i + 1) for i in near if 1 < i < len(xyz) - 3]
        )
        for group in sets:
            options = (
                [(0, 0, 0)] if not group else [v for v in product((-1, 0, 1), repeat=3) if any(v)]
            )
            unit = np.array(options, dtype=float)
            unit /= np.maximum(1, np.linalg.norm(unit, axis=1))[:, None]
            for step in (
                [0]
                if not group
                else sorted({gap, 2 * gap, radius * 0.35, radius * 0.65, radius, 1.5 * radius})
            ):
                p = np.tile(fresh, (len(unit), 1, 1))
                for j in group:
                    p[:, j] += step * unit
                lines = np.diff(p, axis=1)
                lens = np.linalg.norm(lines, axis=2)
                u = lines / np.maximum(lens[:, :, None], 1e-10)
                dot = (u[:, 1:] * u[:, :-1]).sum(axis=2).clip(-1, 1)
                cut = np.pad(
                    radius * np.sqrt((1 - dot) / np.maximum(1 + dot, 1e-12)), ((0, 0), (1, 1))
                )
                good = np.all(lens > cut[:, 1:] + cut[:, :-1] + 0.01, axis=1)
                yield from p[good]


def propose(scene, report, row, samples, point, req):
    import numpy as np
    from scipy.spatial import cKDTree

    from .wire_conductors import sweep

    name = row["name"]
    original = np.asarray(row["waypoints_mm"])
    w = row["od_mm"] / 2
    other = [r for r in report["routes"] if r["name"] != name and r["name"] in samples]
    neighbours = [(cKDTree(samples[r["name"]]), r["od_mm"] / 2) for r in other]
    near = [k for k in scene.ids if k not in (row["source"], row["target"])]
    boxes = scene.boxes[[scene.ids.index(k) for k in near]]
    scored = []
    for v in alternatives(original, point, req.bend_mm, req.clearance_mm):
        # Rank inexpensive chords. Only exact swept solids can pass.
        change = np.linalg.norm(v - original, axis=1)
        cost = change.sum() + float(change @ np.linalg.norm(original - point, axis=1)) / max(
            10, req.bend_mm * 4
        )
        if len(boxes):
            pts = np.linspace(v[1:-2], v[2:-1], 8).reshape(-1, 3)
            if len(pts):
                d = np.maximum(0, np.maximum(boxes[:, None, :3] - pts, pts - boxes[:, None, 3:]))
                cost += 5 * max(0, w + req.clearance_mm - np.linalg.norm(d, axis=-1).min())
        scored.append((cost, v))
    seen = set()
    for _, path in sorted(scored, key=lambda a: a[0]):
        key = path.round(6).tobytes()
        if key in seen:
            continue
        if len(seen) >= 120:
            break
        seen.add(key)
        try:
            solid, pts, spans, info = sweep(path, req.bend_mm, 2 * w)
            if any(
                tree.query(pts)[0].min() < r + w + req.clearance_mm - 0.01 for tree, r in neighbours
            ):
                continue
            band = w + req.clearance_mm + 0.02
            keys = scene.nearby(pts.min(0) - band, pts.max(0) + band)
            gap = float("inf")
            for k in keys:
                if k in (row["source"], row["target"]):
                    if abs(solid.intersect(scene.body(k)).Volume()) > 1e-4:
                        break
                    continue
                dist = solid.distance(scene.body(k))
                if not math.isfinite(dist) or dist < req.clearance_mm:
                    break
                gap = min(gap, dist)
            else:
                # Include bodies just beyond the clearance band when measuring a pass.
                for k in scene.nearby(pts.min(0) - band * 3, pts.max(0) + band * 3):
                    if k in near and k not in keys:
                        gap = min(gap, solid.distance(scene.body(k)))
                return solid, pts, spans, info, len(seen), gap
        except (ValueError, RuntimeError, ArithmeticError):
            continue
    raise ValueError(
        "No local detour passed the bend and space checks. Move a support or change the corridor. The previous design is unchanged."
    )


def repair(request):
    import numpy as np

    from .assembly_edit import installed, revision, signed_tree
    from .design_review import local_handle
    from .electrical import AssemblyWiring
    from .wire_conductors import sweep
    from .wire_diagram import diagram
    from .wire_install import installation
    from .wire_layout import Scene
    from .wire_motion import analyze
    from .wire_publish import publish, screen
    from .wire_supports import supports

    manifest, report = signed_tree(local_handle(request.run), "wire-review.json")
    if manifest["sha256"]["wire-review.json"] != request.report_sha256:
        raise ValueError("The wiring report changed. Reopen it and mark the run again.")
    previous = report["routes"]
    row = next((r for r in previous if r["name"] == request.wire), None)
    if not row or request.trace_index >= len(row.get("trace_mm", [])):
        raise ValueError("Select a modeled wire on a recent pin harness.")
    if len(previous) > 16 or any(r.get("blocked") or r.get("loop_mm") for r in previous):
        raise ValueError(
            "Choose a fully routed section with up to 16 wires and no fixed service loops."
        )
    base = manifest.get("base")
    req = AssemblyWiring(
        **({"base": base} if base else {"source": report["source"]}), **report["settings"]
    )
    if req.action != "harness" or not req.pins:
        raise ValueError("Use a pin-defined harness.")
    tree = revision(base)[1] if base else installed(req.source)
    if len(tree["instances"]) > 100:
        raise ValueError("Select a smaller assembly for the full static check.")
    scene = Scene(tree)
    samples = {}
    for r in previous:
        solid, pts, spans, _ = sweep(
            np.array(r["waypoints_mm"]), r.get("bend_mm") or req.bend_mm, r["od_mm"]
        )
        key = r["name"]
        samples[key] = pts
        scene.added[key] = solid
        scene.spans[key] = spans
    point = row["trace_mm"][request.trace_index]
    old_surface = next(
        (k for k in scene.ids if any(i.startswith(k + " within ") for i in row.get("review", []))),
        None,
    )
    old_gap = scene.added[row["name"]].distance(scene.body(old_surface)) if old_surface else None
    solid, pts, spans, info, tries, gap = propose(scene, report, row, samples, point, req)
    name = request.wire
    proof = {
        "original": request.run,
        "wire": name,
        "marked_mm": point,
        "tested": tries,
        "old_bend_mm": row["bend_mm"],
        "old_gap_mm": round(old_gap, 3) if old_gap is not None else None,
        "rechecked_gap_mm": round(solid.distance(scene.body(old_surface)), 3)
        if old_surface
        else None,
        "before": row.get("review", []),
        "old_length_mm": row["length_mm"],
        "old_trace_mm": row["trace_mm"],
        "new_gap_mm": round(gap, 3) if math.isfinite(gap) else None,
    }
    scene.added[name], scene.spans[name], samples[name] = solid, spans, pts
    row.update(info)
    report["mounts"] = []
    for r in previous:
        r.pop("review", None)
        if r.get("extra_mm"):
            r["review"] = ["Extra length counted for reach only. No service loop geometry."]
        if (r.get("bend_mm") or req.bend_mm) < req.bend_mm - 0.001:
            r.setdefault("review", []).append("Bend below requested radius")
    screen(scene, report, samples)
    if req.supports:
        supports(scene, report, rerouted=name)
    report["motion"] = analyze(scene, report, samples, req)
    installation(scene, report, samples, req)
    proof.update(
        bend_mm=row["bend_mm"],
        length_mm=row["length_mm"],
        issues=row.get("review", []),
        flags=row["motion_flags"],
        poses=row["restraints"]["poses"],
    )
    proof["clear"] = not (
        proof["issues"]
        or proof["flags"]
        or row["restraints"]["short_mm"]
        or any(name in pair["ids"] for pair in report["fit"]["overlaps"])
        or any(name in pair for pair in report["fit"]["unresolved"])
    )
    proof["remaining"] = sum(
        bool(r.get("review") or r.get("motion_flags")) for r in previous if r != row
    )
    report["repair"] = proof
    diagram(report)
    result = publish(scene, report, req)
    return {
        "run": result["handle"].split(".")[0],
        "handle": result["handle"],
        "repair": proof,
        "summary": report["summary"],
    }
