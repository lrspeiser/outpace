"""The desktop library must be portable without publishing drafts or joining strangers."""

import json

import pytest

from grotto_sdk.crypto import save, sha
from mccad.sharing import collaboration, library, network, placements
from mccad.sharing.github import Changed


@pytest.fixture
def home(tmp_path, monkeypatch):
    def select(name):
        path = tmp_path / name
        path.mkdir(exist_ok=True)
        monkeypatch.setenv("MCCAD_OUT", str(path))
        monkeypatch.setenv("MCCAD_STUDIO_DIR", str(path / "studio"))
        return path

    select("first")
    return select


def test_backfill_and_new_projects(home):
    def chat(name, **extra):
        save(
            library.conversation_folder() / name / "main.json",
            {"project": name, "messages": [{"role": "user", "text": "Design a stand"}], **extra},
        )

    chat("older")
    chat("draft", messages=[])
    chat("child", designLink={"parent": "older"})
    chat("busy", pending=True)
    chat("hidden")
    save(library.outputs() / "desktop/file-trash.json", {"entries": [{"id": "design/hidden/main"}]})
    assert library.candidates([], {}) == ["older"]
    chat("newer")
    assert library.candidates([{"project": "older"}], {}) == ["newer"]
    library.exclude({"uid": 7, "project": "newer", "repo": "me/outpace-0000000000000000"})
    assert library.candidates([], library.settings(7)) == ["older"]
    assert library.auto_name(7, "older") != library.auto_name(8, "older")


def test_library_is_account_scoped_and_approves_only_same_user(home, monkeypatch):
    calls = []

    def account(req):
        if req.action == "account":
            return {"state": "signed_in", "id": 7}
        return {
            "projects": [
                {"repo": "me/outpace-0000000000000000", "owner_id": 7},
                {"repo": "other/outpace-1111111111111111", "owner_id": 9},
            ]
        }

    def share(req):
        calls.append((req.action, req.repo, req.device))
        if req.action == "status":
            return {
                "administrator": True,
                "requests": [
                    {"github_id": 9, "device": "a" * 64},
                    {"github_id": 7, "device": "b" * 64},
                ],
            }
        return {"state": "current"}

    monkeypatch.setattr(network, "grotto_project", account)
    monkeypatch.setattr(library, "project_share", share)
    owner = "me/outpace-2222222222222222"
    monkeypatch.setattr(
        library,
        "bindings",
        lambda: [
            {
                "uid": 7,
                "state": "synced",
                "repo": owner,
                "device": "here",
                "owner_device": "here",
                "auto_sync": True,
                "project": "stand",
            }
        ],
    )
    assert library.tick(7) == [] and not calls
    with pytest.raises(ValueError):
        library.configure(8, True)
    library.configure(7, True)
    assert library.tick(7) == []
    assert [r for a, r, d in calls if a == "join"] == ["me/outpace-0000000000000000"]
    assert [d for a, r, d in calls if a == "approve"] == ["b" * 64]
    assert ("sync", owner, None) in calls


def test_legacy_windows_preview_turn():
    doc = collaboration.chat_document(
        {
            "project": "stand",
            "messages": [],
            "run": "d" * 32,
            "options": [{"id": "a" * 32, "revision": "f" * 64, "turn": "c" * 32}],
        }
    )
    assert doc["optionsTurn"] == "c" * 32 and doc["viewedRun"] == "d" * 32
    assert "turn" not in doc["options"][0]


def test_placement_roundtrip_and_local_divergence(home):
    key = "board_123"
    raw = b"STEP data"
    src = "a" * 32
    save(
        placements.studio_file(f"boards/{key}/state.json"),
        {
            "source": src,
            "sha": sha(raw),
            "title": "Cart",
            "revision": 3,
            "offsets": {"1": [1, 2, 3]},
            "history": [],
            "updated_at": 42,
            "job": {"status": "done"},
            "wires": [{"id": "wire"}],
        },
    )
    source = placements.studio_file(f"imports/{src}.step")
    source.parent.mkdir(parents=True)
    source.write_bytes(raw)
    save(
        placements.chat_file(key),
        {
            "project": placements.chat_id(key),
            "messages": [{"role": "user", "text": "Fit the wheel"}],
        },
    )
    data, _, stamp = collaboration.export(key, "main", False)
    home("second")
    collaboration.apply(data, None, None, expected_marker=stamp)
    assert placements.studio_file(f"imports/{src}.step").read_bytes() == raw
    path = placements.studio_file(f"boards/{key}/state.json")
    state = json.loads(path.read_bytes())
    assert state["job"] is None and state["wires"] == [{"id": "wire"}]
    assert (
        json.loads(placements.chat_file(key).read_bytes())["messages"][0]["text"] == "Fit the wheel"
    )
    assert collaboration.current(key, "main", False)[1] == stamp
    save(path, state | {"revision": 4})
    with pytest.raises(Changed):
        collaboration.apply(data, (key, "main", False), stamp, expected_marker=stamp)
    assert json.loads(path.read_bytes())["revision"] == 4


