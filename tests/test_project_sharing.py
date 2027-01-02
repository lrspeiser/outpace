"""Two isolated clients, one conditional object store, no real account or network."""

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from starlette.testclient import TestClient

from mccad.chat_tools import Plate, plate_source
from mccad.design_workflow import (
    AttachmentName,
    WorkflowNotes,
    WorkflowProject,
    upload_attachment,
    workflow_read,
    workflow_save_notes,
)
from mccad.revisions import Write, commit
from mccad.sharing import crypto, github, link, network, service, snapshot

project = "fixture"
repo = "alice/outpace-0123456789abcdef"


class Store:
    number = 483
    owner = 1
    uid = 1
    online = True

    def __init__(self):
        self.files = {}
        self.users = {1: "alice", 2: "bob"}
        self.comments = []
        self.boxes = {}
        self.lock = threading.Lock()

    def close(self):
        pass

    def identity(self):
        if not self.online:
            raise github.Offline("offline")
        return {"login": self.users[self.uid], "id": self.uid}

    def check(self):
        assert self.repo == repo

    def create(self, name):
        return repo

    def mailboxes(self):
        return list(self.boxes.values())

    def put_mailbox(self, key, body):
        key = key or len(self.boxes) + 1
        self.boxes[key] = {"id": key, "body": body, "user": {"id": self.uid}}
        return key

    def members(self):
        return self.users.copy()

    def requests(self):
        return self.comments

    def enroll(self, data):
        self.comments.append((self.uid, data))

    def remove(self, name, uid):
        assert self.users[uid] == name
        del self.users[uid]

    def read(self, file):
        data = self.files.get(file)
        return (json.loads(data), crypto.sha(data)) if data else (None, None)

    def write(self, file, data, old=None):
        with self.lock:
            existing = self.files.get(file)
            if (crypto.sha(existing) if existing else None) != old:
                raise github.Changed("race")
            self.files[file] = data
            return crypto.sha(data)

    def download(self, digest):
        return self.files["objects/" + digest]


def edit(width):
    base = snapshot.current(project, "main", True)[0]
    plate = Plate(width_mm=width, depth_mm=45, thickness_mm=8, hole_mm=6)
    return commit(
        Write(project=project, key=f"width-{width}", base=base, source=plate_source(plate))
    )["revision"]


@pytest.fixture
def pair(tmp_path, monkeypatch):
    store = Store()
    monkeypatch.setattr(service, "GitHub", lambda: store)
    monkeypatch.setattr(network, "GitHub", lambda: store)

    def switch(uid):
        store.uid = uid
        monkeypatch.setenv("MCCAD_OUT", str(tmp_path / str(uid)))

    switch(1)
    rev = edit(80)
    workflow_save_notes(
        WorkflowNotes(project=project, notes="Sensitive fixture note", expected_version=0)
    )
    upload_attachment(
        AttachmentName(project=project, filename="dimensions.md"), b"Sensitive file text"
    )
    call("create", project=project, revision=rev, include_attachments=True)
    switch(2)
    request = call("join")
    assert request["state"] == "pending"
    assert call("join") == request and len(store.comments) == 1
    with pytest.raises(ValueError, match="approve"):
        call("sync")
    with pytest.raises(ValueError, match="original"):
        call("approve", device=request["device"])
    switch(1)
    assert call("status")["requests"][0]["device"] == request["device"]
    assert call("approve", device=request["device"])["state"] == "approved"
    switch(2)
    return store, switch, rev


def call(action, **kwargs):
    return service.project_share(
        service.SharingRequest(
            action=action,
            repo=None if action in ("create", "list") else repo,
            confirm=True,
            **kwargs,
        )
    )


def test_encrypted_sync_conflict_and_rejoin(pair):
    store, switch, rev = pair
    assert not any(
        any(x in data for x in [b"fixture", b"Sensitive", b"dimensions.md"])
        for data in store.files.values()
    )
    result = call("sync")
    assert result["revision"] == rev and result["transport"] == "github"
    state = workflow_read(WorkflowProject(project=project))
    assert state["notes"] == "Sensitive fixture note"
    assert state["attachments"][0]["filename"] == "dimensions.md"
    call("automatic", enabled=True)
    assert call("list")["projects"][0]["auto_sync"]
    store.online = False
    local = edit(92)
    assert call("sync")["state"] == "offline"
    call("automatic", enabled=False)
    assert not call("list")["projects"][0]["auto_sync"]
    store.online = True
    switch(1)
    remote = edit(89)
    assert call("sync")["state"] == "published"
    switch(2)
    branch = call("sync")
    assert branch["state"] == "conflict"
    assert snapshot.current(project, "main", True)[0] == local
    assert snapshot.current(project, branch["branch"], True)[0] == remote
    with pytest.raises(github.Changed):
        call("resolve", choice="remote", revision=remote)
    old = snapshot.current(project, "main", True)[1]
    assert call("resolve", choice="remote", revision=local)["revision"] == remote
    assert snapshot.current(project, "outgoing-" + old[:16], True)[0] == local
    assert call("disconnect")["state"] == "disconnected"
    assert not call("list")["projects"]
    assert call("join")["revision"] == remote
    assert call("sync")["state"] == "current"


def test_local_choice_keeps_other_mac_copy(pair):
    _store, switch, _ = pair
    call("sync")
    local = edit(105)
    switch(1)
    other = edit(86)
    call("sync")
    switch(2)
    assert call("sync")["state"] == "conflict"
    assert call("resolve", choice="local", revision=local)["state"] == "published"
    switch(1)
    assert call("sync")["state"] == "conflict"
    assert snapshot.current(project, "main", True)[0] == other
    assert call("resolve", choice="remote", revision=other)["revision"] == local


def test_failed_direct_never_reports_github_as_wireguard(pair):
    store, _, _ = pair
    with pytest.raises(ValueError, match="WireGuard"):
        call("sync", transport="wireguard")
    index = store.read("outpace.json")[0]
    target = "objects/" + index["body"]["digest"]
    encrypted = store.files[target]
    store.files[target] = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    with pytest.raises(ValueError, match="hash"):
        call("sync")
    assert snapshot.current(project, "main", True) == (None, None)
    store.files[target] = encrypted
    index["body"]["sequence"] += 1
    store.files["outpace.json"] = crypto.encode(index)
    with pytest.raises(ValueError, match="signature"):
        call("sync")


