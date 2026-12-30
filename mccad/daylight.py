"""Rebuild the named Daylight template in CAD Chat. No arbitrary Python or paths from chat."""

import hashlib
import io
import json
import os
from pathlib import Path
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile

from . import eda, interactive
from .api import outputs, worker
from .chat_iterations import describe_step
from .packages import publish_files, save, sha

Stage = Literal["base", "assembly", "test"]

GUIDANCE = """
Only for an explicit Daylight lamp sample/template request or a follow-up to that sample:
For adjusting the simulation alone use run_simulator with engine interactive and template lamp.
For a build use daylight_lamp once for the requested checkpoint. The fixed 5 V template supplies
a 122 mm base, the KiCad design and firmware. Base builds just the enclosure, board,
dial and display. Assembly adds the arm, shade, sensor and LED with the wiring view.
Test builds the whole sample, runs the requested dimming check, and uses local KiCad
when available. Use test alone for a combined build-and-test request. This dedicated
tool produces the CAD checkpoint, wiring viewer and kit. Do not add a parallel design,
research, separate illustration, separate manufacturing workflow, or duplicate posts
for this template. Assembly already posts the wiring diagram. The card shows the
measurements. Skip progress messages and tables. Give one short next step or result
in a single sentence. Say "Open wiring & build kit" to explain the button. Never
claim an original circuit, an editable native revision or a physical test. For other
designs, changed geometry or a custom circuit use the normal design tools instead.
"""


def available(context):
    # A gallery project already has the reference files. Never rebuild over it.
    return (
        not context.example_reference
        and not context.base
        and context.goal_task is None
        and not context.placement
        and os.environ.get("MCCAD_TEAM") != "1"
        and template().is_file()
    )


def guidance(request):
    """Keep sample-specific instructions out of unrelated conversations."""
    if not getattr(request, "agent_mode", False) or not available(request.context):
        return ""
    messages = [request.text, *(m.content for m in request.history)]
    if any("daylight" in text.casefold() for text in messages):
        return GUIDANCE
    if run := request.context.viewed_run:
        try:
            source = json.loads((outputs() / "v2" / run / "source.json").read_bytes())
        except (OSError, ValueError):
            return ""
        if isinstance(source, dict) and source.get("kind") == "daylight.template":
            return GUIDANCE
    return ""


def wiring_post():
    return {
        "topic": "electrical",
        "text": "Route the J2 sensor and J5 LED pairs through the hollow arm. Keep J3 and J4 in the base.",
        "diagram": {
            "blocks": [
                {"role": "power", "label": "J1 · 5 V"},
                {"role": "sensor", "label": "J2 · Top sensor", "occurrence": "photocell"},
                {"role": "device", "label": "J3 · Dial"},
                {"role": "controller", "label": "U1"},
                {"role": "device", "label": "J4 · Display"},
                {"role": "device", "label": "J5 · LED"},
            ],
            "links": [
                {"source": "J1 · 5 V", "target": "U1", "signal": "Supply"},
                {"source": "J2 · Top sensor", "target": "U1", "signal": "LIGHT"},
                {"source": "J3 · Dial", "target": "U1", "signal": "LIMIT"},
                {"source": "U1", "target": "J4 · Display", "signal": "I²C"},
                {"source": "U1", "target": "J5 · LED", "signal": "PWM via R2"},
            ],
        },
    }


def template():
    engine = Path(__file__).resolve().parents[1]
    if (engine / "components.json").is_file():
        return engine.parent / "Daylight-kit.zip"
    return engine / "website/assets/daylight-kit.zip"


def sample(ambient, ceiling, automatic=True):
    outputs = interactive.templates()["lamp"].evaluate(
        {"light": ambient, "limit": ceiling, "auto": int(automatic)}
    )
    return int(outputs["power"])


def simulate(ceiling):
    sweep = [sample(a, ceiling) for a in range(101)]
    if sweep != sorted(sweep, reverse=True) or any(
        sample(a, ceiling, False) != ceiling for a in range(101)
    ):
        raise ValueError("LED response or manual override failed")
    return {
        "ceiling": ceiling,
        "night": sweep[5],
        "office": sweep[48],
        "sunlight": sweep[95],
        "manual": ceiling,
    }


