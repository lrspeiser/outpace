"""Review actual geometry against the current project's evidence, including after edits."""

import asyncio
import base64
import io
import json

import pytest
import trimesh
from PIL import Image

from mccad import mesh_library as lib
from mccad.chat_tools import profile
from mccad.design_workflow import AttachmentUpload, WorkflowProject, workflow_attach
from mccad.visual_compare import View, compare


def test_visual_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    (tmp_path / "context.json").write_text(json.dumps({"project": "fixture"}))
    raw = trimesh.creation.box([24, 15, 7]).export(file_type="stl")
    meta = lib.ingest(
        lib.home("fixture"),
        {
            "source": "https://example.org/plate.stl",
            "download_sha256": lib.sha(raw),
            "bytes": len(raw),
        },
        "plate.stl",
        raw,
    )
    asset = meta["asset"]
    assert {r["offset_from_min"] for r in meta["planar_regions"] if r["axis"] == "Z"} == {0, 7}
    with pytest.raises(ValueError, match="current project"):
        compare(WorkflowProject(project="other"), View(asset=asset))
    with pytest.raises(ValueError, match="Select an image"):
        compare(WorkflowProject(project="fixture"), View(asset=asset, image_index=1))
    with pytest.raises(ValueError, match="Choose one"):
        View(asset=asset, run="b" * 32)

    async def review():
        server = profile(tmp_path)
        args = {"request": {"label": "Tray", "instances": [{"asset": asset}]}}
        initial = await server.call_tool("mesh_compose", args)
        assert all(c.type != "image" for c in initial)
        buf = io.BytesIO()
        Image.new("RGB", (72, 55), "navy").save(buf, format="PNG")
        workflow_attach(
            AttachmentUpload(
                project="fixture",
                filename="tray.png",
                content=base64.b64encode(buf.getvalue()).decode(),
            )
        )
        blocks = await server.call_tool("mesh_compose", args)
        receipt = json.loads(blocks[0].text)
        assert receipt["id"] and blocks[-1].type == "image"
        run = receipt["id"]
        native, plate = await server.call_tool(
            "plate_preview",
            {"width_mm": 45, "depth_mm": 30, "thickness_mm": 4, "hole_mm": 6, "label": "Mount"},
        )
        assert native[-1].type == "image", str(native[-1])[:200]
        import numpy as np

        from mccad.design_review import local_handle
        from mccad.packages import verified_manifest
        from mccad.visual_compare import geometry

        root, manifest, *_ = verified_manifest(local_handle(plate["id"]))
        xyz = geometry(root, manifest).reshape(-1, 3)
        assert np.ptp(xyz, axis=0) == pytest.approx([45, 30, 4], abs=0.15)
        from mcp.types import CallToolResult

        from mccad.chat_agent import call_tool

        class Session:
            async def call_tool(self, name, args):
                return CallToolResult(content=blocks)

        emitted = []
        images = []
        value = await call_tool(
            Session(), "mesh_compose", args, lambda name, **data: emitted.append(data), images
        )
        assert value["id"] == run and images[0]["image_url"].startswith("data:image/jpeg;base64,")
        assert "base64" not in str(emitted)
        for req in ({"asset": asset}, {"run": run}):
            result = await server.call_tool(
                "visual_compare", {"request": {**req, "image_index": 1}}
            )
            images = [
                Image.open(io.BytesIO(base64.b64decode(c.data)))
                for c in result.content
                if c.type == "image"
            ]
            assert [im.size for im in images] == [(72, 55), (960, 736)]
            assert images[-1].convert("L").getextrema()[1] > 155
        with pytest.raises(Exception, match="project|preview|checkpoint|chat"):
            compare(WorkflowProject(project="other"), View(run=run), tmp_path)
        (lib.home("fixture") / (asset + ".bin")).write_bytes(b"changed")
        with pytest.raises(ValueError, match="changed"):
            compare(WorkflowProject(project="fixture"), View(asset=asset))
        # Failure to draw a new review must never lose a completed operation.
        from mccad import visual_compare

        monkeypatch.setattr(visual_compare, "sheet", lambda *_: 1 / 0)
        fallback = server.preview_images(([blocks[0]], receipt))
        assert fallback[1] == receipt and "unavailable" in fallback[0][-1].text

    asyncio.run(review())


def test_rank_model_names_before_limiting(monkeypatch):
    data = [
        {"identifier": "thingiverse-21", "title": "Acoustic knob for cabinet"},
        {"identifier": "thingiverse-22", "title": "Cabinet pull and knob"},
        {"identifier": "thingiverse-23", "title": "Cabinet knob"},
        {"identifier": "thingiverse-24", "title": None},
        {"identifier": "invalid", "title": "Cabinet knob"},
    ]
    monkeypatch.setattr(lib, "fetch", lambda *_: json.dumps({"response": {"docs": data}}))
    hits = lib.mesh_search("cabinet knob", limit=1)["results"]
    assert [r["item"] for r in hits] == ["thingiverse-23"]