def test_acl_rotation_and_stale_write(pair):
    store, switch, _ = pair
    call("sync")
    stale = service.ProjectSync(store, store.identity(), repo)
    old = store.read("outpace.json")[0]["body"]
    switch(1)
    call("revoke", username="bob", github_id=2)
    new = store.read("outpace.json")[0]["body"]
    assert len(new["envelope"]["keys"]) == 1 and new["digest"] != old["digest"]
    with pytest.raises(ValueError, match="approval"):
        crypto.unwrap(
            new["envelope"], stale.fp, stale.secret, {"repo": store.number, "digest": new["digest"]}
        )
    with pytest.raises(github.Changed):
        store.write("outpace.json", b"{}", stale.etag)


def test_invite_identity_and_visibility(monkeypatch):
    calls = []

    def handle(request):
        path = request.url.path
        calls.append((request.method, path))
        if path == "/users/bob":
            return httpx.Response(200, json={"id": 2, "login": "bob", "type": "User"})
        if path.endswith("/collaborators/bob"):
            assert json.loads(request.content) == {"permission": "push"}
            return httpx.Response(201, json={"invitee": {"id": 2}})
        if path == "/user/repository_invitations":
            return httpx.Response(
                200,
                json=[
                    {
                        "repository": {
                            "full_name": repo,
                            "description": github.MARKER,
                            "private": True,
                        },
                        "id": 77,
                        "inviter": {"login": "alice"},
                    }
                ],
            )
        if path.endswith("/77"):
            return httpx.Response(204)
        return httpx.Response(200, json={"private": False})

    monkeypatch.setattr(github, "credential", lambda: "test-only")
    git = github.GitHub()
    git.close()
    git.http = httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handle)
    )
    git.repo = repo
    git.owner = 1
    with pytest.raises(ValueError, match="private"):
        git.check()
    with pytest.raises(ValueError, match="profile"):
        git.invite("bob", 7)
    with pytest.raises(ValueError, match="No matching"):
        git.accept(99)
    assert all(method == "GET" for method, path in calls)
    assert git.invite("bob", 2)["state"] == "invited"
    git.accept(77)
    assert calls[-1] == ("PATCH", "/user/repository_invitations/77")
    git.close()


def test_http_sharing_requires_auth_and_explicit_scope(tmp_path, monkeypatch):
    from mccad.http import app

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_TOKEN", "local")
    url = "/v2/projects/share"
    with TestClient(app) as client:
        assert client.post(url, json={"action": "list"}).status_code == 401
        sdk = "/v2/projects/grotto"
        assert client.post(sdk, json={"action": "account"}).status_code == 401
        client.headers["Authorization"] = "Bearer local"
        assert client.post(sdk, json={"action": "account"}).json() == {"state": "signed_out"}
        assert client.post(sdk, json={"action": "sign_in"}).status_code == 422
        assert (
            client.post(
                sdk, json={"action": "compute_permission", "enabled": True, "repo": repo}
            ).status_code
            == 422
        )
        assert (
            client.post(
                sdk,
                json={
                    "action": "compute_start",
                    "recipe": {"kind": "shell"},
                    "confirm": True,
                    "repo": repo,
                },
            ).status_code
            == 422
        )
        assert client.post(url, json={"action": "list"}).json() == {"projects": []}
        assert client.post(url, json={"action": "join", "repo": repo}).status_code == 422
        monkeypatch.setenv("MCCAD_PROJECTS", '{"one":"local"}')
        assert client.post(url, json={"action": "list"}).status_code == 422


def test_grotto_link_multiblock(tmp_path):
    try:
        link.binary()
    except ValueError:
        pytest.skip("Install Grotto for a live WireGuard test")
    board = Store()
    a, sa, _ = crypto.identity(tmp_path, board.number, 1)
    b, sb, _ = crypto.identity(tmp_path, board.number, 2)
    roster = {crypto.fingerprint(d): d for d in (a, b)}
    data = os.urandom(link.BLOCK + 137)
    key = os.urandom(32)
    scope = {"digest": crypto.sha(data), "repo": board.number}
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(
            link.offer,
            board,
            scope,
            key,
            crypto.fingerprint(a),
            sa,
            roster,
            data,
            seconds=28,
            local=True,
        )
        for _ in range(100):
            if board.read(link.OFFER)[0] or result.done():
                break
            time.sleep(0.1)
        received, info = link.receive(
            board, scope, key, crypto.fingerprint(b), sb, roster, local=True
        )
        assert received == data and info["transport"] == "grotto-wireguard"
        assert result.result()["state"] == "delivered"


def test_remove_one_mac_keeps_github_membership(pair):
    store, switch, _ = pair
    call("sync")
    mac = call("status")["device"]
    switch(1)
    with pytest.raises(ValueError, match="non-owner"):
        call("revoke_device", device=call("status")["device"])
    assert call("revoke_device", device=mac)["state"] == "revoked"
    assert 2 in store.users and not call("status")["requests"]
    switch(2)
    assert not call("status")["approved"]
    with pytest.raises(ValueError, match="approve"):
        call("sync")


