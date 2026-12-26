"""Read-only check between the product and its modeled surroundings at one saved pose."""

import json
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .chat_iterations import ChatPreview, project_chat_preview


def project_environment_check(request: ChatPreview) -> dict[str, object]:
    """Measure actual STEP gaps or overlap against payload, tooling and surroundings in one visible pose. Static only. No edit or movement certification."""
    from .api import outputs, worker
    from .delivery import signed_bytes
    from .design_review import local_handle
    from .packages import verified_manifest

    project_chat_preview(request)
    root, manifest, *_ = verified_manifest(local_handle(request.run))
    plan = json.loads(signed_bytes(root, manifest, "plan.json"))
    groups(plan)
    with TemporaryDirectory(dir=outputs() / "v2") as folder:
        target = Path(folder)
        for name in ["assembly.step", "plan.json"] + [
            f"part-{k}.step" for k in plan["model"]["parts"]
        ]:
            (target / name).write_bytes(signed_bytes(root, manifest, name))
        worker("environment_check", target, timeout_s=120)
        result = json.loads((target / "fit.json").read_bytes())
        if result["overlap_count"]:
            outcome = f"{result['overlap_count']} overlapping pairs"
        elif result["contact_count"]:
            outcome = f"{result['contact_count']} touching pairs, no solid overlap"
        else:
            outcome = f"Closest gap {result['surface_distance_mm']:.5g} mm, no solid overlap"
        return {
            "summary": f"{manifest.get('label') or 'Saved position'} · {outcome}",
            "run": request.run,
            "pose": manifest.get("label"),
            "step_sha256": manifest["sha256"]["assembly.step"],
            "scope": "Static STEP position only. Motion, forces and real operation remain unverified.",
            **result,
        }


def groups(plan):
    roles = {k: v.get("role", "product") for k, v in plan["model"]["occurrences"].items()}
    product = [k for k, role in roles.items() if role == "product"]
    outside = [k for k, role in roles.items() if role in {"payload", "surroundings", "tooling"}]
    if not product or not outside:
        raise ValueError("Model the product and at least one separate environment object first.")
    if len(product) * len(outside) > 200_000:
        raise ValueError("Select a smaller assembly to check the environment.")
    return product, outside


def measure(plan, objects):
    from .solids import extents
    from .travel_check import volume

    product, outside = groups(plan)
    bounds = {k: extents(objects[k]) for k in product + outside}

    def lower(a, b):
        return math.hypot(*(max(0, a[i] - b[i + 3], b[i] - a[i + 3]) for i in range(3)))

    best = math.inf
    nearest = None
    overlaps, touching = [], []
    pairs = sorted((lower(bounds[a], bounds[b]), a, b) for a in product for b in outside)
    for bound, a, b in pairs:
        if bound > best + 1e-6:
            break
        gap = objects[a].distance(objects[b])
        if not math.isfinite(gap) or gap < 0:
            raise ValueError("Unresolved surface distance")
        if gap < best:
            nearest, best = [a, b], gap
        # A fully enclosed solid can have a nonzero *surface* distance.
        if bound <= 1e-6:
            common = volume(objects[a].intersect(objects[b]))
            if not math.isfinite(common):
                raise ValueError("Unresolved intersection")
            if common > 1e-6:
                overlaps.append({"pair": [a, b], "volume_mm3": common})
            elif gap <= 1e-6:
                touching.append([a, b])
    return {
        "status": "overlap" if overlaps else "contact" if touching else "gap",
        "pairs": len(pairs),
        "overlap_count": len(overlaps),
        "overlaps": overlaps[:12],
        "contact_count": len(touching),
        "contacts": touching[:12],
        "nearest": nearest,
        "surface_distance_mm": best,
    }


if __name__ == "__main__":
    from .travel_check import reopen

    root = Path(sys.argv[1])
    plan = json.loads((root / "plan.json").read_bytes())
    _, objects = reopen(root, plan)
    (root / "fit.json").write_text(json.dumps(measure(plan, objects), allow_nan=False))
