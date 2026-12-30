import asyncio
import json
import math
import os
from pathlib import Path

import pytest

from mccad import interactive, simulator_modules
from mccad.chat_agent import report_tool
from mccad.chat_tools import Context, profile


def spring():
    return {
        "title": "Spring <script>throw 1</script>",
        "assumptions": "Linear elastic response",
        "controls": [{"id": "travel", "label": "Extension", "unit": "mm", "max": 100, "value": 20}],
        "calculations": [{"id": "force", "op": "mul", "args": ["travel", 2]}],
        "outputs": [{"ref": "force", "label": "Force", "unit": "N", "digits": 1}],
        "presets": [{"label": "Extended", "values": {"travel": 75}}],
    }


def test_chat_studies(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    path = tmp_path / ("a" * 32)
    path.mkdir()
    context = Context(project="fixture", branch="main", viewed_run="c" * 32)
    (path / "context.json").write_text(context.model_dump_json())
    monkeypatch.setattr(simulator_modules, "download", lambda m: pytest.fail("unexpected download"))

    async def run():
        server = profile(path)
        catalog = (await server.call_tool("simulator_catalog", {}))[1]
        templates = next(m["templates"] for m in catalog["modules"] if m["engine"] == "interactive")
        assert {"lamp", "robot_arm", "drone", "gearbox"} <= templates.keys()
        for key in [*templates, None]:
            case = {"engine": "interactive"}
            if key:
                case.update(template=key)
            else:
                case.update(model=spring(), values={"travel": 30})
            result = (await server.call_tool("run_simulator", {"case": case}))[1]
            events = []
            report_tool(
                "run_simulator",
                result,
                lambda name, events=events, **kw: events.append({"event": name, **kw}),
            )
            (event,) = events
            assert event["event"] == "work_result" and event["result"]["topic"] == "simulate"
            assert json.loads(event["result"]["interactiveStudy"]) == result["model"]
            assert (
                simulator_modules.run_case(simulator_modules.Simulation(case=case).case) == result
            )
            if not key:
                assert result["outputs"] == {"force": 60}
                folder = tmp_path / "desktop" / "conversations" / "fixture"
                folder.mkdir(parents=True)
                row = {
                    "role": "assistant",
                    "topic": "simulate",
                    "text": "Spring",
                    "work": event["result"],
                }
                (folder / "main.json").write_text(
                    json.dumps({"project": "fixture", "messages": [row]})
                )
                saved = (
                    await server.call_tool(
                        "read_project_discussions", {"topic": "simulate", "include_study": True}
                    )
                )[1]
                assert saved["study"]["model"] == result["model"]
                updated = {
                    "engine": "interactive",
                    "model": saved["study"]["model"],
                    "values": {"travel": 40},
                }
                assert (await server.call_tool("run_simulator", {"case": updated}))[1][
                    "outputs"
                ] == {"force": 80}
                if folder := os.getenv("OUTPACE_DIAGRAM_TEST_DIR"):
                    event.update(project="fixture", branch="main", turn="a" * 32)
                    (Path(folder) / "spring.json").write_text(json.dumps(event))

    asyncio.run(run())


def test_analytic_cases():
    models = interactive.templates()
    arm = models["robot_arm"]
    straight = arm.evaluate({"shoulder": 0, "elbow": 0})
    assert straight["reach"] == pytest.approx(0.7)
    assert straight["shoulder_torque"] == pytest.approx(9.81 * (0.6 * 0.2 + 0.4 * 0.55 + 0.7))
    assert straight["elbow_torque"] == pytest.approx(9.81 * (0.4 * 0.15 + 0.3))
    assert arm.evaluate({"shoulder": 90, "elbow": 0})["shoulder_torque"] == pytest.approx(0)
    assert arm.evaluate({"elbow": 180})["reach"] == pytest.approx(0.1)
    gearbox = models["gearbox"].evaluate({"speed": 2400, "ratio": 20, "efficiency": 80})
    assert gearbox["speed_out"] == 120
    assert gearbox["torque_out"] == pytest.approx(19.2)
    assert gearbox["loss"] == pytest.approx(0.2 * 1.2 * 2400 * math.pi / 30)
    drone = models["drone"]
    assert drone.evaluate({"payload": 0})["flight"] == pytest.approx(60 * 5 * 14.8 * 0.8 / 150)
    assert drone.evaluate({"thrust": 1})["flight"] == 0
    assert drone.evaluate({"payload": 1})["flight"] < drone.evaluate({})["flight"]
    case = interactive.InteractiveCase(engine="interactive", template="lamp", values={"limit": 10})
    assert interactive.run(case)["model"]["controls"][1]["value"] == 10
    assert models["lamp"].controls[1].value == 90


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"template": "../lamp"},
        {"template": "unknown"},
        {"template": "lamp", "model": spring()},
        {"template": "lamp", "values": {"auto": 0.5}},
        {"template": "lamp", "values": {"light": 101}},
        {"template": "lamp", "values": {"limit": float("inf")}},
        {"template": "lamp", "values": {"url": 1}},
        {"model": spring() | {"script": "alert(1)"}},
        {"model": spring() | {"presets": [{"label": "x", "values": {"travel": -1}}]}},
        *[
            {"model": spring() | {"calculations": [{"id": "force", "op": op, "args": args}]}}
            for op, args in [
                ("eval", [1]),
                ("div", [1, 0]),
                ("mul", ["force", 2]),
                ("pow", [10, 999]),
                ("sub", [1]),
                ("add", ["missing", 2]),
            ]
        ],
    ],
)
def test_invalid_study(extra):
    with pytest.raises(ValueError):
        simulator_modules.run_case(interactive.InteractiveCase(engine="interactive", **extra))