def test_scope_and_private_attachments(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    store = Store()
    monkeypatch.setattr(service, "GitHub", lambda: store)
    monkeypatch.setattr(network, "GitHub", lambda: store)
    revision = edit(70)
    upload_attachment(AttachmentName(project=project, filename="personal.md"), b"Private document")
    packed, _, _ = snapshot.export(project, "main", False)
    notes, _, files, include = snapshot.unpack(packed)
    assert notes.project == project and files == [] and not include
    call("create", project=project, revision=revision)
    upload_attachment(AttachmentName(project=project, filename="new.md"), b"Private too")
    assert call("sync")["state"] == "current"
    edit(73)
    assert call("join")["state"] == "linked"
    assert call("status")["local_changes"]
    with pytest.raises(ValueError, match="scope"):
        call("sync", include_attachments=True)


def test_render_failure_retries_without_second_download(pair, monkeypatch):
    store, _, revision = pair
    from mccad import packages

    def interrupted(_):
        raise RuntimeError("component unavailable")

    monkeypatch.setattr(packages, "materialize", interrupted)
    first = call("sync", render=True)
    assert first["state"] == "received" and first["render_error"] == "component unavailable"
    monkeypatch.setattr(store, "download", lambda digest: pytest.fail("second download"))
    monkeypatch.setattr(
        packages,
        "materialize",
        lambda req: (
            {"run": "retried"} if req.revision == revision else pytest.fail("wrong version")
        ),
    )
    assert call("sync", render=True)["run"] == "retried"
    assert "run" not in call("sync", render=True)


def g(action, **kwargs):
    return network.grotto_project(
        network.GrottoRequest(action=action, repo=repo, confirm=True, **kwargs)
    )


def test_grotto_presence_opt_in_and_revoke(pair):
    store, switch, _ = pair
    call("sync")
    assert not g("pulse")["compute_enabled"]
    with pytest.raises(ValueError, match="Enable compute"):
        g("compute_start", recipe={"kind": "carrier.v1"})
    with pytest.raises(ValueError, match="Confirm"):
        network.GrottoRequest(action="compute_permission", repo=repo, enabled=True)
    assert "editing" not in store.boxes[1]["body"]
    switch(1)
    seen = g("pulse")
    assert {p["login"] for p in seen["people"]} == {"alice", "bob"}
    assert not any(p["compute"] for p in seen["people"])
    g("compute_permission", enabled=True)
    with pytest.raises(ValueError, match="second approved"):
        g("compute_start", recipe={"kind": "carrier.v1"})
    switch(2)
    edit(88)
    assert g("pulse")["people"][0]["activity"] == "editing"
    store.boxes[1]["body"] = store.boxes[1]["body"][:-20] + "ab"
    switch(1)
    assert [p["login"] for p in g("presence")["people"]] == ["alice"]
    store.online = False
    assert not g("compute_permission", enabled=False)["compute_enabled"]
    store.online = True
    assert not g("pulse")["compute_enabled"]


def test_grotto_two_workers(pair):
    from mccad.study import Study, screen

    store, switch, _ = pair
    call("sync")
    g("compute_permission", enabled=True)
    switch(1)
    g("compute_permission", enabled=True)
    start = g("compute_start", recipe={"kind": "carrier.v1"})["job"]
    assert start["state"] == "waiting" and start["completed"] == 1
    switch(2)
    g("pulse")
    switch(1)
    job = g("compute_status")["job"]
    assert job["state"] == "completed" and job["devices"] == 2
    assert job["selected"] == screen(Study())[0]["selected"]
    assert g("compute_cancel")["job"]["state"] == "idle"
    assert len(store.boxes) == 2
    start = g(
        "compute_start",
        recipe={
            "kind": "sketch_mass.v1",
            "sweep": {"feature": "outline", "dimension": "width", "values_mm": [80, 90, 100, 110]},
        },
    )["job"]
    switch(2)
    g("pulse")
    switch(1)
    job = g("compute_status")["job"]
    assert job["state"] == "completed" and job["evaluated"] == 4, job
    assert job["lightest"]["mm"] == 80 and job["rows"][-1]["mass_g"] > job["lightest"]["mass_g"]
    assert not g("compute_permission", enabled=False)["compute_enabled"]


def test_failed_registration_stays_disabled_and_signout_revokes(pair, monkeypatch):
    store, switch, _ = pair
    call("sync")
    with monkeypatch.context() as m:

        def interrupted(*args):
            raise github.Offline("connection lost")

        m.setattr(store, "put_mailbox", interrupted)
        with pytest.raises(github.Offline):
            g("compute_permission", enabled=True)
    assert not g("pulse")["compute_enabled"]
    g("compute_permission", enabled=True)
    assert (
        network.grotto_project(network.GrottoRequest(action="sign_out", confirm=True))["state"]
        == "signed_out"
    )
    assert not call("list")["projects"][0]["compute_device"]
    switch(1)
    edit(92)
    call("sync")
    assert g("pulse")["people"][0]["last_edit"]


def test_two_accounts_keep_chat_and_plan_local(pair):
    from pathlib import Path

    _, switch, rev = pair
    for uid, quality in [(1, "economy"), (2, "includedMax")]:
        switch(uid)
        local = Path(os.environ["MCCAD_OUT"]) / "desktop" / "traces"
        local.mkdir(parents=True, exist_ok=True)
        (local / "personal.jsonl").write_text(
            json.dumps({"quality": quality, "summary": "private account meter"})
        )
    assert call("sync")["revision"] == rev
    later = edit(90)
    call("sync")
    switch(1)
    assert call("sync")["revision"] == later
    for uid, quality in [(1, "economy"), (2, "includedMax")]:
        switch(uid)
        local = Path(os.environ["MCCAD_OUT"]) / "desktop" / "traces" / "personal.jsonl"
        assert json.loads(local.read_text())["quality"] == quality
        pack, head, _ = snapshot.export(project, "main", True)
        assert head == later and set(json.loads(pack)) == {
            "version",
            "cad",
            "branch",
            "notes",
            "files",
            "include",
        }
        assert b"private account meter" not in pack


@pytest.fixture
def working_pair(tmp_path, monkeypatch):
    from mccad.sharing import collaboration as work

    remote = Store()
    monkeypatch.setattr(service, "GitHub", lambda: remote)

    def switch(uid):
        remote.uid = uid
        monkeypatch.setenv("MCCAD_OUT", str(tmp_path / str(uid)))
        return work.conversation(project, "main")

    def move(*, attachments=False):
        switch(1)
        created = call(
            "create", project=project, scope="workspace", include_attachments=attachments
        )
        switch(2)
        request = call("join")
        switch(1)
        assert call("approve", device=request["device"])["state"] == "approved"
        switch(2)
        return created

    path = switch(1)
    crypto.save(
        path,
        {
            "project": project,
            "messages": [{"role": "user", "text": "Can we check the fit?"}],
            "options": [],
            "agentLink": "private-AI",
            "providerLinks": {"claude": "private-AI"},
            "pending": [{"text": "private-queued"}],
            "composerText": "private-unsent",
            "topicDrafts": {"checks": "private-note"},
            "handoff": {"url": "private-site"},
        },
    )
    return switch, move, remote


def test_whole_project_first_message_and_teammate_round_trip(working_pair):
    from mccad.sharing import collaboration as work

    switch, move, remote = working_pair
    path = switch(1)
    inbox = work.inbox(project, "main")
    crypto.save(
        inbox,
        {
            "updates": [{"id": "saved-check", "text": "Open check", "panel": "checks", "date": 2}],
            "pending": {"checks": {"saved-check": "private-read-state"}},
        },
    )
    report = "9" * 64
    crypto.save(
        inbox.with_suffix(".results") / (report + ".json"),
        {"id": "mcp-" + report, "text": "Motion result"},
    )
    child = work.conversation("gripper", "main")
    crypto.save(
        child,
        {
            "project": "gripper",
            "messages": [],
            "options": [],
            "designLink": {"project": project, "branch": "main", "kind": "subsystem"},
        },
    )
    crypto.save(
        work.conversation("other", "main"),
        {"project": "other", "messages": [{"role": "user", "text": "unrelated"}]},
    )
    upload_attachment(AttachmentName(project=project, filename="required.md"), b"supplier list")
    assert move(attachments=True)["revision"] is None
    assert not any(b"check the fit" in v for v in remote.files.values())
    assert call("sync", render=True)["conversation"]
    shared = switch(2)
    assert not work.conversation("other", "main").exists()
    assert work.conversation("gripper", "main").is_file()
    assert "private-" not in shared.read_text()
    inbox = work.inbox(project, "main")
    assert "private-read-state" not in inbox.read_text()
    assert work.receipts(project, "main")["reports"][report]["text"] == "Motion result"
    assert work.receipts(project, "main")["updates"][0]["text"] == "Open check"
    assert (
        workflow_read(WorkflowProject(project=project))["attachments"][0]["filename"]
        == "required.md"
    )
    message = json.loads(shared.read_bytes())
    assert message["messages"][0]["sharedAuthor"] == "alice"
    message["lastTopic"] = "checks"
    message["composerText"] = "bob-private"
    crypto.save(shared, message)
    assert call("sync")["state"] == "current"
    message["messages"].append(
        {"role": "user", "topic": "checks", "text": "I will check the fork."}
    )
    crypto.save(shared, message)
    assert call("sync")["state"] == "published"
    switch(1)
    assert call("sync", render=True)["state"] == "received"
    arrived = json.loads(path.read_bytes())
    assert arrived["composerText"] == "private-unsent"
    assert (
        arrived["agentLink"] == "private-AI" and arrived["providerLinks"]["claude"] == "private-AI"
    )
    assert arrived["topicDrafts"] == {"checks": "private-note"}
    assert arrived["messages"][-1]["sharedAuthor"] == "bob"
    assert "sharedAuthor" not in arrived["messages"][0]
    assert call("sync")["state"] == "current"


def test_workspace_conflicting_chats_without_cad(working_pair):
    from mccad.sharing import collaboration as work

    switch, move, _ = working_pair
    move()
    call("sync")
    for uid in [1, 2]:
        path = switch(uid)
        doc = json.loads(path.read_bytes())
        doc["messages"].append({"role": "user", "text": "choice" + str(uid)})
        crypto.save(path, doc)
    switch(1)
    call("sync")
    path = switch(2)
    result = call("sync", render=True)
    assert result["state"] == "conflict"
    assert "choice1" in work.conversation(project, result["branch"]).read_text()
    assert "choice2" in path.read_text()
    before = path.read_bytes()
    review = call("review_conflict")
    assert path.read_bytes() == before
    rows = review["designs"][0]["rows"]
    assert any("choice2" in row["before"] for row in rows)
    assert any("choice1" in row["after"] for row in rows)
    with pytest.raises(github.Changed):
        call(
            "resolve", choice="remote", local_marker=review["local_marker"], remote_marker="0" * 64
        )
    with pytest.raises(github.Changed):
        call("resolve", choice="remote", local_marker="0" * 64)
    marker = call("status")["local_marker"]
    assert call("resolve", choice="remote", local_marker=marker)["state"] == "received"
    assert "choice1" in path.read_text()
    outgoing = work.conversation(project, "outgoing-" + marker[:16])
    assert "choice2" in outgoing.read_text()
    assert call("sync")["state"] == "current"


def test_workspace_with_revision_and_private_reference(working_pair):
    switch, move, _ = working_pair
    path = switch(1)
    rev = edit(127)
    crypto.save(path, {**json.loads(path.read_text()), "revision": rev})
    upload_attachment(AttachmentName(project=project, filename="notes.md"), b"scope test")
    move()
    assert call("sync")["revision"] == rev
    assert snapshot.current(project, "main", False)[0] == rev
    assert not workflow_read(WorkflowProject(project=project))["attachments"]
    assert call("sync")["state"] == "current"


def test_workspace_sent_sketch_and_verified_chunks(working_pair, monkeypatch):
    from mccad.api import outputs
    from mccad.sketch_chat import _handle

    switch, move, remote = working_pair
    monkeypatch.setattr(service, "MAX_BYTES", 512)
    monkeypatch.setattr(service.packed, "MEMORY", 384)
    path = switch(1)
    chat = json.loads(path.read_bytes())
    ink = outputs() / "desktop/sketches" / ("b" * 32)
    crypto.save(ink / "ink.json", {"project": project, "branch": "main", "base": None})
    (ink / "view.png").write_bytes(os.urandom(5000))
    chat["messages"][0]["sketch"] = _handle(ink)
    crypto.save(path, chat)
    assert move()["multipart"]
    chunks = json.loads(remote.files[service.INDEX])["body"]["chunks"]
    assert {f"objects/{name}" for name in chunks} == {
        name for name in remote.files if name.startswith("objects/")
    }
    chunk = "objects/" + chunks[0]
    saved = remote.files[chunk]
    remote.files[chunk] = b"damaged"
    with pytest.raises(ValueError, match="chunk"):
        call("sync", transport="github")
    assert not switch(2).exists()
    remote.files[chunk] = saved
    call("sync", transport="github")
    sketch = json.loads(switch(2).read_bytes())["messages"][0]["sketch"]
    assert sketch != chat["messages"][0]["sketch"]
    assert sketch == _handle(outputs() / "desktop/sketches" / ("b" * 32))
    assert call("sync")["state"] == "current"


def test_workspace_rejects_invalid_manifest_and_cross_project_files(working_pair):
    from mccad.api import outputs
    from mccad.sharing import collaboration as work

    switch, _, _ = working_pair
    switch(1)
    run = "a" * 32
    manifest = outputs() / "v2" / run / "manifest.json"
    crypto.save(manifest, {"project": project, "run": run, "sha256": {"../secret": "a" * 64}})
    with pytest.raises(ValueError, match="file name"):
        work.export(project, "main", False)
    crypto.save(manifest, {"project": "other", "run": run, "sha256": {"../secret": "a" * 64}})
    assert not work.capture(project, "main", False)["designs"][project]["runs"]
    with pytest.raises(ValueError, match="revision"):
        call("create", project=project)


def test_workspace_preview_opens_for_recheck_before_acceptance(working_pair):
    from mccad.api import outputs
    from mccad.chat_iterations import Candidate, ChatPreview, project_chat_preview, read_candidate
    from mccad.chat_tools import Context, turn_path
    from mccad.desktop_chat import Apply, apply

    switch, move, _ = working_pair
    path = switch(1)
    chat = json.loads(path.read_bytes())
    run, turn, rev = "a" * 32, "b" * 32, "c" * 64
    folder = outputs() / "v2" / run
    source = plate_source(Plate(width_mm=90, depth_mm=45, thickness_mm=8, hole_mm=6))
    for file, body in [("source.json", source), ("command.json", {})]:
        crypto.save(folder / file, body)
    files = {item.name: crypto.sha(item.read_bytes()) for item in folder.iterdir()}
    crypto.save(
        folder / "manifest.json",
        {
            "run": run,
            "project": project,
            "revision": rev,
            "status": "preview",
            "sha256": files,
            "brief_checks": {"status": "unverified"},
        },
    )
    # A CAD response posted by an external agent is a visible chat preview too.
    from mccad.design_review import local_handle
    from mccad.design_workflow import WorkflowActivity, workflow_activity

    with pytest.raises(ValueError, match="attached"):
        project_chat_preview(ChatPreview(project=project, run=run))
    workflow_activity(
        WorkflowActivity(
            project=project, id="reply", text="Here is the fit study.", handle=local_handle(run)
        )
    )
    assert project_chat_preview(ChatPreview(project=project, run=run))["source"] == source
    chat.update(
        viewedRun=run, optionsTurn=turn, options=[{"id": run, "revision": rev, "ready": False}]
    )
    crypto.save(path, chat)
    move()
    assert call("sync", render=True)["run"] == run
    assert project_chat_preview(ChatPreview(project=project, run=run))["source"] == source
    assert (
        read_candidate(
            Context(project=project), turn_path, Candidate(turn=turn, option=run, revision=rev)
        )["source"]
        == source
    )
    with pytest.raises(ValueError, match="BRIEF_CHECKS"):
        apply(Apply(action="apply", turn=turn, option=run))
    assert snapshot.current(project, "main", False)[0] is None


def test_workspace_published_cad_has_scoped_provenance(working_pair):
    from mccad.api import outputs

    switch, move, _ = working_pair
    path = switch(1)
    rev = edit(111)
    crypto.save(path, {**json.loads(path.read_bytes()), "revision": rev})
    for run, key in [("a" * 32, project), ("b" * 32, "unrelated")]:
        folder = outputs() / "v2" / run
        crypto.save(folder / "provenance.json", {"project": key, "revision": rev})
        crypto.save(
            folder / "manifest.json",
            {
                "run": run,
                "revision": rev,
                "status": "exploratory",
                "sha256": {
                    "provenance.json": crypto.sha((folder / "provenance.json").read_bytes())
                },
            },
        )
    move()
    call("sync")
    assert (outputs() / "v2" / ("a" * 32) / "manifest.json").exists()
    assert not (outputs() / "v2" / ("b" * 32)).exists()


def test_owner_only_connections(pair, monkeypatch, tmp_path):
    store, switch, _ = pair
    with pytest.raises(ValueError, match="account changed"):
        call("join", account_id=1)
    with pytest.raises(ValueError, match="own projects"):
        call("join", account_id=2)
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "guest"))
    guest = call("join")
    store.uid = 1
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "owner-laptop"))
    laptop = call("join", account_id=1, auto_sync=True)
    switch(1)
    with pytest.raises(ValueError, match="manual approval"):
        call("approve", device=guest["device"], account_id=1)
    call("approve", device=laptop["device"], account_id=1)
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "owner-laptop"))
    assert call("sync", account_id=1)["state"] == "received"
    assert call("status")["auto_sync"]


