"""Portable working projects. Share saved design work, never a desktop or agent session."""

import io
import json
import re
import shutil
from contextlib import ExitStack
from pathlib import Path
from tempfile import SpooledTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from grotto_sdk.crypto import encode, sha

from ..api import outputs
from ..design_workflow import (
    MAX_ATTACHMENT,
    MAX_FILES,
    AttachmentName,
    WorkflowProject,
    blob,
    empty,
    workflow_read,
)
from ..project_archive import read_archive, write_archive
from ..project_chat import conversation_folder
from ..revisions import Read, checked, ledger, set_head, write_record
from . import packed
from . import placements as boards
from .github import LOGIN, Changed
from .snapshot import Diverged, tip_or_none

FORMAT = "outpace.workspace.2"
MAX_EXPANDED = 3 * 1024**3
# Bound untrusted downloads by the existing expanded limit plus ZIP headers,
# DEFLATE overhead, and the authentication tag. Do not cap projects at 512 MiB.
MAX_WIRE = MAX_EXPANDED + 32 * 1024**2
RUN = re.compile("[0-9a-f]{32}")
DIGEST = re.compile("[0-9a-f]{64}")
NAME = re.compile("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}")
# Explicit allowlists. Session links, source grants, pinned inputs, hardware preferences,
# pending actions, unsent drafts, tracing and credentials belong to the local user.
SHARED = {
    "project",
    "title",
    "branch",
    "isDraft",
    "revision",
    "messages",
    "options",
    "turn",
    "optionsTurn",
    "applied",
    "viewedRun",
    "brief",
    "questions",
    "questionAnswers",
    "customChats",
    "subsystemIdeas",
    "designLink",
    "variation",
    "versionHistory",
    "assemblyRecord",
    "goalBrief",
    "proposedGoals",
    "chosenConcept",
    "operatingReview",
    "lastReview",
    "flowStudies",
}
PERSONAL = {
    "agentLink",
    "providerLinks",
    "composerText",
    "topicDrafts",
    "pending",
    "conversationMode",
    "parallelDesign",
    "lastTopic",
}
FLOW = set(empty(WorkflowProject(project="example"))) | {"steps", "make_guides", "material_reviews"}
MAX_PROJECTS = 100


def local(relative):
    """Only address ordinary files below the current workspace, including on a retry."""
    root = outputs()
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path or path.is_symlink():
        raise ValueError("Unsafe project storage path")
    return path


def conversation(project, branch):
    return local(Path("desktop/conversations") / project / (branch + ".json"))


def read_chat(project, branch):
    path = conversation(project, branch)
    if not path.exists():
        return None
    data = json.loads(path.read_bytes())
    if (data["project"], data.get("branch", "main")) != (project, branch):
        raise Changed("Project conversation belongs to a different design")
    return data


def chat_document(data):
    doc = {k: v for k, v in data.items() if k in SHARED}
    doc.setdefault("branch", "main")
    doc.setdefault("options", [])
    if not isinstance(doc["messages"], list) or not isinstance(doc["options"], list):
        raise TypeError("Invalid shared conversation")
    for row in doc["messages"]:
        row.pop("peerDelivery", None)
        if row["role"] not in ("user", "assistant", "system", "tool") or not isinstance(
            row["text"], str
        ):
            raise ValueError("Invalid shared message")
        if (sender := row.get("sharedAuthor")) and (
            not re.fullmatch(LOGIN, sender) or row["role"] != "user"
        ):
            raise ValueError("Invalid project contributor")
        if drawing := row.get("sketch"):
            if not re.fullmatch("[a-f0-9]{32}[.][a-f0-9]{64}", drawing):
                raise ValueError("Invalid chat markup")
            # Handles are signed independently by each device.
            row["sketch"] = drawing[:33] + "0" * 64
        if "chatID" in row and not RUN.fullmatch(row["chatID"]):
            raise ValueError("Invalid message ID")
    # Windows used to store the generating turn on each option, while Mac
    # expects a single optionsTurn. Keep local preview capabilities off the wire.
    turns = set()
    for option in doc["options"]:
        if originating := option.pop("turn", None):
            if not RUN.fullmatch(originating):
                raise ValueError("Invalid saved option turn")
            turns.add(originating)
        if option.pop("preview", None):
            option["desktopPreview"] = True
            option.setdefault("issues", [])
            turns.add(option["id"])
    if turns:
        if len(turns) == 1:
            doc["optionsTurn"] = next(iter(turns))
        else:
            doc["optionsTurn"] = sha(
                encode([doc["project"], sorted(turns), [o["id"] for o in doc["options"]]])
            )[:32]
    if data.get("run") and not doc.get("viewedRun"):
        doc["viewedRun"] = data["run"]
    for t in ("turn", "optionsTurn", "viewedRun"):
        if t in doc and not RUN.fullmatch(doc[t]):
            raise ValueError("Invalid shared preview identifier")
    for row in doc["options"]:
        if not RUN.fullmatch(row["id"]) or not DIGEST.fullmatch(row["revision"]):
            raise ValueError("Invalid shared option")
    return doc


