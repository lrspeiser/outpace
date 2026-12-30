import json

from mccad.windows_ui import ROOT, handle


def test_windows_branch_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))

    def call(action, branch="main", **kw):
        return handle({"action": action, "project": "branch-qa", "branch": branch, **kw})

    source = json.loads((ROOT / "examples/block.json").read_text())

    def commit(branch, width):
        source["graph"]["features"]["blank"]["size"] = [width, 20, 5]
        result = call("preview", branch, source=source)
        return call("apply", branch, id=result["run"])

    main = commit("main", 20)
    alt = call("fork", name="wide", revision=main["revision"])
    assert alt["revision"] == main["revision"] and alt["branch"] == "wide"
    assert not alt["messages"]
    alt = commit("wide", 25)
    assert call("open")["revision"] == main["revision"]
    assert call("open", "wide")["revision"] == alt["revision"]
    assert len(call("branches")["branches"]) == 2
    assert {x["branch"] for x in call("init")["projects"]} == {"main", "wide"}
    call("trash", "wide", title="Alternative")
    assert [x["branch"] for x in call("init")["projects"]] == ["main"]
    call("undelete", "wide")
    target = commit("main", 28)
    kw = {"base": target["revision"], "source": "wide", "head": alt["revision"]}
    conflict = call("merge", **kw)
    path = conflict["conflicts"][0]["path"]
    preview = call("merge", **kw, resolutions={path: "source"})
    merged = call("apply", id=preview["run"])
    assert merged["revision"] != target["revision"]
    assert merged["view"]["source"]["graph"]["features"]["blank"]["size"][0] == 25
    assert call("open", "wide")["revision"] == alt["revision"]
