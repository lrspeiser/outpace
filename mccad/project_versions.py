"""Project variations are linked designs with a pinned starting point and their own chat.

A draft never gains approval by being copied, merged or restored. Native revisions use
the same ancestry, interference checks and signed command replay as revision_merge_preview.
"""

import fcntl
import json
import os
import shutil
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4
from zipfile import ZipFile

from pydantic import Field, TypeAdapter

from .api import outputs
from .brief_checks import Scope
from .change import Accept, accept, preview, preview_merge
from .chat_iterations import Token, draft_from_manifest
from .design_review import local_handle
from .packages import verified_manifest
from .project_archive import CloneProject, project_clone, read_archive, write_archive
from .project_history import RevisionList, history
from .revision_merge import FieldMerge
from .revisions import (
    Conflict,
    Merge,
    Project,
    Read,
    Restore,
    Sha,
    Write,
    checked,
    ledger,
    load,
    set_head,
    write_record,
)
from .sharing import collaboration as work
from .sharing.service import hidden
from .sharing.snapshot import tip_or_none
from .study import digest
from .validation import Strict


class VersionRequest(Strict):
    project: Project
    action: Literal["list", "create", "save", "request_review", "compare", "review", "apply"] = (
        "list"
    )
    name: str = Field(default="", max_length=90)
    note: str = Field(default="", max_length=2000)
    source: Project | None = None
    run: Token | None = None
    restore: Sha | Token | None = None
    resolutions: dict[str, Literal["target", "source", "base"]] = Field(
        default_factory=dict, max_length=128
    )
    comparison: Sha | None = None
    incoming_run: Token | None = None
    ticket: Token | None = None
    confirm: bool = False


def tip(key):
    with ledger() as db:
        row = tip_or_none(db, key, "main")
        return checked(row)["revision"] if row else None


def document(key):
    TypeAdapter(Project).validate_python(key)
    if hidden(key, "main"):
        raise ValueError("Restore this project from Trash first.")
    doc = work.read_chat(key, "main")
    rev = tip(key)
    if doc is None:
        doc = {"project": key, "branch": "main", "messages": [], "options": []}
        if rev:
            doc["revision"] = rev
    if doc.get("revision") != rev:
        raise Conflict("Reopen this project at its latest saved revision first.")
    return doc


def pin(d, run=None):
    if not d.get("applied") and d.get("options"):
        options = {o["id"] for o in d["options"]}
        if run and run not in options:
            raise ValueError("Select a current CAD option.")
        if run or len(options) == 1:
            return run or next(iter(options))
        raise ValueError("Choose which CAD option to branch or compare first.")
    if run:
        raise ValueError("This preview is no longer current.")
    return d.get("revision") or ""


def content(key, ref):
    if not ref:
        return {}
    if len(ref) == 64:
        record = load(Read(project=key, revision=ref))
    else:
        TypeAdapter(Token).validate_python(ref)
        root, manifest, *_ = verified_manifest(local_handle(ref))
        if (
            manifest.get("project"),
            manifest.get("branch", "main"),
            manifest["run"],
            manifest["status"],
        ) != (key, "main", ref, "preview"):
            raise ValueError("This preview belongs to another design.")
        record = draft_from_manifest(root, manifest)
    return {k: record[k] for k in ("source", "metadata") if record.get(k) is not None}


def stamp(doc):
    # Ignore local navigation, provider sessions and unsent drafts.
    fields = work.chat_document(json.loads(json.dumps(doc)))
    fields.pop("viewedRun", None)
    for row in fields["messages"]:
        row.pop("sharedAuthor", None)
    return digest(fields)


def message(doc, text, run=None):
    row = {
        "chatID": uuid4().hex,
        "role": "assistant",
        "text": text,
        "topic": "design",
        "recorded_at": time.time(),
    }
    if run:
        row["cadRun"] = run
    doc["messages"].append(row)


def record(doc, title, before, after, **details):
    doc.setdefault("versionHistory", []).append(
        dict(title=title, before=before, after=after, **details)
    )


