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
            source = ROOT / ("mechanical/model.py" if name == "model.py" else name)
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
