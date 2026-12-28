"""Build a reviewable occurrence move without rewriting a repeated part in place."""

import math
from copy import deepcopy
from uuid import uuid4


def move(source, occurrence, delta):
    """World translations, with conservative recognition of simple drilled stacks."""
    if (
        len(delta) != 3
        or not all(math.isfinite(d) and abs(d) <= 1000 for d in delta)
        or not any(delta)
    ):
        raise ValueError("Supply the nonzero XYZ drag in mm")
    if source.get("kind") != "custom.v1" or source.get("swerve"):
        raise ValueError("Use the source family's edit tools for this design")
    result = deepcopy(source)
    g = result["graph"]
    parts, features, instances = g["parts"], g["features"], g["occurrences"]
    if g.get("unit") != "mm" or occurrence not in instances:
        raise ValueError("Select an editable occurrence on the displayed mm model")
    item = instances[occurrence]
    if item.get("role", "product") != "product":
        raise ValueError("Only product parts can move")
    if g.get("joints") or g.get("constraints"):
        raise ValueError("Use the assembly constraints to position this part")
    frame = item.get("frame")
    while frame:
        parent = g["frames"][frame]
        if parent.get("rotation"):
            raise ValueError("Use a frame-aware placement edit for this rotated group")
        frame = parent.get("parent")
    start = item["origin"]
    item["origin"] = [x + d for x, d in zip(start, delta)]
    rod = features[parts[item["part"]]["body"]]
    holes = {}
    if rod["op"] != "cylinder" or item.get("rotation") or delta[2]:
        return result, holes
    x, y, z = (a + b for a, b in zip(start, rod["origin"]))

    def unique(table, suffix):
        i = 1
        while f"refit_{suffix}{i}" in table:
            i += 1
        return f"refit_{suffix}{i}"

    for name, other in instances.items():
        if (
            name == occurrence
            or other.get("frame") != item.get("frame")
            or other.get("rotation")
            or other.get("role", "product") != "product"
        ):
            continue
        definition = parts[other["part"]]
        root = definition["body"]
        chain = []
        cuts = []
        ox, oy, oz = other["origin"]
        while features[root]["op"] == "cut":
            node = features[root]
            tool = features[node["tool"]]
            if tool["op"] == "cylinder":
                a, b, c = tool["origin"]
                if math.hypot(ox + a - x, oy + b - y) < 1e-6 and max(oz + c, z) < min(
                    oz + c + tool["height"], z + rod["height"]
                ):
                    cuts.append(root)
            chain.append(root)
            root = node["stock"]
        if not cuts:
            continue
        stock = features[root]
        if len(cuts) != 1 or stock["op"] != "box" or result.get("profile_rules"):
            raise ValueError(f"Review the mounting geometry of {name} separately")
        bore = features[features[cuts[0]]["tool"]]
        radius = bore["radius"]
        bx, by, bz = stock["origin"]
        w, h, t = stock["size"]
        a, b, c = bore["origin"]
        a += delta[0]
        b += delta[1]
        wall = min(a - bx, bx + w - a, b - by, by + h - b) - radius
        if (
            wall <= 1e-6
            or radius < rod["radius"]
            or c > bz
            or c + bore["height"] < bz + t
            or z > oz + bz + 1e-6
            or z + rod["height"] < oz + bz + t - 1e-6
        ):
            raise ValueError(f"That move would break through an edge or leave {name} unsupported")
        for other_cut in chain:
            obstacle = features[features[other_cut]["tool"]]
            # A subtraction fits entirely inside its stock. Use that conservative envelope.
            while obstacle["op"] == "cut":
                obstacle = features[obstacle["stock"]]
            if other_cut == cuts[0]:
                continue
            if obstacle["op"] == "box":
                u, v, _ = obstacle["origin"]
                dx, dy, _ = obstacle["size"]
                wall = min(
                    wall, math.hypot(max(0, u - a, a - u - dx), max(0, v - b, b - v - dy)) - radius
                )
                continue
            if obstacle["op"] != "cylinder":
                raise ValueError(f"Review the nearby cuts in {name} separately")
            u, v, _ = obstacle["origin"]
            wall = min(wall, math.hypot(a - u, b - v) - radius - obstacle["radius"])
        if wall <= 1e-6:
            raise ValueError(f"The new hole would run into another cut in {name}")
        # Clone only the changed path. Original tools and part definitions can
        # be shared with other occurrences and must stay byte-for-byte intact.
        head = features[cuts[0]]["stock"]
        for old in reversed(chain[: chain.index(cuts[0]) + 1]):
            cut = dict(features[old], stock=head)
            if old == cuts[0]:
                tool_id = unique(features, "bore")
                features[tool_id] = dict(bore, origin=[a, b, c])
                cut["tool"] = tool_id
            head = unique(features, "cut")
            features[head] = cut
        part = unique(parts, "plate")
        parts[part] = dict(definition, body=head)
        other["part"] = part
        holes[name] = {
            "radial_gap_mm": round(radius - rod["radius"], 6),
            "min_plan_wall_mm": round(wall, 6),
        }
    return result, holes