def attach(doc, result, label):
    # Deliberately non-applicable. A fresh checked final proposal is needed for approval.
    if (
        result.get("base") != doc.get("revision")
        or result.get("project") != doc["project"]
        or result.get("branch", "main") != "main"
        or result.get("status") != "preview"
    ):
        raise Conflict("Choose a preview on the current version of this project.")
    run = result["run"]
    option = {
        "id": run,
        "revision": result["revision"],
        "label": label,
        "ready": False,
        "mass_g": result.get("mass_g", 0) or 0,
        "issues": [{"code": i["code"]} for i in result.get("issues", [])],
    }
    if result.get("brief_checks"):
        option["brief_checks"] = result["brief_checks"]
    for field in ("applied", "selection", "topology", "pinnedSketches"):
        doc.pop(field, None)
    turn = uuid4().hex
    doc.update(options=[option], optionsTurn=turn, turn=turn, viewedRun=run)


def persist(doc, expected, *, commit=None, other=None):
    key = doc["project"]
    desktop = work.local("desktop")
    desktop.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=outputs()) as tmp, ExitStack() as undo:
        lock = undo.enter_context(work.local(desktop / ".conversation.lock").open("ab"))
        fcntl.flock(lock, fcntl.LOCK_EX)
        for ident, check in [(key, expected)] + ([other] if other else []):
            current = document(ident)
            if stamp(current) != check:
                raise Conflict("Work changed during review. Compare again before applying.")
            if ident == key:
                # Navigation and unsent text on this Mac can change during a long CAD check.
                # Keep the live values rather than replaying the pre-check snapshot.
                for field in work.PERSONAL:
                    if field in current:
                        doc[field] = current[field]
                    else:
                        doc.pop(field, None)
        placements = {}
        work.restore_options(
            {"chat": doc, "revision": doc.get("revision")}, key, "main", Path(tmp), placements
        )
        for path, tmp_path in placements.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                raise Conflict("This preview already belongs to a different turn.")
            tmp_path.rename(path)
            undo.callback(shutil.rmtree, path)
        doc["sharedGeneration"] = uuid4().hex
        raw = work.encode(doc)
        work.replace(work.conversation(key, "main"), raw, undo)
        active = work.local("desktop/chat-history.json")
        if active.exists():
            saved = json.loads(active.read_bytes())
            if (saved.get("project"), saved.get("branch", "main")) == (key, "main"):
                work.replace(active, raw, undo)
        work.replace(
            work.local("desktop/shared-arrival"),
            work.encode({"project": key, "branch": "main", "generation": doc["sharedGeneration"]}),
            undo,
        )
        if commit:
            # Re-check both heads, the approval signature and CAD checks while the chat is locked.
            accept(commit)
        undo.pop_all()


def child_of(doc, parent):
    link = doc.get("designLink") or {}
    return (
        bool(doc.get("variation"))
        and link.get("project") == parent
        and link.get("branch") == "main"
    )


def describe(d):
    try:
        ref = pin(d)
    except ValueError:
        ref = None
    return {
        "project": d["project"],
        "name": d.get("title") or d["project"],
        "ref": ref,
        "messages": len(d["messages"]),
        "mode": (
            "choose"
            if ref is None
            else "revision"
            if len(ref) == 64
            else "draft"
            if ref
            else "chat"
        ),
    }


def switch_effect(left, right):
    """Describe what actually changes on switch, independently of a past merge or a goal."""
    if left is None or right is None:
        return "Multiple previews. Choose a specific option to compare CAD."
    if not right:
        return "Opens the discussion. No CAD is saved here yet."
    if not left:
        return "Opens the saved design and its discussion."
    changes = delta(left.get("source"), right.get("source"), limit=4)
    if not changes:
        return (
            "Same CAD source. Different design details."
            if left != right
            else "Same CAD and design details. Separate conversation."
        )
    steps = []
    for item in changes[:3]:
        path = item["path"].split("/")
        if (
            len(path) > 3
            and path[-2] in ("origin", "size", "point_mm")
            and path[-1] in ("0", "1", "2")
        ):
            label = (
                path[-3].replace("_", " ")
                + " "
                + ("size " if path[-2] == "size" else "")
                + "XYZ"[int(path[-1])]
            )
            try:
                difference = float(item["after"]) - float(item["before"])
            except ValueError:
                steps.append(label + " changes")
            else:
                name = path[-3].replace("_", " ")
                if path[-2] == "origin":
                    direction = (
                        ("toward −X", "toward +X"),
                        ("toward −Y", "toward +Y"),
                        ("down", "up"),
                    )[int(path[-1])][difference > 0]
                    steps.append(f"{name} moves {direction} {abs(difference):.4g} mm")
                else:
                    steps.append(f"{label} {item['before']} → {item['after']} mm")
        elif len(path) > 1:
            label = " ".join(path[-2:]).strip().replace("_", " ")
            if max(len(item["before"]), len(item["after"])) < 24:
                steps.append(f"{label} {item['before']} → {item['after']}")
            else:
                steps.append(label + " changes")
    return " · ".join(steps) + (" · more changes" if len(changes) > 3 else "")


