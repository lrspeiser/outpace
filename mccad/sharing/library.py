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


def candidates(links, prefs, *, stamps=None, parents=None):
    """Standalone saved work only. Children travel with their parent."""
    stamps = {} if stamps is None else stamps
    parents = {} if parents is None else parents
    used = {a.get("project") for a in links} | set(prefs.get("project", []))
    with ledger() as db:
        native = dict(
            db.execute(
                "SELECT b.project, r.seq FROM revision_branches b JOIN revisions r "
                "ON b.revision=r.revision WHERE b.name='main'"
            )
        )
    for project, seq in native.items():
        stamps[project] = [0, seq]
    ready = set(native)
    for file in conversation_folder().glob("*/main.json"):
        key = file.parent.name
        if file.is_symlink() or file.parent.is_symlink():
            ready.discard(key)
            continue
        try:
            doc = json.loads(file.read_bytes())
            stamps[key] = [file.stat().st_mtime_ns, native.get(key, 0)]
            link = doc.get("designLink")
            if (
                isinstance(link, dict)
                and link.get("branch") == "main"
                and doc.get("project") == key
                and isinstance(link.get("project"), str)
            ):
                parents[key] = link["project"]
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
                chat = placements.chat_file(key)
                stamps[key] = [
                    file.stat().st_mtime_ns,
                    chat.stat().st_mtime_ns if chat.is_file() else 0,
                ]
                boards.add(key)
        except (ValueError, OSError, KeyError):
            continue
    return [
        p
        for p in sorted((ready | boards) - used, key=lambda p: (-stamps[p][0], -stamps[p][1], p))
        if not hidden(p, "main")
    ]


def families(parents):
    """Include newly added variations before they appear in the last published manifest."""
    children = {}
    for child in parents:
        parent = child
        seen = {child}
        while parent in parents and parents[parent] not in seen:
            parent = parents[parent]
            seen.add(parent)
            children.setdefault(parent, set()).add(child)
    return children


