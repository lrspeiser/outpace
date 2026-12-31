"""A STEP question has exactly one pinned file and no unrelated design tools."""

import asyncio
import base64
import json
import os
import struct
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from mccad.chat_tools import Context, turn_path
from mccad.codex_chat import cli_arguments
from mccad.studio import board


def test_scoped_placement_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "projects"))
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path / "separate"))
    key = "a" * 64
    thread = "board_1234"
    state = {
        "sha": key,
        "source": "sample",
        "title": "Widget",
        "revision": 3,
        "offsets": {"1.1": [4, 0, 0]},
    }
    directory = board.source_cache("sample")
    directory.mkdir(parents=True)
    rows = [
        {"name": "Panel", "id": "1.1", "box": [0, 0, 0, 20, 40, 2]},
        {"name": "Stand", "id": "1.2", "box": [0, 0, -5, 10, 2, 4]},
    ]
    board.save(directory / "index.json", {"sha256": key, "items": rows})
    board.folder(thread).mkdir(parents=True)
    file = board.folder(thread) / "state.json"
    board.save(file, state)
    pin = {"thread": thread, "sha": key, "revision": 3, "target": "1.1"}
    context = Context(project="step-abcd", placement=pin)
    with pytest.raises(ValidationError):
        Context(project="step-abcd", placement=pin, base="f" * 64)
    with pytest.raises(ValidationError):
        Context(project="step-abcd", placement={**pin, "thread": "../../other"})
    turn = "b" * 32
    path = turn_path(turn)
    path.mkdir(parents=True)
    board.save(path / "context.json", context.model_dump())
    args = cli_arguments(path, turn, None, tmp_path, placement=True)
    assert (
        'mcp_servers.mccad.enabled_tools=["placement_inspect", "placement_fit", "placement_wiring", "post_design_update", "read_project_discussions", "write_project_chat", "simulator_catalog", "run_simulator", "project_sources"]'
        in args
    )

    async def exercise():
        command = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mccad.chat_tools", turn],
            env=dict(os.environ),
        )
        async with stdio_client(command) as channel, ClientSession(*channel) as session:
            await session.initialize()
            assert [t.name for t in (await session.list_tools()).tools] == [
                "read_project_discussions",
                "write_project_chat",
                "simulator_catalog",
                "run_simulator",
                "project_sources",
                "post_design_update",
                "placement_inspect",
                "placement_fit",
                "placement_wiring",
            ]
            result = await session.call_tool("placement_inspect", {"search": "panel"})
            assert not result.isError
            report = result.structuredContent or json.loads(result.content[0].text)
            assert report["selection"]["bounds_mm"] == [4, 0, 0, 24, 40, 2]
            assert report["bounds_mm"] == [0, 0, -5, 24, 40, 4]
            assert report["matches"] == 1
            blocked = await session.call_tool("placement_wiring", {"request": {"action": "build"}})
            assert blocked.isError and "offset" in blocked.content[0].text
            other = await session.call_tool("placement_wiring", {"request": {"source": "c" * 64}})
            assert other.isError
            board.save(file, {**state, "revision": 4})
            result = await session.call_tool("placement_inspect", {})
            assert result.isError and "changed" in result.content[0].text

    asyncio.run(exercise())


def test_pair_fit_uses_real_solids_and_saved_offsets(tmp_path, monkeypatch):
    import cadquery as cq

    from mccad.chat_results import receipts

    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path))
    directory = board.source_cache("sample")
    directory.mkdir(parents=True)
    file = directory / "geometry.bin"
    cq.Compound.makeCompound(
        [
            cq.Solid.makeBox(10, 3, 4),
            cq.Solid.makeBox(8, 3, 4, (7, 0, 0)),
        ]
    ).exportBin(str(file))
    rows = [
        {"name": "A", "id": "1.1", "box": [0, 0, 0, 10, 3, 4]},
        {"name": "B", "id": "1.2", "box": [7, 0, 0, 15, 3, 4]},
    ]
    key = "a" * 64
    board.save(
        directory / "index.json",
        {
            "sha256": key,
            "geometry_sha256": board.digest(file),
            "items": rows,
        },
    )
    pin = Context(
        project="step-test",
        placement={
            "thread": "board_42",
            "sha": key,
            "revision": 7,
            "target": "1.2",
        },
    ).placement
    folder = board.folder(pin.thread)
    folder.mkdir(parents=True)
    state = {"sha": key, "source": "sample", "revision": 7, "offsets": {"1.2": [1, 0, 0]}}
    board.save(folder / "state.json", state)
    original = (folder / "state.json").read_bytes()
    result = board.placement_fit(pin, "1.2", "1.1", [3, 0, 0])
    assert result["before"]["overlap_mm3"] == pytest.approx(24)
    assert result["after"] == {"overlap_mm3": 0, "gap_mm": 1}
    (receipt,) = receipts("placement_fit", result)
    assert receipt["component"] is False
    assert receipt["placementMove"]["delta"] == [3, 0, 0]
    assert receipt["placementPair"] == {
        "moving": "1.2",
        "fixed": "1.1",
        "sha": key,
        "revision": 7,
        "thread": pin.thread,
    }
    (check,) = receipts("placement_fit", board.placement_fit(pin, "1.2", "1.1"))
    assert check["placementPair"] == receipt["placementPair"]
    assert "placementMove" not in check
    command = board.Command(
        op="fitSurface", source="sample", fit_sha=key, revision=7, target="1.2", sink="1.1"
    )
    surface = board.handle(pin.thread, command)
    assert surface["overlap_mm3"] == pytest.approx(24)
    mesh = list(struct.iter_unpack("<3f", base64.b64decode(surface["triangles"])))
    assert len(mesh) >= 3 and len(mesh) % 3 == 0
    assert min(x for x, y, z in mesh) == 8
    assert max(x for x, y, z in mesh) == 10
    for shift in (2, 3):
        preview = command.model_copy(update={"delta_mm": [shift, 0, 0]})
        assert board.handle(pin.thread, preview) == {"overlap_mm3": 0, "gap_mm": shift - 2}
    for change in ({"fit_sha": "b" * 64}, {"revision": 6}, {"source": "kitbot"}):
        with pytest.raises(ValueError, match="changed"):
            board.handle(pin.thread, command.model_copy(update=change))
    with pytest.raises(ValidationError):
        board.PlacementCommand.model_validate(command.model_dump())
    assert not any(key in row["value"] for row in receipt["fields"])
    assert (folder / "state.json").read_bytes() == original
    for a, b, delta in [("1", "1.2", None), ("1.2", "1.2", None), ("1.2", "1.1", [0, 0, 0])]:
        with pytest.raises(ValueError):
            board.placement_fit(pin, a, b, delta)
    board.save(folder / "state.json", {**state, "revision": 8})
    with pytest.raises(ValueError, match="changed"):
        board.placement_fit(pin, "1.2", "1.1")