def family(doc):
    """Only follow explicit variation links. Never expose unrelated projects or private drafts."""
    root = doc
    seen = set()
    while root.get("variation") and len(seen) < work.MAX_PROJECTS:
        seen.add(root["project"])
        parent = (root.get("designLink") or {}).get("project")
        if not parent or parent in seen or hidden(parent, "main"):
            break
        other = work.read_chat(TypeAdapter(Project).validate_python(parent), "main")
        if not other or not child_of(root, parent):
            break
        root = other
    children = {}
    for ident in sorted(work.tree(root["project"], "main") - {root["project"]}):
        d = work.read_chat(ident, "main")
        if d and d.get("variation") and d.get("designLink"):
            children.setdefault(d["designLink"]["project"], []).append(d)
    active = describe(doc)

    def load_model(item):
        try:
            if item["ref"] is not None:
                return content(item["project"], item["ref"])
        except (OSError, KeyError, ValueError):
            pass
        return None

    current = load_model(active) if children else None
    result = []
    queue = [(root, 0, None)]
    seen.clear()
    while queue and len(result) < work.MAX_PROJECTS:
        d, depth, parent = queue.pop(0)
        ident = d["project"]
        if ident in seen:
            continue
        seen.add(ident)
        queue[0:0] = [(child, depth + 1, d) for child in children.get(ident, [])]
        item = describe(d)
        here = ident == doc["project"]
        effect = "" if here else switch_effect(current, load_model(item))
        var = d.get("variation") or {}
        purpose = var.get("purpose") or var.get("note", "")
        state = "Main" if not depth else "Variation"
        if parent:
            last = next(
                (r for r in reversed(parent.get("versionHistory", [])) if r.get("source") == ident),
                {},
            )
            if last and last.get("sourceRef") == item["ref"]:
                state = (
                    "Merged"
                    if describe(parent)["ref"] == last.get("after")
                    else "Previously merged · original changed since"
                )
            elif "requested" in var and var["requested"] == item["ref"]:
                state = "Review requested"
            else:
                state = "In progress"
        elif d.get("versionHistory"):
            last = d["versionHistory"][-1]
            state += " · " + ("Earlier CAD restored" if last.get("restoredFrom") else last["title"])
        if item["mode"] == "draft":
            state += " · working preview"
        result.append(
            dict(
                **item,
                depth=depth,
                current=here,
                displayState=state,
                purpose=purpose[:300],
                effect=effect,
            )
        )
    return result


def versions(doc):
    key = doc["project"]
    entries = []
    for ident in sorted(work.tree(key, "main") - {key}):
        d = work.read_chat(ident, "main")
        if d and child_of(d, key):
            info = describe(d)
            last = next(
                (r for r in reversed(doc.get("versionHistory", [])) if r.get("source") == ident), {}
            )
            variation = d["variation"]
            state = (
                "Merged"
                if last
                and (
                    last.get("sourceStamp") == stamp(d)
                    or (info["ref"] and last.get("sourceRef") == info["ref"])
                )
                else "Review requested"
                if variation.get("requested") == info["ref"]
                else "In progress"
            )
            entries.append({**info, "state": state, "base": variation["base"]})
    steps = list(reversed(doc.get("versionHistory", [])))
    saved = []
    if doc.get("revision"):
        req = RevisionList(project=key, limit=100)
        while True:
            page = history(req)
            saved.extend(page["history"])
            if not page["next_before"]:
                break
            req = RevisionList(
                project=key, limit=100, revision=page["revision"], before=page["next_before"]
            )
    return {
        **describe(doc),
        "variations": entries,
        "family": family(doc),
        "history": steps,
        "revisions": saved,
        "parent": (doc.get("designLink") or {}).get("project") if doc.get("variation") else None,
        "options": [{"id": o["id"], "label": o["label"]} for o in doc["options"]],
    }


def draft(key, base, values, label):
    return preview(
        Write(project=key, base=base, key=uuid4().hex, **values),
        brief=(Scope(), None),
        chat_review=True,
        label=label,
        draft_only=True,
    )