def expedited(cursor, kind, rows, now, *, signals=()):
    """Bound extra handshaking to one project per tick with progressively slower retries."""
    by_name = {item["repo"]: item for item in rows}
    watches = cursor.setdefault(kind, {})
    for name in list(watches):
        if name not in by_name:
            del watches[name]
    for item in rows:
        name = item["repo"]
        # Pending bindings get their timestamp when the enrollment request is sent.
        stamp = item.get("last_edit" if kind == "owners" else "updated") or 0
        if name in signals:
            watches[name] = [now, now, 0]
        elif 0 <= now - stamp < 180 and (name not in watches or stamp > watches[name][0]):
            watches[name] = [stamp, now, 0]
    delays = (15, 30, 60, 90)
    for name in sorted(watches, key=lambda k: watches[k][0], reverse=True):
        start, due, attempt = watches[name]
        if attempt >= len(delays) or due > now:
            continue
        watches[name] = [start, now + delays[attempt], attempt + 1]
        return by_name[name]
    return None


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
            return result["state"]

        def run(key, fn):
            try:
                return fn()
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                changes.append({"project": key, "state": "paused", "message": str(exc)[:240]})
                return "paused"

        now = time.time()

        # Devices share one API allowance. Rotate checks instead of running
        # discovery, approvals, pending requests and a sync every 15 seconds.
        def due(name, seconds):
            if now < cursor.get(name, 0) <= now + seconds:
                return False
            cursor[name] = now + seconds
            return True

        full = due("refresh", 120)
        signals = []
        if due("recent_at", 15) or full:

            def discover():
                remote = grotto_project(GrottoRequest(action="shared", recent=not full))
                projects = remote["projects"]
                mine = [r["repo"] for r in projects if r["owner_id"] == uid]
                # A partial page never removes an older subscription.
                if not full:
                    mine += cursor.get("remote", [])
                cursor["remote"] = list(dict.fromkeys(mine))
                updated = {r["repo"]: r.get("pushed") or r.get("updated") for r in projects}
                previous = cursor.get("updated", {})
                signals.extend(k for k in updated if k in previous and previous[k] != updated[k])
                signals.sort(key=lambda repo: updated[repo] or "", reverse=True)
                cursor["changed"] = list(dict.fromkeys([*signals, *cursor.get("changed", [])]))
                cursor["updated"] = updated if full else previous | updated

            run("GitHub", discover)

        repos = cursor.get("remote", [])
        known = {a["repo"].lower() for a in links} | {s.lower() for s in prefs.get("repo", [])}
        stamps, parents = {}, {}
        local = candidates(links, prefs, stamps=stamps, parents=parents)
        children = families(parents)
        previous = cursor.get("files")
        legacy = cursor.pop("stamps", {})
        cursor["files"] = stamps

        def members(item):
            project = item["project"]
            return {project, *children.get(project, ()), *(item.get("design_markers") or {})}

        # Prefer real arrivals over old backfill. One failure shouldn't monopolize
        # the front of either queue or cause a rapid retry after a network error.
        retries = cursor.setdefault("retry", {})
        for key in list(retries):
            if not now < retries[key] <= now + 60:
                del retries[key]
        unseen = [r for r in repos if r.lower() not in known and r not in retries]
        if unseen:
            name = max(unseen, key=lambda r: cursor.get("updated", {}).get(r) or "")
            retries[name] = now + 60
            run(
                name,
                lambda: report(
                    {"repo": name}, call("join", repo=name, auto_sync=True, render=True)
                ),
            )

        if "remote" in cursor:
            existing = {r.split("/")[-1] for r in repos}
            new = [
                p
                for p in local
                if p not in retries
                and p not in writing
                and writing.isdisjoint(children.get(p, ()))
                and auto_name(uid, p) not in existing
            ]
            if new:
                # The first observation is a backfill. Later additions and edits
                # jump ahead, including native revisions without a conversation.
                key = max(
                    new,
                    key=lambda p: (
                        previous is not None and previous.get(p) != stamps[p],
                        p == active,
                    ),
                )
                retries[key] = now + 60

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
            return report(item, call("sync", repo=item["repo"], render=True))

        pending = [a for a in own if a["state"] == "pending"]
        linked = [a for a in own if a["state"] == "synced"]
        owners = [a for a in linked if a.get("device") and a["device"] == a.get("owner_device")]

        # New requests and approvals bypass the round robin. Keep the old
        # background sweep independent so even very old requests get serviced.
        def checks(kind, items, timer, seconds, action):
            fast = expedited(cursor, kind, items, now, signals=signals)
            slow = pick(timer, items) if items and due(timer + "_at", seconds) else None
            for item in (fast, slow if slow != fast else None):
                if item:
                    run(item["repo"], lambda item=item: action(item))

        def check(waiting):
            if call("status", repo=waiting["repo"])["approved"]:
                receive(waiting)

        def approve(owner):
            name = owner["repo"]
            state = call("status", repo=name)
            if state.get("administrator"):
                own_devices = [
                    r["device"] for r in state.get("requests", []) if r["github_id"] == uid
                ]
                for device in own_devices[:2]:
                    call("approve", repo=name, device=device)

        checks("waiting", pending, "check", 30 if len(pending) > 1 else 120, check)
        checks("owners", owners, "approve", 60, approve)

        subscribed = {a["repo"]: a for a in linked}
        eligible = {
            r: a
            for r, a in subscribed.items()
            if "sync/" + r not in retries and protected.isdisjoint(members(a))
        }
        # File times and native head IDs are hints. Always compare the full
        # workspace marker before sending, so a draft or reopened tab stays local.
        dirty = []
        for repo, item in subscribed.items():
            changed_keys = [
                p
                for p in members(item)
                if previous is not None and previous.get(p) != stamps.get(p)
            ]
            # Keep a save made while upgrading from the root-only cursor.
            if (
                previous is None
                and repo in legacy
                and legacy[repo] != stamps.get(item["project"], [0])[0]
            ):
                changed_keys.append(item["project"])
            if changed_keys:
                dirty.append((max(stamps.get(p, [0, 0]) for p in changed_keys), repo))
        fresh = [repo for _, repo in sorted(dirty, reverse=True)]
        cursor["dirty"] = list(
            dict.fromkeys(fresh + [r for r in cursor.get("dirty", []) if r in subscribed])
        )
        cursor["changed"] = [r for r in cursor.get("changed", []) if r in subscribed]

        def ready(queue, *, upload=False):
            for repo in queue:
                item = subscribed[repo]
                if "sync/" + repo in retries:
                    continue
                if repo in eligible or (upload and writing.isdisjoint(members(item))):
                    queue.remove(repo)
                    return item
            return None

        def local_edits(item):
            from . import collaboration, snapshot

            codec = collaboration if item.get("scope") == "workspace" else snapshot
            _, marker = codec.current(item["project"], item["branch"], item["include"])
            if marker == item["base"]:
                return
            if item["repo"] in eligible:
                return receive(item)
            result = call("sync", repo=item["repo"], publish_only=True)
            if result["state"] == "deferred":
                if item["repo"] not in cursor["changed"]:
                    cursor["changed"].append(item["repo"])
            else:
                return report(item, result)

        def transfer(item, operation, queue):
            repo = item["repo"]
            if run(repo, lambda: operation(item)) in ("offline", "paused"):
                # Retry without waiting for the entire library to rotate. A broken
                # project must still leave the next slot available to other work.
                retries["sync/" + repo] = now + 30
                if repo not in queue:
                    queue.append(repo)

        # The active editor processes incoming changes itself, once it has no draft.
        if active and any(subscribed.get(r, {}).get("project") == active for r in signals):
            changes.append({"state": "active_update", "project": active})
        rows = list(eligible.values())
        remote = ready(cursor["changed"])
        if remote:
            transfer(remote, receive, cursor["changed"])
            if remote["repo"] in cursor["dirty"]:
                cursor["dirty"].remove(remote["repo"])
        saved = ready(cursor["dirty"], upload=True)
        if saved:
            transfer(saved, local_edits, cursor["dirty"])
        if rows and due("sync_at", 75):
            current = pick("sync", rows)
            if current not in (remote, saved):
                run(current["repo"], lambda: receive(current))
        elif not remote and not saved and (current := pick("local", rows)):
            run(current["repo"], lambda: local_edits(current))
        save(path, cursor)
        return changes
