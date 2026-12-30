"""Keep the offline lamp, editable PCB and Outpace import in agreement."""

import base64
import json
from itertools import pairwise
from pathlib import Path
from zipfile import ZipFile

import pytest

from examples.daylight.package import build
from mccad import eda

ROOT = Path(__file__).resolve().parents[1] / "examples" / "daylight"


def test_daylight_import_and_rendered_connections(tmp_path, monkeypatch):
    build(tmp_path)
    bundle = tmp_path / "Daylight-KiCad.zip"
    html = (tmp_path / "Daylight.html").read_text()
    assert base64.b64encode(bundle.read_bytes()).decode() in html
    assert "@@" not in html and "<svg" in html
    with ZipFile(bundle) as archive:
        archive.extractall(tmp_path)
    folder = tmp_path / "Daylight"
    assert (folder / "Daylight.pretty/DIP8.kicad_mod").is_file()
    assert (folder / "Daylight.kicad_sym").is_file()
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "daylight-test")
    result = eda.import_bytes(
        (folder / "board.kicad_pcb").read_bytes(), (folder / "board.kicad_sch").read_bytes()
    )
    assert result["eda"]["footprints"] == 10 and result["eda"]["nets"] == 9
    design = eda.eda_design_read(eda.BundleRef(handle=result["handle"]))["design"]
    view = json.loads((ROOT / "layout.json").read_text())
    assert view["parts"].keys() == design["components"].keys()
    for ref, part in view["parts"].items():
        pads = design["components"][ref]["pads"]
        for i, (pad, (x, y, net)) in enumerate(zip(pads, part["pads"], strict=True), 1):
            assert pad["pin"] == str(i) and pad["net"] == "/" + net
            assert pad["at_mm"] == pytest.approx([x * 1.27, y * 1.27])
    tracks = iter(design["segments"])
    for net, layer, points in view["tracks"]:
        for start, end in pairwise(points):
            segment = next(tracks)
            assert segment["layer"] == ("B.Cu" if layer else "F.Cu")
            assert segment["net"] == "/" + net
            for key, xy in [("start", start), ("end", end)]:
                assert segment[key] == pytest.approx([v * 1.27 for v in xy])
    assert next(tracks, None) is None
    pins = [eda.Pinout(ref="U1", pins={"2": "/LIGHT", "3": "/LIMIT", "6": "/PWM"})]
    report = eda.eda_validate(
        eda.ValidateBoard(handle=result["handle"], expected=pins, kicad=True)
    )["validation"]
    assert not report["issues"]
    assert report["kicad"]["status"] == ("checked" if eda.cli_path() else "unavailable")


def test_complete_lamp_kit_and_website(tmp_path):
    import hashlib
    import io

    build(tmp_path)
    html = (tmp_path / "Daylight.html").read_bytes()
    public = ROOT.parents[1] / "website" / "assets"
    assert html == (public / "daylight.html").read_bytes()
    kit = (tmp_path / "Daylight-kit.zip").read_bytes()
    assert base64.b64encode(kit) in html
    with ZipFile(io.BytesIO(kit)) as bundle:

        def read(name):
            return bundle.read("Daylight/" + name)

        manifest = json.loads(read("manifest.json"))
        assert manifest["status"] == "prototype"
        for name, digest in manifest["sha256"].items():
            assert hashlib.sha256(read(name)).hexdigest() == digest
            source = (
                (ROOT.parents[1] / "mccad/daylight_model.py") if name == "model.py" else ROOT / name
            )
            if source.is_file():
                assert read(name) == source.read_bytes(), name
        assert base64.b64encode(read("assembly.glb")) in html
        assert len([n for n in bundle.namelist() if n.endswith(".stl")]) == 5
        assert read("firmware/daylight.hex").strip().endswith(b":00000001FF")
        fit = json.loads(read("mechanical-checks.json"))
        assert fit["step_solids"] == 11
        assert len(fit["intersection_volumes_mm3"]) == 55
        assert all(a[2] < 1e-4 for a in fit["intersection_volumes_mm3"])
        checks = json.loads(read("electrical-checks.json"))
        assert not checks["issues"] and checks["kicad"]["status"] == "checked"
        assert checks["eda"]["drills"] == 29 and checks["eda"]["segments"] == 45
        assert checks["readback"]["drills_match"]
        assert all(v["missing"] == 0 for v in checks["readback"]["straight_segments"].values())
        with ZipFile(io.BytesIO(read("Daylight-fabrication.zip"))) as fab:
            assert len(fab.namelist()) == 8
            assert checks["readback"]["sha256"] == {
                f: hashlib.sha256(fab.read(f)).hexdigest() for f in fab.namelist()
            }


