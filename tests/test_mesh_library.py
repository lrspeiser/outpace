"""Real triangle data, with the public transport mocked at the response boundary."""

import io
import json
import zipfile

import pytest
import trimesh

from mccad import mesh_library as lib
from mccad.chat_agent import report_tool
from mccad.delivery import signed_bytes
from mccad.mesh_compose import Composition, compose
from mccad.packages import verified_manifest


@pytest.fixture()
def fixture(monkeypatch, tmp_path):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    geometry = trimesh.creation.box([4, 6, 4])
    raw = geometry.export(file_type="stl")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("part.stl", raw)
        z.writestr("sub/part.obj", geometry.export(file_type="obj"))
        z.writestr("../outside.obj", b"invalid")
        z.writestr("readme.sh", b"not executable")

    def public(url, limit):
        if "/metadata/" in url:
            return b'{"files":[{"name":"models.zip"}]}'
        if "/advancedsearch" in url:
            return b'{"response":{"docs":[{"identifier":"thingiverse-42","title":"a model"}]}}'
        return buf.getvalue() if url.endswith("zip") else raw

    monkeypatch.setattr(lib, "fetch", public)
    return raw


def test_source_is_the_downloaded_geometry(fixture, monkeypatch, tmp_path):
    key = lib.mesh_search("example component")["results"][0]["item"]
    selected = lib.acquire("study", lib.ImportMesh(url="https://www.thingiverse.com/thing:42"))
    assert [v["name"] for v in selected["members"]] == ["part.stl", "sub/part.obj"]
    inputs = lib.acquire("study", lib.ImportMesh(item=key, members=["part.stl", "sub/part.obj"]))[
        "assets"
    ]
    assert inputs[0]["sha256"] == lib.sha(fixture)
    req = Composition(
        label="Raised lugs",
        instances=[
            {"asset": inputs[0]["asset"], "at": [-4, 0, 1]},
            {"asset": inputs[1]["asset"], "at": [4, 0, 1], "rotation": [0, 0, 90]},
        ],
        supports=[
            {"kind": "box", "size": [18, 10, 2]},
            {"kind": "cylinder", "radius": 0.7, "height": 6, "at": [0, 0, -1], "operation": "cut"},
        ],
    )
    result = compose("study", "main", req)
    assert result["mesh"]["size_mm"] == [18, 10, 5]
    assert all(x["visible_triangles"] > 0 for x in result["placements"])
    root, m, *_ = verified_manifest(result["handle"])
    assert m["mesh"]["connected_bodies"] == 1 and not m["can_commit"]
    saved = json.loads(signed_bytes(root, m, "source.json"))
    assert saved["recipe"] == req.model_dump()
    assert signed_bytes(root, m, "mesh-" + inputs[0]["asset"] + ".bin") == fixture
    for ext in [".3mf", ".stl"]:
        model = lib.read_mesh(signed_bytes(root, m, "model" + ext), ext)
        assert model.is_volume
        assert model.volume == pytest.approx(m["mesh"]["volume_mm3"], abs=0.001)
    assert signed_bytes(root, m, "assembly.glb")[:4] == b"glTF"
    events = []
    report_tool("mesh_compose", result, lambda e, **x: events.append((e, x)))
    assert events[0][0] == "iteration"
    assert events[0][1]["checkpoint"]["id"] == result["id"]
    from mccad import chat_iterations

    monkeypatch.setattr(chat_iterations, "project_chat_preview", lambda req: {"source": saved})
    monkeypatch.setattr(lib, "fetch", lambda *a: pytest.fail("Must work offline"))
    (lib.home("study") / (inputs[0]["asset"] + ".bin")).unlink()
    recalled = lib.reuse("study", "main", lib.Reuse(run=m["run"]))
    assert recalled == saved
    assert lib.restore("study", inputs[0]["asset"])[0] == inputs[0]
    assert not (tmp_path / "outside.obj").exists()


def test_foreign_stale_and_disconnected(fixture):
    meta = lib.acquire("sample", lib.ImportMesh(url="https://example.com/m.stl"))["assets"][0]
    key = meta["asset"]
    req = Composition(label="draft", instances=[{"asset": key}, {"asset": key, "at": [7, 0, 0]}])
    with pytest.raises(ValueError, match="current project"):
        compose("private", "main", req)
    with pytest.raises(ValueError, match="disconnected"):
        compose("sample", "main", req)
    assert (
        compose("sample", "main", req.model_copy(update={"single_piece": False}))["mesh"][
            "connected_bodies"
        ]
        == 2
    )
    (lib.home("sample") / (key + ".bin")).write_bytes(b"x")
    with pytest.raises(ValueError, match="changed"):
        lib.restore("sample", key)


def test_unsafe_and_malformed_inputs(fixture):
    for url in ("file:///private.stl", "http://127.0.0.1/x", "https://user:pwd@example.com/f.obj"):
        with pytest.raises(ValueError):
            lib.acquire("study", lib.ImportMesh(url=url))
    with pytest.raises(ValueError, match="hash mismatch"):
        lib.acquire(
            "study", lib.ImportMesh(url="https://example.com/t.stl", expected_sha256="a" * 64)
        )
    with pytest.raises(ValueError):
        lib.read_mesh(b"bad", ".stl")
    with pytest.raises(ValueError):
        lib.read_mesh(b"v nan 0 1\nf 1 2 3", ".obj")
    with pytest.raises(ValueError):
        lib.acquire("study", lib.ImportMesh(item="thingiverse-42", members=["../outside.obj"]))


def test_scale_and_rotate_source(fixture):
    key = lib.acquire("sample", lib.ImportMesh(url="https://example.com/part.stl"))["assets"][0][
        "asset"
    ]
    req = Composition(
        label="fixture",
        instances=[
            {"asset": key, "longest_mm": 12.0, "rotation": [90, 0, 0], "at": [0, 10, 1], "spin": 90}
        ],
    )
    item = compose("sample", "main", req)
    assert item["placements"][0]["bounds"] == [-14, -4, 1, -6, 4, 13]
