"""The project picker can browse conversations and pictures without touching a design."""

import json
from hashlib import sha256

from mccad import windows_ui as ui


def test_project_threads_with_drafts_and_custom_chats():
    custom = "custom-" + "a" * 32
    row = {
        "messages": [
            {"text": "legacy"},
            {"topic": "checks", "threadTitle": "Fit"},
            {"topic": custom},
        ],
        "customChats": [{"id": custom, "name": "Cabinet"}],
        "codexDrafts": {"assembly": {"text": "unsent"}},
    }
    assert ui.project_threads(row) == [
        {"id": "design", "title": "Design", "count": 1},
        {"id": "checks", "title": "Fit", "count": 1},
        {"id": custom, "title": "Cabinet", "count": 1},
        {"id": "assembly", "title": "Assembly", "count": 0},
    ]


def test_picker_uses_selected_run_and_rejects_wrong_owner_or_branch(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    a, b, c = "a" * 32, "b" * 32, "c" * 32
    saved = {"project": "stand", "branch": "main", "sha256": {"assembly.glb": "b" * 64}}
    for run, branch in ((a, "main"), (b, "main"), (c, "alternative")):
        folder = tmp_path / "v2" / run
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps(dict(saved, run=run, branch=branch)))
    names = {("stand", "main"): {"selectedRun": a}, ("other", "main"): {}}
    ui.project_pictures(names)
    assert names["stand", "main"]["picture"] == a
    assert "picture" not in names["other", "main"]
    monkeypatch.setattr(ui, "bundle", lambda run: (None, saved))
    monkeypatch.setattr(ui, "payload", lambda *args: b"model")

    def thumb(project, branch="main"):
        return ui.project_picture(ui.ProjectChatLocation(project=project, branch=branch), a)

    assert thumb("stand") == {"glb": "bW9kZWw="}
    assert thumb("other") == thumb("stand", "alternative") == {}


def test_cached_step_picture_never_launches_conversion_and_checks_bytes(tmp_path, monkeypatch):
    from mccad.studio import board

    monkeypatch.setattr(board, "source_cache", lambda _: tmp_path)

    def no_rebuild(*args):
        raise AssertionError("Project list should not run STEP conversion")

    monkeypatch.setattr(board, "prepare", no_rebuild)
    monkeypatch.setattr(board, "meshes", no_rebuild)
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"source": "sample", "sha": "assembly", "offsets": {"part": [1, 2, 3]}})
    )
    assert ui.cached_step_picture(state) == {}
    (tmp_path / "index.json").write_text(
        json.dumps({"sha256": "assembly", "geometry_sha256": "mesh", "items": [{"id": "part"}]})
    )
    (tmp_path / "mesh-v1.json").write_text(
        json.dumps({"source": "mesh", "size": 4, "sha": sha256(b"good").hexdigest()})
    )
    binary = tmp_path / "mesh-v1.bin"
    binary.write_bytes(b"good")
    assert ui.cached_step_picture(state)["assembly"]["offsets"] == {"part": [1, 2, 3]}
    binary.write_bytes(b"oops")
    assert ui.cached_step_picture(state) == {}
