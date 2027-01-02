import io
import json
from uuid import uuid4

import pytest

from mccad import windows_review as review
from mccad import windows_ui as ui


def test_recent_families(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setattr(
        "mccad.sharing.service.listed",
        lambda: {
            "projects": [{"project": "arm", "branch": "main", "state": "synced", "activity_at": 88}]
        },
    )
    names = {
        ("base", "main"): {"title": "base", "updated": 1},
        ("cab", "main"): {"title": "cab", "updated": 70},
        ("arm", "main"): {"title": "arm", "updated": 2, "designLink": {"project": "base"}},
    }
    rows = review.recent_projects(names)
    assert [row["title"] for row in rows] == ["base", "arm", "cab"]
    assert rows[1]["depth"] == 1
    assert rows[1]["updated"] == 88


def test_restore_from_verified_provenance(monkeypatch, tmp_path):
    from hashlib import sha256

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    a, b, c, d = [k * 32 for k in "abcd"]
    raw = json.dumps({"project": "parent", "revision": "a" * 64}).encode()
    manifests = {
        a: {
            "status": "exploratory",
            "sha256": {"provenance.json": sha256(raw).hexdigest()},
            "revision": "a" * 64,
        },
        b: {"project": "other"},
        c: {"project": "parent", "branch": "other"},
    }
    for run in manifests:
        p = tmp_path / "v2" / run
        p.mkdir(parents=True)
        (p / "manifest.json").write_text("{}")
    monkeypatch.setattr(ui, "bundle", lambda run: (None, manifests[run]))
    monkeypatch.setattr(ui, "payload", lambda run, name: raw)
    doc = {
        "project": "parent",
        "runs": [],
        "viewedRun": d,
        "messages": [{"role": "assistant", "cadRun": k} for k in (a, b, a, c)],
    }
    review.restore(doc, d)
    assert doc["run"] is None and doc["runs"] == [a]
    assert [x["id"] for x in review.stages(doc)] == [a, b, c, d]
    review.restore(doc, a)
    assert doc["run"] == a


def test_steer_relay(monkeypatch):
    key = str(uuid4())
    packet = json.dumps({"id": key, "text": "Check the axle"}).encode()
    stream = io.BytesIO()
    pending = {}
    monkeypatch.setattr(
        review, "pipe_reader", lambda accept: [accept(data) for data in [packet, packet]]
    )
    review.relay(stream, pending)
    assert stream.getvalue() == packet + b"\n"
    assert pending == {key: "Check the axle"}


def test_subsystem_is_independent_and_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    from examples.native_mates import fixture

    parent = ui.handle({"action": "new", "title": "Sensor guard"})["project"]
    base = ui.handle({"action": "preview", "project": parent, "source": fixture()})
    req = {"action": "subsystem", "project": parent, "run": base["run"]}
    child = ui.handle(
        {**req, "operation": "subsystem", "title": "Hinge", "goal": "Protect the sensor"}
    )
    assert child["project"] != parent and child["run"] != base["run"]
    assert not ui.handle({**req, "operation": "list"})["choices"]
    sub = {**req, "project": child["project"], "run": child["run"]}
    ui.handle({**sub, "operation": "submit", "goal": "Protect the sensor"})
    choices = ui.handle({**req, "operation": "list"})["choices"]
    assert choices[0]["pin"]["run"] == child["run"]
    ui.handle({**sub, "operation": "withdraw"})
    assert not ui.handle({**req, "operation": "list"})["choices"]
    with pytest.raises(ValueError):
        ui.handle({**req, "operation": "submit", "goal": "invalid"})
    assert ui.handle({"action": "open", "project": parent})["run"] == base["run"]


def test_printer_handoff_requires_current_verified_file(tmp_path, monkeypatch):
    import subprocess
    from hashlib import sha256
    from pathlib import Path

    from mccad import print_bed

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    exe = tmp_path / "vendor"
    exe.touch()
    monkeypatch.setattr(print_bed, "executable", lambda: exe)
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: calls.append(cmd))
    run, folder = "a" * 32, "b" * 32
    file = tmp_path / "desktop" / "manufacturing" / folder / "model.stl"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"sample")
    receipt = {
        "run": run,
        "folder": folder,
        "files": [
            {"filename": file.name, "sha256": sha256(file.read_bytes()).hexdigest(), "bytes": 6}
        ],
    }
    doc = {"run": run, "fabrication": [receipt]}
    args = {"run": run, "folder": folder, "name": file.name}
    with pytest.raises(ValueError):
        review.open_printer(doc, args)
    args["_approved"] = True
    review.open_printer(doc, args)
    assert calls[0][0] == str(exe)
    assert Path(calls[0][1]).read_bytes() == b"sample"
    file.write_bytes(b"wrong")
    with pytest.raises(ValueError):
        review.open_printer(doc, args)
    assert len(calls) == 1
