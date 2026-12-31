"""Opt-in, per-GitHub-account discovery of saved designs and imported STEP projects."""

import fcntl
import json
import time

from grotto_sdk.crypto import save, sha

from ..api import outputs
from ..project_chat import conversation_folder
from ..revisions import ledger
from . import placements
from .service import SharingRequest, bindings, hidden, project_share, workspace


def preferences(uid):
    return outputs() / "desktop" / f"library-sync-{uid}.json"


def settings(uid):
    path = preferences(uid)
    return json.loads(path.read_bytes()) if path.is_file() else {}


def configure(uid, enabled):
    from .network import GrottoRequest, grotto_project

    session = grotto_project(GrottoRequest(action="account"))
    if session.get("id") != uid or session.get("state") != "signed_in":
        raise ValueError("Sign in to this GitHub account first.")
    if enabled:
        project_share(SharingRequest(action="identity", account_id=uid))
    data = settings(uid)
    data["enabled"] = enabled
    save(preferences(uid), data)
    return {"enabled": enabled}


def exclude(record):
    if not record.get("uid"):
        return
    uid = record["uid"]
    data = settings(uid)
    for key in ("project", "repo"):
        if name := record.get(key):
            data[key] = sorted(set(data.get(key, [])) | {name})
    save(preferences(uid), data)


def candidates(links, prefs):
    """Standalone saved work only. Children travel with their parent."""
    used = {a.get("project") for a in links} | set(prefs.get("project", []))
    with ledger() as db:
        native = {r[0] for r in db.execute("SELECT DISTINCT project FROM revisions")}
    ready = set(native)
    for file in conversation_folder().glob("*/main.json"):
        key = file.parent.name
        if file.is_symlink() or file.parent.is_symlink():
            ready.discard(key)
            continue
        try:
            doc = json.loads(file.read_bytes())
            if (
                doc.get("project") != key
                or doc.get("branch", "main") != "main"
                or doc.get("pending")
                or doc.get("sharedGeneration")
                or doc.get("designLink")
                or doc.get("board")
            ):
                ready.discard(key)
                continue
            if doc.get("options") or any(m.get("role") == "user" for m in doc.get("messages", [])):
                ready.add(key)
        except (OSError, ValueError, AttributeError, TypeError):
            ready.discard(key)
    boards = set()
    for file in (placements.root() / "boards").glob("*/state.json"):
        key = file.parent.name
        try:
            if placements.available(key) and json.loads(file.read_bytes())["source"] not in {
                "sample",
                "kitbot",
            }:
                boards.add(key)
        except (ValueError, OSError, KeyError):
            continue
    return [
        p
        for p in sorted((ready | boards) - used, key=lambda p: (p not in boards, p))
        if not hidden(p, "main")
    ]


def auto_name(uid, project):
    # Concurrent enrollment of the same local ID must not create two repositories.
    return "outpace-" + sha(f"library-v1/{uid}/{project}".encode())[:16]