def create(doc, req):
    if not req.name.strip():
        raise ValueError("Name the idea you want to try.")
    if any(
        row["name"].casefold() == req.name.strip().casefold() for row in versions(doc)["variations"]
    ):
        raise ValueError("Give this variation a different name so reviewers can tell them apart.")
    ref = pin(doc, req.run)
    key = doc["project"]
    child = "variation-" + uuid4().hex[:20]
    original = stamp(doc)
    if len(ref) == 64:
        project_clone(CloneProject(project=key, revision=ref, target=child))
    new = document(child)
    initial = stamp(new)
    new.update(
        title=req.name.strip(),
        designLink={
            "kind": "prototype",
            "project": key,
            "branch": "main",
            "parentTitle": doc.get("title") or key,
            "purpose": req.note.strip()
            or "Try " + req.name.strip() + " independently, then compare with the original.",
        },
        variation={"base": ref, "purpose": req.note.strip()},
    )
    for field in ("brief", "goalBrief"):
        if field in doc:
            new[field] = doc[field]
    # Start an independent transcript. The parent remains readable via its project link.
    if len(ref) == 64:
        from .packages import materialize
        from .revisions import Materialize

        new["viewedRun"] = materialize(Materialize(project=child, revision=new["revision"]))["run"]
    if len(ref) == 32:
        copy = draft(child, None, content(key, ref), "Starting design")
        attach(new, copy, "Starting design")
        new["designLink"]["run"] = ref
    message(
        new,
        "Variation of "
        + (doc.get("title") or key)
        + ". Changes stay here until you review and merge them."
        + (" " + req.note if req.note else ""),
        new.get("viewedRun"),
    )
    record(new, "Starting point", "", pin(new))
    persist(new, initial, other=(key, original))
    return {**describe(new), "parent": key, "base": ref}


def delta(before, after, path="", limit=120):
    if before == after or limit <= 0:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        changes = []
        for k in sorted(before.keys() | after.keys()):
            changes.extend(delta(before.get(k), after.get(k), path + "/" + k, limit - len(changes)))
            if len(changes) >= limit:
                break
        return changes
    if (
        isinstance(before, list)
        and isinstance(after, list)
        and len(before) == len(after)
        and len(after) <= 4
    ):
        return [
            r
            for i, (a, b) in enumerate(zip(before, after, strict=True))
            for r in delta(a, b, path + "/" + str(i))
        ][:limit]

    def display(value):
        return "absent" if value is None else str(value)[:140]

    return [{"path": path, "before": display(before), "after": display(after)}]


def remap(key, source, ref):
    """Import the source's immutable ancestry under the parent's native project ID."""
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "branch.mccad"
        write_archive(Read(project=source, revision=ref), path)
        with ZipFile(path) as package:
            _, _, rows, mapping = read_archive(package, key)
    target = mapping[ref]
    branch = "review-" + target[:32]
    with ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        old = tip_or_none(db, key, branch)
        if old and checked(old)["revision"] != target:
            raise Conflict("The review branch has changed.")
        for row in rows:
            sha = row.pop("revision")
            if write_record(db, row, "review." + sha, sha)["revision"] != sha:
                raise Conflict("The source could not be rebuilt.")
        set_head(db, key, branch, target)
    return branch, target


def merge_values(base, ours, theirs, choices):
    # Match native machining conflict semantics for unapproved previews too.
    tools = {
        f["tool"]
        for obj in (base, ours, theirs)
        for f in obj.get("source", {}).get("graph", {}).get("features", {}).values()
        if f.get("op") == "cut"
    }
    merge = FieldMerge(choices, tools)
    if not base and ours and theirs and ours != theirs:
        values = merge.choose(("design",), base, ours, theirs)
    else:
        values = merge.merge((), base, ours, theirs)
    if choices.keys() - merge.used:
        raise Conflict("These choices are out of date. Compare the designs again.")
    return values, merge.conflicts


def affected(model, path):
    """Resolve a source edit to the displayed occurrences, including nested frames."""
    graph = model.get("source", {}).get("graph", {})
    tokens = path.split("/")
    if len(tokens) < 5 or tokens[1:3] != ["source", "graph"]:
        return set()
    kind, ident = tokens[3:5]
    items = graph.get("occurrences", {})
    if kind == "occurrences":
        return {ident} if ident in items else set()
    if kind == "frames":
        frames = {ident}
        while True:
            more = {
                name for name, f in graph.get("frames", {}).items() if f.get("parent") in frames
            }
            if more <= frames:
                break
            frames.update(more)
        return {name for name, o in items.items() if o.get("frame") in frames}
    if kind == "features":
        features = {ident}
        while True:
            more = {
                name
                for name, f in graph.get("features", {}).items()
                if any(isinstance(v, str) and v in features for v in f.values())
            }
            if more <= features:
                break
            features.update(more)
        parts = {name for name, p in graph.get("parts", {}).items() if p.get("body") in features}
    elif kind == "parts":
        parts = {ident}
    else:
        return set()
    return {name for name, o in items.items() if o.get("part") in parts}


