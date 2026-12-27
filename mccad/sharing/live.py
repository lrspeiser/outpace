"""Low latency, encrypted recent text for approved devices. Snapshots remain authoritative.

One bounded mailbox per device. No GitHub issue comments, public relay, IP listeners,
agent invocation or unsent composer data. A missed delivery is repaired by normal sync.
"""

import fcntl
import json
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from uuid import uuid4

import httpx
from pydantic import Field

from ..project_chat import CustomTopic, DiscussionTopic
from ..revisions import Branch, Project
from ..validation import Strict
from . import collaboration as work
from . import crypto as c
from .github import Changed, GitHub, auth_folder
from .service import INDEX, ProjectSync, bindings, hidden, workspace


class ChatPost(Strict):
    project: Project
    branch: Branch = "main"
    topic: DiscussionTopic | CustomTopic = "design"
    text: str = Field(min_length=1, max_length=32000)
    message_id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[a-f0-9]{32}$")
    confirm: bool = False


def append(project, branch, rows, *, retry=False):
    """Serialize read/merge/replace with desktop saves, full transfers and other clients."""
    with ExitStack() as undo:
        guard = undo.enter_context(work.local("desktop/.conversation.lock").open("ab"))
        fcntl.flock(guard, fcntl.LOCK_EX)
        doc = work.read_chat(project, branch)
        if not doc or hidden(project, branch):
            raise ValueError("Open an existing project chat first.")
        prior = doc["messages"]
        if retry:
            row = rows[0]
            for item in prior:
                if item.get("chatID") == row["chatID"]:
                    if any(item.get(k) != row[k] for k in ("role", "text", "topic", "viaMCP")):
                        raise Changed("Message ID is already in use.")
                    return False
        doc["messages"] = work.combine_rows(prior, rows, prefer_preview=True)
        if len(doc["messages"]) == len(prior):
            return False
        raw = c.encode(doc)
        work.replace(work.conversation(project, branch), raw, undo)
        active = work.local("desktop/chat-history.json")
        if active.exists():
            current = json.loads(active.read_bytes())
            if (current.get("project"), current.get("branch", "main")) == (project, branch):
                work.replace(active, raw, undo)
        work.replace(
            work.local("desktop/message-arrival"),
            c.encode({"project": project, "branch": branch}),
            undo,
        )
        undo.pop_all()
        guard.close()
    return True


def project_chat_post(request: ChatPost) -> dict[str, object]:
    """Post a confirmed human note to an existing chat without starting an AI turn or editing CAD.
    Use only for a user-requested post. Reuse message_id on retries. Never copy private drafts."""
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Post from the local Outpace desktop.")
    if not request.confirm or not request.text.strip():
        raise ValueError("Confirm the message before posting.")
    row = {
        "chatID": request.message_id,
        "role": "user",
        "text": request.text,
        "viaMCP": True,
        "topic": request.topic,
        "recorded_at": time.time(),
    }
    changed = append(request.project, request.branch, [row], retry=True)
    return {"project": request.project, "message_id": request.message_id, "posted": changed}


# No tools, rich cards, arbitrary topics, attachments or model sessions on this path.
def plain(row):
    return (
        isinstance(row, dict)
        and row.keys()
        <= {"chatID", "role", "text", "viaMCP", "topic", "recorded_at", "cadRun", "progressUpdate"}
        and isinstance(row.get("chatID"), str)
        and work.RUN.fullmatch(row["chatID"])
        and row.get("role") in ("user", "assistant")
        and isinstance(row.get("text"), str)
        and 0 < len(row["text"]) <= 32000
        and isinstance(row.get("topic", "design"), str)
        and re.fullmatch(r"[a-z][a-z0-9_-]{0,60}", row.get("topic", "design"))
        and (
            "cadRun" not in row
            or (isinstance(row["cadRun"], str) and work.RUN.fullmatch(row["cadRun"]))
        )
        and all(type(row.get(k, False)) is bool for k in ("viaMCP", "progressUpdate"))
        and type(row.get("recorded_at")) in (int, float)
        and math.isfinite(row["recorded_at"])
    )


def context(sync, fp):
    return [
        "outpace-chat-v1",
        sync.git.number,
        c.sha(c.encode(sync.team)),
        fp,
        sync.local["project"],
        sync.local["branch"],
    ]


