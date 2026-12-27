import pytest

from examples.project_transfer import PROJECT, fixture, intent, width
from mccad.project_versions import VersionRequest, content, document, pin, project_versions
from mccad.revisions import Read, Write, commit, read
from mccad.sharing import collaboration as work
from mccad.study import digest


def version(op, project=PROJECT, **kw):
    return project_versions(VersionRequest(action=op, project=project, **kw))


def test_native_variation_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    root = commit(Write(project=PROJECT, key="start", source=fixture(), metadata=intent()))[
        "revision"
    ]
    branch = version("create", name="Try longer plate")["project"]
    for p, w in [(PROJECT, 54), (branch, 56)]:
        rev = commit(
            Write(
                project=p, key="edit", base=read(Read(project=p))["revision"], operations=[width(w)]
            )
        )["revision"]
        if p == branch:
            import json

            path = work.conversation(p, "main")
            path.write_bytes(work.encode(json.loads(path.read_bytes()) | {"revision": rev}))
    version("request_review", branch, note="Please review")
    result = version("compare", source=branch)
    key = result["conflicts"][0]["path"]
    choice = {key: "source"}
    test = version("review", source=branch, resolutions=choice)
    assert test["mode"] == "revision" and not test.get("blocked")
    version("request_review", branch, note="Changed my mind")
    with pytest.raises(ValueError, match="changed"):
        version("apply", ticket=test["ticket"], confirm=True)
    test = version("review", source=branch, resolutions=choice)
    reviewed = version("apply", ticket=test["ticket"], confirm=True)
    assert read(Read(project=PROJECT))["merge_parent"]
    undo = version("review", restore=root)
    version("apply", ticket=undo["ticket"], confirm=True)
    restored = read(Read(project=PROJECT))
    assert restored["parent"] == reviewed["ref"] and restored["restored_from"] == root
    assert work.tree(PROJECT, "main") == {PROJECT, branch}
    assert version("list")["variations"][0]["state"] == "Merged"


def test_draft_keeps_chat_and_never_approves(tmp_path, monkeypatch):
    from mccad.change import preview

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    (tmp_path / "v2").mkdir()

    def save(key, amount):
        model = fixture()
        model["graph"]["features"]["outline"]["size"][0] = amount
        result = preview(Write(project=key, key="demo", source=model, metadata=intent()))
        return version("save", key, run=result["run"], confirm=True, note="My design")

    save(PROJECT, 48)
    branch = version("create", name="New size")["project"]
    original = save(PROJECT, 54)
    save(branch, 56)
    d = version("compare", source=branch)
    assert d["conflicts"][0]["base"]["value"] == 48
    assert "ticket" not in version("review", source=branch)
    test = version("review", source=branch, resolutions={d["conflicts"][0]["path"]: "source"})
    assert test["mode"] == "draft" and test["checks"] == "unverified"
    version("apply", ticket=test["ticket"], confirm=True)
    assert "revision" not in document(PROJECT)
    undo = version("review", restore=original["ref"])
    version("apply", ticket=undo["ticket"], confirm=True)
    assert digest(content(PROJECT, pin(document(PROJECT)))) == digest(
        content(PROJECT, original["ref"])
    )
    assert len(document(PROJECT)["messages"]) == 4 and len(document(branch)["messages"]) == 2


def test_highlights_resolve_feature_and_parent_frame():
    from mccad.project_versions import affected

    model = {
        "source": {
            "graph": {
                "frames": {"slide": {"parent": "bracket"}},
                "parts": {"cap": {"body": "finish"}},
                "features": {"finish": {"op": "cut", "tool": "drill"}},
                "occurrences": {
                    "moving": {"frame": "slide", "part": "cap"},
                    "stationary": {"part": "wall"},
                },
            }
        }
    }
    assert affected(model, "/source/graph/frames/bracket/origin/1") == {"moving"}
    assert affected(model, "/source/graph/features/drill/radius") == {"moving"}


def test_chat_only_and_unrelated_review(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    path = work.conversation(PROJECT, "main")
    path.parent.mkdir(parents=True)
    path.write_bytes(
        work.encode(
            {
                "project": PROJECT,
                "messages": [{"role": "user", "text": "Try a clamp"}],
                "options": [],
            }
        )
    )
    branch = version("create", name="Latch")["project"]
    version("request_review", branch, note="Consider a latch.")
    with pytest.raises(ValueError, match="variation of this project"):
        version("review", "different", source=branch)
    review = version("review", source=branch)
    assert review["mode"] == "chat"
    with pytest.raises(ValueError, match="confirm"):
        version("apply", ticket=review["ticket"])
    version("apply", ticket=review["ticket"], confirm=True)
    assert "Consider a latch." in document(PROJECT)["messages"][-1]["text"]
    assert document(PROJECT)["messages"][0]["text"] == "Try a clamp"


def test_switch_summary_for_siblings(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    path = work.conversation(PROJECT, "main")
    path.parent.mkdir(parents=True)
    path.write_bytes(
        work.encode(
            {
                "project": PROJECT,
                "messages": [{"role": "user", "text": "Make a handle."}],
                "options": [],
            }
        )
    )
    version("create", name="Safer grip", note="Keep hands clear.")
    second = version("create", name="Pocket size", note="Fit in a smaller bag.")["project"]
    page = version("list", second)
    assert {r["name"] for r in page["family"]} == {PROJECT, "Safer grip", "Pocket size"}
    assert [r["name"] for r in page["family"] if r["current"]] == ["Pocket size"]
    assert (
        next(r for r in page["family"] if r["name"] == "Safer grip")["purpose"]
        == "Keep hands clear."
    )
