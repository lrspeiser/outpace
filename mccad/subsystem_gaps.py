"""Find the interfaces between independently edited solids for the joint sweep."""

from itertools import combinations, product

from .model_tree import feature_nodes


def edited_solids(before, after):
    """Include nested feature edits, repeated parts and mate-driven moves."""
    old, new = before["model"], after["model"]
    affected = {
        "feature." + name
        for name, feature in new["features"].items()
        if old["features"].get(name) != feature
    }
    dependents = {}
    for name, feature in new["features"].items():
        for node in feature_nodes(name, feature):
            for dependency in node["depends_on"]:
                dependents.setdefault(dependency, set()).add(node["id"])
    pending = list(affected)
    while pending:
        for key in dependents.get(pending.pop(), ()):
            if key not in affected:
                affected.add(key)
                pending.append(key)
    changed = set()
    for name, occurrence in new["occurrences"].items():
        key = occurrence["part"]
        part = new["parts"][key]
        if (
            old["occurrences"].get(name) != occurrence
            or old["parts"].get(key) != part
            or "feature." + part["body"] in affected
            or before["placements"].get(name) != after["placements"][name]
        ):
            changed.add(name)
    return sorted(changed)


def include_interfaces(required, edits):
    """Use remaining measurement slots without weakening any explicit requirement."""
    seen = {(r["first"], r["second"]) for r in required}
    measurements = []
    for left, right in combinations(edits, 2):
        for a, b in product(left, right):
            if a == b:
                continue
            key = tuple(sorted((a, b)))
            if key in seen:
                continue
            if len(seen) >= 128:
                return measurements, True
            seen.add(key)
            measurements.append({"first": key[0], "second": key[1], "minimum_mm": 0})
    return measurements, False


def describe_interfaces(report, observations, truncated):
    """A distance without a design requirement is evidence, never a passing test."""
    details = []
    for p in sorted(observations, key=lambda row: row["distance_mm"]):
        a, b = p["first"].replace("_", " "), p["second"].replace("_", " ")
        gap = p["distance_mm"]
        label = "Contact · confirm this is intended" if gap <= 1e-7 else f"{gap:.4g} mm gap"
        if not details:
            report["summary"] += " · " + label
        details.append(f"{label} · {a} × {b} · {p['at']}")
    if details:
        details.insert(0, "Between edited parts · no minimum specified for these pairs")
    if truncated:
        report["summary"] += " · partial gap coverage"
        details.append("128 pairs measured. Specify critical gaps to include them in the check.")
    report["details"] = details + report["details"]
