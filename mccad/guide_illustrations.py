"""Match straight rectangular joints to actual cuts in the resolved CAD plan."""

from dataclasses import dataclass
from math import isclose

EPS = 1e-6
Bounds = tuple[tuple[float, float], ...]


def bounds(feature, pose):
    """Only axis-aligned stock, including quarter turns. Never fit a box to a mesh."""
    if feature.get("op") not in ("box", "rectangle_extrude"):
        return None
    size = list(feature["size"])
    if feature["op"] == "rectangle_extrude":
        size.append(feature["height"])
    start = feature.get("origin", [0, 0, 0])
    result = []
    for offset, row in zip(pose["origin"], pose["rotation"], strict=True):
        axis = max(range(3), key=lambda i: abs(row[i]))
        if any(abs(x) > 1e-9 for i, x in enumerate(row) if i != axis):
            return None
        if not isclose(abs(row[axis]), 1.0) or size[axis] <= EPS:
            return None
        lo = offset + row[axis] * start[axis]
        hi = lo + row[axis] * size[axis]
        result.append((min(lo, hi), max(lo, hi)))
    return tuple(result)


@dataclass(frozen=True)
class Seat:
    receiver: str
    moving: str
    face: str
    anchor: tuple[float, ...]


def match(stock, cut, part):
    """Require an end fully inside one open pocket and seated on its blind floor."""
    contact = [(max(a, c), min(b, d)) for (a, b), (c, d) in zip(stock, part)]
    if any(b - a <= EPS or a < c - EPS or b > d + EPS for (a, b), (c, d) in zip(contact, cut)):
        return
    for axis, (lo, hi) in enumerate(stock):
        for side, sign in enumerate((-1, 1)):
            mouth = stock[axis][side]
            floor = cut[axis][1 - side]
            if not (
                lo + EPS < floor < hi - EPS
                and sign * (cut[axis][side] - mouth) >= -EPS
                and sign * (part[axis][side] - mouth) > EPS
                and abs(part[axis][1 - side] - floor) <= EPS
            ):
                continue
            if any(
                part[i][0] < stock[i][0] - EPS or part[i][1] > stock[i][1] + EPS
                for i in range(3)
                if i != axis
            ):
                continue
            point = []
            for i, ((a, b), (c, d)) in enumerate(zip(stock, contact)):
                # Aim near the exposed end of a long channel, clear of its raised insert.
                fraction = 0.5
                if d - c > 0.8 * (b - a) and i == 1:
                    fraction = 0.85 if axis == 2 and not side else 0.15
                point.append(float(side) if i == axis else (c + fraction * (d - c) - a) / (b - a))
            yield sign, axis, tuple(point)


def seats(plan, items):
    model = plan.get("model", {})
    features = model.get("features", {})
    placements = plan.get("placements", {})
    solids = {}
    pockets = []
    for row in items:
        for key in row["occurrences"]:
            pose = placements.get(key)
            if not pose:
                continue
            part = model.get("occurrences", {}).get(key, {}).get("part")
            body = model.get("parts", {}).get(part, {}).get("body")
            shape = features.get(body, {})
            if shape.get("op") != "feature_stack":
                if box := bounds(shape, pose):
                    solids[key] = box
                continue
            stock = bounds(features.get(shape["base"], {}), pose)
            if not stock:
                continue
            ops = [s["operation"] for s in shape["steps"] if not s.get("suppressed")]
            if any(op["kind"] not in {"cut", "fillet"} for op in ops):
                continue
            for op in ops:
                if op["kind"] == "cut" and (tool := bounds(features.get(op["tool"], {}), pose)):
                    pockets.append((key, stock, tool))
    # Large assemblies still have the ordinary BOM, coverage and scope checks.
    if len(pockets) * len(solids) > 100000:
        return []
    matches = {}
    for receiver, stock, cut in pockets:
        for moving, part in solids.items():
            for sign, axis, point in match(stock, cut, part):
                face = ("-" if sign < 0 else "+") + "XYZ"[axis]
                matches.setdefault(moving, []).append(Seat(receiver, moving, face, point))
    return [v[0] for v in matches.values() if len(v) == 1]


def targets(joints):
    ordered = sorted(joints, key=lambda j: j.anchor)
    lateral = len(ordered) == 2 and ordered[0].anchor[0] < 0.5 < ordered[1].anchor[0]
    for n, joint in enumerate(ordered):
        label = ("Left groove", "Right groove")[n] if lateral else f"Seat {n + 1}"
        yield {"occurrence": joint.receiver, "label": label, "anchor": list(joint.anchor)}
