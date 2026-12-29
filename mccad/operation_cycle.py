"""Continuous rigid travel checked in sequence on the signed scene, including supplier groups."""

import json
import sys
from pathlib import Path

from pydantic import Field

from .travel import Motion
from .validation import Strict


class Stage(Strict):
    name: str = Field(min_length=1, max_length=80)
    motion: Motion
    required: float = Field(description="Signed full stroke in mm or degrees")
    support: list[list[str]] = Field(
        default_factory=list,
        max_length=24,
        description="Named pairs requiring support at the endpoint",
    )
    release_after: list[str] = Field(
        default_factory=list,
        max_length=24,
        description="Payload IDs to leave on a stationary support after this stroke. Each needs a verified endpoint support pair. Released loads remain collision obstacles.",
    )


def linked_members(plan, detail, motion):
    """Carry every attached supplier solid along with its mount, even without proxies."""
    members = set(motion.resolve(plan))
    secondary = set(motion.secondary(plan))
    frames = plan["model"].get("frames", {})

    def attached(frame, parent):
        while frame and parent:
            if frame == parent:
                return True
            frame = frames[frame].get("parent")
        return False

    for instance, link in plan.get("links", {}).items():
        proxies = set(link["replaces"])
        placed = {k for k, row in detail["instances"].items() if row["instance"] == instance}
        for frame, selected in ((motion.frame, members), (motion.secondary_frame, secondary)):
            if not frame:
                continue
            mounted = attached(link.get("frame"), frame)
            if (mounted or proxies & selected) and not proxies <= selected:
                raise ValueError(f"Use explicit supplier groups for partial motion of {instance}")
            if mounted or proxies & selected:
                selected.update(placed)
    return members & detail["instances"].keys(), secondary & detail["instances"].keys()


def check(folder):
    import cadquery as cq

    from . import exchange
    from .packages import save
    from .solids import extents, location
    from .travel_check import Hinge, check_pairs, transform, volume

    plan = json.loads((folder / "plan.json").read_bytes())
    detailed = (folder / "linked.json").is_file()
    detail = json.loads((folder / "linked.json").read_bytes()) if detailed else {}
    stages = [Stage.model_validate(s) for s in json.loads((folder / "cycle.json").read_bytes())]
    names = set(detail["instances"] if detailed else plan["model"]["occurrences"])
    shapes = {}
    for _, _, path, pose, shape in exchange.components(exchange.read(folder / "scene.step", {})):
        key = next((k for k in reversed(path) if k in names), None)
        if not key or key in shapes or len(shape.Solids()) != 1:
            raise ValueError(f"Unresolved motion body at {path}")
        shapes[key] = shape.Solids()[0].moved(pose)
    if shapes.keys() != names:
        raise ValueError("Motion scene differs from the checked assembly")
    poses = {
        k: exchange.placement(detail["instances"][k]["matrix"])
        if detailed
        else location(plan["placements"][k])
        for k in shapes
    }

    def save_pose(number, label):
        frames = {}
        for key, loc in poses.items():
            rows = exchange.transform(loc)[:3]
            frames[key] = {"origin": [r[3] for r in rows], "rotation": [r[:3] for r in rows]}
        save(
            folder,
            f"pose-{number}.json",
            {
                "name": label,
                "bounds_mm": {k: extents(v) for k, v in shapes.items()},
                "frame": {"at_s": elapsed, "poses": frames},
            },
        )

    elapsed = 0.0
    save_pose(0, "Initial pose")
    results = []
    parked = {}
    for stage in stages:
        motion = stage.motion
        if motion.frame:
            if detailed:
                members, secondary = linked_members(plan, detail, motion)
            else:
                members = set(motion.resolve(plan))
                secondary = set(motion.secondary(plan))
        else:
            members = set()
            secondary = set()
            for moving in motion.moving:
                if moving in names:
                    members.add(moving)
                    continue
                group = {
                    k
                    for k, g in detail.get("groups", {}).items()
                    if detail["instances"][k]["instance"] + "__" + g == moving
                }
                if not group:
                    raise ValueError(f"Unknown moving body or supplier group {moving}")
                members.update(group)
        if not motion.frame and members.intersection(parked):
            raise ValueError("A released payload must remain on its support for this cycle")
        members.difference_update(parked)
        secondary.difference_update(parked)
        if members.intersection(parked.values()):
            raise ValueError("A released payload needs a stationary support")
        if motion.secondary_frame and (not secondary or secondary == members):
            raise ValueError("Release leaves no distinct secondary motion group")
        releasing = {}
        for key in stage.release_after:
            if (
                key not in members
                or plan["model"]["occurrences"].get(key, {}).get("role") != "payload"
            ):
                raise ValueError("Release a moving payload occurrence only")
            for pair in stage.support:
                if (
                    len(pair) == 2
                    and key in pair
                    and (other := pair[1 - pair.index(key)]) not in members
                ):
                    releasing[key] = other
                    break
            else:
                raise ValueError("Release needs an endpoint support pair with a stationary body")
        if not members or not names - members:
            raise ValueError("Choose moving and stationary parts of this scene")
        result = check_pairs(shapes, sorted(members), motion, secondary=secondary)
        joint = motion.joint
        travel = joint.travel_deg if isinstance(joint, Hinge) else joint.travel_mm
        gaps = [
            (i["gap_bound_mm"], p["pair"])
            for p in result["pairs"]
            for i in p.get("intervals", [])
            if i.get("gap_bound_mm") is not None
        ]
        row = {
            "name": stage.name,
            "unit": result["unit"],
            "coverage": "complete"
            if stage.required and travel / stage.required >= 1 - 1e-10
            else "partial",
            "required": stage.required,
            "interval": [0, travel],
            "status": result["status"],
            "witness": result["witness"],
            "limiting_lower_bound_mm_and_pair": min(gaps) if gaps else None,
            "certified": result["certified_pairs"],
            "total": result["total_pairs"],
            "endpoint_support": [],
            "stationary_payloads": dict(parked),
        }
        results.append(row)
        if result["status"] != "clear":
            break
        if isinstance(joint, Hinge):
            pivot = cq.Location(tuple(joint.pivot_mm))
            rotation = cq.Location((0, 0, 0), tuple(joint.axis), travel)
            move = pivot * rotation * pivot.inverse
        for k in members:
            factor = 1 + motion.extra_travel_mm / travel if k in secondary else 1
            if not isinstance(joint, Hinge):
                move = cq.Location(tuple(v * travel * factor for v in joint.axis))
            poses[k] = move * poses[k]
            shapes[k] = transform(shapes[k], joint, factor)
        elapsed += motion.duration_s
        for pair in stage.support:
            if len(pair) != 2 or pair[0] == pair[1] or set(pair) - names:
                raise ValueError("Name two distinct bodies for a support contact")
            a, b = [shapes[k] for k in pair]
            gap = a.distance(b)
            ok = gap < 1e-5 and volume(a.intersect(b)) < 1e-6
            row["endpoint_support"].append({"pair": pair, "nominal_touch": ok, "gap_mm": gap})
            if not ok:
                row["status"] = "support missing"
        if row["status"] != "clear":
            break
        parked.update(releasing)
        row["released"] = releasing
        save_pose(len(results), stage.name)
    save(
        folder,
        "cycle-results.json",
        {
            "stages": results,
            "unreached": [s.name for s in stages[len(results) :]],
            "geometry": "linked scene" if detailed else "native scene",
            "scope": "Rigid intervals in sequence. Endpoint touch does not prove continuous load support, traction, compliance, wiring or dynamics.",
        },
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]))