def test_reviewed_merge(pair):
    _, switch, _ = pair
    call("sync")
    local = edit(90)
    switch(1)
    edit(100)
    call("sync")
    switch(2)
    assert call("sync")["state"] == "conflict"
    first = call("merge_preview", revision=local)
    assert first["conflicts"]
    choices = {item["path"]: "source" for item in first["conflicts"]}
    preview = call("merge_preview", revision=local, resolutions=choices)
    assert preview["can_commit"]
    assert snapshot.current(project, "main", True)[0] == local
    result = call(
        "merge_apply",
        revision=local,
        preview=preview["handle"],
        merged_revision=preview["revision"],
    )
    assert result["revision"] == preview["revision"]
    assert call("sync")["state"] == "published"
    switch(1)
    assert call("sync")["revision"] == result["revision"]


def test_merge_rejects_new_remote_edit(pair):
    _, switch, _ = pair
    call("sync")
    local = edit(93)
    switch(1)
    edit(101)
    call("sync")
    switch(2)
    call("sync")
    first = call("merge_preview", revision=local)
    preview = call(
        "merge_preview",
        revision=local,
        resolutions={item["path"]: "target" for item in first["conflicts"]},
    )
    switch(1)
    edit(110)
    call("sync")
    switch(2)
    with pytest.raises(github.Changed, match="incoming design changed"):
        call(
            "merge_apply",
            revision=local,
            preview=preview["handle"],
            merged_revision=preview["revision"],
        )
    assert snapshot.current(project, "main", True)[0] == local