def tree(project, branch):
    """Descend only through explicit project links. Never follow a link up to a parent."""
    from .service import hidden

    projects = {project}
    if branch != "main":
        return projects
    children = {}
    for file in conversation_folder().glob("*/main.json"):
        if file.is_symlink() or file.parent.is_symlink():
            continue
        try:
            doc = json.loads(file.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get("designLink"), dict):
            continue
        link = doc["designLink"]
        if link.get("branch") == branch and doc.get("project") == file.parent.name:
            children.setdefault(link["project"], []).append(doc["project"])
    pending = [project]
    while pending:
        for child in children.get(pending.pop(), []):
            if child not in projects and not hidden(child, branch):
                projects.add(child)
                pending.append(child)
    return projects


def linked_sketches(chat):
    return {row["sketch"][:32] for row in (chat or {}).get("messages", []) if row.get("sketch")}


def result_owner(manifest, read):
    # Published CAD stores the owner in signed provenance. Preview runs carry it directly.
    if not isinstance(manifest, dict):
        return None
    owner = manifest.get("project")
    if owner is None and manifest.get("status") == "exploratory":
        digest = manifest.get("sha256", {}).get("provenance.json")
        if digest:
            body = read(digest)
            if sha(body) != digest:
                raise ValueError("Invalid CAD provenance")
            record = json.loads(body)
            if record.get("revision") != manifest.get("revision"):
                raise ValueError("CAD revision differs from its provenance")
            owner = record.get("project")
    return owner if isinstance(owner, str) else None


def inbox(project, branch):
    return local("desktop/panel-activity/" + sha(f"{project}/{branch}".encode()) + ".json")


def receipts(project, branch):
    # Seen flags and unread counts belong to a person. Saved tool results belong to the chat.
    path = inbox(project, branch)
    activity = json.loads(path.read_bytes()) if path.exists() else {}
    reports = {}
    for result in sorted(path.with_suffix(".results").glob("*.json")):
        if DIGEST.fullmatch(result.stem):
            item = json.loads(local(result).read_bytes())
            if item["id"] == "mcp-" + result.stem:
                reports[result.stem] = item
    return {"updates": activity.get("updates") or [], "reports": reports}


def restore_receipts(project, branch, records, undo):
    path = inbox(project, branch)
    updates = records["updates"]
    if updates:
        old = json.loads(path.read_bytes()) if path.exists() else {}
        old["updates"] = updates
        old["seen"] = sorted(set(old.get("seen", [])) | {row["id"] for row in updates})
        old.setdefault("pending", {})
        replace(path, encode(old), undo)
    for name, item in records["reports"].items():
        if not DIGEST.fullmatch(name) or item["id"] != "mcp-" + name:
            raise ValueError("Invalid project result ID")
        file = local(path.with_suffix(".results") / (name + ".json"))
        if file.exists() and json.loads(file.read_bytes()) != item:
            raise Changed("A local result differs from the incoming project.")
        if not file.exists():
            replace(file, encode(item), undo)