def seal(sync, events):
    scope = context(sync, sync.fp)
    key = os.urandom(32)
    body = {
        "scope": scope,
        "keys": c.wrap(key, sync.devices, scope),
        "data": c.b64(c.encrypt(key, c.encode(events), scope)),
    }
    return c.encode(c.signed(body, sync.signer))


def unseal(sync, fp, packet):
    if fp == sync.fp or fp not in sync.devices:
        raise ValueError("Unknown chat sender")
    author = sync.members[sync.devices[fp]["uid"]]
    scope = context(sync, fp)
    body = c.verify(packet, sync.devices[fp])
    if body["scope"] != scope or set(body["keys"]["keys"]) != set(sync.devices):
        raise ValueError("Different sharing group")
    key = c.unwrap(body["keys"], sync.fp, sync.secret, scope)
    events = json.loads(c.decrypt(key, c.raw(body["data"]), scope))
    if not isinstance(events, list) or len(events) > 64:
        raise ValueError("Invalid message batch")
    batches = {}
    for project, row in events:
        if project not in sync.local["design_markers"] or not plain(row):
            raise ValueError("Invalid chat destination or message")
        if row["role"] == "user":
            row["sharedAuthor"] = author
        row["peerDelivery"] = True
        batches.setdefault(project, []).append(row)
    return batches


def enabled(item):
    return (
        item.get("auto_sync", True)
        and item.get("state") in ("synced", "conflict")
        and item.get("scope") == "workspace"
        and item.get("design_markers")
    )


class Mailbox:
    def __init__(self, item):
        self.git = GitHub()
        try:
            self.sync = ProjectSync(self.git, self.git.identity(), item["repo"])
            self.sync.verify()
            self.sync.key()
        except Exception:
            self.git.close()
            raise
        self.seen = {}
        self.files = {}
        self.pending = {}
        self.sent = {}
        self.etag = None
        self.poll_at = 0
        self.next_write = 0
        self.latest = 0
        self.received = set()
        self.branch = item["branch"]
        self.local_tag = item.get("etag")
        self.path = "chat-" + self.sync.fp + ".json"

    def valid(self):
        local = json.loads(self.sync.path.read_bytes())
        return (
            account() == self.sync.uid
            and enabled(local)
            and local.get("etag") == self.local_tag
            and local["device"] == self.sync.fp
            and not hidden(local["project"], self.branch)
        )

    def scan(self):
        # Only conversations already covered by a signed workspace snapshot qualify.
        for project in self.sync.local["design_markers"]:
            path = work.conversation(project, self.branch)
            if not path.exists() or self.files.get(project) == path.stat().st_mtime_ns:
                continue
            stamp = path.stat().st_mtime_ns
            doc = work.read_chat(project, self.branch)
            if not doc or hidden(project, self.branch):
                continue
            base = (self.sync.local.get("chat_bases") or {}).get(project) or {}
            for row in doc["messages"][-64:]:
                ident = row.get("chatID")
                if (
                    not ident
                    or ident in self.received
                    or ident in self.sent
                    or ident in base.get("sent", {})
                    or not plain(row)
                ):
                    continue
                if row["recorded_at"] < max(
                    time.time() - 600, self.sync.local.get("last_sync", 0) - 2
                ):
                    continue
                self.pending[ident] = [project, row]
            self.files[project] = stamp

    def tree(self):
        headers = {"If-None-Match": self.etag} if self.etag else {}
        r = self.git.http.get(self.git.base + "/git/trees/" + self.git.branch, headers=headers)
        if r.status_code == 304:
            return None
        if r.status_code in (403, 429):
            raise RuntimeError("Pause live delivery until GitHub is available")
        if r.status_code != 200 or len(r.content) > 2_000_000:
            raise Changed("Cannot check the shared inbox")
        data = r.json()
        if data.get("truncated"):
            raise Changed("Incomplete shared inbox")
        files = {r["path"]: r["sha"] for r in data["tree"]}
        if files.get(INDEX) != self.sync.etag:
            raise Changed("Refresh the signed sharing group")
        return files, r.headers.get("etag")

    def exchange(self):
        if not self.valid():
            raise Changed("Background sharing paused")
        # Verify owner, privacy and membership at publish time. These are independent reads.
        publishing = self.pending and time.monotonic() >= self.next_write
        if publishing:
            with ThreadPoolExecutor(max_workers=2) as pool:
                check = pool.submit(self.git.check)
                active = pool.submit(self.git.members)
                listing = self.tree()
                check.result()
                self.sync.members = active.result()
        else:
            listing = self.tree()
        if not listing and not publishing:
            return
        sync = self.sync
        if listing:
            files, tag = listing
            incoming = [(fp, "chat-" + fp + ".json") for fp in sync.devices if fp != sync.fp]
            changed = [
                (fp, path)
                for fp, path in incoming
                if files.get(path) != self.seen.get(path) and path in files
            ]
        else:
            changed = []
        if changed and not publishing:
            sync.members = self.git.members()
        if (changed or publishing) and (
            self.git.number != sync.local["number"]
            or sync.uid not in sync.members
            or any(d["uid"] not in sync.members for d in sync.devices.values())
        ):
            raise Changed("Sharing membership changed")
        if listing:
            for fp, path in changed:
                data, sha = self.git.read(path)
                if sha != files[path] or not self.valid():
                    raise Changed("The conversation changed during delivery")
                if data.get("body", {}).get("scope") != context(sync, fp):
                    continue
                batches = unseal(sync, fp, data)
                for k, rows in batches.items():
                    self.received.update(r["chatID"] for r in rows)
                    if append(k, self.branch, rows):
                        self.latest = time.monotonic()
            self.seen = files
            self.etag = tag
        if publishing and self.valid():
            events = []
            for event in reversed(list(self.sent.values()) + list(self.pending.values())):
                if len(events) >= 64 or len(c.encode([event] + events)) > 140000:
                    break
                events.insert(0, event)
            if not events:
                self.pending.clear()
                return
            # Independent mailbox writes can race on the repository head. Retry only
            # with the same conditional SHA after checking that the roster hasn't changed.
            previous = self.seen.get(self.path)
            packet = seal(sync, events)
            try:
                revision = self.git.write(self.path, packet, previous)
            except Changed:
                self.etag = None
                listing = self.tree()
                if not listing or listing[0].get(self.path) != previous or not self.valid():
                    raise
                revision = self.git.write(self.path, packet, previous)
            self.seen[self.path] = revision
            self.sent = {item[1]["chatID"]: item for item in events}
            self.pending.clear()
            self.next_write = time.monotonic() + 1.2
            self.latest = time.monotonic()