def test_concurrent_variation_and_original_chat_sync(working_pair):
    from mccad.project_versions import VersionRequest, project_versions
    from mccad.sharing import collaboration as work

    switch, move, _ = working_pair
    move()
    call("sync")
    path = switch(1)
    with pytest.raises(ValueError, match="queued"):
        project_versions(VersionRequest(project=project, action="create", name="New grip"))
    ready = json.loads(path.read_bytes())
    ready.pop("pending")
    crypto.save(path, ready)
    branch = project_versions(VersionRequest(project=project, action="create", name="New grip"))[
        "project"
    ]
    call("sync")
    switch(2)
    call("sync")
    project_versions(VersionRequest(project=branch, action="request_review", note="Try this grip."))
    path = switch(1)
    chat = json.loads(path.read_bytes())
    chat["messages"].append({"role": "user", "text": "Keep the original shape."})
    crypto.save(path, chat)
    call("sync")
    switch(2)
    assert call("sync")["received_changes"]
    switch(1)
    assert call("sync")["state"] == "received"
    for uid in [1, 2]:
        switch(uid)
        assert work.read_chat(project, "main")["messages"][-1]["text"] == "Keep the original shape."
        assert work.read_chat(branch, "main")["variation"]["note"] == "Try this grip."
        assert "agentLink" not in work.read_chat(branch, "main")


