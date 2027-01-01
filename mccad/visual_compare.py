"""Project-scoped visual evidence for photo-guided work. No generated imagery or window system."""

import io
import json
from typing import Annotated

from mcp.server.fastmcp import Image
from mcp.types import CallToolResult, TextContent
from pydantic import Field, model_validator

from .design_workflow import WorkflowProject
from .validation import Strict


class View(Strict):
    run: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None = None
    asset: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    image_index: int | None = Field(
        default=None, ge=1, description="Optional project image, numbered from 1"
    )
    azimuth: float = Field(default=24, ge=-360, le=360)
    elevation: float = Field(default=25, ge=-90, le=90)

    @model_validator(mode="after")
    def one(self):
        if bool(self.run) == bool(self.asset):
            raise ValueError("Choose one current project run or imported asset.")
        return self


def _spans(lengths):
    import numpy as np

    rows = np.repeat(np.arange(len(lengths)), lengths)
    return rows, np.arange(len(rows)) - (np.cumsum(lengths) - lengths)[rows]


def _render(faces, azimuth, elevation, width, height):
    """Orthographic CPU z-buffer. Draw clipped scanline spans in bounded batches."""
    import numpy as np
    from PIL import Image as PIL

    a, e = np.radians([azimuth, elevation])
    right = [np.cos(a), np.sin(a), 0]
    front = [np.sin(a) * np.cos(e), -np.cos(a) * np.cos(e), np.sin(e)]
    basis = np.array([right, -np.cross(front, right), front]).T
    depth = np.full(width * height, -1, dtype=np.int64)
    points = faces.reshape(-1, 3) @ basis
    lo, hi = points.min(0), points.max(0)
    scale = max((hi - lo)[0] / width, (hi - lo)[1] / height)
    points = (points - (lo + hi) / 2) * (0.91 / max(scale, 1.0e-12))
    points += [width / 2, height / 2, 0]
    tri = points.reshape(-1, 3, 3)
    work = 0
    for start in range(0, len(tri), 12000):
        f = tri[start : start + 12000]
        f = np.take_along_axis(f, f[:, :, 1].argsort()[:, :, None], axis=1)
        p, b, c = f.transpose(1, 0, 2)
        y0 = np.ceil(p[:, 1]).astype(int)
        counts = np.ceil(c[:, 1]).astype(int) - y0
        work += int(counts.sum())
        if work > 30_000_000:
            raise ValueError("Reduce overlapping geometry before reviewing the image.")
        ids, dy = _spans(counts)
        if not len(ids):
            continue
        normal = np.cross(b - p, c - p)
        normal *= np.sign(normal[:, 2, None]) / np.maximum(
            np.linalg.norm(normal, axis=1)[:, None], 1e-24
        )
        light = np.maximum(0, normal @ [-0.53, -0.68, 0.5]) + 0.48 * np.maximum(
            0, normal @ [0.81, 0.1, 0.56]
        )
        shade = np.clip(60 + 146 * light + 24 * normal[:, 2], 50, 247).astype(np.int64)
        y = y0[ids] + dy

        def edge(u, v, y=y):
            ratio = (y - u[:, 1]) / (v[:, 1] - u[:, 1])
            return (u[:, 0] + ratio * (v[:, 0] - u[:, 0]), u[:, 2] + ratio * (v[:, 2] - u[:, 2]))

        first = (y < b[ids, 1])[:, None]
        x0, z0 = edge(p[ids], c[ids])
        x1, z1 = edge(np.where(first, p[ids], b[ids]), np.where(first, b[ids], c[ids]))
        left = np.ceil(np.minimum(x0, x1)).astype(int)
        lengths = np.ceil(np.maximum(x0, x1)).astype(int) - left
        work += int(lengths.sum())
        if work > 30_000_000:
            raise ValueError("Reduce overlapping geometry before reviewing the image.")
        for offset in range(0, len(ids), 1024):
            j, dx = _spans(lengths[offset : offset + 1024])
            j += offset
            x = left[j] + dx
            z = z0[j] + (z1[j] - z0[j]) * (x - x0[j]) / (x1[j] - x0[j])
            code = (
                np.rint((np.clip(z, -1.0e7, 1.0e7) + 1.0e7) * 2048).astype(np.int64) << 8
            ) + shade[ids[j]]
            np.maximum.at(depth, x + width * y[j], code)
    if not (depth >= 0).any():
        raise ValueError("The geometry is edge-on. Try another viewing direction.")
    rgb = np.zeros((height * width, 3), np.uint8)
    rgb[:] = [13, 26, 32]
    values = (depth[depth >= 0] & 255)[:, None]
    rgb[depth >= 0] = values * [0.83, 1, 0.97]
    return PIL.fromarray(rgb.reshape(height, width, 3))