def test_user_local_kicad(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("MCCAD_KICAD_CLI", raising=False)
    executable = tmp_path / "Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
    monkeypatch.setattr(eda.shutil, "which", lambda path: path if path == str(executable) else None)
    assert eda.cli_path() == str(executable)


def test_template_in_cad_chat(tmp_path, monkeypatch):
    import hashlib

    from mccad import daylight
    from mccad.chat_agent import report_tool
    from mccad.chat_tools import Context
    from mccad.sensor_diagram import SensorDiagram

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "daylight-test")
    context = Context(project="daylight-test")
    with pytest.raises(ValueError):
        daylight.build(context, "test", 101)
    with pytest.raises(ValueError):
        daylight.build(context, "custom", 50)
    monkeypatch.setenv("MCCAD_TEAM", "1")
    with pytest.raises(ValueError):
        daylight.build(context, "base", 90)
    monkeypatch.delenv("MCCAD_TEAM")
    diagram = SensorDiagram.model_validate(daylight.wiring_post()["diagram"])
    assert [b.occurrence for b in diagram.blocks if b.role == "sensor"] == ["photocell"]
    for stage, count in [("base", 6), ("assembly", 11), ("test", 11)]:
        step = daylight.build(context, stage, 90)
        events = []
        report_tool(
            "daylight_lamp", step, lambda event, events=events, **p: events.append((event, p))
        )
        assert events[0] == ("iteration", {"checkpoint": step})
        if stage == "base":
            assert len(events) == 1
        else:
            assert len(events) == 2 and events[1][0] == "work_result"
            receipt = events[1][1]["result"]
            assert receipt["topic"] == "simulate"
            assert json.loads(receipt["interactiveStudy"])["controls"][1]["value"] == 90
        assert step["solids"] == count and step["interference_count"] == 0
        folder = tmp_path / "v2" / step["id"]
        assert json.loads((folder / "source.json").read_text())["stage"] == stage
        checks = json.loads((folder / "mechanical-checks.json").read_text())
        assert len(checks["intersection_volumes_mm3"]) == count * (count - 1) // 2
        archive = folder / "daylight-kit.zip"
        if stage == "base":
            assert not archive.exists() and "daylight_limit" not in step
            continue
        assert step["daylight_limit"] == 90
        with ZipFile(archive) as kit:
            for name, sha in json.loads(kit.read("Daylight/manifest.json"))["sha256"].items():
                assert hashlib.sha256(kit.read("Daylight/" + name)).hexdigest() == sha
            for file in ("assembly.glb", "assembly.step"):
                assert kit.read("Daylight/" + file) == (folder / file).read_bytes()
            if stage == "test":
                result = json.loads(kit.read("Daylight/simulation.json"))
                assert result["hardware"] == "untested"
                assert result["pwm_percent"] == {
                    "ceiling": 90,
                    "night": 90,
                    "office": 53,
                    "sunlight": 5,
                    "manual": 90,
                }
                assert ("parity passed" if eda.cli_path() else "unavailable") in result["board"]
                monkeypatch.setattr(eda, "cli_path", lambda: None)
                design = {
                    p: kit.read("Daylight/" + p)
                    for p in ("board/board.kicad_sch", "board/board.kicad_pcb")
                }
                assert "unavailable" in daylight.check_board(design)


def test_template_prompt_and_dial():
    from examples.daylight.video.record import PROMPTS
    from mccad.daylight import simulate

    page = (ROOT.parents[1] / "website/index.html").read_text()
    assert len(PROMPTS) == 3
    for prompt in PROMPTS:
        assert page.count(f'data-prompt="{prompt}"') == 1
    for limit in range(101):
        result = simulate(limit)
        assert result["manual"] == result["night"] == limit
        assert result["office"] >= result["sunlight"]


def test_daylight_guidance_scope(monkeypatch, tmp_path):
    from mccad.daylight import guidance
    from mccad.desktop_chat import Prompt

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    ordinary = Prompt(
        action="prompt",
        turn="c" * 32,
        text="Create a passive shelf",
        agent_mode=True,
        context={"project": "daylight-scope"},
    )
    assert not guidance(ordinary)
    lamp = ordinary.model_copy(update={"text": "Use the Daylight lamp template."})
    assert "daylight_lamp" in guidance(lamp)
    assert not guidance(lamp.model_copy(update={"agent_mode": False}))
    path = tmp_path / "v2" / ("a" * 32)
    path.mkdir(parents=True)
    (path / "source.json").write_text('{"kind": "daylight.template"}')
    followup = ordinary.model_copy(update={"text": "Test the attached board."})
    followup.context.viewed_run = path.name
    assert "daylight_lamp" in guidance(followup)


def test_study_matches_firmware(tmp_path):
    """Use the shipping C implementation as the independent PWM oracle."""
    import shutil
    import subprocess

    from mccad.interactive import templates

    compiler = shutil.which("cc")
    if not compiler:
        pytest.skip("Requires a host C compiler")
    source = tmp_path / "response.c"
    source.write_text("""#include <stdio.h>
#include "control.h"
int main(void) {
    for (int automatic=0; automatic<2; ++automatic)
        for (int limit=0; limit<=100; ++limit)
            for (int adc=0; adc<=1023; ++adc)
                putchar(brightness(adc,limit,automatic));
    return 0;
}
""")
    exe = tmp_path / "response"
    subprocess.run([compiler, "-I", ROOT / "firmware", source, "-o", exe], check=True)
    pwm = subprocess.check_output([exe])
    model = templates()["lamp"]
    for auto in (0, 1):
        for limit in range(101):
            for light in range(101):
                sample = model.evaluate({"auto": auto, "limit": limit, "light": light})
                expected = pwm[(auto * 101 + limit) * 1024 + int(sample["adc"])]
                assert sample["pwm"] == expected
                assert sample["power"] == (expected * 100 + 127) // 255