def test_concurrent_same_chat_retry_offline_and_authors(working_pair):
    from mccad.sharing.live import ChatPost, project_chat_post

    switch, move, _ = working_pair
    move()
    call("sync")
    for uid in (1, 2):
        switch(uid)
        post = ChatPost(
            project=project, confirm=True, text="Keep the grip", message_id=str(uid) * 32
        )
        assert project_chat_post(post)["posted"]
        assert not project_chat_post(post)["posted"]
        with pytest.raises(github.Changed):
            project_chat_post(post.model_copy(update={"text": "Overwrite"}))
    switch(2)
    call("sync")
    switch(1)
    result = call("sync")
    assert result["received_changes"] and result["conversation"]
    for uid, name in [(2, "alice"), (1, "bob")]:
        path = switch(uid)
        assert call("sync")["state"] != "conflict"
        saved = json.loads(path.read_bytes())
        messages = saved["messages"][1:]
        assert [row["text"] for row in messages] == ["Keep the grip"] * 2
        assert {row["chatID"] for row in messages} == {"1" * 32, "2" * 32}
        assert any(row.get("sharedAuthor") == name for row in messages)
        assert ("private-unsent" in path.read_text()) == (uid == 1)
        assert call("sync")["state"] == "current"


def test_chat_envelopes_concurrent_delivery_and_verification(working_pair):
    from mccad.sharing import live

    switch, move, remote = working_pair
    move()
    call("sync")

    def open_project(uid):
        switch(uid)
        sync = service.ProjectSync(remote, remote.identity(), repo)
        sync.verify()
        return sync

    a = open_project(1)
    b = open_project(2)
    row = {"chatID": "e" * 32, "role": "user", "text": "Private note", "recorded_at": 1}
    packet = json.loads(live.seal(a, [[project, row]]))
    assert "Private note" not in str(packet)
    assert not live.plain(row | {"composerText": "secret"})
    assert not live.plain(row | {"sharedAuthor": "bob"})
    rows = live.unseal(b, a.fp, packet)[project]
    assert rows[0]["sharedAuthor"] == "alice"
    assert live.append(project, "main", rows)
    assert not live.append(project, "main", rows)
    with pytest.raises(ValueError):
        live.unseal(b, a.fp, json.loads(live.seal(a, [["another", row]])))
    with pytest.raises(ValueError):
        live.unseal(b, a.fp, packet | {"body": {}})
    b.team["epoch"] += 1
    with pytest.raises(ValueError):
        live.unseal(b, a.fp, packet)
    b.members.pop(1, None)
    with pytest.raises((ValueError, KeyError)):
        live.unseal(b, a.fp, packet)


def test_same_chat_union_cannot_overwrite_edits():
    from mccad.sharing import collaboration as work

    def doc(*rows, cad=1):
        return {"chat": {"messages": list(rows)}, "other": cad}

    one = {"chatID": "1" * 32, "role": "user", "text": "Initial"}
    two = {"chatID": "2" * 32, "role": "assistant", "text": "Another"}
    three = {"chatID": "3" * 32, "role": "assistant", "text": "Another"}
    base = work.chat_base(doc(one))
    assert work.concurrent_chat(base, doc(two), doc(one, three)) is None
    assert work.concurrent_chat(base, doc(one | {"text": "Changed"}), doc(one, three)) is None
    assert work.concurrent_chat(base, doc(one, two), doc(one, two | {"text": "Changed"})) is None
    assert work.concurrent_chat(base, doc(one, two, cad=3), doc(one, three, cad=2)) is None
    assert work.concurrent_chat(base, doc(one, three, cad=2), doc(one, two)) == (
        True,
        [one, two, three],
    )
    assert work.concurrent_chat(base, doc(one, two), doc(one, three, cad=2)) == (
        False,
        [one, two, three],
    )


