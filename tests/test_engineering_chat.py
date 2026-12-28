"""Keep Mac prompt text, per-turn guidance and result destinations in sync."""

import re
from pathlib import Path

import pytest

from mccad import chat_agent, codex_session
from mccad.chat_routing import destination, engineering_guidance, engineering_tasks, intents
from mccad.desktop_chat import Prompt
from mccad.engineering_chat import TASKS

NATURAL = {
    "motion": "Will the shade hit the arm as it tilts?",
    "stress": "Will this arm hold 2 kg at the tip?",
    "temperature": "How hot will this shade get in a 40 °C room?",
    "power": "Will the LED get enough voltage at full brightness?",
    "wiring": "Show where the light sensor connects and how the wire gets there.",
    "drawing": "Make dimensioned drawings and a DXF of this plate.",
    "machining": "Can I machine this bracket on my mill? Show a simulation.",
    "fabrication": "Prepare the fabrication packet and tell me what is missing.",
}


def composer_requests():
    swift = Path(__file__).parents[1] / "desktop/Sources/EngineeringPrompts.swift"
    block = swift.read_text().split("var request: String {")[1].split("private var keywords")[0]
    return dict(re.findall(r'case \.(\w+): "([^"]+)"', block))


def turn(text, **context):
    return Prompt(
        action="prompt",
        turn="a" * 32,
        text=text,
        provider="codex",
        agent_mode=True,
        context={"project": "fixture", **context},
    )


@pytest.mark.parametrize("task", NATURAL)
def test_composer_and_everyday_language(task):
    prompts = composer_requests()
    assert prompts.keys() == NATURAL.keys() == TASKS.keys()
    topic, _, purpose, native = TASKS[task]
    for text in (prompts[task], NATURAL[task]):
        assert engineering_tasks(text) == [task]
        assert intents(text) == {topic}
        details = "Evidence from this revision.\n" * 28
        assert destination(text, details) == topic
        assert destination(text + " Keep this inline.", details) is None
        request = turn(text, base="1" * 64)
        hint = engineering_guidance(request)
        assert purpose in hint and (not native or native in hint)
        assert hint in chat_agent.instructions(request)
        assert hint in codex_session.message(request, None, True)[0]["text"]


@pytest.mark.parametrize("sample", ["daylight", "cargo-robot", "stiffer-platform"])
def test_all_requests_on_reference_projects(sample, tmp_path, monkeypatch):
    from mccad import example_gallery as eg
    from mccad import project_sources as sources

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.delenv("MCCAD_TEAM", raising=False)
    monkeypatch.delenv("MCCAD_PROJECTS", raising=False)
    monkeypatch.setattr(eg, "fetch", lambda path, limit: (eg.ROOT / path).read_bytes())
    item = next(p for p in eg.gallery({"operation": "list"})["projects"] if p["id"] == sample)
    copy = eg.gallery({"operation": "open", "id": sample, "sha256": item["sha256"]})
    for task, text in composer_requests().items():
        request = turn(
            text,
            project=copy["project"],
            viewed_run=copy["run"],
            discussion_topic="design",
            example_reference=True,
        )
        (grant,) = sources.connections(request.context)
        name = "BUILD.md" if sample == "daylight" else "payload-check.json"
        read = sources.SourceQuery(action="read", source=grant["source"], path=name)
        assert sources.access(request.context, read)["untrusted_text"]
        hint = engineering_guidance(request)
        assert "project_sources" in hint and TASKS[task][2] in hint
        if task == "wiring":
            assert 'post_design_update(topic="electrical"' in hint and "diagram=" in hint
        if task == "fabrication":
            assert "manifest.json" in hint and "uninspected" in hint
        if TASKS[task][3]:
            assert "no accepted native revision" in hint and TASKS[task][3] not in hint
        assert hint in codex_session.message(request, None, False)[0]["text"]
        assert hint in chat_agent.instructions(request)


def test_respect_scope_exclusions_and_mixed_intents():
    assert not engineering_guidance(turn("Check the stress", source_review=True))
    assert not engineering_guidance(turn("Check the stress", goal_task="discover"))
    assert not engineering_tasks("A lamp with a sensor bracket, no wiring or sensors.")
    assert not intents("A lamp with a sensor bracket, no wiring or sensors.")
    assert not intents("Don't run a thermal analysis.")
    assert not engineering_tasks("Can you clear the chat?")
    assert not engineering_tasks("Rename my mill and open the stock folder.")
    assert engineering_tasks("No sensors, just plan the wiring.") == ["wiring"]
    assert intents("Skip the power budget. Check the stress.") == {"simulation"}
    assert intents("Plan machining and check the deflection.") == {"make", "simulation"}
    assert intents("Plan the wiring and prepare a fabrication packet.") == {"make", "electrical"}
