"""Windows desktop choices and file exports stay scoped to the active project."""

import hashlib

import pytest

from mccad import windows_ui as ui
from mccad import windows_workbench as bench


def test_concept_requires_current_brief(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    doc = ui.handle({"action": "new", "title": "Work stand"})
    scope = {"project": doc["project"]}
    current = ui.handle(
        {**scope, "action": "brief", "version": doc["version"], "text": "Compare two stands."}
    )
    chat = {
        **scope,
        "action": "chat",
        "conceptTask": "concepts",
        "provider": "codex",
        "text": "Compare stands.",
    }
    with pytest.raises(ValueError, match="current brief"):
        ui.handle({**chat, "version": doc["version"]})
    with pytest.raises(ValueError, match="Refresh the concepts"):
        ui.handle(
            {**chat, "version": current["version"], "conceptTask": "draft", "concept": "other"}
        )
    with pytest.raises(ValueError, match="no longer available"):
        ui.handle({**scope, "action": "optionInfo", "run": "f" * 32})


def test_supplier_links_and_preferences(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    bill = {"run": "a" * 32, "items": [{"id": "pin", "method": "buy"}]}
    assert bench.purchasing_settings(bill, {"enabled": ["rev"]})["enabled"] == ["rev"]
    with pytest.raises(ValueError, match="supported suppliers"):
        bench.purchasing_settings(bill, {"enabled": ["other"]})
    with pytest.raises(ValueError, match="current part"):
        bench.purchasing_settings(bill, {"item": "missing", "sku": ""})
    bench.purchasing_settings(bill, {"item": "pin", "vendor": "rev", "sku": "REV-1"})
    assert bench.purchasing_settings(bill)["links"]["pin"]["sku"] == "REV-1"
    assert not bench.purchasing_settings({**bill, "run": "b" * 32})["links"]
    assert not bench.purchasing_settings(bill, {"item": "pin", "sku": ""})["links"]


def test_prepared_file_is_bound_to_receipt(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    key = "1" * 32
    run = "a" * 32
    src = tmp_path / "desktop" / "manufacturing" / key / "part.step"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"original")
    dest = tmp_path / "saved.step"
    record = {
        "filename": src.name,
        "bytes": 8,
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
    }
    doc = {"fabrication": [{"folder": key, "run": run, "files": [record]}]}
    args = {"folder": key, "name": src.name, "_path": str(dest)}
    for invalid in [
        {"name": "../part.step"},
        {"folder": ".."},
        {"_path": str(tmp_path / "other.exe")},
    ]:
        with pytest.raises(ValueError, match="original manufacturing"):
            bench.save_prepared(doc, run, args | invalid)
    with pytest.raises(ValueError, match="original manufacturing"):
        bench.save_prepared(doc, "b" * 32, args)
    assert bench.save_prepared(doc, run, args)["bytes"] == 8
    src.write_bytes(b"modified")
    with pytest.raises(ValueError, match="changed"):
        bench.save_prepared(doc, run, args)
    assert dest.read_bytes() == b"original"