def capture(project, branch, include):
    if branch == "main" and boards.available(project):
        return boards.capture(project)
    ids = tree(project, branch)
    if len(ids) > MAX_PROJECTS:
        raise ValueError("Too many linked designs in this project")
    docs = {}
    for key in sorted(ids):
        request = WorkflowProject(project=key, branch=branch)
        with ledger() as db:
            row = tip_or_none(db, key, branch)
            revision = checked(row)["revision"] if row else None
        chat = read_chat(key, branch)
        flow = workflow_read(request)
        if not (chat or revision or flow["version"]):
            raise Changed("Start a project chat before sharing")
        if chat and chat.get("revision") != revision:
            raise Changed("Reopen the latest design before sharing. Its saved revision changed.")
        flow = {k: v for k, v in flow.items() if k in FLOW}
        if not include:
            flow["attachments"] = []
        shared = chat_document(chat) if chat else None
        sketches = {}
        for ident in sorted(linked_sketches(shared)):
            folder = Path("desktop/sketches") / ident
            ink = local(folder / "ink.json")
            view = local(folder / "view.png")
            if not ink.is_file() or not view.is_file():
                raise Changed("A sent drawing is missing from this project")
            data = json.loads(ink.read_bytes())
            if (data.get("project"), data.get("branch", "main")) != (key, branch):
                raise Changed("A drawing belongs to a different project")
            sketches[ident] = [sha(ink.read_bytes()), sha(view.read_bytes())]
        docs[key] = {
            "chat": shared,
            "workflow": flow,
            "revision": revision,
            "runs": {},
            "sketches": sketches,
            "receipts": receipts(key, branch),
        }
    for path in sorted((outputs() / "v2").glob("*/manifest.json")):
        run = path.parent.name
        if not RUN.fullmatch(run) or path.is_symlink() or path.parent.is_symlink():
            continue
        raw = path.read_bytes()
        try:
            manifest = json.loads(raw)
        except ValueError:
            continue
        try:
            owner = result_owner(
                manifest, lambda _, path=path: local(path.parent / "provenance.json").read_bytes()
            )
        except (ValueError, OSError):
            if any(
                d["revision"] and d["revision"] == manifest.get("revision") for d in docs.values()
            ):
                raise
            continue
        doc = docs.get(owner)
        if doc is None or manifest.get("branch", "main") != branch:
            continue
        if manifest.get("expires_at_unix") is not None or "sha256" not in manifest:
            continue
        if manifest["run"] != run:
            raise ValueError("Preview ID changed")
        doc["runs"][run] = sha(raw)
        for option in (doc["chat"] or {}).get("options", []):
            if option["id"] == run and option.get("desktopPreview"):
                option["mass_g"] = manifest["mass_g"]
                option["issues"] = manifest.get("issues", [])

    return {
        "format": FORMAT,
        "project": project,
        "branch": branch,
        "include": include,
        "designs": docs,
    }


def marker(bundle):
    # Opening a tab or switching the displayed version is not a competing design edit.
    docs = {}
    for name, doc in bundle["designs"].items():
        chat = doc["chat"]
        if chat is not None:
            chat = {k: v for k, v in chat.items() if k != "viewedRun"}
            chat["messages"] = [
                {k: v for k, v in m.items() if k != "sharedAuthor"} for m in chat["messages"]
            ]
        docs[name] = {**doc, "chat": chat}
    return sha(encode({**bundle, "designs": docs}))


def design_markers(bundle):
    """Keep the last common fingerprint of each design, including its own chat."""
    return {key: marker({"designs": {key: doc}}) for key, doc in bundle["designs"].items()}


def message_hash(row):
    return sha(encode({k: v for k, v in row.items() if k not in ("sharedAuthor", "peerDelivery")}))


def chat_base(doc):
    chat = doc.get("chat")
    if not chat:
        return None
    fixed = {k: v for k, v in chat.items() if k not in ("messages", "viewedRun", "turn")}
    rows = chat["messages"]
    return {
        "fixed": sha(encode({**doc, "chat": fixed})),
        "legacy": sha(encode([message_hash(m) for m in rows if not m.get("chatID")])),
        "sent": {m["chatID"]: message_hash(m) for m in rows if m.get("chatID")},
    }


def chat_bases(bundle):
    return {k: chat_base(v) for k, v in bundle["designs"].items()}


def without_preview(row):
    return message_hash({k: v for k, v in row.items() if k != "cadRun"})


def combine_rows(left, right, *, prefer_preview=False):
    """Keep existing legacy rows in place and order identified sends identically on each Mac."""
    seen = {}
    for rows in (left, right):
        ids = set()
        for row in rows:
            ident = row.get("chatID")
            if not ident:
                continue
            if ident in ids or (
                ident in seen
                and message_hash(seen[ident]) != message_hash(row)
                and not (prefer_preview and without_preview(seen[ident]) == without_preview(row))
            ):
                raise Changed("Two different messages claim the same ID. Both copies retained.")
            ids.add(ident)
            seen.setdefault(ident, row)
    ordered = iter(sorted(seen.values(), key=lambda m: (m.get("recorded_at") or 0, m["chatID"])))
    return [next(ordered) if m.get("chatID") else m for m in left] + list(ordered)


def completed_preview_link(first, second, row, old):
    """A live message started on the previous option while its replacement was building."""
    previous, run = old.get("cadRun"), row.get("cadRun")
    if not isinstance(previous, str) or not RUN.fullmatch(previous):
        return False
    # Only a current, newly produced preview may supersede the previous option.
    # Require its predecessor to be retained byte for byte by the producing side.
    prior = second.get("runs", {}).get(previous)
    return (
        bool(prior)
        and first["runs"].get(previous) == prior
        and run not in second["runs"]
        and any(o["id"] == previous for o in second["chat"].get("options", []))
        and any(o["id"] == run for o in first["chat"].get("options", []))
        and without_preview(row) == without_preview(old)
    )


