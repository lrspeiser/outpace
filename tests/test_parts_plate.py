import hashlib
import zipfile
from xml.etree import ElementTree

import pytest

from mccad import example_gallery as eg
from mccad.example_parts import listing
from mccad.parts_plate import PartsPlate, prepare_parts_plate
from mccad.project_parts import LocalPartsRequest, desktop_parts
from mccad.studio import board


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(tmp_path / "studio"))
    monkeypatch.delenv("MCCAD_TEAM", raising=False)
    monkeypatch.delenv("MCCAD_PROJECTS", raising=False)
    monkeypatch.setattr(eg, "fetch", lambda path, limit: (eg.ROOT / path).read_bytes())


def plate(run, keys, size=256, **options):
    return PartsPlate(
        run=run,
        occurrences=keys,
        machine={
            "name": "Test bed",
            "id": "custom",
            "process": "print",
            "width": size,
            "depth": size,
        },
        **options,
    )


def verify(result, keys):
    assert set(result["paths"]) == set(keys)
    r = result["receipt"]
    (f,) = r["files"]
    p = eg.outputs() / "desktop/manufacturing" / r["folder"] / f["filename"]
    assert hashlib.sha256(p.read_bytes()).hexdigest() == f["sha256"]
    with zipfile.ZipFile(p) as z:
        assert not any("gcode" in name for name in z.namelist())
        doc = ElementTree.fromstring(z.read("3D/3dmodel.model"))
        assert doc.attrib["unit"] == "millimeter"
        assert {o.attrib["name"] for o in doc.findall(".//{*}object")} == set(keys)
        assert len(doc.findall(".//{*}item")) == len(keys)


@pytest.mark.parametrize("sample", ["daylight", "cargo-robot", "stiffer-platform"])
def test_example_parts_and_plate(sample):
    item = next(p for p in eg.gallery({"operation": "list"})["projects"] if p["id"] == sample)
    copy = eg.gallery({"operation": "open", "id": sample, "sha256": item["sha256"]})
    run = copy["run"]
    data = desktop_parts(LocalPartsRequest(run=run))
    parts = data["production"]["parts"]
    assert sum(p["count"] for p in parts) == (11 if sample == "daylight" else 212)
    assert any(row.get("product_url") for row in data["items"])
    if sample == "daylight":
        assert sum(p["has_stl"] for p in parts) == 5
        keys = ["base", "housing"]
        with pytest.raises(ValueError, match="meshes"):
            prepare_parts_plate(plate(run, ["photocell"]))
    else:
        with pytest.raises(ValueError, match="fits"):
            prepare_parts_plate(plate(run, ["fl_gusset", "fr_gusset"]))
        keys = next(
            p["occurrences"][:2]
            for p in parts
            if p["has_stl"] and p["count"] > 1 and p["id"] == "part:endstop"
        )
    with pytest.raises(ValueError, match="distinct"):
        prepare_parts_plate(plate(run, keys * 2))
    with pytest.raises(ValueError, match="fits"):
        prepare_parts_plate(plate(run, keys, 10))
    preview = prepare_parts_plate(plate(run, keys))
    assert "receipt" not in preview
    result = prepare_parts_plate(plate(run, keys, export=True))
    assert result["paths"] == preview["paths"]
    verify(result, keys)
    (eg.cache() / (item["sha256"] + ".zip")).write_bytes(b"modified")
    with pytest.raises(ValueError, match="archive changed"):
        prepare_parts_plate(plate(run, keys))


@pytest.mark.parametrize("status", ["preview", "revision_review"])
def test_saved_model_and_preview(status):
    import cadquery as cq

    from mccad.packages import publish_files, save

    folder = eg.outputs() / "v2" / ("new-" + status)
    folder.mkdir(parents=True, exist_ok=True)
    keys = ["left", "right"]
    save(folder, "plan.json", {"model": {"occurrences": {k: {"part": "arm"} for k in keys}}})
    cq.exporters.export(cq.Workplane("XY").box(20, 16, 4), str(folder / "part-arm.stl"))
    run = publish_files(folder, {"project": "desk", "status": status, "revision": "a" * 64})["run"]
    req = plate(run, keys, export=True)
    if status == "preview":
        with pytest.raises(ValueError, match="Accept"):
            prepare_parts_plate(req)
    else:
        verify(prepare_parts_plate(req), keys)


def test_step_revision_and_plate():
    board.handle("housing", board.Command(op="open", source="sample"))
    keys = ["1.7"]
    verify(prepare_parts_plate(plate("housing", keys, step_revision=0, export=True)), keys)
    with pytest.raises(ValueError, match="revision"):
        prepare_parts_plate(plate("housing", keys, step_revision=1))
    with pytest.raises(ValueError, match="individual"):
        prepare_parts_plate(plate("housing", ["other"], step_revision=0))


def test_supplier_links():
    assert listing("https://www.digikey.com/en/products/detail/item")
    assert not listing("https://www.digikey.com@other.org/order")
    assert not listing("file:///tmp/order")
