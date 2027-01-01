"""Geometry witnesses for fitting real conductors. Never modify the source STEP."""

import itertools

import cadquery as cq
import numpy as np

from .wire_motion import members, transform
from .wire_service import review


def label(scene, key):
    names = scene.rows[key].get("names") or []
    return next(
        (n[:90] for n in reversed(names) if n and n.upper() not in {"SOLID", "COMPOUND"}), key
    )


def direct_path(scene, row, a, b, remaining):
    """Test the wire's OD on a straight shortcut. This is not a proposed bore."""
    radius = row["od_mm"] / 2
    length = float(np.linalg.norm(b - a))
    result = {"distance_mm": round(length, 2), "through": [], "incomplete": False}
    if length < 1e-5:
        result["incomplete"] = True
        return result
    probe = None
    for key in scene.nearby(np.minimum(a, b) - radius, np.maximum(a, b) + radius):
        if key in (row["source"], row["target"]):
            continue
        box = np.asarray(scene.rows[key]["bounds"]).reshape(2, 3)
        # Cull by a segment/slab test before spending the bounded solid-intersection budget.
        low, high = 0.0, 1.0
        for i, delta in enumerate(b - a):
            if abs(delta) < 1e-10:
                if not box[0, i] - radius <= a[i] <= box[1, i] + radius:
                    high = -1.0
            else:
                x, y = (box[:, i] + np.array([-radius, radius]) - a[i]) / delta
                low, high = max(low, min(x, y)), min(high, max(x, y))
        if low > high:
            continue
        if remaining[0] <= 0 or len(result["through"]) >= 6:
            result["incomplete"] = True
            break
        remaining[0] -= 1
        meta = scene.tree["definitions"][scene.rows[key]["ref"]]
        if not meta["valid"] or meta["kind"] != "Solid":
            result["incomplete"] = True
            continue
        try:
            if probe is None:
                probe = cq.Solid.makeCylinder(radius, length, cq.Vector(*a), cq.Vector(*(b - a)))
            overlap = probe.intersect(scene.body(key))
            if overlap.Solids() and abs(overlap.Volume()) > 1e-4:
                pt = overlap.Solids()[0].Center()
                result["through"].append(
                    {
                        "id": key,
                        "part": label(scene, key),
                        "at_mm": [round(v, 2) for v in pt.toTuple()],
                    }
                )
        except (ValueError, RuntimeError, ArithmeticError):
            result["incomplete"] = True
    return result


def anchors(row, pts, pads, sweeps):
    """Lower bound on extra length needed in each fixed span. No assumed slack transfer."""
    lengths = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    stops = [(0, row["source"], row["start_pin"]), (len(pts) - 1, row["target"], row["end_pin"])]
    for pad in pads:
        if pad.get("obstacles") != []:
            continue
        station = int(np.linalg.norm(pts - pad["center_mm"], axis=1).argmin())
        stops.append((station, pad["host"], pad["name"]))
        pad["along_mm"] = round(float(lengths[station]), 1)
    stops.sort()
    deficit = 0.0
    study = None
    moving = False
    for (i, u, x), (j, v, y) in itertools.pairwise(stops):
        for name, group, poses in sweeps:
            if (u in group) == (v in group):
                continue
            moving = True
            for value, r, t in poses:
                p = r @ pts[i] + t if u in group else pts[i]
                q = r @ pts[j] + t if v in group else pts[j]
                need = float(np.linalg.norm(q - p) - (lengths[j] - lengths[i]))
                if need > max(0.1, deficit):
                    deficit = need
                    study = {"study": name, "at": value, "start": x, "end": y}
    return {
        "moving": moving,
        "poses": sum(len(p) for _, _, p in sweeps),
        "short_mm": round(deficit, 2),
        "worst": study,
    }


def installation(scene, report, samples, request):
    review(scene, report, samples)
    remaining = [256]
    sweeps = [
        (
            move.name,
            members(scene, move),
            [(p["value"], *transform(move, p["value"])) for p in result["poses"]],
        )
        for move, result in zip(request.motions, report["motion"])
    ]
    for row in report["routes"]:
        name = row["name"]
        row["from_part"] = label(scene, row["source"])
        row["to_part"] = label(scene, row["target"])
        a, b = (
            np.array(report["terminals"][row[pin]]["point_mm"], dtype=float)
            for pin in ("start_pin", "end_pin")
        )
        row["direct"] = direct_path(scene, row, a, b, remaining)
        if name not in samples:
            continue
        pts = samples[name]
        pads = [p for p in report["mounts"] if p["cable"] == name]
        row["restraints"] = anchors(row, pts, pads, sweeps)
        if row["restraints"]["short_mm"]:
            row.setdefault("review", []).append(
                "A fixed span cannot reach. Move the support or model a service loop and retest."
            )
        row["motion_flags"] = sorted(
            {flag for m in report["motion"] for flag in m["flags"].get(name, [])}
        )
        row["unmodeled_mm"] = row["extra_mm"]
        row["bend_target_mm"] = request.bend_mm
        row["clearance_target_mm"] = request.clearance_mm
        # Keep detail for the native route inset without returning the full collision cloud.
        row["trace_mm"] = (
            pts[np.linspace(0, len(pts) - 1, min(70, len(pts)), dtype=int)].round(2).tolist()
        )
    # Only the physical wire run receives these findings, never its parent bundle.
    rows = {r["name"]: r for r in report["routes"]}
    for path in report["service"]["paths"]:
        row = rows[path["cable"]]
        path["group"] = (row["start_pin"] + " → " + row["end_pin"])[:100]
        if row.get("restraints", {}).get("short_mm"):
            path.update(
                status="Check slack",
                action="Move the tie or model a longer loop and retest.",
                detail=row["review"][-1],
            )
        elif row.get("motion_flags") and path["status"] == "Try the fit":
            path.update(
                status="Check motion",
                action="Check the flagged poses before choosing a tie point.",
                detail=", ".join(row["motion_flags"]),
            )
    report["installation_basis"] = (
        "Direct tests the bare wire diameter between pin centers, excluding endpoint bodies. "
        "A crossing rules out the shortcut. Try routing around the obstruction before considering a new opening. "
        "A new passage needs connector, edge protection, structure and access review. No stock removed. "
        "Fixed-span reach uses clear candidate pads, sampled poses and modeled length only. "
        "Surplus route length is not free slack. Service access and pad attachment need physical checks."
    )