def concurrent_chat(base, ours, theirs):
    """Merge only provable additions. Never guess about an edit, removal or competing geometry."""
    if not base:
        return None
    a, b = chat_base(ours), chat_base(theirs)
    if not a or not b or a["legacy"] != base["legacy"] or b["legacy"] != base["legacy"]:
        return None
    if a["fixed"] != b["fixed"] and base["fixed"] not in (a["fixed"], b["fixed"]):
        return None
    local = a["fixed"] != base["fixed"] and a["fixed"] != b["fixed"]
    first, second = (ours, theirs) if local else (theirs, ours)
    primary, peer = (a, b) if local else (b, a)
    if not base["sent"].items() <= peer["sent"].items():
        return None

    # A chat may already have synced before CAD finished. Only the side with
    # the design change may attach a preview to an otherwise identical row.
    # Check the old hash as well, so deletions and edits never look like pins.
    primary_rows = first["chat"]["messages"]
    by_id = {row["chatID"]: row for row in primary_rows if row.get("chatID")}
    peer_rows = {m["chatID"]: m for m in second["chat"]["messages"] if m.get("chatID")}
    for ident, digest in peer["sent"].items():
        if ident not in by_id:
            if ident in base["sent"]:
                return None
            continue
        if primary["sent"][ident] == digest:
            continue
        row = by_id[ident]
        run = row.get("cadRun")
        if (
            a["fixed"] == b["fixed"]
            or not isinstance(run, str)
            or not RUN.fullmatch(run)
            or run not in first.get("runs", {})
            or (
                without_preview(row) != digest
                and (
                    ident in base["sent"]
                    or not completed_preview_link(first, second, row, peer_rows[ident])
                )
            )
        ):
            return None
    try:
        rows = combine_rows(primary_rows, second["chat"]["messages"], prefer_preview=True)
    except Changed:
        return None
    return local, rows


def independent(base, local_bundle, incoming, chat_history=None, merged=None):
    # Never silently discard a deletion, a moved link, or two edits of the same design.
    if not base:
        return None
    ours, theirs = design_markers(local_bundle), design_markers(incoming)
    if not base.keys() <= ours.keys() & theirs.keys():
        return None
    changed = {k for k, v in ours.items() if v != base.get(k)}
    if len(ours.keys() | theirs.keys()) > MAX_PROJECTS:
        return None
    additions = {}
    keep = set(changed)
    for k in changed:
        if theirs.get(k) in (base.get(k), ours[k]):
            continue
        if k not in base or merged is None:
            return None
        baseline = (chat_history or {}).get(k)
        if not baseline:
            # First sync after upgrading a workspace with no message IDs. Require
            # an exact match to the previously signed design before inferring a base.
            for bundle in (local_bundle, incoming):
                original = bundle["designs"][k]
                chat = original.get("chat")
                if chat:
                    legacy = {
                        **original,
                        "chat": {
                            **chat,
                            "messages": [m for m in chat["messages"] if not m.get("chatID")],
                        },
                    }
                    if marker({"designs": {k: legacy}}) == base[k]:
                        baseline = chat_base(legacy)
                        break
        result = concurrent_chat(baseline, local_bundle["designs"][k], incoming["designs"][k])
        if result is None:
            return None
        local, additions[k] = result
        if not local:
            keep.remove(k)
    if merged is not None:
        merged.update(additions)
    return keep


def current(project, branch, include):
    doc = capture(project, branch, include)
    return doc["designs"][project]["revision"], marker(doc)


def attachment(project, row):
    name = row["filename"]
    AttachmentName(project=project, filename=name)
    if (
        not DIGEST.fullmatch(row["id"])
        or not re.fullmatch(r"\.[a-z0-9]{1,15}", row["extension"])
        or Path(name).suffix.lower() != row["extension"]
    ):
        raise ValueError("Invalid shared attachment")
    return local(blob(row))


def validate_manifest(run, manifest, project, branch, read):
    if not RUN.fullmatch(run) or (
        manifest["run"],
        result_owner(manifest, read),
        manifest.get("branch", "main"),
    ) != (run, project, branch):
        raise ValueError("Preview is outside this project")
    if manifest.get("expires_at_unix") is not None:
        raise ValueError("Expired or temporary results cannot be shared")
    for name, digest in manifest["sha256"].items():
        if (
            not NAME.fullmatch(name)
            or name.lower() == "manifest.json"
            or not DIGEST.fullmatch(digest)
        ):
            raise ValueError("Invalid preview file name or digest")