def compare(req, doc):
    key = req.project
    ref = pin(doc, req.run)
    current = content(key, ref)
    other = None
    version = stamp(doc)
    native = None
    choices = req.resolutions
    conflicts = []
    if req.restore:
        selected = req.restore
        allowed = {
            r[k] for r in doc.get("versionHistory", []) for k in ("before", "after") if r.get(k)
        }
        if len(selected) == 64:
            allowed.update(row["revision"] for row in versions(doc)["revisions"])
        if selected not in allowed or selected == ref:
            raise ValueError("Choose another version in this project's history.")
        title = "Restore earlier CAD"
        incoming = content(key, selected)
        values = incoming
        base = current
        if len(selected) == 64 and doc.get("revision"):
            native = Restore(project=key, base=doc["revision"], revision=selected, key=uuid4().hex)
    else:
        if not req.source or req.source == key:
            raise ValueError("Choose a variation to compare.")
        child = document(req.source)
        if not child_of(child, key):
            raise ValueError("Choose a variation of this project.")
        selected = pin(child, req.incoming_run)
        other = (req.source, stamp(child))
        title = "Merge " + child["title"]
        last = next(
            (r for r in reversed(doc.get("versionHistory", [])) if r.get("source") == req.source),
            {},
        )
        if (
            req.action == "review"
            and last.get("sourceStamp") == other[1]
            and last.get("after") == ref
        ):
            raise Conflict("This variation is already merged.")
        incoming = content(req.source, selected)
        base = (
            content(req.source, last["sourceRef"])
            if last and last.get("after") == ref
            else content(key, child["variation"]["base"])
        )
        values, conflicts = merge_values(base, current, incoming, choices)
        if (
            len(ref) == len(selected) == len(child["variation"]["base"]) == 64
            and incoming != base
            and req.action == "review"
        ):
            branch, source_head = remap(key, req.source, selected)
            native = Merge(
                project=key,
                key=uuid4().hex,
                base=ref,
                source_branch=branch,
                source_head=source_head,
                resolutions=choices,
            )
    comparison = digest([version, other, ref, selected])
    if req.comparison and req.comparison != comparison:
        raise Conflict("The versions changed. Compare again before choosing which edit to keep.")
    report = {
        "comparison": comparison,
        "alreadyMerged": bool(other and last.get("sourceStamp") == other[1]),
        "project": key,
        "title": title,
        "current": ref,
        "incoming": selected,
        "changes": delta(current, incoming),
        "originalChanges": delta(base, current),
        "variationChanges": delta(base, incoming),
        "conflicts": conflicts,
        "mode": "revision" if native else "draft" if values else "chat",
    }
    for change in report["changes"]:
        path = change["path"]
        change["parts"] = sorted(affected(current, path) | affected(incoming, path))[:128]
    if other:
        report.update(
            source=other[0],
            messages=len(child["messages"]),
            note=child["variation"].get("note", ""),
        )
    if req.action == "compare" or conflicts:
        return report
    result = None
    if native:
        result = preview_merge(native) if isinstance(native, Merge) else preview(native)
        if result.get("status") == "conflict":
            if not result.get("conflicts"):
                raise Conflict(result["code"])
            return report | {"conflicts": result["conflicts"]}
    elif values and (incoming != base or req.restore) and values != current:
        result = draft(key, doc.get("revision"), values, title[:80])
    else:
        report["mode"] = "chat"
    if result:
        report.update(
            run=result["run"],
            revision=result["revision"],
            issues=result["issues"][:30],
            checks=result.get("brief_checks", {}).get("status", "geometry only"),
            solids=result.get("solids"),
            interferences=result["interference_count"],
        )
        if (
            result["issues"]
            or result.get("rejected")
            or (native and not result["can_commit"])
            or not {"assembly.glb", "assembly.step"} <= result["sha256"].keys()
        ):
            return report | {"blocked": True}
    if version != stamp(document(key)) or (other and other[1] != stamp(document(other[0]))):
        raise Conflict("One version changed during the check. Compare again.")
    ticket = uuid4().hex
    path = work.local("desktop/version-reviews/" + ticket + ".json")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(
        work.encode(
            {
                "report": report,
                "expected": version,
                "other": other,
                "choices": choices,
                "restore": req.restore,
                "created": time.time(),
            }
        )
    )
    return report | {"ticket": ticket}