def test_idle_ticks_rotate_network_checks_and_publish_saved_edits(home, monkeypatch):
    from types import SimpleNamespace

    now = [1000]
    monkeypatch.setattr(library, "time", SimpleNamespace(time=lambda: now[0]))
    rows = [
        {
            "uid": 7,
            "project": f"p{i}",
            "repo": f"me/outpace-{i:016x}",
            "state": "synced",
            "scope": "workspace",
            "auto_sync": True,
            "base": "old",
            "branch": "main",
            "include": False,
        }
        for i in range(5)
    ]
    monkeypatch.setattr(library, "bindings", lambda: rows)
    monkeypatch.setattr(
        network, "grotto_project", lambda req: {"state": "signed_in", "id": 7, "projects": []}
    )
    calls = []

    def share(req):
        calls.append(req.repo)
        return {"state": "current"}

    monkeypatch.setattr(library, "project_share", share)
    monkeypatch.setattr(collaboration, "current", lambda *args: (None, "old"))
    save(library.preferences(7), {"enabled": True})
    for _ in range(25):
        assert library.tick(7) == []
        now[0] += 15
    assert calls == [r["repo"] for r in rows]
    monkeypatch.setattr(collaboration, "current", lambda *args: (None, "edited"))
    for _ in range(2):
        library.tick(7)
        now[0] += 15
    assert len(calls) == 7


def test_github_throttle_survives_process_restart(home, monkeypatch):
    import time

    import httpx

    from mccad.sharing import github

    monkeypatch.setattr(github, "credential", lambda: "fixture")
    git = github.GitHub()
    git.close()

    def limited(req):
        return httpx.Response(
            403,
            headers={
                "x-ratelimit-remaining": "0",
                "x-ratelimit-reset": str(int(time.time()) + 300),
            },
        )

    with (
        httpx.Client(
            base_url="https://api.github.com", transport=httpx.MockTransport(limited)
        ) as git.http,
        pytest.raises(github.Offline, match="automatically"),
    ):
        git.identity()
    with pytest.raises(github.Offline, match="automatically"):
        github.GitHub()


def test_browser_login_rate_limit_preserves_secure_account(home, monkeypatch):
    from types import SimpleNamespace

    from grotto_sdk import auth

    folder = home("rate")
    config = folder / "fixture"
    config.mkdir()
    hosts = config / "hosts.yml"
    hosts.write_text("github.com:\n  user: test\n")
    monkeypatch.setattr(auth, "executable", lambda: "gh")
    monkeypatch.setattr(
        auth.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=1, stdout=b"", stderr=b"API rate limit exceeded"
        ),
    )
    with pytest.raises(auth.VerificationDelayed):
        auth.account(folder, "fixture")
    assert hosts.exists()


def test_saved_conversation_beats_large_queue_and_refreshes_after_merge(home, monkeypatch):
    from types import SimpleNamespace

    now = [1000]
    monkeypatch.setattr(library, "time", SimpleNamespace(time=lambda: now[0]))
    rows = [
        {
            "uid": 7,
            "project": f"p{i}",
            "repo": f"me/outpace-{i:016x}",
            "state": "synced",
            "scope": "workspace",
            "auto_sync": True,
            "base": "original",
            "branch": "main",
            "include": False,
        }
        for i in range(40)
    ]
    path = library.conversation_folder() / "p39/main.json"
    save(path, {"project": "p39", "messages": []})
    monkeypatch.setattr(library, "bindings", lambda: rows)
    monkeypatch.setattr(
        network, "grotto_project", lambda req: {"state": "signed_in", "id": 7, "projects": []}
    )
    calls = []

    def share(req):
        calls.append(req.repo)
        if req.repo == rows[-1]["repo"]:
            return {"state": "published", "received_changes": True}
        return {"state": "current"}

    monkeypatch.setattr(library, "project_share", share)
    monkeypatch.setattr(
        collaboration, "current", lambda p, *_: (None, "edited" if p == "p39" else "original")
    )
    save(library.preferences(7), {"enabled": True})
    assert library.tick(7) == []
    save(path, {"project": "p39", "title": "Renamed", "messages": []})
    now[0] += 15
    assert library.tick(7, busy=["p39"]) == []
    now[0] += 15
    assert library.tick(7) == [{"project": "p39", "branch": "main", "state": "received"}]
    assert calls == [rows[0]["repo"], rows[-1]["repo"]]