def export(project, branch, include, *, author=None):
    bundle = capture(project, branch, include)
    if author:
        for doc in bundle["designs"].values():
            for row in (doc["chat"] or {}).get("messages", []):
                if row["role"] == "user":
                    row.setdefault("sharedAuthor", author)
    with SpooledTemporaryFile(max_size=packed.MEMORY) as buf:
        _write_pack(bundle, branch, buf)
        return packed.finish(buf), bundle["designs"][project]["revision"], marker(bundle)


def _write_pack(bundle, branch, buf):
    written = set()
    total = 0
    with ZipFile(buf, "w") as z, TemporaryDirectory() as tmp:

        def add(name, body):
            nonlocal total
            if name in written:
                return
            total += len(body)
            if total > MAX_EXPANDED or len(written) >= 50000:
                raise ValueError("Shared project exceeds the expanded project limit")
            z.writestr(ZipInfo(name), body, compress_type=ZIP_DEFLATED, compresslevel=3)
            written.add(name)

        def asset(path, digest):
            if digest in written:
                return
            body = path.read_bytes()
            if sha(body) != digest:
                raise Changed("A project file changed during sharing. Retry when saved.")
            add(digest, body)

        add("project.json", encode(bundle))
        for key, doc in bundle["designs"].items():
            if placement := doc.get("placement"):
                asset(
                    boards.studio_file("imports/" + placement["source"] + ".step"), placement["sha"]
                )
            for ident, (ink, view) in doc["sketches"].items():
                folder = Path("desktop/sketches") / ident
                asset(local(folder / "ink.json"), ink)
                asset(local(folder / "view.png"), view)
            if rev := doc["revision"]:
                path = Path(tmp) / "history"
                write_archive(Read(project=key, branch=branch, revision=rev), path)
                add(key + ".mccad", path.read_bytes())
            for row in doc["workflow"]["attachments"]:
                asset(attachment(key, row), row["id"])
            for run, digest in doc["runs"].items():
                root = Path("v2") / run
                path = local(root / "manifest.json")
                asset(path, digest)
                manifest = json.loads(path.read_bytes())
                validate_manifest(
                    run,
                    manifest,
                    key,
                    branch,
                    lambda _, root=root: local(root / "provenance.json").read_bytes(),
                )
                for name, file_digest in manifest["sha256"].items():
                    asset(local(root / name), file_digest)


def inspect(data, expected_marker):
    with ZipFile(packed.reader(data)) as z:
        if (
            len(z.infolist()) > 50000
            or len(set(z.namelist())) != len(z.namelist())
            or sum(x.file_size for x in z.infolist()) > MAX_EXPANDED
            or z.getinfo("project.json").file_size > 64 * 1024**2
        ):
            raise ValueError("Invalid shared project size or duplicate files")
        bundle = json.loads(z.read("project.json"))
    root = bundle["project"]
    branch = bundle["branch"]
    docs = bundle["designs"]
    if (
        bundle["format"] not in (FORMAT, boards.FORMAT)
        or type(bundle["include"]) is not bool
        or root not in docs
        or len(docs) > MAX_PROJECTS
        or marker(bundle) != expected_marker
    ):
        raise ValueError("Project contents do not match the signed snapshot")
    for key, doc in docs.items():
        WorkflowProject(project=key, branch=branch)
        if bundle["format"] == boards.FORMAT:
            if (
                len(docs) != 1
                or branch != "main"
                or bundle["include"]
                or doc["revision"]
                or doc["runs"]
                or not doc["chat"]
            ):
                raise ValueError("Invalid STEP project scope")
            boards.check(doc["placement"])
        elif "placement" in doc:
            raise ValueError("Unexpected placement in a CAD project")
        flow = doc["workflow"]
        if (
            set(flow) - FLOW
            or (flow["project"], flow["branch"]) != (key, branch)
            or len(flow["attachments"]) > MAX_FILES
            or (not bundle["include"] and flow["attachments"])
        ):
            raise ValueError("Invalid shared workflow")
        chat = doc["chat"]
        if chat is not None and (
            chat_document(chat) != chat
            or (chat["project"], chat["branch"], chat.get("revision"))
            != (key, branch, doc["revision"])
        ):
            raise ValueError("Invalid shared conversation scope")
        seen = set()
        while key != root:
            if key in seen:
                raise ValueError("Invalid nested design")
            seen.add(key)
            link = docs[key]["chat"]["designLink"]
            if link["branch"] != branch or link["project"] not in docs:
                raise ValueError("Unrelated shared project")
            key = link["project"]
    return bundle


def version(bundle):
    return bundle["designs"][bundle["project"]]["revision"]