def test_live_delivery_does_not_change_snapshot_and_does_not_repin_other_text(working_pair):
    from mccad.sharing import collaboration as work
    from mccad.sharing import live

    switch, move, _ = working_pair
    move()
    call("sync")
    path = switch(2)
    row = {
        "role": "user",
        "text": "Where would it jam?",
        "recorded_at": 1,
        "chatID": "e" * 32,
        "peerDelivery": True,
        "sharedAuthor": "alice",
    }
    assert live.append(project, "main", [row])
    doc = json.loads(path.read_bytes())
    assert doc["messages"][-1]["peerDelivery"]
    assert "peerDelivery" not in work.chat_document(doc)["messages"][-1]
    repinned = {**row, "cadRun": "1" * 32}
    assert not live.append(project, "main", [repinned])
    with pytest.raises(github.Changed):
        live.append(project, "main", [{**row, "text": "Replace the text"}])
    a = {"chat": {"messages": [row]}}
    b = {
        "chat": {"messages": [repinned], "options": [{"id": "1" * 32}]},
        "runs": {"1" * 32: "a" * 64},
    }
    assert work.concurrent_chat(work.chat_base({"chat": {"messages": []}}), a, b) == (
        False,
        [repinned],
    )


def test_concurrent_chat_after_upgrade_with_legacy_markers():
    from mccad.sharing import collaboration as work

    def packet(*new):
        return {
            "designs": {"x": {"chat": {"messages": [{"role": "user", "text": "Legacy"}, *new]}}}
        }

    base = work.design_markers(packet())
    ours = packet({"chatID": "1" * 32, "text": "left", "role": "user"})
    theirs = packet({"chatID": "2" * 32, "text": "right", "role": "user"})
    changes = {}
    assert work.independent(base, ours, theirs, {}, changes) == set()
    assert [r["text"] for r in changes["x"]] == ["Legacy", "left", "right"]


def test_workspace_compare_cad_and_chat_before_choosing(working_pair):
    switch, move, _ = working_pair

    def change(uid, width, text):
        path = switch(uid)
        doc = json.loads(path.read_bytes())
        doc["messages"].append({"role": "user", "text": text})
        doc["revision"] = edit(width)
        crypto.save(path, doc)

    change(1, 80, "Start with the base plate")
    move()
    call("sync")
    change(1, 90, "Make room for a second sensor")
    change(2, 95, "Leave space for the cable")
    switch(1)
    call("sync")
    switch(2)
    assert call("sync")["state"] == "conflict"
    report = call("review_conflict")
    row = report["designs"][0]
    assert row["both"] and row["local"] != row["remote"]
    assert "private-unsent" not in str(report)
    assert any("cable" in r["before"] for r in row["rows"])
    assert any("sensor" in r["after"] for r in row["rows"])
    assert any("95" in r["before"] and "90" in r["after"] and r.get("focus") for r in row["rows"])
    change(2, 96, "New edit while the window was open")
    with pytest.raises(github.Changed):
        call("review_conflict")
    with pytest.raises(github.Changed):
        call(
            "resolve",
            choice="remote",
            local_marker=report["local_marker"],
            remote_marker=report["remote_marker"],
        )


def test_workspace_compare_built_plates_with_provenance(working_pair):
    from mccad.packages import materialize
    from mccad.revisions import Materialize

    switch, move, _ = working_pair
    move()
    call("sync")
    for uid, width in ((1, 90), (2, 110)):
        path = switch(uid)
        doc = json.loads(path.read_bytes())
        revision = edit(width)
        run = materialize(Materialize(project=project, revision=revision))["run"]
        doc.update(
            revision=revision,
            viewedRun=run,
            optionsTurn=run,
            options=[{"id": run, "revision": revision, "ready": True}],
        )
        crypto.save(path, doc)
    switch(1)
    call("sync")
    switch(2)
    assert call("sync")["state"] == "conflict"
    design = call("review_conflict")["designs"][0]
    assert design["shared_glb"] and design["local"] == run
    assert design["remote"] != run and design["both"]
    first = design["rows"][0]
    assert first["path"] == "Outline · size along X"
    assert first["before"] == "110.0 mm" and first["after"] == "90.0 mm"
    assert first["focus"] == ["mounting_plate"]
    assert "optionsTurn" not in str(design["rows"])


def test_two_computers_reuse_received_cad_without_publishing_extra_runs(working_pair):
    from mccad.packages import materialize
    from mccad.revisions import Materialize

    switch, move, _ = working_pair
    switch(1).unlink()
    revision = edit(80)
    run = materialize(Materialize(project=project, revision=revision))["run"]
    move()
    assert call("sync", render=True)["run"] == run
    assert call("sync", render=True)["state"] == "current"
    switch(1)
    assert call("sync", render=True)["state"] == "current"


@pytest.mark.parametrize("reverse", [False, True])
def test_delayed_cad_preview_after_chat_sync(reverse):
    from mccad.sharing import collaboration as work

    run = "a" * 32
    rows = [
        {"chatID": f"{n:032x}", "text": f"Step {n}", "role": "assistant", "recorded_at": n}
        for n in range(1, 10)
    ]

    def doc(messages, runs=None):
        return {"chat": {"messages": messages}, "runs": runs or {}}

    # Four messages synced, then peer delivery raced with completion of the first CAD run.
    base = work.chat_base(doc(rows[:4]))
    peer = doc(rows[:7] + rows[8:])
    pinned = [dict(m, cadRun=run) for m in rows[:8]]
    finished = doc(pinned, {run: "b" * 64})

    def merge(a, b):
        return work.concurrent_chat(base, b, a) if reverse else work.concurrent_chat(base, a, b)

    assert merge(peer, finished) == (reverse, pinned + rows[8:])
    assert merge(peer, doc(pinned, {"c" * 32: "b" * 64})) is None
    assert merge(peer, doc(pinned[1:], finished["runs"])) is None
    for key, change in (("text", "edited"), ("recorded_at", 34), ("topic", "assembly")):
        altered = [dict(pinned[0], **{key: change}), *pinned[1:]]
        assert merge(peer, doc(altered, finished["runs"])) is None
    assert merge(peer, doc([*pinned, pinned[0]], finished["runs"])) is None
    competing = [*rows[:6], dict(rows[6], cadRun="c" * 32)]
    assert merge(doc(competing), finished) is None
    # A base link cannot be removed, moved or replaced.
    old = work.chat_base(doc([dict(rows[0], cadRun="d" * 32)]))
    assert work.concurrent_chat(old, peer, finished) is None


