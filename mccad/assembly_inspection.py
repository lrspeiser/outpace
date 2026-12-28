"""Reopen the exact published STEP in an isolated worker. No reference assembly needed."""

import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .api import worker
from .assembly_edit import Handle
from .delivery import signed_bytes
from .packages import verified_manifest
from .validation import Strict


class InspectAssembly(Strict):
    handle: Handle


def _occurrences(solids, properties):
    """Match only unambiguous native centers. Keep anonymous STEP indices otherwise."""
    entries = properties.get("occurrences", {})
    if entries and len(entries) == len(solids):
        remaining = dict(entries)
        result = {}
        for solid in solids:
            import math

            point = solid.Center().toTuple()
            names = [
                name
                for name, row in remaining.items()
                if len(row.get("center_mm", [])) == 3 and math.dist(row["center_mm"], point) < 1e-5
            ]
            if len(names) != 1:
                break
            name = names[0]
            del remaining[name]
            result[name] = solid
        if not remaining:
            return result, "occurrence"
    return {f"solid_{n}": solid for n, solid in enumerate(solids, 1)}, "STEP solid"


def headline(summary):
    if summary["invalid"]:
        return "Invalid solids · " + ", ".join(summary["invalid"][:3])
    if summary["status"] == "incomplete":
        return "Incomplete check · " + (
            "inspect " + ", ".join(summary["unresolved"][0][:-1])
            if summary["unresolved"]
            else "select a smaller assembly"
        )
    if summary["positive_volume_pairs"]:
        a, b, _ = summary["largest_mm3"][0]
        return f"Check overlap · {a} and {b}"
    if offsets := summary["possible_axis_offsets_move_first_xyz_mm_and_axis_count"]:
        a, b, _, _ = offsets[0]
        return f"Check alignment · {a} and {b}"
    if summary["contact_groups"] > 1:
        return f"{summary['contact_groups']} separate groups · check mounting or intended clearance"
    if alternatives := summary["other_concentric_seats_part_trial_shift_xyz_mm_neighbors"]:
        return f"Confirm mounting position · {alternatives[0][0]}"
    if polar := summary["direction_sensitive_check_ends_against_drawing"]:
        return "Check which end faces outward · " + polar[0]["part"]
    if phase := summary["check_side_or_phase_not_resolved_by_concentric_fit"]:
        return "Check the seated side and orientation · " + phase[0]
    return "No issues flagged in the static fit screen"


def inspect_solids(solids, properties):
    from .assembly_verifier import verify

    if not solids:
        raise ValueError("No solids in this STEP")
    if len(solids) > 1024:
        raise ValueError("Select a smaller assembly of up to 1024 solids")
    if len(solids) > 96:
        # Pairwise contact and seat inference do not scale to large models.
        # Reopen every solid and bound the exact interference pass separately.
        from .solids import collisions

        bodies, labels = _occurrences(solids, properties)
        if not all(s.isValid() for s in solids):
            raise ValueError("Invalid solid in reopened STEP")
        hits = collisions(bodies)
        count = len(hits)
        return {
            "summary": {
                "status": "review" if count else "screened",
                "headline": f"STEP · {len(solids)} solids · {count} static overlaps",
                "scope": "Positive-volume interference above 0.000001 mm³ only, including reference solids. Contacts, alignment, motion and strength not tested.",
                "solids": len(solids),
                "labels": labels,
                "pairs_screened": len(solids) * (len(solids) - 1) // 2,
                "positive_volume_pairs": count,
                "largest_mm3": [
                    [h["a"], h["b"], h["volume_mm3"]]
                    for h in sorted(hits, key=lambda h: -h["volume_mm3"])[:10]
                ],
            }
        }
    bodies, labels = _occurrences(solids, properties)
    report = verify(bodies)
    report["summary"].update(
        headline=headline(report["summary"]), labels=labels, solids=len(solids)
    )
    return report


def measure(root, focus=None):
    import cadquery as cq

    from .packages import save

    step = root / "assembly.step"
    source = root / "properties.json"
    props = json.loads(source.read_bytes()) if source.exists() else {}
    solids = cq.importers.importStep(str(step)).solids().vals()
    if focus:
        from .mount_move import inspect_mount

        report = inspect_solids(solids, props)
        mounts = inspect_mount(solids, props, focus)["summary"]
        summary = report["summary"]
        summary.update(post=mounts["post"], gaps_mm=mounts["gaps_mm"], mount_scope=mounts["scope"])
        summary["headline"] += " · " + mounts["headline"].removeprefix("STEP · ")
    else:
        report = inspect_solids(solids, props)
    report["summary"]["step_sha256"] = hashlib.sha256(step.read_bytes()).hexdigest()
    save(root, "assembly-verification.json", report)


def inspect_folder(root, focus=None):
    args = [json.dumps(focus)] if focus else []
    worker("assembly_inspection", root, *args, timeout_s=90)
    return json.loads((root / "assembly-verification.json").read_bytes())["summary"]


def inspect_bundle(request: InspectAssembly):
    root, manifest, _, _ = verified_manifest(request.handle)
    with TemporaryDirectory() as stage:
        folder = Path(stage)
        for key in ("assembly.step", "properties.json"):
            if key == "assembly.step" or key in manifest["sha256"]:
                (folder / key).write_bytes(signed_bytes(root, manifest, key))
        summary = inspect_folder(folder)
        return {"run": request.handle.split(".")[0], "assembly_check": summary}


if __name__ == "__main__":
    measure(Path(sys.argv[1]), json.loads(sys.argv[2]) if len(sys.argv) > 2 else None)