def stage(data, bundle, temp):
    """Never extract zip paths. Reconstruct only validated, project-owned output files."""
    placements = {}
    rows = {}
    remaining = MAX_EXPANDED
    with ZipFile(packed.reader(data)) as z:

        def content(digest):
            if not DIGEST.fullmatch(digest):
                raise ValueError("Invalid project file digest")
            body = z.read(digest)
            if sha(body) != digest:
                raise ValueError("Damaged project file")
            return body

        def install(dest, source):
            if dest in placements:
                if placements[dest].read_bytes() != source.read_bytes():
                    raise Changed("File collision in shared project")
                return
            if dest.exists():
                if dest.is_dir() or dest.read_bytes() != source.read_bytes():
                    raise Changed("A different local copy of this file already exists")
                return
            placements[dest] = source

        for project, doc in bundle["designs"].items():
            branch = bundle["branch"]
            if set(doc["sketches"]) != linked_sketches(doc["chat"]):
                raise ValueError("Unexpected project markup")
            for ident, (ink, view) in doc["sketches"].items():
                if not RUN.fullmatch(ident):
                    raise ValueError("Invalid markup ID")
                body = content(ink)
                item = json.loads(body)
                if (item["project"], item.get("branch", "main")) != (project, branch):
                    raise ValueError("Markup belongs to a different project")
                folder = Path("desktop/sketches") / ident
                for name, raw in [("ink.json", body), ("view.png", content(view))]:
                    src = temp / (ident + name)
                    src.write_bytes(raw)
                    install(local(folder / name), src)
            if rev := doc["revision"]:
                with ZipFile(io.BytesIO(z.read(project + ".mccad"))) as archive:
                    index, key, history, mapping = read_archive(archive, None)
                if key != project or index.head != rev or mapping[index.head] != rev:
                    raise ValueError("Cannot reproduce the shared project revision")
                rows[project] = history
            for row in doc["workflow"]["attachments"]:
                target = attachment(project, row)
                body = content(row["id"])
                if not 0 < len(body) <= MAX_ATTACHMENT or row["bytes"] != len(body):
                    raise ValueError("Invalid attachment length")
                source = temp / row["id"]
                source.write_bytes(body)
                install(target, source)
            for run, digest in doc["runs"].items():
                raw = content(digest)
                manifest = json.loads(raw)
                validate_manifest(run, manifest, project, branch, content)
                target = local("v2/" + run)
                if target.is_dir():
                    if local(target / "manifest.json").read_bytes() != raw:
                        raise Changed("Preview collision. Local results were kept.")
                    for name, asset in manifest["sha256"].items():
                        if sha(local(target / name).read_bytes()) != asset:
                            raise Changed(
                                "A local preview file is damaged. Local results were kept."
                            )
                    continue
                folder = temp / run
                folder.mkdir(mode=0o700)
                (folder / "manifest.json").write_bytes(raw)
                for name, asset in manifest["sha256"].items():
                    remaining -= z.getinfo(asset).file_size
                    if remaining < 0:
                        raise ValueError("Expanded previews exceed the workspace limit")
                    with (folder / name).open("xb") as file:
                        file.write(content(asset))
                install(target, folder)
            chat = doc["chat"] or {}
            if chat.get("options") and not chat.get("applied"):
                for opt in chat["options"]:
                    if opt["id"] not in doc["runs"]:
                        raise ValueError("The shared project is missing a pending CAD preview")
                    manifest = json.loads(content(doc["runs"][opt["id"]]))
                    if manifest.get("revision") != opt["revision"]:
                        raise ValueError("Preview revision does not match the conversation")
    return placements, rows


def restore_options(doc, project, branch, temp, placements):
    """Rebind only this project's exact preview. The receiving Mac supplies its own handles."""
    from ..chat_tools import Context, turn_path
    from ..design_review import local_handle

    chat = doc["chat"]
    if not chat or chat.get("applied") or not chat["options"]:
        return
    turn = chat.get("optionsTurn") or chat.get("turn")
    if not turn:
        raise ValueError("Missing CAD turn for this preview")
    folder = local(turn_path(turn))
    if folder.exists():
        context = json.loads(local(folder / "context.json").read_bytes())
        if (context["project"], context.get("branch", "main")) != (project, branch):
            raise Changed("An unrelated local CAD turn uses this identifier")
        for opt in chat["options"]:
            saved = json.loads(local(folder / ("option-" + opt["id"] + ".json")).read_bytes())
            if saved["revision"] != opt["revision"]:
                raise Changed("A saved option has a different revision")
        return
    target = temp / ("turn-" + turn)
    target.mkdir(mode=0o700)
    context = Context(
        project=project, branch=branch, base=doc["revision"], design_goals=chat.get("goalBrief")
    )
    (target / "context.json").write_text(context.model_dump_json())
    for opt in chat["options"]:
        run = opt["id"]
        manifest = json.loads(local("v2/" + run + "/manifest.json").read_bytes())
        receipt = {**opt, "handle": local_handle(run)}
        (target / ("option-" + run + ".json")).write_bytes(encode(receipt))
        if manifest.get("review_mode") != "geometry":
            # desktop_chat.apply still checks the stored brief version, decision and exact evidence.
            (target / "brief-scope.json").write_bytes(encode({"shared": True}))
    placements[folder] = target


