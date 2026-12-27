"""Rebuild the Daylight enclosure and inspect the actual KiCad laminate in place."""

import csv
import json
import tempfile
from itertools import combinations
from pathlib import Path

import cadquery as cq
import numpy as np

from mccad import eda
from mccad.assembly_assets import glb
from mccad.pcb_geometry import board_solid

SCREWS = [(0, 52), (0, -51), (50, -6), (-50, -6)]


def box(x, y, z, w, d, h):
    return cq.Solid.makeBox(w, d, h, (x - w / 2, y - d / 2, z))


def cyl(x, y, z, r, h):
    return cq.Solid.makeCylinder(r, h, (x, y, z))


def lamp(board_folder, base_only=False):
    # Z is up. Board origin is the top-left corner as seen from above.
    floor = cyl(0, 0, 0, 61, 3)
    for y in (-7.1, 27.1):
        floor = floor.fuse(box(0, y, 3, 54, 1.35, 5))
    # Two pairs of registration stops. Leave space under the solder joints.
    for x in (-29.3, 29.3):
        for y in (-4, 24):
            floor = floor.fuse(box(x, y, 3, 1.7, 7, 7))
    for y in (-9, 29):
        floor = floor.fuse(box(0, y, 3, 12, 1.5, 7))
    for x in (-24, -16):
        floor = floor.cut(box(x, 43, -1, 3, 4, 6))
    shell = cyl(0, 0, 3, 61, 32).cut(cyl(0, 0, 2, 58, 30))
    shell = shell.cut(box(-20, 55, 2, 6, 12, 9))
    for x, y in SCREWS:
        floor = floor.cut(cyl(x, y, -1, 1.8, 6))
        shell = shell.fuse(cyl(x, y, 3, 4.5, 29)).cut(cyl(x, y, 2, 1.3, 14))
    shell = shell.cut(
        box(-43, 11, 31, 16.7, 18.7, 6), box(-10, -27, 31, 30, 12, 6), cyl(30, -20, 31, 4.2, 6)
    )
    parts = {"base": floor, "housing": shell}
    board, missing = board_solid(eda.board_model(board_folder), [27.94, 27.78])
    assert not missing
    parts.update(
        {
            "controller": board.translate((0, 0, 8)),
            "socket_and_mcu": box(0, 10, 9.6, 11, 11, 11),
            "screen": box(-10, -27, 26, 36, 21, 6),
            "dial": cyl(30, -20, 18, 9, 14).fuse(
                cyl(30, -20, 32, 3.8, 5), cyl(30, -20, 37, 3.1, 13)
            ),
        }
    )
    if base_only:
        return {k: s.clean().Solids()[0] for k, s in parts.items() if len(s.Solids()) == 1}
    # Open channel prints as a flat L with no trapped supports.
    arm = box(-43, 10, 25, 16, 16, 151).fuse(
        box(2, 10, 160, 106, 16, 16), box(-43, 10, 35, 22, 16, 3)
    )
    arm = arm.cut(box(-43, 12, 24, 10, 14, 149), box(2, 12, 163, 100, 14, 10))
    arm = arm.cut(cyl(47, 10, 159, 3.8, 6), cyl(47, 10, 172, 2.9, 6))
    cover = box(-43, 19, 25, 16, 2, 151).fuse(box(2, 19, 160, 106, 2, 16))
    shade = cq.Solid.makeCone(36, 14, 32, (47, 10, 128)).cut(
        cq.Solid.makeCone(34, 13.4, 30, (47, 10, 127)), cyl(47, 10, 156, 2.75, 6)
    )
    parts.update(
        {
            "arm": arm,
            "cover": cover,
            "shade": shade,
            "photocell": cyl(47, 10, 174, 2.55, 2.5),
            "led": cyl(47, 10, 152, 2.5, 8).fuse(cyl(47, 10, 160, 3, 1)),
        }
    )
    return {k: s.clean().Solids()[0] for k, s in parts.items() if len(s.Solids()) == 1}


