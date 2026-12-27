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