def check_board(assets):
    design = eda.import_bytes(assets["board/board.kicad_pcb"], assets["board/board.kicad_sch"])
    pins = [eda.Pinout(ref="U1", pins={"2": "/LIGHT", "3": "/LIMIT", "6": "/PWM"})]
    validation = eda.eda_validate(eda.ValidateBoard(handle=design["handle"], expected=pins))[
        "validation"
    ]
    if validation["issues"]:
        raise ValueError("Daylight signal pin mismatch")
    if not eda.cli_path():
        return "KiCad unavailable · installation required to recheck the included board files"
    exported = eda.eda_export(
        eda.ExportBoard(
            handle=design["handle"],
            manufacturing=True,
            layers=["F.Cu", "B.Cu", "F.Mask", "B.Mask", "F.Silkscreen", "Edge.Cuts"],
        )
    )
    report = exported["export"]
    if report["issues"] or report["kicad"]["status"] != "checked":
        raise ValueError("Daylight board checks failed")
    files = outputs() / "v2" / exported["run"]
    for name in ("kicad-erc.json", "kicad-drc.json", "board.step"):
        assets[name] = (files / name).read_bytes()
    assets["electrical-checks.json"] = (files / "eda-export.json").read_bytes()
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as fab:
        for name in report["fabrication_files"]:
            fab.write(files / name, name)
    assets["Daylight-fabrication.zip"] = output.getvalue()
    counts = report["eda"]
    return (
        f"KiCad {report['kicad']['version']} · ERC, DRC and parity passed · "
        f"{counts['drills']} holes and {counts['segments']} traces checked"
    )


def make_kit(root, assets):
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in assets.items()}
    with ZipFile(root / "daylight-kit.zip", "w", ZIP_DEFLATED) as kit:
        for name, data in assets.items():
            kit.writestr("Daylight/" + name, data)
        kit.writestr(
            "Daylight/manifest.json",
            json.dumps({"status": "prototype", "sha256": hashes}, indent=2),
        )


def build(context, stage: Stage, ceiling: int):
    if stage not in ("base", "assembly", "test") or not 0 <= ceiling <= 100:
        raise ValueError("Choose a Daylight stage and a ceiling between 0 and 100")
    if os.getenv("MCCAD_TEAM") == "1" or context.placement or context.base:
        raise ValueError("Start Daylight in a new local project")
    with ZipFile(template()) as source:
        manifest = json.loads(source.read("Daylight/manifest.json"))
        assets = {name: source.read("Daylight/" + name) for name in manifest["sha256"]}
    if any(
        hashlib.sha256(data).hexdigest() != manifest["sha256"][key] for key, data in assets.items()
    ):
        raise ValueError("The Daylight template has changed")
    with eda.workdir() as temp:
        root = Path(temp)
        with eda.workdir() as scratch:
            work = Path(scratch)
            (work / "board").mkdir()
            (work / "board/board.kicad_pcb").write_bytes(assets["board/board.kicad_pcb"])
            worker("daylight_model", work, stage)
            report = json.loads((work / "mechanical-checks.json").read_bytes())
            for item in (work / "print").glob("*.stl"):
                name = "print/" + item.name
                if sha(item) != manifest["sha256"][name]:
                    raise ValueError("The printed part differs from its verified mesh: " + name)
                assets[name] = item.read_bytes()
            for name in ("assembly.glb", "assembly.step"):
                assets[name] = (work / name).read_bytes()
                (root / name).write_bytes(assets[name])
        labels = {
            "base": "Daylight · Base and controls",
            "assembly": "Daylight · Wired lamp",
            "test": "Daylight · Dimming test",
        }
        summary = "122 mm base · Board supports, dial and display opening"
        if stage != "base":
            summary = "J2 · Top sensor   /   J5 · LED   /   J3 · Dial   /   J4 · Display"
            master = json.loads(assets["mechanical-checks.json"])
            if report["intersection_volumes_mm3"] != master["intersection_volumes_mm3"]:
                raise ValueError("The lamp geometry differs from the verified kit")
            if stage == "test":
                levels = simulate(ceiling)
                checked = check_board(assets)
                summary = (
                    f"Night {levels['night']}% · Office {levels['office']}% · Sunlight {levels['sunlight']}% · "
                    f"Manual {levels['manual']}%\n{checked}"
                )
                assets["simulation.json"] = json.dumps(
                    {"pwm_percent": levels, "board": checked, "hardware": "untested"}, indent=2
                ).encode()
            make_kit(root, assets)
        save(root, "mechanical-checks.json", report)
        save(root, "source.json", {"kind": "daylight.template", "stage": stage, "ceiling": ceiling})
        save(root, "provenance.json", {"project": context.project, "title": "Daylight desk lamp"})
        label = labels[stage]
        record = publish_files(
            root,
            {
                "project": context.project,
                "branch": context.branch,
                "status": "preview",
                "label": label,
                "iteration_phase": "fit",
                "solids": report["step_solids"],
                "issues": [],
                "interference_count": 0,
                "daylight": stage,
            },
        )
    step = describe_step(record, "fit", label)
    step["daylight_report"] = summary
    step["daylight_stage"] = stage
    if stage != "base":
        step["daylight_limit"] = ceiling
        step["simulation_case"] = {"engine":"interactive", "template":"lamp", "values":{"limit":ceiling}}
    return step


def register(server, context):
    @server.tool()
    def daylight_lamp(stage: Stage, ceiling: int = 90) -> dict[str, object]:
        """Build only the named Daylight lamp template. Use base for the base, assembly for the wired lamp, test for dimming, local KiCad validation and the kit. Ceiling is 0–100 percent. No hardware test."""
        return build(context, stage, ceiling)