def restore_chat(doc, key, branch, stamp, prior, *, reader=None):
    chat = doc["chat"]
    if chat is None:
        return None
    result = {**chat, "branch": branch, "sharedGeneration": stamp}
    if reader:
        for message in result["messages"]:
            if message.get("sharedAuthor") == reader:
                message.pop("sharedAuthor")
    if prior:
        result.update({k: v for k, v in prior.items() if k in PERSONAL})
    return result


def replace(path, data, undo):
    previous = path.read_bytes() if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    def write(body):
        if body is None:
            path.unlink(missing_ok=True)
        else:
            from tempfile import NamedTemporaryFile

            with NamedTemporaryFile(dir=path.parent, delete=False) as f:
                f.write(body)
            Path(f.name).replace(path)

    write(data)
    undo.callback(write, previous)


def keep_copy(data, bundle, stamp, prefix):
    """Preserve the complete conflicting bundle plus a distinct, non-applicable discussion."""
    branch = prefix + "-" + stamp[:16]
    project = bundle["project"]
    folder = local("sharing/saved")
    file = folder / (stamp + ".outpace")
    with ExitStack() as undo:
        replace(file, data, undo)
        for key, doc in bundle["designs"].items():
            path = conversation(key, branch)
            if path.exists():
                if read_chat(key, branch).get("sharedGeneration") != stamp:
                    raise Changed("Review branch already contains local work")
                continue
            chat = restore_chat(doc, key, branch, stamp, None) or {
                "project": key,
                "branch": branch,
                "messages": [],
                "sharedGeneration": stamp,
            }
            chat.update(title="Review · " + (chat.get("title") or key), options=[])
            # A review copy has no authority to apply another branch's pending option.
            for field in ("revision", "applied", "turn", "optionsTurn", "designLink", "viewedRun"):
                chat.pop(field, None)
            replace(path, encode(chat), undo)
        undo.pop_all()
    return project, branch, version(bundle), stamp, bundle["include"]


def preserve(project, branch, revision, expected, include):
    data, rev, stamp = export(project, branch, include)
    if rev != revision or stamp != expected:
        raise Changed("Local project changed before resolution")
    keep_copy(data, inspect(data, stamp), stamp, "outgoing")