def tick(uid, active=None, *, busy=()):
    """Bound each pass. Rotate independent queues so a bad project never blocks others."""
    from .network import GrottoRequest, grotto_project

    with (workspace() / ".library.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return []
        prefs = settings(uid)
        if not prefs.get("enabled"):
            return []
        session = grotto_project(GrottoRequest(action="account"))
        if session.get("state") != "signed_in" or session.get("id") != uid:
            raise ValueError("GitHub account changed. Check project sync.")
        writing = set(busy)
        protected = writing | ({active} if active else set())
        links = bindings()
        own = [
            a
            for a in links
            if a["uid"] == uid
            and a.get("auto_sync")
            and (not a.get("project") or not hidden(a["project"], a.get("branch", "main")))
        ]
        path = workspace() / "library" / str(uid)
        cursor = json.loads(path.read_bytes()) if path.exists() else {}
        changes = []

        def pick(kind, rows):
            if not rows:
                return None
            i = cursor.get(kind, 0)
            cursor[kind] = i + 1
            return rows[i % len(rows)]

        def call(action, **kw):
            return project_share(SharingRequest(action=action, account_id=uid, confirm=True, **kw))

        def report(item, result):
            if result["state"] != "current":
                changes.append(
                    {
                        "project": result.get("project") or item.get("project") or item["repo"],
                        "branch": result.get("branch", "main"),
                        # A merge can download a new preview and upload the
                        # combined conversation in the same operation.
                        "state": "received" if result.get("received_changes") else result["state"],
                    }
                )

        def run(key, fn):
            try:
                fn()
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                changes.append({"project": key, "state": "paused", "message": str(exc)[:240]})

        now = time.time()

        # Devices share one API allowance. Rotate checks instead of running
        # discovery, approvals, pending requests and a sync every 15 seconds.
        def due(name, seconds):
            if now < cursor.get(name, 0) <= now + seconds:
                return False
            cursor[name] = now + seconds
            return True

        if due("refresh", 120):

            def discover():
                remote = grotto_project(GrottoRequest(action="shared"))
                cursor["remote"] = [r["repo"] for r in remote["projects"] if r["owner_id"] == uid]
                updated = {
                    r["repo"]: r.get("pushed") or r.get("updated") for r in remote["projects"]
                }
                previous = cursor.get("updated", {})
                changed = [k for k in updated if k in previous and previous[k] != updated[k]]
                # On upgrade several repositories may gain a newer timestamp at
                # once. Check the latest pushes first without starving older work.
                changed.sort(key=lambda repo: updated[repo] or "", reverse=True)
                cursor["changed"] = list(dict.fromkeys([*cursor.get("changed", []), *changed]))
                cursor["updated"] = updated

            run("GitHub", discover)
        repos = cursor.get("remote", [])
        known = {a["repo"].lower() for a in links} | {s.lower() for s in prefs.get("repo", [])}
        unseen = sorted(r for r in repos if r.lower() not in known)
        if name := pick("join", unseen):
            run(
                name,
                lambda: report(
                    {"repo": name}, call("join", repo=name, auto_sync=True, render=True)
                ),
            )

        if "remote" in cursor:
            new = [
                p
                for p in candidates(links, prefs)
                if p not in writing
                and not any(r.split("/")[-1] == auto_name(uid, p) for r in repos)
            ]
            if key := pick("create", new):

                def publish():
                    result = call(
                        "create",
                        project=key,
                        scope="workspace",
                        auto_sync=True,
                        library_create=True,
                    )
                    report({"project": key}, result)

                run(key, publish)

        def receive(item):
            report(item, call("sync", repo=item["repo"], render=True))

        pending = [a for a in own if a["state"] == "pending"]
        if pending and due("check_at", 30 if len(pending) > 1 else 120):
            waiting = pick("pending", pending)

            def check():
                if call("status", repo=waiting["repo"])["approved"]:
                    receive(waiting)

            run(waiting["repo"], check)
        linked = [a for a in own if a["state"] == "synced"]
        owners = [a for a in linked if a.get("device") and a["device"] == a.get("owner_device")]
        if owners and due("approve_at", 60):
            owner = pick("owner", owners)

            def approve():
                name = owner["repo"]
                state = call("status", repo=name)
                if state.get("administrator"):
                    for request in state.get("requests", []):
                        if request["github_id"] == uid:
                            call("approve", repo=name, device=request["device"])
                            break

            run(owner["repo"], approve)
        eligible = {
            a["repo"]: a
            for a in linked
            if a.get("project") not in protected
            and protected.isdisjoint(a.get("design_markers") or {})
        }
        # Notice edits between sweeps of a large library. The timestamp is
        # only a scheduling hint. Compare snapshots before contacting GitHub.
        stamps = {}
        subscribed = {a["repo"]: a for a in linked}
        dirty = [r for r in cursor.get("dirty", []) if r in subscribed]
        previous = cursor.get("stamps", {})
        for repo, item in subscribed.items():
            if item.get("scope") != "workspace":
                continue
            try:
                folder = conversation_folder() / item["project"]
                stamps[repo] = (folder / (item["branch"] + ".json")).stat().st_mtime_ns
            except OSError:
                continue
            if repo in previous and previous[repo] != stamps[repo] and repo not in dirty:
                dirty.append(repo)
        cursor.update(stamps=stamps, dirty=dirty)
        changed = [r for r in cursor.get("changed", []) if r in subscribed]
        cursor["changed"] = changed

        def ready(queue):
            # Leave work for a busy editor queued until its next idle poll.
            for repo in queue:
                if repo in eligible:
                    queue.remove(repo)
                    return eligible[repo]
            return None

        rows = list(eligible.values())
        # Keep separate cursors so the periodic network check visits every
        # project even when its interval is a multiple of the polling interval.
        if rows and due("sync_at", 75):
            current = pick("sync", rows)
            run(current["repo"], lambda: receive(current))
        elif current := ready(changed):
            run(current["repo"], lambda: receive(current))
        elif current := ready(dirty) or pick("local", rows):

            def local_edits():
                from . import collaboration, snapshot

                codec = collaboration if current.get("scope") == "workspace" else snapshot
                _, marker = codec.current(current["project"], current["branch"], current["include"])
                if marker != current["base"]:
                    receive(current)

            run(current["repo"], local_edits)
        save(path, cursor)
        return changes