def account():
    from grotto_sdk import auth

    session = auth.status(auth_folder())
    return session.get("id") if session.get("state") == "signed_in" else None


def run(parent):
    # One worker per workspace. Bound idle polling across projects and back off on errors.
    lock = (workspace() / ".chat.lock").open("ab")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    boxes = {}
    retry = {}
    next_read = 0
    while os.getppid() == parent and (uid := account()):
        now = time.monotonic()
        items = {b["repo"]: b for b in bindings() if b.get("uid") == uid and enabled(b)}
        for repo in list(boxes):
            if repo not in items or items[repo]["etag"] != boxes[repo].local_tag:
                boxes.pop(repo).git.close()
        for repo, item in items.items():
            if repo not in boxes and retry.get(repo, 0) <= now:
                try:
                    box = Mailbox(item)
                    if len(box.sync.devices) > 1:
                        boxes[repo] = box
                    else:
                        box.git.close()
                        retry[repo] = now + 120
                except (OSError, ValueError, RuntimeError, KeyError, TypeError, httpx.HTTPError):
                    retry[repo] = now + 20
        for box in boxes.values():
            try:
                box.scan()
            except (OSError, ValueError, TypeError, KeyError):
                # A deleted or unavailable conversation must not block all other projects.
                continue
        due = [b for b in boxes.values() if b.pending and b.next_write <= now]
        if not due and boxes and next_read <= now:
            due = [min(boxes.values(), key=lambda b: b.poll_at)]
        for box in due:
            repo = box.git.repo
            try:
                box.exchange()
                box.poll_at = now
                # A reply often arrives immediately after a send. Recheck promptly.
                next_read = now + (0.6 if time.monotonic() - box.latest < 8 else 1.30)
            except (
                OSError,
                ValueError,
                RuntimeError,
                KeyError,
                TypeError,
                httpx.HTTPError,
            ) as error:
                boxes.pop(repo).git.close()
                retry[repo] = now + (1 if isinstance(error, Changed) else 20)
        time.sleep(0.12)


if __name__ == "__main__":
    run(int(sys.argv[1]))
