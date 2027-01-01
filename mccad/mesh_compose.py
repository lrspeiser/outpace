"""Compose downloaded triangles as signed mesh previews. Do not represent these as STEP."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .api import outputs
from .mesh_library import Asset, restore, sha
from .packages import publish_files, save
from .validation import Strict

Coord = Annotated[float, Field(ge=-10000, le=10000)]
Dim = Annotated[float, Field(gt=0, le=5000)]
Vector = Annotated[list[Coord], Field(min_length=3, max_length=3)]


class Pose(Strict):
    at: Vector = Field(
        default_factory=lambda: [0.0, 0.0, 0.0],
        description="XY center and bottom Z in mm, before spin",
    )
    rotation: Vector = Field(
        default_factory=lambda: [0.0, 0.0, 0.0],
        description="Rotation around X then Y then Z in degrees",
    )
    spin: Coord = Field(
        default=0,
        description="Optional final rotation of the whole placement about the global Z axis, including its position",
    )


class Instance(Pose):
    asset: Asset
    height_mm: Dim | None = None
    longest_mm: Dim | None = None

    @model_validator(mode="after")
    def independent(self):
        if self.height_mm and self.longest_mm:
            raise ValueError("Choose height or longest edge")
        return self


class Support(Pose):
    kind: Literal["ring", "cylinder", "box", "sphere"]
    radius: Dim | None = None
    inner_radius: Dim | None = None
    height: Dim | None = None
    size: Vector | None = None
    operation: Literal["add", "cut"] = "add"

    @model_validator(mode="after")
    def dimensions(self):
        if self.kind == "box":
            if not self.size or min(self.size) <= 0:
                raise ValueError("Supply a positive XYZ size for the box")
        elif not self.radius or (self.kind != "sphere" and not self.height):
            raise ValueError("Supply radius and height")
        if self.kind == "ring" and not (self.inner_radius and self.inner_radius < self.radius):
            raise ValueError("Supply inner_radius smaller than radius")
        return self


class Composition(Strict):
    label: str = Field(min_length=1, max_length=80)
    instances: list[Instance] = Field(min_length=1, max_length=60)
    supports: list[Support] = Field(default_factory=list, max_length=64)
    simplify_mm: float = Field(
        default=0.035,
        ge=0,
        le=0.3,
        description="Surface simplification tolerance after scaling. 0 keeps original triangles.",
    )
    repair: Literal["none", "auto", "resample"] = "auto"
    single_piece: bool = Field(
        default=True,
        description="Require everything to be joined. Otherwise publish a multi-body mesh.",
    )

    @model_validator(mode="after")
    def limits(self):
        if len({i.asset for i in self.instances}) > 12:
            raise ValueError("Use at most 12 unique source meshes")
        return self


def solid(t):
    import manifold3d as m
    import numpy as np

    return m.Manifold(
        m.Mesh64(
            np.ascontiguousarray(t.vertices, dtype="float64"),
            np.ascontiguousarray(t.faces, dtype="uint64"),
        )
    )


def resample(mesh):
    """Reconstruct a damaged closed scan from a bounded stack of parity slices."""
    import numpy as np
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    from vtkmodules.vtkFiltersCore import vtkFlyingEdges3D, vtkSmoothPolyDataFilter
    from vtkmodules.vtkImagingStencil import vtkImageStencilToImage, vtkPolyDataToImageStencil

    from .mesh_library import checked

    v = vtkPoints()
    v.SetData(numpy_to_vtk(np.ascontiguousarray(mesh.vertices), deep=True))
    cells = vtkCellArray()
    cells.SetData(
        3,
        numpy_to_vtkIdTypeArray(np.ascontiguousarray(mesh.faces.ravel(), dtype="int64"), deep=True),
    )
    pd = vtkPolyData()
    pd.SetPoints(v)
    pd.SetPolys(cells)
    pitch = max(mesh.extents) / 320
    dims = np.ceil(mesh.extents / pitch).astype(int) + 6
    stencil = vtkPolyDataToImageStencil()
    stencil.SetInputData(pd)
    stencil.SetOutputOrigin(*(mesh.bounds[0] - pitch * 2.33))
    stencil.SetOutputSpacing(pitch, pitch, pitch)
    stencil.SetOutputWholeExtent(0, dims[0] - 1, 0, dims[1] - 1, 0, dims[2] - 1)
    convert = vtkImageStencilToImage()
    convert.SetInputConnection(stencil.GetOutputPort())
    convert.SetInsideValue(1)
    convert.SetOutsideValue(0)
    convert.SetOutputScalarTypeToUnsignedChar()
    surface = vtkFlyingEdges3D()
    surface.SetInputConnection(convert.GetOutputPort())
    surface.SetValue(0, 0.5)
    smooth = vtkSmoothPolyDataFilter()
    smooth.SetInputConnection(surface.GetOutputPort())
    smooth.SetRelaxationFactor(0.25)
    smooth.SetNumberOfIterations(8)
    smooth.Update()
    poly = smooth.GetOutput()
    if not poly.GetNumberOfPolys():
        raise ValueError("Could not reconstruct a closed surface")
    return checked(
        vtk_to_numpy(poly.GetPoints().GetData()).copy(),
        vtk_to_numpy(poly.GetPolys().GetConnectivityArray()).reshape((-1, 3)).copy(),
    ), pitch


def prepare(t, repair):
    import manifold3d as m

    pitch = None
    a = solid(t)
    if repair == "resample" or (repair == "auto" and a.status() != m.Error.NoError):
        t, pitch = resample(t)
        a = solid(t)
    if a.status() != m.Error.NoError or a.is_empty() or a.volume() <= 0:
        raise ValueError(
            "This model has open or inconsistent surfaces. Try repair=resample or choose another source."
        )
    pieces = a.decompose()
    largest = max(pieces, key=lambda b: b.volume())
    removed = 0
    if repair != "none" and len(pieces) > 1:
        # Do not silently discard secondary components or internal cavities.
        small = [p for p in pieces if 0 <= p.volume() < largest.volume() * 0.00005]
        if small and sum(p.volume() for p in small) < largest.volume() * 0.0002:
            removed = len(small)
            keep = [p for p in pieces if p not in small]
            a = m.Manifold.compose(keep)
    return a, pitch, removed


def support(s):
    from manifold3d import Manifold as M

    if s.kind == "box":
        return M.cube(s.size)
    if s.kind == "sphere":
        return M.sphere(s.radius, 64)
    p = M.cylinder(s.height, s.radius, circular_segments=160)
    if s.kind == "ring":
        p = p - M.cylinder(s.height + 2, s.inner_radius, circular_segments=160).translate(
            [0, 0, -1]
        )
    return p


def place(body, pos):
    x, y, z, X, Y, _ = body.bounding_box()
    return body.translate([pos.at[0] - (x + X) / 2, pos.at[1] - (y + Y) / 2, pos.at[2] - z]).rotate(
        [0, 0, pos.spin]
    )


def roundtrip_mesh(raw):
    # At a tangency the kernel can assign multiple topological vertices to one
    # point. STL loses indices. Separate pinched fans toward their own one-ring
    # centers by at most two microns before writing, then recheck the STL.
    import numpy as np
    import trimesh

    f = raw.tri_verts.astype(np.int32)
    v = raw.vert_properties[:, :3].astype(np.float64)
    for _ in range(3):
        _, idx, count = np.unique(
            v.astype(np.float32).round(7), axis=0, return_inverse=True, return_counts=True
        )
        dup = count[idx.ravel()] > 1
        if not dup.any():
            break
        accum = np.zeros_like(v)
        np.add.at(accum, f.ravel(), v[np.roll(f, 1, axis=1).ravel()])
        delta = accum[dup] / np.bincount(f.ravel(), minlength=len(v))[dup, None] - v[dup]
        mag = np.linalg.norm(delta, axis=1, keepdims=True)
        v[dup] += delta * np.minimum(0.025, 0.00065 / np.maximum(1.0e-9, mag))
    return trimesh.Trimesh(v.astype(np.float32), f, process=False)


def build(project, recipe):
    import manifold3d as m
    import numpy as np

    bodies = []
    cuts = []
    for s in recipe.supports:
        (cuts if s.operation == "cut" else bodies).append(place(support(s).rotate(s.rotation), s))
    inputs = {}
    receipts = {}
    placements = []

    triangles = 0
    prepared = {}
    for i in recipe.instances:
        if i.asset not in inputs:
            receipt, t = restore(project, i.asset)
            if sum(o["bytes_in_mesh"] for o in receipts.values()) + len(t.faces) * 50 > 220_000_000:
                raise ValueError("Use fewer source triangles")
            model, pitch, removed = prepare(t, recipe.repair)
            inputs[i.asset] = model
            receipts[i.asset] = receipt | {
                "repair_pitch": pitch,
                "removed_specks": removed,
                "bytes_in_mesh": len(t.faces) * 50,
            }

        a = inputs[i.asset].rotate(i.rotation)
        size = np.diff(np.array(a.bounding_box()).reshape(2, 3), axis=0)[0]
        factor = (
            i.height_mm / size[2]
            if i.height_mm
            else i.longest_mm / max(size)
            if i.longest_mm
            else 1.0
        )
        if not np.isfinite(factor) or min(size * factor) < 0.001 or max(size * factor) > 5000:
            raise ValueError("Scale to a practical size in mm")
        key = (i.asset, round(factor, 10))
        if key not in prepared:
            shape = inputs[i.asset].scale(float(factor))
            if recipe.simplify_mm:
                shape = shape.simplify(recipe.simplify_mm)
            if shape.is_empty() or shape.volume() <= 0:
                raise ValueError("Reduce simplify_mm for this size")
            prepared[key] = shape
        part = place(prepared[key].rotate(i.rotation), i)
        triangles += part.num_tri()
        if triangles > 1900000:
            raise ValueError("Increase simplify_mm or use fewer instances")
        placements.append(
            {
                "asset": i.asset,
                "scale": float(factor),
                "bounds": np.round(part.bounding_box(), 4).tolist(),
                "triangles": part.num_tri(),
            }
        )
        bodies.append(part.as_original())
    obj = m.Manifold.batch_boolean(bodies, m.OpType.Add)
    if cuts:
        obj = obj - m.Manifold.batch_boolean(cuts, m.OpType.Add)
    if obj.status() != m.Error.NoError or obj.is_empty() or obj.volume() <= 0:
        raise ValueError("No valid volume after union. Check overlaps and repair.")
    shells = obj.decompose()
    discarded = 0
    if recipe.repair != "none" and len(shells) > 1:
        tiny = [s for s in shells if abs(s.volume()) < min(0.02, abs(obj.volume()) * 0.00001)]
        if tiny and sum(abs(s.volume()) for s in tiny) < obj.volume() * 0.0001:
            discarded = len(tiny)
            shells = [s for s in shells if s not in tiny]
            obj = m.Manifold.compose(shells)
    positive = [s for s in shells if s.volume() > 0]
    if not positive:
        raise ValueError("No connected body")
    if recipe.single_piece and len(positive) != 1:
        raise ValueError(
            f"{len(positive)} disconnected bodies. Sink parts deeper or add bridging geometry. Largest bounds: {[(round(p.volume(), 2), np.round(p.bounding_box(), 2).tolist()) for p in sorted(positive, key=lambda p: -p.volume())[:10]]}"
        )
    # Require a nonzero visible contribution from every supplied model.
    raw = obj.to_mesh()
    from collections import Counter

    counts = Counter()
    for item, start, end in zip(raw.run_original_id, raw.run_index, raw.run_index[1:]):
        counts[item] += (end - start) // 3
    for k, part in enumerate(bodies[-len(placements) :]):
        count = counts[part.original_id()]
        if not count:
            raise ValueError(f"Instance {k + 1} is fully buried or removed. Check its placement.")
        placements[k]["visible_triangles"] = count
    result = roundtrip_mesh(raw)
    if len(result.faces) > 1500000:
        raise ValueError("Use a larger simplification tolerance")
    from .mesh_library import read_mesh

    stl = result.export(file_type="stl")
    check = read_mesh(stl, ".stl")
    if not check.is_volume or abs(check.volume - obj.volume()) > max(0.0001, obj.volume() * 0.0001):
        raise ValueError(
            "STL topology did not survive export. Change overlap or use repair=resample."
        )
    metrics = {
        "size_mm": result.extents.round(3).tolist(),
        "volume_mm3": round(float(check.volume), 3),
        "triangles": len(result.faces),
        "watertight": True,
        "connected_bodies": len(positive),
        "discarded_specks": discarded,
        "internal_shells": sum(p.volume() < -1.0e-7 for p in shells),
    }
    return result, stl, metrics, list(receipts.values()), placements


def compose(project, branch, recipe, base=None):
    from .manufacture import mesh_file
    from .mesh_library import home

    try:
        result, stl, metrics, sources, placements = build(project, recipe)
    except ValueError as exc:
        if recipe.repair != "auto" or "STL topology" not in str(exc):
            raise
        recipe = recipe.model_copy(update={"repair": "resample"})
        result, stl, metrics, sources, placements = build(project, recipe)
    source = {
        "kind": "mesh.v1",
        "recipe": recipe.model_dump(),
        "sources": sources,
        "placements": placements,
    }
    revision = sha(json.dumps(source, sort_keys=True).encode())
    parent = outputs() / "v2"
    parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=parent) as tmp:
        root = Path(tmp)
        save(root, "source.json", source)
        save(root, "command.json", {"metadata": {"title": recipe.label}})
        save(root, "provenance.json", {"title": recipe.label, "project": project})
        for s in sources:
            data = (home(project) / (s["asset"] + ".bin")).read_bytes()
            if sha(data) != s["sha256"]:
                raise ValueError("Import changed during build")
            (root / ("mesh-" + s["asset"] + ".bin")).write_bytes(data)
        (root / "model.stl").write_bytes(stl)
        mesh_file(root / "model.3mf", stl, "model")
        result.apply_transform(
            [[0.001, 0, 0, 0], [0, 0, 0.001, 0], [0, -0.001, 0, 0], [0, 0, 0, 1]]
        )
        (root / "assembly.glb").write_bytes(result.export(file_type="glb", include_normals=False))
        receipt = publish_files(
            root,
            {
                "status": "preview",
                "project": project,
                "branch": branch,
                "base": base,
                "revision": revision,
                "can_commit": False,
                "label": recipe.label,
                "iteration_phase": "fit",
                "mesh": metrics,
                "issues": [],
            },
        )
    n = metrics["connected_bodies"]
    origin = "source" if any(s["source"].startswith("outpace:") for s in sources) else "downloaded"
    summary = (
        f"{len(placements)} placement{'s' if len(placements) != 1 else ''} from {len(sources)} {origin} file{'s' if len(sources) != 1 else ''} · {n} closed mesh bod{'y' if n == 1 else 'ies'}\n"
        + " × ".join(f"{v:g}" for v in metrics["size_mm"])
        + " mm · Export STL or 3MF above the model"
    )
    if any(s["repair_pitch"] for s in sources):
        summary += "\nSome surfaces were resampled to close mesh defects."
    return {
        "id": receipt["run"],
        "label": recipe.label,
        "phase": "fit",
        "mesh_summary": summary,
        "solids": 0,
        "interference_count": 0,
        "changes": [],
        "highlights": [],
        "exact_wireframe": False,
        "mesh": metrics,
        "sources": sources,
        "placements": placements,
        "handle": receipt["handle"],
    }