@pytest.mark.parametrize(
    "fields",
    [
        {"goal_task": "test"},
        {"placement": {"thread": "assembly", "sha": "a" * 64, "revision": 1}},
    ],
)
def test_interactive_outside_design_chat(tmp_path, monkeypatch, fields):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    path = tmp_path / ("b" * 32)
    path.mkdir()
    (path / "context.json").write_text(Context(project="other", **fields).model_dump_json())

    async def test():
        server = profile(path)
        tools = {t.name for t in await server.list_tools()}
        assert {"simulator_catalog", "run_simulator"} <= tools
        result = (
            await server.call_tool(
                "run_simulator",
                {
                    "case": {
                        "engine": "interactive",
                        "template": "lamp",
                        "values": {"limit": 61, "auto": 0},
                    }
                },
            )
        )[1]
        assert result["outputs"]["power"] == 61

    asyncio.run(test())


def test_offline_reader_matches_solver():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("The offline reader test needs Node.js")
    script = Path(__file__).resolve().parents[1] / "desktop/Simulation/study.js"
    runner = (
        script.read_text()
        + """
        const studies=JSON.parse(require('fs').readFileSync(0,'utf8'));
        const results = studies.map(([model,samples])=>samples.map(values=>{
          const state=StudyView.evaluate(model,values);
          return model.outputs.map(o=>state[o.ref]);
        }));
        process.stdout.write(JSON.stringify(results));
    """
    )
    fixtures = []
    expected = []
    for model in [*interactive.templates().values(), interactive.Study.model_validate(spring())]:
        values = {c.id: c.value for c in model.controls}
        samples = [values, *(values | p.values for p in model.presets)]
        for c in model.controls:
            steps = round((c.max - c.min) / c.step)
            for i in range(min(100, steps) + 1):
                tick = round(i * steps / min(100, steps))
                samples.append(values | {c.id: c.max if tick == steps else c.min + tick * c.step})
        fixtures.append([model.model_dump(), samples])
        expected.append([list(model.evaluate(v).values()) for v in samples])
    raw = subprocess.check_output(
        [node, "-e", runner], input=json.dumps(fixtures), text=True, timeout=15
    )
    for rows, reference in zip(json.loads(raw), expected, strict=True):
        for row, baseline in zip(rows, reference, strict=True):
            assert row == pytest.approx(baseline)
