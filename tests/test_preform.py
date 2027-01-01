"""The live desktop and MCP print path must stay local and revision-pinned."""

import asyncio
from types import SimpleNamespace

import pytest

from mccad import desktop_bridge, desktop_chat, preform, viewer


@pytest.mark.parametrize(
    "message, target",
    [
        ("Print it on my Form Studio 1.", "formstudio1"),
        ("please 3D print this on our Formlabs machine", ""),
        ("Could you print this on my Formlabs Form 4B?", "form4b"),
        ("print it with preform", ""),
        ("don't print it on my Form Studio 1", None),
        ("How should I print it on my Form Studio 1?", None),
        ("Print it on my Form Studio 1 and change the size", None),
        ("Print this on my Bambu", None),
        ("Print it on my Form 1", None),
        ("print it", None),
    ],
)
def test_intent(message, target):
    assert preform.intent(message) == target
    assert preform.intent("print it", True) == ""


def test_matching_physical_printer_and_cartridge():
    printer = {
        "is_connected": True,
        "connection_type": "WIFI",
        "product_name": "Form Studio 1",
        "tank_material_code": "ABC",
        "cartridge_data": {"a": {"cartridgeMaterialCode": "ABC"}},
    }
    virtual = {**printer, "connection_type": "VIRTUAL"}
    other = {**printer, "product_name": "Form 4"}
    settings = {"material_code": "ABC", "layer_thickness_mm": 0.1, "print_setting": "DEFAULT"}
    table = [
        {
            "supported_product_names": ["Form Studio 1"],
            "materials": [{"label": "Test", "material_settings": [{"scene_settings": settings}]}],
        }
    ]
    assert preform.choose([virtual, other, printer], "formstudio1", table)[2] == settings
    for devices in (
        [virtual],
        [printer, printer],
        [other],
        [dict(printer, tank_material_code="other")],
        [dict(printer, cartridge_data={})],
        [dict(printer, is_connected=False)],
    ):
        with pytest.raises(preform.PreparationError):
            preform.choose(devices, "formstudio1", table)


def test_no_hardware_commands():
    for path in ["scene/print", "device/upload-firmware", "login", "scene/../scene/print"]:
        with pytest.raises(preform.PreparationError):
            preform.call(None, path)


def test_mcp_and_chat_share_selected_preview(monkeypatch):
    request = preform.PrintChat(project="test", text="Print it on my Form Studio 1.")
    rid = "a" * 32
    monkeypatch.setattr(
        desktop_bridge, "desktop_context", lambda: {"viewer_open": True, "run": rid}
    )
    monkeypatch.setattr(
        preform,
        "stored_result",
        lambda run: (
            None,
            {"project": "test", "revision": "c" * 64, "sha256": {"model.stl": "a" * 64}},
        ),
    )
    monkeypatch.setattr(viewer, "enqueue", lambda action, **kw: dict(action=action, **kw))
    with pytest.raises(ValueError, match="Confirm"):
        preform.viewer_print_chat(request)
    request = request.model_copy(update={"confirm": True})
    with pytest.raises(ValueError, match="matching"):
        preform.viewer_print_chat(request.model_copy(update={"project": "different"}))
    command = preform.viewer_print_chat(request)
    assert command["run"] == rid and command["action"] == "print_chat"
    events = []
    monkeypatch.setattr(desktop_chat, "emit", lambda event, **kw: events.append((event, kw)))

    def local(context, target, progress):
        assert target == "formstudio1" and context.viewed_run == rid
        progress("Supports")
        return {"run": rid}

    monkeypatch.setattr(preform, "prepare", local)
    for from_mcp in (True, False):
        turn = desktop_chat.Prompt(
            action="prompt",
            turn="1" * 32,
            text=command["print_text"],
            context={"project": "test", "branch": "main", "viewed_run": rid},
            provider="codex",
            agent_mode=True,
            print_only=from_mcp,
        )
        asyncio.run(desktop_chat.run(turn, None))
        assert events[-1] == ("manufacturing_files", {"receipt": {"run": rid}})
    with pytest.raises(ValueError, match="direct"):
        asyncio.run(
            desktop_chat.run(
                turn.model_copy(update={"text": "Other work", "print_only": True}), None
            )
        )


@pytest.mark.parametrize("second", [0, 7])
def test_support_retry_preserves_best_file(monkeypatch, tmp_path, second):
    def support(*args):
        file = args[2]
        i = second if args[3] else 2
        file.write_text(str(i))
        stats = {
            "has_supports": True,
            "in_bounds": True,
            "is_manifold": True,
            "cup_count": 0,
            "minima_count": i,
            "percent_unsupported": 0,
        }
        return "id", {}, stats

    monkeypatch.setattr(preform, "support_once", support)
    _, report, _ = preform.support(None, "model", tmp_path, lambda status: None)
    assert (tmp_path / "Supported-model.form").read_text() == str(min(2, second))
    assert bool(preform.problems(report)) == bool(second)
    for k, v in [
        ("in_bounds", False),
        ("percent_unsupported", 0.01),
        ("cup_count", 1),
        ("is_manifold", False),
    ]:
        assert preform.problems({**report, k: v})


def test_reject_stale_print_input(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    source = tmp_path / "model.stl"
    source.write_bytes(b"changed")
    monkeypatch.setattr(
        preform, "source", lambda *a: (tmp_path, {"sha256": {"model.stl": "0" * 64}}, "model.stl")
    )
    with pytest.raises(ValueError, match="changed"):
        preform.prepare(
            SimpleNamespace(viewed_run="a" * 32, project="test", branch="main"), "", lambda _: None
        )
    assert not list(tmp_path.rglob("*.form"))


def test_vendor_choice_prefers_verified_print_then_resin_then_time():
    good = {
        "in_bounds": True,
        "is_manifold": True,
        "cup_count": 0,
        "minima_count": 0,
        "percent_unsupported": 0,
    }
    report = {"issues": [], "after": good, "ml": 20, "estimate_seconds": 1200}
    invalid = {
        **report,
        "issues": ["unsupported"],
        "after": {**good, "percent_unsupported": 0.001},
        "ml": 5,
    }
    assert preform.rank(report) < preform.rank(invalid)
    assert preform.rank(report) < preform.rank({**report, "ml": 24})
    assert preform.rank(report) < preform.rank({**report, "estimate_seconds": 2400})