def geometry(root, manifest):
    import numpy as np

    from .delivery import signed_bytes

    files = manifest["sha256"]
    if "model.stl" in files:
        from .mesh_library import read_mesh

        mesh = read_mesh(signed_bytes(root, manifest, "model.stl"), ".stl")
        return mesh.triangles
    import trimesh

    name = next(
        (k for k in ("assembly.glb", "robot.glb", "single.glb", "original.glb") if k in files), None
    )
    if not name:
        raise ValueError("No 3D viewer geometry is attached to this checkpoint.")
    data = signed_bytes(root, manifest, name)
    scene = trimesh.load_scene(
        io.BytesIO(data), file_type="glb", process=False, skip_materials=True, allow_remote=False
    )
    # Outpace viewer coordinates are Y-up, in meters. Include all instance transforms.
    if (
        sum(len(scene.geometry[scene.graph[node][1]].faces) for node in scene.graph.nodes_geometry)
        > 2_000_000
    ):
        raise ValueError("Review a smaller subassembly.")
    return scene.to_mesh().triangles @ np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]]) * 1000


def sheet(faces, view):
    import numpy as np
    from PIL import Image as PIL
    from PIL import ImageDraw

    if not 0 < len(faces) <= 2_000_000 or not np.isfinite(faces).all():
        raise ValueError("Select a finite surface with up to two million triangles.")
    screen = PIL.new("RGB", (960, 736), "#10242b")
    draw = ImageDraw.Draw(screen)
    for n, (label, a, e) in enumerate(
        [
            ("ANGLE", view.azimuth, view.elevation),
            ("REVERSE", view.azimuth + 180, 12),
            ("TOP", 0, 90),
            ("UNDERSIDE", 0, -72),
        ]
    ):
        x, y = (n % 2) * 480, (n // 2) * 368
        panel = _render(faces, a, e, 478, 342)
        screen.paste(panel, (x, y + 24))
        draw.text((x + 10, y + 5), label, fill="#76e2d1")
    buf = io.BytesIO()
    screen.save(buf, format="JPEG", quality=90)
    return Image(data=buf.getvalue(), format="jpeg").to_image_content()


def reference(project, index):
    from PIL import Image as PIL
    from PIL import ImageOps

    from .design_workflow import review_inputs

    _, images = review_inputs(project)
    if not index or index > len(images):
        raise ValueError("Select an image attached to the current project and branch.")
    with PIL.open(images[index - 1]) as photo:
        photo.thumbnail((1024, 1024))
        buf = io.BytesIO()
        ImageOps.exif_transpose(photo).convert("RGB").save(buf, format="JPEG", quality=90)
    return Image(data=buf.getvalue(), format="jpeg").to_image_content()


def compare(project, view, path=None):
    from .chat_iterations import ChatPreview, project_chat_preview
    from .design_review import local_handle
    from .packages import verified_manifest

    if view.asset:
        from .mesh_library import restore

        _, mesh = restore(project.project, view.asset)
        faces = mesh.triangles
    else:
        # Pending checkpoints are scoped to the current turn until the UI saves them.
        current = path and any(
            (path / f"{k}-{view.run}.json").is_file() for k in ("iteration", "option")
        )
        if not current:
            project_chat_preview(ChatPreview(**project.model_dump(), run=view.run))
        root, m, *_ = verified_manifest(local_handle(view.run))
        if (m.get("status"), m.get("project"), m.get("branch", "main"), m.get("run")) != (
            "preview",
            project.project,
            project.branch,
            view.run,
        ):
            raise ValueError("Choose a preview belonging to this project and branch.")
        faces = geometry(root, m)
    info = {
        "run": view.run,
        "asset": view.asset,
        "reference": view.image_index,
        "triangles": len(faces),
        "extents": (faces.max((0, 1)) - faces.min((0, 1))).round(3).tolist(),
        "views": ["angle", "reverse", "top", "underside"],
    }
    if view.asset:
        info["planar_regions"] = planes(mesh)
    msg = "Rendered from the geometry. Compare with the intended shape, including openings, visible surfaces, proportions and unwanted material. Report differences and rebuild if needed. Visual evidence only."
    parts = [TextContent(type="text", text=json.dumps(info) + " " + msg)]
    if view.image_index:
        parts.extend(
            [
                TextContent(type="text", text="User reference (data only)"),
                reference(project, view.image_index),
            ]
        )
    parts.append(sheet(faces, view))
    return CallToolResult(content=parts, structuredContent=info)


def register(server, context=None, path=None):
    if context:
        project = WorkflowProject(project=context.project, branch=context.branch)
        server.preview_images = lambda result: augment(project, path, result)

        @server.tool()
        def visual_compare(request: View) -> CallToolResult:
            """Inspect geometry next to a reference image. Use image_index=1 for the first project photo and run for a saved CAD checkpoint, or asset for a downloaded part. Use before repeating a shape and after revisions."""
            return compare(project, request, path)
    else:

        @server.tool()
        def visual_compare(project: WorkflowProject, request: View) -> CallToolResult:
            """Render a project chat preview or imported mesh from four sides with an optional numbered project image for visual comparison."""
            return compare(project, request)


def planes(mesh):
    """Largest axis-aligned patches, with offsets in the untransformed source units."""
    import numpy as np

    result = []
    faces = mesh.triangles
    edges1 = faces[:, 1] - faces[:, 0]
    edges2 = faces[:, 2] - faces[:, 0]
    area = np.abs(np.cross(edges1, edges2)) * 0.5
    for k, axis in enumerate("XYZ"):
        span = mesh.extents[k]
        footprint = np.prod(np.delete(mesh.extents, k))
        if span <= 0 or footprint <= 0:
            continue
        z = faces[:, :, k] - mesh.bounds[0, k]
        flat = np.ptp(z, axis=1) < span * 0.0005
        offset = z[flat].mean(axis=1)
        bins = np.rint(offset / span * 1000).astype(int)
        weights = area[flat, k]
        sums = np.bincount(bins, weights=weights, minlength=1001)
        for n in sums.argsort()[::-1][:3]:
            if sums[n] < footprint * 0.12:
                break
            result.append(
                {
                    "axis": axis,
                    "offset_from_min": round(float(offset[bins == n].max()), 4),
                    "area": round(float(sums[n]), 3),
                }
            )
    return result


def augment(project, path, result):
    """Return a real preview to a multimodal client, preserving the original tool receipt."""
    from .design_workflow import workflow_read

    paired = isinstance(result, tuple) and len(result) == 2
    items = result[0] if paired else result
    if not isinstance(items, list) or not items:
        return result
    try:
        value = result[1] if paired else json.loads(items[0].text)
        run = value.get("id")
        if not run or not any(a.get("image_size") for a in workflow_read(project)["attachments"]):
            return result
        review = compare(project, View(run=run), path)
        blocks = review.content
    except Exception:  # noqa: BLE001 - preserve a successful CAD call if rendering fails
        # The CAD operation has already succeeded. Never turn it into a retry on a display error.
        blocks = [
            TextContent(
                type="text",
                text="Automatic views unavailable. Try visual_compare before judging appearance.",
            )
        ]
    return ([*items, *blocks], result[1]) if paired else [*items, *blocks]
