import io
import json
import stat
import zipfile
from pathlib import Path

import httpx
import pytest

from mccad import example_gallery as eg
from mccad import project_sources as sources
from mccad.design_workflow import WorkflowProject


@pytest.fixture
def gallery(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.delenv("MCCAD_TEAM", raising=False)
    monkeypatch.delenv("MCCAD_PROJECTS", raising=False)
    monkeypatch.setattr(eg, "fetch", lambda path, limit: (eg.ROOT / path).read_bytes())
    return eg.gallery({"operation": "list"})["projects"]


def request(item, operation="open"):
    return eg.gallery({"operation": operation, "id": item["id"], "sha256": item["sha256"]})


def offline(*args):
    raise httpx.ConnectError("Offline")


def test_published_projects(gallery):
    assert {"daylight", "cargo-robot", "stiffer-platform"} <= {p["id"] for p in gallery}
    for item in gallery:
        copy = request(item)
        assert copy["source"] == "GitHub"
        root = Path(copy["folder"])
        assert Path(copy["scene"]).read_bytes()[:4] == b"glTF"
        run = eg.outputs() / "v2" / copy["run"]
        manifest = json.loads((run / "manifest.json").read_bytes())
        assert manifest["project"] == copy["project"]
        assert (run / "assembly.step").read_bytes() == (root / "assembly.step").read_bytes()
        assert (run / Path(copy["scene"]).name).read_bytes() == Path(copy["scene"]).read_bytes()
        assert "revision" not in manifest
        scope = WorkflowProject(project=copy["project"])
        (grant,) = sources.connections(scope)
        if item["id"] in {"daylight", "cargo-robot", "stiffer-platform"}:
            name = "BUILD.md" if item["id"] == "daylight" else "payload-check.json"
            result = sources.access(
                scope, sources.SourceQuery(action="read", source=grant["source"], path=name)
            )
            assert result["untrusted_text"]
            assert not (root / name).stat().st_mode & stat.S_IXUSR


def test_copy_isolation_and_offline(gallery, monkeypatch):
    item = gallery[0]
    a = request(item)
    (Path(a["folder"]) / "assembly.step").write_bytes(b"local change")
    monkeypatch.setattr(eg, "fetch", offline)
    assert eg.gallery({"operation": "list"})["source"] == "Saved catalog"
    b = request(item)
    assert b["source"] == "Saved copy"
    assert a["folder"] != b["folder"] and a["project"] != b["project"]
    assert (Path(b["folder"]) / "assembly.step").read_bytes() != b"local change"
    assert (Path(a["folder"]) / "assembly.step").read_bytes() == b"local change"
    eg.cache().joinpath("catalog.json").unlink()
    eg.cache().joinpath(item["sha256"] + ".zip").unlink()
    assert eg.gallery({"operation": "list"})["source"] == "Bundled catalog"
    download = request(item, "download")
    assert download["source"] == "Bundled copy"
    assert "project" not in download and "run" not in download


def test_new_example_without_code_change(gallery, monkeypatch):
    new = {**gallery[0], "id": "new-project", "title": "Another teaching project"}
    existing = eg.fetch

    def fetch(path, limit):
        if path == eg.INDEX:
            return json.dumps({"version": 1, "projects": [*gallery, new]}).encode()
        return existing(path, limit)

    monkeypatch.setattr(eg, "fetch", fetch)
    assert eg.gallery({"operation": "list"})["projects"][-1] == new
    assert request(new)["project"].startswith("example-")
    with pytest.raises(ValueError):
        request({**new, "sha256": "0" * 64})
    with pytest.raises(ValueError):
        request({**new, "id": "missing"})


@pytest.mark.parametrize(
    "bad",
    [
        "../outside.zip",
        "https://example.org/download.zip",
        "examples/../x.zip",
        "examples/file.exe",
    ],
)
def test_untrusted_index(gallery, monkeypatch, bad):
    invalid = {**gallery[0], "archive": bad}
    monkeypatch.setattr(
        eg, "fetch", lambda *args: json.dumps({"version": 1, "projects": [invalid]}).encode()
    )
    result = eg.gallery({"operation": "list"})
    assert result["source"] == "Saved catalog"
    assert result["projects"] == gallery


def test_corrupt_download(gallery, monkeypatch):
    data = (eg.ROOT / gallery[0]["archive"]).read_bytes()
    monkeypatch.setattr(eg, "fetch", lambda *args: b"!" + data[1:])
    with pytest.raises(ValueError, match="changed"):
        request(gallery[0])
    assert not (eg.outputs() / "v2").exists()


@pytest.mark.parametrize(
    "name", ["../bad", "/outside", "folder\\file", "folder/.secret", "symlink", "ASSEMBLY.STEP"]
)
def test_reject_bad_archives(tmp_path, name):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("assembly.step", b"model")
        z.writestr("assembly.glb", b"preview")
        entry = zipfile.ZipInfo(name)
        if name == "symlink":
            entry.external_attr = stat.S_IFLNK << 16
        z.writestr(entry, b"bad")
    with pytest.raises(ValueError, match="Unexpected"):
        eg.extract(b.getvalue(), tmp_path)


def test_fetch_size_limit(monkeypatch):
    requested = []

    def response(method, url, **kwargs):
        requested.append((url, kwargs["follow_redirects"]))
        return httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"oversized"))
        ).stream(method, url)

    monkeypatch.setattr(httpx, "stream", response)
    with pytest.raises(ValueError, match="limit"):
        eg.fetch(eg.INDEX, 3)
    assert requested == [(eg.BASE + eg.INDEX, False)]


def test_sample_chat_reads_project_instead_of_rebuilding(gallery, tmp_path):
    import asyncio

    from mccad.chat_tools import profile
    from mccad.daylight import guidance
    from mccad.desktop_chat import Prompt

    lamp = next(x for x in gallery if x["id"] == "daylight")
    opened = request(lamp)
    context = {"project": opened["project"], "viewed_run": opened["run"], "example_reference": True}
    path = tmp_path / ("a" * 32)
    path.mkdir()
    (path / "context.json").write_text(json.dumps(context))
    (path / "agent-mode.json").write_text('{"version":1,"parallel_design":false}')
    turn = Prompt(
        action="prompt",
        turn=path.name,
        text="Explain the Daylight lamp sensor.",
        provider="codex",
        context=context,
        agent_mode=True,
    )
    assert not guidance(turn)
    server = profile(path)

    async def check():
        names = {tool.name for tool in await server.list_tools()}
        assert "project_sources" in names and "daylight_lamp" not in names
        (grant,) = sources.connections(WorkflowProject(project=opened["project"]))
        result = await server.call_tool(
            "project_sources",
            {"request": {"source": grant["source"], "path": "BUILD.md", "action": "read"}},
        )
        assert "untrusted_text" in str(result) and "Daylight" in str(result)

    asyncio.run(check())
    turn.context.example_reference = False
    turn.context.base = "1" * 64
    assert not guidance(turn)
