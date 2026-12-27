"""Replay desktop electrical posts, a real harness and a negative STEP survey."""

import asyncio
import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from mccad.chat_agent import report_tool
from mccad.chat_routing import destination, routing_hint
from mccad.chat_tools import profile
from mccad.imports import install

GUARD = {
    "blocks": [
        {"role": "sensor", "label": "Sliding head", "occurrence": "head"},
        {"role": "sensor", "label": "Home switch", "occurrence": "base", "proposed_mount": True},
        {"role": "controller", "label": "Controller"},
    ],
    "links": [
        {"source": "Sliding head", "target": "Controller", "signal": "Detection"},
        {"source": "Home switch", "target": "Controller", "signal": "Retracted"},
    ],
}
STEPS = "\n1. Identify the current position.\n2. Check the travel.\n3. Record the result."


@pytest.mark.parametrize(
    "ask,expected",
    [
        ("Plan the sensors on the sliding guard", "electrical"),
        ("Show the wiring for the lamp without sensors", "electrical"),
        ("No sensors, just wire the light", "electrical"),
        ("Design a bolted rail joint", None),
        ("Design a rail without sensors or wiring", None),
        ("No electronics, sensors, or wiring", None),
        ("Make it purely mechanical", None),
        ("Do not add sensors or wiring", None),
        ("Thicken the sensor bracket", None),
        ("Keep the wiring plan inline", None),
    ],
)
def test_scope(ask, expected):
    assert destination(ask, STEPS) == expected
    assert ("electrical" in routing_hint(ask)) == bool(expected)


def test_empty_survey_is_not_a_plan():
    assert destination("Check this rail", STEPS, ["wire_assembly"]) is None
    assert destination("Does this need wiring?", "No wiring needed." + STEPS) is None


def test_products(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "outputs"))
    dest = Path(os.environ.get("OUTPACE_DIAGRAM_TEST_DIR", tmp_path))
    examples = Path(__file__).resolve().parents[1] / "examples"
    with ZipFile(examples / "mated-sensor-guard.zip") as z:
        (dest / "guard.glb").write_bytes(z.read("assembly.glb"))
    with ZipFile(examples / "inspection-rail-joint.zip") as z:
        joint = tmp_path / "joint.step"
        joint.write_bytes(z.read("before/assembly.step"))

    async def product(name, tool, args):
        folder = tmp_path / name / ("a" * 32)
        folder.mkdir(parents=True)
        context = {"project": name, "discussion_topic": "design", "branch": "main"}
        (folder / "context.json").write_text(json.dumps(context))
        server = profile(folder)
        if name == "guard":
            bad = dict(GUARD, links=[dict(GUARD["links"][0], target="Missing")])
            with pytest.raises(ToolError):
                await server.call_tool(tool, dict(args, diagram=bad))
            with pytest.raises(ToolError):
                await server.call_tool(tool, dict(args, topic="parts"))
        if name == "joint":
            with pytest.raises(ToolError):
                await server.call_tool(
                    "post_design_update",
                    {"topic": "electrical", "text": "This rail has no sensors or wiring."},
                )
        _, result = await server.call_tool(tool, args)
        events = []

        def emit(event, **data):
            if event == "work_result":
                data.update(turn=folder.name, project=name, branch="main")
            events.append({"event": event, **data})

        report_tool(tool, result, emit)
        (dest / (name + ".json")).write_text(json.dumps(events))
        return events

    guard = asyncio.run(
        product(
            "guard",
            "post_design_update",
            {
                "topic": "electrical",
                "text": "Check the head and proposed home sensor.",
                "diagram": GUARD,
            },
        )
    )
    assert guard[0]["diagram"]["links"] == GUARD["links"]
    lamp = asyncio.run(
        product(
            "lamp", "wire_assembly", {"request": {"example": "hinged-lamp", "action": "harness"}}
        )
    )
    assert len(lamp[0]["result"]["schematic"]) == 2
    assert not asyncio.run(
        product(
            "joint",
            "wire_assembly",
            {"request": {"source": install(joint), "action": "survey", "refresh_catalog": False}},
        )
    )


@pytest.mark.parametrize("scope", ["draft", "placement", "electrical"])
def test_diagram_in_scoped_chats(scope, tmp_path):
    from mccad.chat_agent import instructions
    from mccad.desktop_chat import Prompt

    context = {"project": "guard", "discussion_topic": "design"}
    if scope == "draft":
        context.update(goal_task="draft", intake_version=1)
    elif scope == "placement":
        context.update(placement={"thread": "guard", "revision": 0, "sha": "1" * 64})
    else:
        context.update(discussion_topic="electrical")
    prompt = Prompt(
        action="prompt", turn="a" * 32, text="Plan the sensors", provider="codex", context=context
    )
    assert "proposed_mount=true" in instructions(prompt)
    (tmp_path / "context.json").write_text(json.dumps(context))

    async def exercise():
        server = profile(tmp_path)
        if scope != "electrical":
            with pytest.raises(ToolError):
                await server.call_tool(
                    "post_design_update", {"topic": "parts", "text": "More parts"}
                )
        _, result = await server.call_tool(
            "post_design_update",
            {"topic": "electrical", "text": "Update the sensor diagram.", "diagram": GUARD},
        )
        assert result["diagram"]["blocks"][1]["proposed_mount"] is True

    asyncio.run(exercise())
