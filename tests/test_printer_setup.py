import asyncio
import json

import pytest
from pydantic import ValidationError

from mccad import desktop_chat, preform, printers
from mccad.printers import PrinterSetup, printer_setup
from mccad.shop_profiles import parse_profile
from mccad.workshop import Equipment, Machine


def test_connect_verify_forget(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    req = PrinterSetup(vendor="preform")
    assert not printer_setup(req)["saved"]
    for action in ("connect", "forget"):
        with pytest.raises(ValueError):
            printer_setup(req.model_copy(update={"action": action}))

    def fake(r):
        return {"label": "Printer", "identity": printers.signature("hidden"), "sample": "1 mL"}

    monkeypatch.setattr(printers, "check", fake)
    assert printer_setup(req.model_copy(update={"action": "check"}))["ready"]
    assert not printer_setup(req)["saved"]
    saved = printer_setup(req.model_copy(update={"action": "connect", "confirm": True}))
    assert saved["saved"] and saved["ready"] and "identity" not in saved
    assert "hidden" not in printers.record("preform").read_text()
    assert printer_setup(req)["saved"] and not printer_setup(req)["ready"]
    assert not printer_setup(PrinterSetup(vendor="bambu"))["saved"]
    monkeypatch.setattr(preform, "detect", lambda *a: ("Other", {}, {"printer_id": "other"}))
    with pytest.raises(preform.PreparationError, match="different"):
        preform.build(None, "", None, None, None)
    printer_setup(req.model_copy(update={"action": "forget", "confirm": True}))
    assert not printer_setup(req)["saved"]


def test_missing_studio_is_recoverable(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setattr(printers.print_bed, "CONFIG", tmp_path / "absent")
    info = printer_setup(PrinterSetup(vendor="bambu", action="connect", confirm=True))
    assert not info["ready"] and not info["saved"] and "Studio" in info["detail"]
    assert not printers.record("bambu").exists()


@pytest.mark.parametrize(
    "text,target",
    [
        ("Print it on my Bambu.", ""),
        ("Please print this with the Bambu Lab P1S", "p1s"),
        ("How do I print it on my Bambu?", None),
        ("Don't print it on my Bambu", None),
        ("Print it and send it to Bambu", None),
        ("print it", None),
        ("Print it on my Form Studio 1.", None),
    ],
)
def test_bambu_scope(text, target):
    assert printers.bambu_intent(text) == target


def test_same_local_path_for_bambu(monkeypatch):
    events = []
    monkeypatch.setattr(desktop_chat, "emit", lambda *args, **kw: events.append(args[0]))
    monkeypatch.setattr(printers, "prepare_bambu", lambda ctx, name, status: {"run": "1" * 32})
    for via_mcp in [False, True]:
        request = desktop_chat.Prompt(
            action="prompt",
            text="Print it on my Bambu." if via_mcp else "Print it.",
            context={"project": "test", "branch": "main", "viewed_run": "1" * 32},
            turn="2" * 32,
            provider="codex",
            print_only=via_mcp,
            prefer_bambu=not via_mcp,
        )
        asyncio.run(desktop_chat.run(request, None))
    assert events == ["manufacturing_files", "manufacturing_files"]


def test_imported_workshop_is_data_only():
    row = {"name": "Shop router", "process": "router", "handoff": "step"}

    def spec(*rows):
        return json.dumps({"version": 1, "machines": rows}).encode()

    original = parse_profile(spec(row))["machines"]
    assert original == parse_profile(spec(row))["machines"]
    assert original[0]["handoff"] == "step"
    for bad in [
        {"command": "send"},
        {"token": "key"},
        {"process": "print"},
        {"handoff": "gcode"},
        {"process": "mill"},
    ]:
        with pytest.raises(ValueError):
            parse_profile(spec(row | bad))
    with pytest.raises(ValueError):
        parse_profile(spec(row, row))
    with pytest.raises(ValueError):
        parse_profile(b" " * 16385)
    with pytest.raises(ValidationError):
        Equipment(
            machines=[Machine(**original[0] | {"process": "print", "width": 20, "depth": 20})]
        )