def build(folder, *, base_only=False, for_chat=False):
    prints = folder / "print"
    prints.mkdir(parents=True, exist_ok=True)
    parts = lamp(folder / "board", base_only)
    if len(parts) != (6 if base_only else 11) or not all(
        shape.isValid() for shape in parts.values()
    ):
        raise ValueError("Invalid Daylight solid")
    checks = []
    for (a, one), (b, two) in combinations(parts.items(), 2):
        overlap = one.intersect(two).Volume()
        if overlap >= 1e-4:
            raise ValueError(f"Daylight interference between {a} and {b}")
        checks.append([a, b, round(overlap, 5)])
    poses = {"base": 0, "housing": 180, "arm": 90, "cover": 90, "shade": 180}
    assembly = cq.Assembly(name="Daylight")
    meta = {"instances": [], "definitions": {}}
    palette = {
        "controller": "138b78",
        "screen": "102b36",
        "dial": "dd9037",
        "photocell": "12dbbf",
        "led": "ffc26a",
        "socket_and_mcu": "233541",
        "cover": "517987",
        "arm": "3f626e",
        "housing": "b6cbd0",
        "shade": "f2b354",
        "base": "405e68",
    }
    grid = []
    with (
        tempfile.TemporaryDirectory() as tmp,
        (folder / "make.csv").open("w", newline="") as stream,
    ):
        writer = csv.writer(stream)
        writer.writerow(["part", "count", "width_mm", "depth_mm", "height_mm", "volume_cm3"])
        for key, body in parts.items():
            rgb = [v / 255 for v in bytes.fromhex(palette[key])]
            assembly.add(body, name=key, color=cq.Color(*rgb))
            v, f = body.tessellate(0.05, 0.13)
            vertices = np.array([p.toTuple() for p in v])
            np.savez(Path(tmp) / (key + ".npz"), v=vertices, f=np.array(f))
            meta["instances"].append(
                {"id": key, "ref": key, "names": [key], "matrix": np.eye(4).tolist()}
            )
            meta["definitions"][key] = {"triangles": len(f), "rgba": rgb + [1]}
            if key not in poses:
                continue
            solid = body.rotate((0, 0, 0), (1, 0, 0), poses[key])
            b = solid.BoundingBox()
            solid = solid.translate((-b.xmin, -b.ymin, -b.zmin))
            target = prints / (key + ".stl")
            solid.exportStl(str(target), tolerance=0.035, angularTolerance=0.1)
            if for_chat:
                # The app compares every regenerated mesh to its independently verified master.
                continue
            import trimesh

            check = trimesh.load_mesh(str(target))
            assert (
                check.is_volume
                and check.body_count == 1
                and abs(check.volume / body.Volume() - 1) < 0.002
            )
            assert abs(check.bounds[0, 2]) < 0.001
            grid.append([key, check.faces.shape[0], round(check.volume, 2)])
            writer.writerow([key, 1, *np.round(check.extents, 2), round(check.volume / 1000, 2)])
        glb(Path(tmp), meta, folder / "assembly.glb")
    assembly.export(str(folder / "assembly.step"))
    reloaded = cq.importers.importStep(str(folder / "assembly.step")).solids().vals()
    if len(reloaded) != len(parts) or not all(s.isValid() for s in reloaded):
        raise ValueError("Daylight STEP readback failed")
    report = {
        "scope": "Nominal rigid bodies only. Excludes tolerances, hardware, loose wires, solder joints and thermal tests.",
        "step_solids": len(reloaded),
        "stl_triangles_and_mm3": grid,
        "intersection_volumes_mm3": checks,
    }
    (folder / "mechanical-checks.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Step solids", len(reloaded), "solid STL files", len(grid), "pair checks", len(checks))


if __name__ == "__main__":
    import sys

    dest = Path(sys.argv[1])
    if len(sys.argv) == 3 and sys.argv[2] in {"base", "assembly", "test"}:
        build(dest, base_only=sys.argv[2] == "base", for_chat=True)
    else:
        import shutil

        shutil.copytree(Path(__file__).resolve().parent / "board", dest / "board")
        build(dest)