def apply(
    data,
    destination,
    expected,
    *,
    fork=None,
    expected_marker=None,
    allow_divergence=False,
    preserve_local=frozenset(),
    merged_messages=None,
    reader=None,
):
    import fcntl

    from ..sketch_chat import _handle
    from .service import bindings, hidden

    bundle = inspect(data, expected_marker)
    root, branch, include = bundle["project"], bundle["branch"], bundle["include"]
    scope = (root, branch, include)
    if destination and scope != destination:
        raise ValueError("The incoming project has a different scope")
    if not destination and any(
        b.get("project") == root and b.get("branch") == branch for b in bindings()
    ):
        raise Changed("This design is already linked")
    if any(hidden(key, branch) for key in bundle["designs"]):
        raise Changed("Restore the local project from Trash before syncing")
    if bundle["format"] == boards.FORMAT:
        if fork:
            return keep_copy(data, bundle, expected_marker, "incoming")
        if preserve_local or merged_messages:
            raise Changed("Review simultaneous STEP edits on both devices")
        boards.apply(data, bundle, expected_marker, expected, destination, reader)
        return root, branch, None, expected_marker, include
    with TemporaryDirectory(dir=outputs()) as tmp, ExitStack() as undo:
        temp = Path(tmp)
        placements, rows = stage(data, bundle, temp)
        if fork:
            return keep_copy(data, bundle, expected_marker, "incoming")
        desktop = local("desktop")
        desktop.mkdir(exist_ok=True, mode=0o700)
        guard = undo.enter_context(local(desktop / ".conversation.lock").open("ab"))
        fcntl.flock(guard, fcntl.LOCK_EX)
        prior = {}
        for key in bundle["designs"]:
            prior[key] = read_chat(key, branch)
            workflow_read(WorkflowProject(project=key, branch=branch))
        existing = tree(root, branch)
        if destination or prior[root]:
            old = capture(*scope)
            stamp = marker(old)
            if stamp == expected_marker:
                return root, branch, version(bundle), stamp, include
            if stamp != expected:
                raise Changed("Local project changed. Sync again to review both versions.")
            if existing - set(bundle["designs"]) - preserve_local:
                raise Changed(
                    "A linked design is missing from the incoming copy. Keep both projects."
                )
        active = local("desktop/chat-history.json")
        active_doc = json.loads(active.read_bytes()) if active.is_file() else {}

        def put_assets():
            for target, src in placements.items():
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if target.exists():
                    raise Changed("A project file changed during transfer")
                src.rename(target)
                if target.is_dir():
                    undo.callback(shutil.rmtree, target)
                else:
                    undo.callback(target.unlink)
            placements.clear()

        put_assets()
        for key, doc in bundle["designs"].items():
            if key not in preserve_local:
                restore_options(doc, key, branch, temp, placements)
        put_assets()
        # Local signing can initialize the ledger. Finish it before taking the write lock.
        drawings = {
            ident: _handle(local("desktop/sketches/" + ident))
            for doc in bundle["designs"].values()
            for ident in doc["sketches"]
        }
        with ledger() as db:
            db.execute("ATTACH DATABASE ? AS flow", (str(outputs() / "workflows.sqlite"),))
            db.execute("BEGIN IMMEDIATE")
            for key, doc in bundle["designs"].items():
                if key in preserve_local:
                    if key in (merged_messages or {}):
                        # Keep the local CAD, handles and private fields intact.
                        chat = dict(prior[key])
                        chat["messages"] = combine_rows(chat["messages"], merged_messages[key])
                        chat["sharedGeneration"] = expected_marker
                        raw = encode(chat)
                        replace(conversation(key, branch), raw, undo)
                        if (
                            active_doc.get("project") == key
                            and active_doc.get("branch", "main") == branch
                        ):
                            replace(active, raw, undo)
                    continue
                request = WorkflowProject(project=key, branch=branch)
                row = tip_or_none(db, key, branch)
                rev = checked(row)["revision"] if row else None
                current_state = db.execute(
                    "SELECT body FROM flow.workflow WHERE project=? AND branch=?", (key, branch)
                ).fetchone()
                state = json.loads(current_state[0]) if current_state else empty(request)
                if not destination or key not in existing:
                    if rev or prior[key] or state["version"]:
                        raise Changed(
                            "A local design already uses this project name. Keep both projects."
                        )
                else:
                    was = old["designs"][key]
                    if rev != was["revision"] or state["version"] != was["workflow"]["version"]:
                        raise Changed("The local design changed during sync")
                if rev and not doc["revision"]:
                    raise Changed("A preview cannot remove accepted CAD")
                if rev and not allow_divergence and rev not in {r["revision"] for r in rows[key]}:
                    raise Diverged("The project histories diverged")
                if key in rows:
                    main = tip_or_none(db, key, "main")
                    if branch != "main":
                        if main is None:
                            raise Changed("Sync the main design before receiving this branch")
                        set_head(db, key, "main", checked(main)["revision"])
                    for item in rows[key]:
                        record = item.copy()
                        digest = record.pop("revision")
                        if (
                            write_record(db, record, "share." + digest, digest)["revision"]
                            != digest
                        ):
                            raise ValueError("Imported revision failed verification")
                    set_head(db, key, branch, doc["revision"])
                flow = doc["workflow"]
                if not include:
                    flow = {**flow, "attachments": state["attachments"]}
                db.execute(
                    "INSERT OR REPLACE INTO flow.workflow VALUES (?,?,?)",
                    (key, branch, encode(flow).decode()),
                )
                restore_receipts(key, branch, doc["receipts"], undo)
                if key in (merged_messages or {}):
                    doc["chat"]["messages"] = merged_messages[key]
                chat = restore_chat(doc, key, branch, expected_marker, prior[key], reader=reader)
                if chat:
                    for message in chat["messages"]:
                        if sketch := message.get("sketch"):
                            message["sketch"] = drawings[sketch[:32]]
                    raw = encode(chat)
                    replace(conversation(key, branch), raw, undo)
                    if (
                        active_doc.get("project") == key
                        and active_doc.get("branch", "main") == branch
                    ):
                        replace(active, raw, undo)
                    if "brief" in chat:
                        replace(
                            local(f"desktop/briefs/{key}/{branch}.md"), chat["brief"].encode(), undo
                        )
            replace(
                local("desktop/shared-arrival"),
                encode({"project": root, "branch": branch, "generation": expected_marker}),
                undo,
            )
        # Unlock only after all filesystem and database updates are committed.
        undo.pop_all()
        guard.close()
    return root, branch, version(bundle), expected_marker, include