def command(context, occurrence, delta):
    from .design_review import project
    from .project_parts import json_file, stored_result
    from .revisions import Read, Write, load

    if not context.viewed_run:
        raise ValueError("Open the CAD version you dragged first")
    root, manifest = stored_result(context.viewed_run)
    if project(root, manifest) != (context.project, context.branch):
        raise ValueError("The displayed model belongs to another project or branch")
    if manifest["status"] == "preview":
        original = json_file(root, manifest, "command.json", {})
        if manifest.get("base") != context.base:
            raise ValueError("The branch changed. Open the current design before moving it")
    elif manifest.get("revision") and manifest["revision"] == context.base:
        original = load(Read(project=context.project, branch=context.branch, revision=context.base))
    else:
        raise ValueError("Open the current editable model")
    source = original.get("source") or json_file(root, manifest, "source.json", {})
    revised, holes = move(source, occurrence, delta)
    metadata = deepcopy(original.get("metadata"))
    if metadata and holes:
        # Keep make/buy and material settings on the newly independent plates.
        for group in ("procurement", "materials"):
            rules = (metadata.get(group) or {}).get("parts", {})
            for name in holes:
                old = source["graph"]["occurrences"][name]["part"]
                new = revised["graph"]["occurrences"][name]["part"]
                if old in rules:
                    rules[new] = deepcopy(rules[old])
    return Write(
        project=context.project,
        branch=context.branch,
        base=context.base,
        key="drag-" + uuid4().hex,
        source=revised,
        metadata=metadata,
    ), holes


def inspect_mount(solids, properties, focus):
    """Reopen STEP and measure the new post against every mate, independently of the CSG."""
    entries = properties["occurrences"]
    post, *mates = focus
    centers = [s.Center().toTuple() for s in solids]

    def identify(name):
        target = entries[name]["center_mm"]
        hits = [s for s, c in zip(solids, centers) if math.dist(c, target) < 1e-5]
        if len(hits) != 1 or not hits[0].isValid():
            raise ValueError("No unique STEP match for " + name)
        return hits[0]

    body = identify(post)
    gaps = {}
    for name in mates:
        target = identify(name)
        distance = body.distance(target)
        if not math.isfinite(distance):
            raise ValueError("Could not check " + name)
        gaps[name] = round(distance, 6)
    least = min(gaps.values())
    return {
        "summary": {
            "status": "scoped",
            "scope": "Moved post and matching mounts only",
            "headline": f"STEP · {len(mates)} mounts measured · smallest gap {least:g} mm",
            "post": post,
            "gaps_mm": gaps,
            "solids": len(solids),
        }
    }


def guidance(request):
    if "Drag from the displayed CAD" not in getattr(request, "text", ""):
        return ""
    return (
        "\nFor the current drag, use refit_move first with the exact occurrence and XYZ offset. "
        "It produces the final CAD option. Do not repeat the move or ask for dimensions. "
        "Explain what was moved and how many mounts changed. Check the issues and measured "
        "gaps, flag thin walls, distinguish whole-model interference from scoped STEP checks. "
        "Never claim untested mounts, motion or strength passed. Keep the result concise.\n"
    )