@pytest.mark.parametrize("guard", [{"active": "child"}, {"busy": ["child", "other"]}])
def test_active_child_prevents_replacing_parent_snapshot(home, monkeypatch, guard):
    rows = [
        {
            "uid": 7,
            "project": key,
            "repo": "me/outpace-" + key[0] * 16,
            "state": "synced",
            "scope": "workspace",
            "auto_sync": True,
            "branch": "main",
            "design_markers": {"child": "last"} if key == "assembly" else {},
        }
        for key in ("assembly", "child", "frame")
    ]
    monkeypatch.setattr(library, "bindings", lambda: rows)
    monkeypatch.setattr(
        network, "grotto_project", lambda req: {"state": "signed_in", "id": 7, "projects": []}
    )
    calls = []

    def share(req):
        calls.append(req.repo)
        return {"state": "current"}

    monkeypatch.setattr(library, "project_share", share)
    save(library.preferences(7), {"enabled": True})
    assert library.tick(7, **guard) == []
    assert calls == [rows[-1]["repo"]]


def test_background_workers_do_not_block_other_projects(home, monkeypatch, capsys):
    import io
    import sys

    from mccad import desktop_workflow

    for key in ("a", "b", "c"):
        save(
            library.conversation_folder() / key / "main.json",
            {"project": key, "messages": [{"role": "user", "text": "Make a stand"}]},
        )
    monkeypatch.setattr(
        network, "grotto_project", lambda req: {"state": "signed_in", "id": 7, "projects": []}
    )
    created = []

    def share(req):
        assert req.action == "create"
        created.append(req.project)
        return {"state": "published"}

    monkeypatch.setattr(library, "project_share", share)
    save(library.preferences(7), {"enabled": True})
    request = {
        "action": "sharing",
        "sharing": {"action": "library_sync", "account_id": 7, "active": "a", "busy": ["a", "b"]},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request)))
    desktop_workflow.main()
    assert json.loads(capsys.readouterr().out)["changes"][0]["project"] == "c"
    assert created == ["c"]


def test_push_detected_without_metadata_change_and_newest_first(home, monkeypatch):
    from types import SimpleNamespace

    from mccad.sharing.github import MARKER, GitHub

    now = [1000]
    monkeypatch.setattr(library, "time", SimpleNamespace(time=lambda: now[0]))
    rows = [
        {
            "uid": 7,
            "project": f"p{i}",
            "repo": f"me/outpace-{i:016x}",
            "state": "synced",
            "scope": "workspace",
            "auto_sync": True,
            "branch": "main",
        }
        for i in range(4)
    ]
    items = [
        {
            "full_name": row["repo"],
            "owner": {"login": "me", "id": 7},
            "description": MARKER,
            "private": True,
            "updated_at": "2026-12-31T21:17:45Z",
        }
        for row in rows
    ]
    git = object.__new__(GitHub)
    monkeypatch.setattr(git, "api", lambda *args: items)
    monkeypatch.setattr(library, "bindings", lambda: rows)
    monkeypatch.setattr(
        network,
        "grotto_project",
        lambda req: {"state": "signed_in", "id": 7, "projects": git.shared()},
    )
    calls = []

    def share(req):
        calls.append(req.repo)
        return {"state": "current"}

    monkeypatch.setattr(library, "project_share", share)
    save(library.preferences(7), {"enabled": True})
    assert library.tick(7) == []
    items[2]["pushed_at"] = "2026-12-31T21:50:00Z"
    items[3]["pushed_at"] = "2026-12-31T22:07:58Z"
    for step in (120, 15, 15):
        now[0] += step
        assert library.tick(7) == []
    assert calls == [rows[i]["repo"] for i in (0, 1, 3, 2)]
