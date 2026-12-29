import asyncio
import hashlib
import json
from zipfile import ZipFile

import pytest

from mccad.chat_tools import profile
from mccad.design_evidence import (
    DrawingCheck,
    TravelTarget,
    compare,
    motion_evidence,
)
from mccad.design_workflow import WorkflowProject, workflow_read
from mccad.packages import save, verified_manifest
from mccad.project_chat import conversation_folder
from mccad.sensor_diagram import SensorDiagram
from mccad.supplier_library import Supplier, fetch, verified


def chat(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    turn = tmp_path / ("a" * 32)
    turn.mkdir()
    save(turn, "context.json", {"project": "fixture", "discussion_topic": "design"})
    save(turn, "brief-scope.json", {})
    save(turn, "network.json", {"research": True})
    server = profile(turn)

    def call(tool, **kw):
        return asyncio.run(server.call_tool(tool, kw))[1]

    return call, turn


def test_direction_and_correction(tmp_path, monkeypatch):
    call, path = chat(tmp_path, monkeypatch)
    call("read_project_workflow")
    card = call(
        "offer_direction",
        question="Material?",
        default="Steel",
        reason="Stiff",
        alternative="Aluminum",
        tradeoff="Light",
    )
    assert card["choices"][0]["label"] == "Steel" and not workflow_read(
        WorkflowProject(project="fixture")
    ).get("decision")
    call("update_design_brief", markdown="Trial steel bracket")
    contract = {"checks": [{"kind": "span", "label": "Width", "axis": "x", "maximum": 32}]}
    call("set_brief_checks", contract=contract)
    call("update_design_brief", markdown="User chose aluminum", correction_reason="Reply")
    assert (path / "refreeze.json").is_file()
    call("set_brief_checks", contract=contract)
    assert not (path / "refreeze.json").exists()
    assert (
        json.loads(next(path.glob("superseded-*.json")).read_text())["notes"]
        == "Trial steel bracket"
    )


def test_reference_reuse(tmp_path, monkeypatch):
    import io

    from reportlab.pdfgen.canvas import Canvas

    call, path = chat(tmp_path, monkeypatch)
    buf = io.BytesIO()
    doc = Canvas(buf)
    doc.drawString(30, 40, "Hinge detail. Bore spacing 40 mm")
    doc.save()

    def retrieve(url, target, limit):
        target.write_bytes(buf.getvalue())
        return url

    monkeypatch.setattr("mccad.design_evidence.retrieve", retrieve)
    data = {"url": "https://example.org/spec.pdf", "title": "Hinge", "first_page": 9}
    result = call("attach_reference", **data)
    save(path, "network.json", {"research": False})
    assert result == call("attach_reference", **data)
    pages = call("search_project_pdf", id=result["id"], query="spacing")
    assert pages["matches"][0]["printed_page"] == 9
    assert call("read_project_workflow")["attachments"][0]["provenance"]["url"] == data["url"]


def test_wrong_pitch_and_partial_stroke():
    dims = DrawingCheck(
        ids=["a", "b"], source="test drawing", measurement="pitch", nominal=1, unit="in"
    )
    bounds = {"a": [0, 0, 0, 2, 2, 2], "b": [12, 0, 0, 14, 2, 2]}
    assert compare(dims, bounds)["status"] == "mismatch"
    dims.nominal = 12 / 25.4
    assert compare(dims, bounds)["status"] == "matched"
    dims.uncertainty = 0.01
    assert compare(dims, bounds)["status"] == "open"
    m = {"run": "fixture", "sha256": {"assembly.step": "sha"}, "revision": "one"}
    case = {
        "status": "preview_motion",
        "selected": "fixture",
        "step_sha256": "sha",
        "revision": "one",
        "motion": {"interval": [0, 10]},
    }
    req = TravelTarget(name="slide", motion_run="1" * 32, required=10.2)
    assert motion_evidence(m, case, req)["coverage"] == "partial"
    m["revision"] = "other"
    with pytest.raises(ValueError):
        motion_evidence(m, case, req)


def test_duplicate_ports():
    payload = {
        "blocks": [
            {"label": k, "role": "device", "bus": "shared", "address": "1"} for k in ["a", "b"]
        ],
        "links": [{"source": "a", "target": "b", "signal": "power"}],
    }
    with pytest.raises(ValueError, match="Duplicate bus address"):
        SensorDiagram.model_validate(payload)


def source(x=20):
    return {
        "kind": "custom.v1",
        "graph": {
            "version": "model.v1",
            "unit": "mm",
            "features": {"blank": {"op": "box", "size": [4, 4, 4], "origin": [0, 0, 0]}},
            "parts": {"bar": {"body": "blank", "density_kg_m3": 2700}},
            "occurrences": {
                "block": {"part": "bar", "origin": [0, 0, 0]},
                "other": {"part": "bar", "origin": [x, 0, 0]},
            },
        },
    }


def test_run_continuity_and_offline_package(tmp_path, monkeypatch):
    call, _path = chat(tmp_path, monkeypatch)
    call("read_project_workflow")
    call(
        "set_brief_checks",
        contract={"checks": [{"kind": "span", "label": "width", "axis": "x", "maximum": 50}]},
    )
    args = {"request": {"source": source()}, "label": "Pair"}
    row = call("change_preview", **args)
    assert call("change_preview", **args)["id"] == row["id"]
    folder = conversation_folder() / "fixture"
    folder.mkdir(parents=True)
    diagram = {
        "blocks": [
            {"label": "A", "role": "sensor", "occurrence": "block"},
            {"label": "B", "role": "controller", "occurrence": "other"},
        ],
        "links": [{"source": "A", "target": "B", "signal": "signal"}],
    }
    save(
        folder,
        "main.json",
        {
            "project": "fixture",
            "options": [row],
            "messages": [
                {"role": "assistant", "text": "sense", "cadRun": row["id"], "diagram": diagram}
            ],
        },
    )
    stage = {
        "name": "move",
        "motion": {
            "moving": ["block"],
            "joint": {"kind": "slide", "axis": [1, 0, 0], "travel_mm": 40},
        },
        "required": 40,
    }
    report = call(
        "audit_preview",
        run=row["id"],
        review={
            "cycle": [
                {
                    "name": "approach",
                    "motion": {
                        "moving": ["block"],
                        "joint": {"kind": "slide", "axis": [1, 0, 0], "travel_mm": 5},
                    },
                    "required": 5,
                },
                stage,
            ],
            "access": {
                "plug": {
                    "start_mm": [1, 1, -2],
                    "direction": [0, 0, 1],
                    "length_mm": 10,
                    "tool_diameter_mm": 1,
                }
            },
        },
    )
    assert (
        report["cycle"]["stages"][0]["status"] == "clear"
        and report["cycle"]["stages"][1]["status"] == "blocked"
        and report["access"]["plug"]["status"] == "blocked"
    )
    pkg = call("export_review", run=row["id"])
    with ZipFile(tmp_path / "v2" / pkg["review_run"] / "review.zip") as z:
        assert f"audits/{report['audit_run']}/pose-1.json" in z.namelist()
        assert f"audits/{report['audit_run']}/pose-2.json" not in z.namelist()
        assert b"Next test" in z.read("index.html")
        assert b"Service or installation path obstructed." in z.read("index.html")
        assert "diagram.svg" in z.namelist()
        assert b"terminals open" in z.read("wiring.csv")
        assert json.loads(z.read("review-status.json"))["latest_audit"]
        for filename, digest in json.loads(z.read("sha256.json")).items():
            assert hashlib.sha256(z.read(filename)).hexdigest() == digest


def test_arbitrary_component_link(tmp_path, monkeypatch):
    import cadquery as cq

    from mccad.change import preview
    from mccad.project_parts import result_parts
    from mccad.revisions import Write

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    step = tmp_path / "motor.step"
    assy = cq.Assembly(name="Sample")
    assy.add(cq.Solid.makeCylinder(2, 4), name="Spindle")
    assy.export(str(step))
    data = step.read_bytes()
    item = Supplier(
        vendor="Other",
        sku="S",
        variant="spindle",
        url="https://example.org/s.step",
        expected_sha256=hashlib.sha256(data).hexdigest(),
    )

    def retrieve(url, target, limit):
        target.write_bytes(data)
        return url

    monkeypatch.setattr("mccad.supplier_library.retrieve", retrieve)
    with pytest.raises(ValueError, match="disabled"):
        fetch("", item, False)
    with pytest.raises(ValueError, match="mismatch"):
        fetch("", item.model_copy(update={"expected_sha256": "0" * 64}), True)
    folder, _ = fetch("", item, True)
    assert fetch("", item, False)[0] == folder
    for x in [20, 30]:
        s = source(x)
        s["graph"]["frames"] = {"mount": {"origin": [x, 0, 0]}}
        s["graph"]["occurrences"]["other"].update(frame="mount", origin=[0, 0, 0])
        s["links"] = {
            "installed": {"frame": "mount", "sha256": item.expected_sha256, "replaces": ["other"]}
        }
        receipt = preview(Write(project="other", key="test", source=s), label="Motion study")
        root, manifest, *_ = verified_manifest(receipt["handle"])
        linked = json.loads((root / "linked.json").read_bytes())
        assert linked["scene.step"]["solids"] == 2 and linked["instances"]["installed__0"][
            "bounds"
        ][0] == pytest.approx(x - 2)
        assert "other" not in linked["instances"]
        assert len(result_parts(root, manifest, False)["items"]) == 2
    from mccad.design_evidence import Audit, run_audit

    stage = {
        "name": "swing",
        "motion": {
            "moving": ["installed__fixed"],
            "joint": {"kind": "hinge", "axis": [0, 0, 1], "pivot_mm": [10, 0, 0], "travel_deg": 90},
        },
        "required": 90,
    }
    audit = run_audit(root, manifest, Audit(cycle=[stage]), tmp_path)
    assert audit["cycle"]["stages"][0]["status"] == "clear"
    end = json.loads((tmp_path / "pose-1.json").read_text())
    assert end["frame"]["poses"]["installed__0"]["origin"] == pytest.approx([10, 20, 0])
    assert end["bounds_mm"]["installed__0"] == pytest.approx([8, 18, 0, 12, 22, 4], abs=1e-5)
    turn = tmp_path / ("b" * 32)
    turn.mkdir()
    save(turn, "context.json", {"project": "other", "discussion_topic": "design"})
    save(turn, "agent-mode.json", {"version": 1})
    history = conversation_folder() / "other"
    history.mkdir(parents=True, exist_ok=True)
    save(
        history,
        "main.json",
        {"project": "other", "messages": [], "options": [{"id": receipt["run"]}]},
    )
    server = profile(turn)
    result = asyncio.run(
        server.call_tool("preview_sweep", {"run": receipt["run"], "motion": stage["motion"]})
    )[1]
    assert result["cycle"]["geometry"] == "linked scene" and result["audit_run"]
    assert "motion_run" not in result
    (folder / "source.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        verified(item.expected_sha256)


def test_engagement_uses_actual_depth():
    import cadquery as cq

    from mccad.linked_geometry import engagement

    bore = cq.Solid.makeCylinder(7, 8).cut(cq.Solid.makeCylinder(2, 8))
    screw = cq.Solid.makeCylinder(2.4, 12, (0, 0, 3))
    assert engagement(screw, bore, screw.intersect(bore))["depth_mm"] == pytest.approx(5)
    shifted = screw.translate((0.1, 0, 0))
    assert engagement(shifted, bore, shifted.intersect(bore)) is None


def test_pattern_is_derived_in_host_frame_and_fails_closed():
    import cadquery as cq

    from mccad.linked_geometry import cylinders, drill
    from mccad.supplier_library import Mount

    shape = cq.Solid.makeBox(20, 20, 3).cut(cq.Solid.makeCylinder(2, 3, (7, 8, 0)))
    axes = cylinders(shape)
    idx = next(i for i, row in enumerate(axes) if row["internal"] and row["full"])
    key = "1" * 64
    spec = Mount(
        sha256=key,
        origin=[100, 10, -4],
        drill=[{"host": "stock", "body": 0, "cylinders": [idx], "clearance_diameter_mm": 5}],
    )
    plan = {
        "model": {"occurrences": {"stock": {"part": "plate"}}},
        "placements": {"stock": {"origin": [100, 10, 0]}},
        "links": {"fit": spec.model_dump()},
    }
    definitions = {key: ({}, {"bodies": [{"cylinders": axes}]}, [shape])}
    host = cq.Solid.makeBox(20, 20, 5)
    drilled = drill(plan, "plate", host, definitions)
    assert any(r["start"] == [7, 8, 0] and r["diameter"] == 5 for r in cylinders(drilled))
    plan["links"]["fit"]["degrees"] = 180
    with pytest.raises(ValueError, match="stock axis"):
        drill(plan, "plate", host, definitions)


def test_cycle_keeps_previous_endpoint_and_stops_at_blocker(tmp_path):
    import cadquery as cq

    from mccad.operation_cycle import check

    assy = cq.Assembly(name="Travel")
    assy.add(cq.Solid.makeBox(2, 2, 2), name="slider")
    assy.add(cq.Solid.makeBox(2, 2, 2, (15, 0, 0)), name="obstacle")
    assy.export(str(tmp_path / "scene.step"))
    save(
        tmp_path,
        "plan.json",
        {
            "model": {"occurrences": {"slider": {}, "obstacle": {}}},
            "placements": {k: {"origin": [0, 0, 0]} for k in ("slider", "obstacle")},
        },
    )

    def step(name, travel):
        return {
            "name": name,
            "required": travel,
            "motion": {
                "moving": ["slider"],
                "joint": {"kind": "slide", "axis": [1, 0, 0], "travel_mm": travel},
            },
        }

    save(tmp_path, "cycle.json", [step("rise", 10), step("cross", 10), step("return", -20)])
    check(tmp_path)
    report = json.loads((tmp_path / "cycle-results.json").read_bytes())
    assert report["unreached"] == ["return"]
    pose = json.loads((tmp_path / "pose-1.json").read_bytes())["frame"]
    assert pose["poses"]["slider"]["origin"] == [10, 0, 0]
    assert not (tmp_path / "pose-2.json").exists()
    assert pose["poses"]["obstacle"]["origin"] == [0, 0, 0]
    assert [r["status"] for r in report["stages"]] == ["clear", "blocked"]
    assert json.loads((tmp_path / "pose-1.json").read_bytes())["bounds_mm"]["slider"][
        0
    ] == pytest.approx(10)


def test_catalog_list_does_not_fetch_or_assert_stock(monkeypatch, tmp_path):
    from mccad.supplier_library import supply

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    data = supply("list", "", None, False, None, 0)
    assert data["catalog"] and not any(r["cached"] for r in data["catalog"])
    assert not list(tmp_path.iterdir())


def test_generic_rules_do_not_supply_product_choices():
    from mccad.chat_agent import CHECKPOINT_GUIDANCE

    assert "current available compatible hardware" in CHECKPOINT_GUIDANCE
    assert "offer_direction" in CHECKPOINT_GUIDANCE
    assert "Continue immediately" in CHECKPOINT_GUIDANCE
    assert "explicit eligibility" in CHECKPOINT_GUIDANCE
    assert "supplier_cad" in CHECKPOINT_GUIDANCE


def test_duplicate_power_branch_and_stale_anchor():
    from mccad.review_export import electrical_review

    blocks = [{"label": k, "role": "device", "occurrence": k} for k in ("feed", "a", "b")]
    links = [{"source": "feed", "target": k, "signal": "V", "branch": "1"} for k in ("a", "b")]
    with pytest.raises(ValueError, match="Duplicate power branch"):
        SensorDiagram.model_validate({"blocks": blocks, "links": links})
    links[1]["branch"] = "2"
    diagram = SensorDiagram.model_validate({"blocks": blocks, "links": links})
    csv, svg, issues = electrical_review(diagram.model_dump(), {"a", "feed"})
    assert b"b unbound" in csv and issues and b"<svg" in svg


def test_block_private_sources_without_network():
    from mccad.design_research import public_url

    for value in [
        "file:///tmp/model.step",
        "http://example.org/part.step",
        "https://example.local/x",
        "https://user:pass@example.org/",
    ]:
        with pytest.raises(ValueError):
            public_url(value)


def test_nested_mount_moves_with_frame_without_replacement():
    from mccad.operation_cycle import linked_members
    from mccad.travel import Motion

    plan = {
        "model": {
            "frames": {"lift": {}, "extend": {"parent": "lift"}, "socket": {"parent": "extend"}},
            "occurrences": {"beam": {"frame": "lift"}, "pin": {"frame": "socket"}, "floor": {}},
        },
        "links": {"tool": {"frame": "socket", "replaces": []}},
    }
    detail = {
        "instances": {
            "beam": {"instance": None},
            "pin": {"instance": None},
            "floor": {"instance": None},
            "tool__0": {"instance": "tool"},
        }
    }
    motion = Motion(
        frame="lift",
        secondary_frame="extend",
        extra_travel_mm=2,
        joint={"kind": "slide", "axis": [0, 0, 1], "travel_mm": 10},
    )
    assert linked_members(plan, detail, motion) == ({"beam", "pin", "tool__0"}, {"pin", "tool__0"})
    plan["links"]["tool"]["replaces"] = ["floor"]
    with pytest.raises(ValueError, match="partial motion"):
        linked_members(plan, detail, motion)


def test_one_supplier_receipt_per_fetch():
    from mccad.chat_results import receipts

    for action in ["list", "inspect"]:
        assert not list(receipts("supplier_cad", {"action": action, "summary": "4 solids"}))
    assert len(list(receipts("supplier_cad", {"action": "fetch", "summary": "4 solids"}))) == 1


def test_mount_exclusions_apply_across_links():
    from mccad.supplier_library import Mount, validate_links

    plan = {"model": {"occurrences": {"bar": {"part": "stock"}}}}
    first = Mount(
        sha256="1" * 64,
        drill=[{"host": "bar", "body": 0, "cylinders": [1], "clearance_diameter_mm": 3.4}],
    )
    second = Mount(sha256="2" * 64, replaces=["bar"])
    with pytest.raises(ValueError, match="retained host"):
        validate_links(plan, {"left": first, "right": second})


def test_multi_body_supplier_purchase_units(tmp_path, monkeypatch):
    import cadquery as cq

    from mccad.change import preview
    from mccad.project_parts import result_parts
    from mccad.revisions import Write
    from mccad.supplier_library import Mount

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    assembly = cq.Assembly(name="Ball caster")
    for index in range(3):
        assembly.add(cq.Solid.makeCylinder(1, 3, (index * 4, 0, 0)), name=f"part{index}")
    step = tmp_path / "sample.step"
    assembly.export(str(step))
    data = step.read_bytes()

    def retrieve(url, target, limit):
        target.write_bytes(data)
        return url

    monkeypatch.setattr("mccad.supplier_library.retrieve", retrieve)
    product = Supplier(
        vendor="Shop", sku="B", variant="Caster", url="https://example.org/caster.step"
    )
    _, metadata = fetch("", product, True)
    with pytest.raises(ValueError, match="different variant"):
        fetch("", product.model_copy(update={"sku": "C"}), True)
    sale = {
        "vendor": "Shop",
        "sku": "P",
        "item": "Separate pins",
        "quantity": 2,
        "bodies": [1, 2],
        "source": "https://example.org/pins",
        "observed": "2026-01-15",
    }
    with pytest.raises(ValueError, match="once per instance"):
        Mount(sha256=metadata["sha256"], separate=[sale, sale])
    s = source()
    s["links"] = {
        label: {
            "sha256": metadata["sha256"],
            "origin": [0, y, 0],
            "separate": [sale],
            "included": [key],
        }
        for label, y, key in [("left", 20, "block"), ("right", 40, "other")]
    }
    from mccad.brief_checks import Contract, Scope, Span

    expected = Contract(checks=[Span(kind="span", label="caster clearance", axis="y", maximum=10)])
    receipt = preview(
        Write(project="caster", key="test", source=s),
        label="Pair of casters",
        brief=(Scope(), expected),
    )
    test = next(x for x in receipt["brief_checks"]["checks"] if x["label"] == "caster clearance")
    assert test["status"] == "failed" and "41 mm" in test["detail"]
    root, manifest, *_ = verified_manifest(receipt["handle"])
    rows = result_parts(root, manifest, False)["items"]
    assert [(r["sku"], r["quantity"]) for r in rows] == [("B", 2), ("P", 4)]
    assert set(rows[0]["occurrences"]) == {"left__0", "right__0", "block", "other"}
    assert set(rows[1]["occurrences"]) == {"left__1", "left__2", "right__1", "right__2"}


def test_declared_departure_and_landing_keeps_full_interval():
    import cadquery as cq

    from mccad.travel import Motion
    from mccad.travel_check import check_pairs

    def try_stroke(z, travel, endpoint, extra=None):
        objects = {
            "load": cq.Solid.makeBox(2, 2, 2, (0, 0, z)),
            "table": cq.Solid.makeBox(10, 10, 5, (-3, -3, -5)),
        }
        if extra:
            objects["stop"] = extra
        case = Motion(
            moving=["load"],
            joint={"kind": "slide", "axis": [0, 0, 1], "travel_mm": travel},
            contacts=[{"first": "load", "second": "table", "normal": "z", "endpoint": endpoint}],
        )
        return check_pairs(objects, ["load"], case)

    assert try_stroke(0, 10, "start")["status"] == "clear"
    assert try_stroke(10, -10, "end")["status"] == "clear"
    assert try_stroke(0, -10, "start")["status"] == "blocked"
    assert try_stroke(-0.01, 10, "start")["status"] == "blocked"
    assert try_stroke(10, -9.9, "end")["status"] == "blocked"
    middle = cq.Solid.makeBox(1, 1, 1, (0, 0, 6))
    assert "stop" in try_stroke(0, 10, "start", middle)["witness"]["pair"]


def test_release_keeps_supported_load_in_scene_as_obstacle(tmp_path):
    import cadquery as cq

    from mccad.operation_cycle import check

    scene = cq.Assembly(name="Transfer")
    items = {"tool": {"frame": "arm"}, "box": {"frame": "arm", "role": "payload"}, "table": {}}
    for key, z in zip(items, [10, 6, 0], strict=True):
        scene.add(cq.Solid.makeBox(2, 2, 2, (0, 0, z)), name=key)
    scene.export(str(tmp_path / "scene.step"))
    save(
        tmp_path,
        "plan.json",
        {
            "model": {"occurrences": items, "frames": {"arm": {}}},
            "placements": {k: {"origin": [0, 0, 0]} for k in items},
        },
    )

    def step(name, dz):
        return {
            "name": name,
            "required": dz,
            "motion": {
                "frame": "arm",
                "joint": {"kind": "slide", "axis": [0, 0, 1], "travel_mm": dz},
            },
        }

    lower = step("lower", -4)
    lower["motion"]["contacts"] = [
        {"first": "box", "second": "table", "normal": "z", "endpoint": "end"}
    ]
    lower["release_after"] = ["box"]
    save(tmp_path, "cycle.json", [lower])
    with pytest.raises(ValueError, match="endpoint support pair"):
        check(tmp_path)
    lower["support"] = [["box", "table"]]
    save(tmp_path, "cycle.json", [lower, step("withdraw", 4), step("strike", -7)])
    check(tmp_path)
    stages = json.loads((tmp_path / "cycle-results.json").read_bytes())["stages"]
    assert [s["status"] for s in stages] == ["clear", "clear", "blocked"]
    assert stages[1]["stationary_payloads"] == {"box": "table"}
    assert set(stages[2]["witness"]["pair"]) == {"tool", "box"}
    pose = json.loads((tmp_path / "pose-2.json").read_bytes())["frame"]["poses"]
    assert pose["box"]["origin"] == [0, 0, -4] and pose["tool"]["origin"] == [0, 0, 0]