@pytest.mark.parametrize("reverse", [True, False])
def test_live_chat_on_an_older_option_then_new_preview(reverse):
    from mccad.sharing import collaboration as work

    prior, run = "c" * 32, "a" * 32
    files = {prior: "f" * 64}
    sent = [
        {
            "chatID": f"{i:032x}",
            "role": role,
            "text": f"step {i}",
            "cadRun": prior,
            "recorded_at": i,
        }
        for i, role in enumerate(("assistant", "user", "assistant", "assistant"))
    ]

    def doc(rows, current=prior, runs=files):
        return {"chat": {"messages": rows, "options": [{"id": current}]}, "runs": runs}

    base = work.chat_base(doc(sent[:1]))
    pinned = [sent[0]] + [dict(row, cadRun=run) for row in sent[1:]]
    both = {**files, run: "b" * 64}
    peer = doc(sent[:-1] + [pinned[-1]])

    def merge(finished, other=peer):
        a, b = (finished, other) if reverse else (other, finished)
        return work.concurrent_chat(base, a, b)

    assert merge(doc(pinned, run, both)) == (reverse, pinned)
    for key, value in (("text", "edited"), ("topic", "other"), ("recorded_at", 10)):
        altered = [*pinned[:2], {**pinned[2], key: value}, pinned[3]]
        assert merge(doc(altered, run, both)) is None
    assert merge(doc([dict(pinned[0], cadRun=run), *pinned[1:]], run, both)) is None
    assert merge(doc(pinned, run, {run: both[run]})) is None
    assert merge(doc(pinned, run, {**both, prior: "0" * 64})) is None
    assert merge(doc(pinned, prior, both)) is None
    assert merge(doc(pinned, run, both), doc(sent, "d" * 32)) is None


def test_spooled_wire_compatibility_and_rejection(monkeypatch):
    from mccad.sharing import packed

    monkeypatch.setattr(packed, "MEMORY", 300)
    monkeypatch.setattr(packed, "BLOCK", 100)
    data, key, context = os.urandom(982), os.urandom(32), ["outpace-v1", 42]
    with packed.encrypt(key, data, context) as payload:
        assert crypto.decrypt(key, payload, context) == data
    blob = crypto.encrypt(key, data, context)
    with packed.decrypt(key, blob, context) as saved:
        assert saved[:] == data
    for value, scope in [(blob[:-1], context), (blob, ["outpace-v1", 43])]:
        with pytest.raises(ValueError, match="authentication"):
            packed.decrypt(key, value, scope)


def test_workspace_activity_follows_edit_across_devices_not_approval_or_download(working_pair):
    switch, move, store = working_pair
    move()
    assert call("sync")["state"] == "received"
    assert call("list")["projects"][0].get("activity_at") is None
    path = switch(2)
    crypto.save(path, {**json.loads(path.read_bytes()), "title": "Revised guide plate"})
    start = time.time()
    assert call("sync")["state"] == "published"
    stamp = call("list")["projects"][0]["activity_at"]
    assert start <= stamp <= time.time()
    switch(1)
    assert call("sync")["state"] == "received"
    assert call("sync")["state"] == "current"
    assert call("list")["projects"][0]["activity_at"] == stamp
    store.users[3] = "carol"
    switch(3)
    device = call("join")["device"]
    switch(1)
    assert call("approve", device=device)["state"] == "approved"
    assert call("list")["projects"][0]["activity_at"] == stamp
    switch(3)
    assert call("sync")["state"] == "received"
    assert call("list")["projects"][0]["activity_at"] == stamp


def test_background_upload_cannot_replace_open_work_on_remote_change(working_pair):
    switch, move, _ = working_pair
    move()
    assert call("sync")["state"] == "received"
    path = switch(2)
    crypto.save(path, {**json.loads(path.read_bytes()), "title": "A new fixture"})
    assert call("sync", publish_only=True)["state"] == "published"
    other = switch(1)
    original = other.read_bytes()
    assert call("sync", publish_only=True)["state"] == "deferred"
    assert other.read_bytes() == original
    assert call("status")["remote_changes"]
    assert call("sync")["state"] == "received"
    assert json.loads(other.read_bytes())["title"] == "A new fixture"


def test_two_automatic_libraries_exchange_new_project_and_next_save(working_pair, monkeypatch):
    from types import SimpleNamespace

    from mccad.sharing import library

    switch, _, remote = working_pair
    now = [time.time()]
    monkeypatch.setattr(library, "time", SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setenv("MCCAD_STUDIO_DIR", str(switch(1).parents[3] / "empty-studio"))

    def discover(req):
        if req.action == "account":
            return {"state": "signed_in", "id": 1}
        index, version = remote.read(service.INDEX)
        return {"projects": [{"repo": repo, "owner_id": 1, "pushed": version}] if index else []}

    def select(device):
        path = switch(device)
        remote.uid = 1  # Two workspaces, one GitHub account, independent device keys.
        return path

    monkeypatch.setattr(network, "grotto_project", discover)
    path = select(1)
    crypto.save(path, {**json.loads(path.read_bytes()), "pending": []})
    library.configure(1, True)
    assert library.tick(1)[0]["state"] == "published"
    copy = select(2)
    library.configure(1, True)
    assert library.tick(1)[0]["state"] == "pending"
    select(1)
    now[0] += 2
    assert library.tick(1) == []
    select(2)
    assert library.tick(1)[0]["state"] == "received"
    assert json.loads(copy.read_bytes())["messages"][0]["text"] == "Can we check the fit?"
    select(1)
    crypto.save(path, {**json.loads(path.read_bytes()), "title": "Print one bank"})
    now[0] += 2
    assert library.tick(1, active=project)[0]["state"] == "published"
    select(2)
    now[0] += 15
    assert library.tick(1)[0]["state"] == "received"
    assert json.loads(copy.read_bytes())["title"] == "Print one bank"
    assert call("list")["projects"][0]["activity_at"] > 0