def apply_review(req, doc):
    if not req.ticket or not req.confirm:
        raise ValueError("Review the exact result, then confirm the merge or restore.")
    path = work.local("desktop/version-reviews/" + req.ticket + ".json")
    data = json.loads(path.read_bytes())
    report = data["report"]
    if (
        report["project"] != req.project
        or stamp(doc) != data["expected"]
        or time.time() - data["created"] > 3600
    ):
        raise Conflict("Review expired or the project changed. Compare again.")
    run = report.get("run")
    commit = None
    detail = {}
    if run:
        handle = local_handle(run)
        _, result, *_ = verified_manifest(handle)
        if result["revision"] != report["revision"] or result["run"] != run:
            raise Conflict("The checked CAD changed. Compare again.")
        if report["mode"] == "revision":
            commit = Accept(project=req.project, preview=handle, revision=result["revision"])
            doc.update(revision=result["revision"], options=[], viewedRun=run)
            for field in (
                "applied",
                "optionsTurn",
                "turn",
                "selection",
                "topology",
                "pinnedSketches",
            ):
                doc.pop(field, None)
        else:
            attach(doc, result, report["title"])
    summary = report["title"] + (
        " · saved revision"
        if commit
        else " · working preview, checks still open"
        if run
        else " · discussion only"
    )
    if data["other"]:
        child, checksum = data["other"]
        detail.update(source=child, sourceRef=report["incoming"], sourceStamp=checksum)
        summary += ". The original discussion is in the variation’s chat."
        if report.get("note"):
            summary += " " + report["note"]
    if data["restore"]:
        detail.update(restoredFrom=data["restore"])
    if data["choices"]:
        detail.update(choices=json.dumps(data["choices"], sort_keys=True))
    record(
        doc, report["title"], report["current"], pin(doc) if run else report["current"], **detail
    )
    message(doc, summary, run)
    persist(doc, data["expected"], other=data["other"], commit=commit)
    path.unlink(missing_ok=True)
    return {**describe(doc), "summary": summary, "run": run}


def project_versions(request: VersionRequest) -> dict[str, object]:
    """Manage a project's Versions. List or create a named variation with its own chat.
    Explain family.current and each switch effect in user terms. On create use note for the
    design goal and what must stay unchanged. Switching alone never merges or approves CAD.
    Save attaches a signed working preview by run, never approving it. Request_review on
    the child, compare or review on the parent with source=child project, or review with
    restore=history ref. Resolve conflicting paths as target (original), source (variation)
    or base. Only apply a reviewed ticket on explicit user confirmation. Whole-project
    sync includes variations. No private drafts, model sessions or credentials are copied."""
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Use the local Outpace desktop to review project versions.")
    req = request
    doc = document(req.project)
    original = stamp(doc)
    if req.action in {"apply", "create", "save", "request_review"} and doc.get("pending"):
        raise Conflict("Wait for the queued chat message to finish first.")
    if req.restore and req.source:
        raise ValueError("Choose either a restore or a merge.")
    if req.action == "list":
        return versions(doc)
    if req.action == "create":
        if not (doc.get("revision") or work.conversation(req.project, "main").is_file()):
            raise ValueError("Start the project chat first.")
        return create(doc, req)
    if req.action in ("compare", "review"):
        return compare(req, doc)
    if req.action == "apply":
        return apply_review(req, doc)
    if req.action == "request_review":
        if not doc.get("variation"):
            raise ValueError("Open a variation to ask for review.")
        doc["variation"].update(requested=pin(doc), note=req.note)
        message(doc, "Review requested. " + (req.note or "Compare this variation in Versions."))
    else:
        if not req.confirm or not req.run:
            raise ValueError("Confirm the working preview to save.")
        before = pin(doc)
        _, manifest, *_ = verified_manifest(local_handle(req.run))
        if manifest["run"] != req.run:
            raise Conflict("Choose the correct preview.")
        if not doc.get("title"):
            doc["title"] = req.name or req.project
        label = req.name or "Working preview"
        attach(doc, manifest, label)
        record(doc, label, before, req.run)
        message(doc, req.note or label, req.run)
    persist(doc, original)
    return describe(doc)
