"""Windows views of local, project-scoped CAD history and device reviews."""

import base64
import re


def stages(doc):
    """Use conversation order, including Mac checkpoints and replaced options."""
    from .api import outputs

    result = {}

    def add(run, label, kind):
        if not isinstance(run, str) or not re.fullmatch("[a-f0-9]{32}", run):
            return
        if run not in result:
            result[run] = {
                "id": run,
                "label": str(label or kind)[:100],
                "kind": kind,
                "available": (outputs() / "v2" / run / "manifest.json").is_file(),
            }

    for m in doc.get("messages", []):
        if m.get("role") != "assistant":
            continue
        step = m.get("iteration") or {}
        if step and step.get("id") != m.get("cadRun"):
            continue
        kind = (
            "Mesh"
            if step.get("mesh_summary")
            else "Check fit"
            if step.get("interference_count")
            else "Outline"
            if step.get("phase") == "wireframe"
            else "Working CAD"
            if step
            else "CAD"
        )
        add(m.get("cadRun"), step.get("label") or (m.get("text") or "").split("\n")[0], kind)
        add((m.get("turnReplay") or {}).get("run"), None, "Simulation")
        add((m.get("work") or {}).get("wiringRun"), None, "Wiring")
        add(m.get("guideRun"), None, "Assembly")
        add(m.get("drawingRun"), None, "Drawings")
    for option in doc.get("options", []):
        add(option["id"], option.get("label"), "Option")
    for run in doc.get("runs", []):
        add(run, None, "Saved CAD")
    add(doc.get("viewedRun"), None, "Selected")
    add(doc.get("run"), None, "Current")
    return list(result.values())


def restore(doc, active):
    """Only import synced checkpoints belonging to this design."""
    from .sharing.collaboration import result_owner
    from .windows_ui import bundle, payload

    known = set(doc.get("runs", []))
    available = []
    for stage in stages(doc):
        run = stage["id"]
        if not stage["available"]:
            continue
        if run not in known:
            try:
                _, manifest = bundle(run)
                owner = result_owner(manifest, lambda _, run=run: payload(run, "provenance.json"))
                if owner != doc["project"] or manifest.get("branch", "main") != doc.get(
                    "branch", "main"
                ):
                    continue
            except (ValueError, OSError, KeyError, TypeError):
                continue
            known.add(run)
            doc["runs"].append(run)
        available.append(run)
    if active:
        doc["run"] = active if active in available else None


def recent_projects(names):
    """Order a project family by its newest edit, preserving parent-first navigation."""
    from .sharing.service import listed

    for link in listed()["projects"]:
        item = names.get((link.get("project"), link.get("branch", "main")))
        if item and link.get("state") == "synced" and link.get("activity_at"):
            item["updated"] = max(item.get("updated") or 0, link["activity_at"])
    dates = {key: row.get("updated") or 0 for key, row in names.items()}
    children = {}
    for key, row in names.items():
        # Ledger-only entries use "parent" for the previous revision SHA.
        # Only a chat's designLink identifies another project in this tree.
        link = row.pop("designLink", None)
        if not isinstance(link, dict):
            continue
        project, branch = link.get("project"), link.get("branch", "main")
        if not isinstance(project, str) or not isinstance(branch, str):
            continue
        parent = (project, branch)
        if parent in names and key != parent:
            children.setdefault(parent, []).append(key)
    roots = set(names)
    for parent, items in children.items():
        roots.difference_update(items)
    seen = set()

    def score(key):
        if key in seen:
            return dates[key]
        seen.add(key)
        for child in children.get(key, []):
            dates[key] = max(dates[key], score(child))
        return dates[key]

    def order(key):
        return -score(key), key

    result = []
    emitted = set()

    def visit(key, depth):
        if key in emitted:
            return
        emitted.add(key)
        row = names[key]
        if depth:
            row["depth"] = depth
        result.append(row)
        for child in sorted(children.get(key, []), key=order):
            visit(child, depth + 1)

    for key in sorted(roots, key=order) + sorted(names, key=order):
        visit(key, 0)
    return result


def print_review(doc, args):
    from .form_queue import job, verified
    from .windows_ui import checked_run

    run = checked_run(doc, args["run"])
    item = next(
        (
            i
            for i in doc.get("fabrication", [])
            if i["run"] == run and i.get("process") == "preform" and i["folder"] == args["folder"]
        ),
        None,
    )
    if not item or run != doc.get("run"):
        raise ValueError("Reopen the original model for this build.")
    packet = {"run": run, "folder": item["folder"], "digest": item["files"][0]["sha256"]}
    if args.get("_approved") is True:
        return job({**packet, "confirm_queue": True, "serial": args["serial"]})
    info = job(packet)
    root, _ = verified(packet["folder"], packet["digest"], run)
    return {**info, "picture": base64.b64encode((root / "Review.png").read_bytes()).decode()}


def device(args):
    from .printers import PrinterSetup, printer_setup
    from .shop_profiles import preview

    if args["action"] == "profilePreview":
        return preview({"data": args["data"]} if "data" in args else {"url": args["url"]})
    return printer_setup(PrinterSetup.model_validate(args["device"]))


def repair(doc, args):
    from .windows_ui import bundle, checked_run, message, set_run
    from .wire_repair import Reroute, reroute_wire

    run = checked_run(doc, args["run"])
    if run != doc.get("run"):
        raise ValueError("Reopen this harness first.")
    _, manifest = bundle(run)
    data = reroute_wire(
        Reroute(
            run=run,
            wire=args["wire"],
            trace_index=args["point"],
            report_sha256=manifest["sha256"]["wire-review.json"],
        )
    )
    set_run(doc, data["run"])
    message(
        doc,
        "Checked reroute for " + args["wire"],
        topic="electrical",
        cadRun=data["run"],
        details=data["repair"],
    )


def team(doc, args, base):
    from .subsystem import Combine, DraftQuery, Submit, drafts, integrate, submit

    project = doc["project"]
    if not base or doc.get("branch", "main") != "main":
        raise ValueError("Open a saved main assembly.")
    if args.get("operation") == "combine":
        return integrate(Combine(project=project, base=base, drafts=args["drafts"]))
    if args.get("operation") in ("submit", "withdraw"):
        submit(Submit(project=project, draft=args["draft"], action=args["operation"]))
    return drafts(DraftQuery(project=project, base=base))


def pipe_reader(accept):
    # Windows subprocess pipes don't support asyncio.connect_read_pipe.
    # Each dedicated --turn worker has one writer and exits after a single reply.
    import os
    import sys
    import threading

    def read():
        data = b""
        try:
            while chunk := os.read(sys.stdin.fileno(), 8192):
                data += chunk
                while b"\n" in data:
                    line, data = data.split(b"\n", 1)
                    if len(line) <= 32768:
                        try:
                            accept(line)
                        except (ValueError, TypeError, KeyError, AttributeError):
                            continue
                if len(data) > 32768:
                    break
        except (OSError, RuntimeError, ValueError):
            return

    threading.Thread(target=read, daemon=True).start()


def relay(stream, pending):
    import json
    from uuid import UUID

    def send(line):
        packet = json.loads(line)
        token = str(UUID(packet["id"]))
        text = packet["text"].strip()
        if not text or len(text.encode()) > 16000 or token in pending:
            return
        pending[token] = text
        stream.write(line + b"\n")
        stream.flush()

    pipe_reader(send)


async def listen(server):
    import asyncio
    import json

    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()
    pipe_reader(lambda line: loop.call_soon_threadsafe(lines.put_nowait, line))
    server.emit("steer_ready")
    while True:
        try:
            await server.steer(json.loads(await lines.get()))
        except (ValueError, TypeError, KeyError, AttributeError):
            continue


def subsystem(doc, args):
    """Use the same detached, explicitly submitted CAD versions as the Mac editor."""
    import asyncio
    from uuid import uuid4

    from .assembly_choice import AssemblyChoice, compose, projects
    from .design_copy import DesignCopy, DesignPin, copy_design, load_design
    from .integration import Goals
    from .windows_ui import bundle, message, remember, set_run, snapshot, token

    def pin(project, branch, run):
        _, manifest = bundle(token(run))
        return DesignPin(project=project, branch=branch, run=run, revision=manifest["revision"])

    project, branch = doc["project"], doc.get("branch", "main")
    base = pin(project, branch, args["run"])
    if base.run != doc.get("run"):
        raise ValueError("Reopen the selected version first.")
    op = args["operation"]
    if op in ("submit", "withdraw"):
        link = doc.get("designLink") or {}
        if link.get("kind") != "subsystem" and "submittedRuns" not in link:
            raise ValueError("Open a linked subsystem first.")
        submit = op == "submit"
        if submit:
            load_design(base)
            goals = Goals.model_validate(
                {**(link.get("reviewGoals") or {}), "goal": args["goal"].strip()}
            )
            link["reviewGoals"] = goals.model_dump()
        link.update(submittedRuns=[base.run] if submit else [], submissionID=str(uuid4()))
        message(
            doc,
            "Submitted for assembly review: " + goals.goal
            if submit
            else "Withdrew this version from assembly review.",
            cadRun=base.run,
            progressUpdate=True,
        )
        remember(doc)
        return snapshot(doc)
    if op == "list":
        choices = []
        index = projects()
        for (p, b), row in index.items():
            link = row.get("designLink") or {}
            if not link.get("submittedRuns"):
                continue
            from .assembly_choice import origin

            for run in link["submittedRuns"]:
                try:
                    group, _ = origin(index, (project, branch), (p, b))
                    ref = pin(p, b, run)
                except (KeyError, ValueError, OSError, TypeError):
                    continue
                choices.append(
                    {
                        "pin": ref.model_dump(),
                        "group": list(group),
                        "title": row.get("title") or p,
                        "goal": (link.get("reviewGoals") or {}).get("goal"),
                    }
                )
        return {"choices": choices}
    if op == "combine":
        if not args.get("selections"):
            raise ValueError("Select at least one submitted version.")
        report = asyncio.run(
            compose(
                AssemblyChoice(
                    **base.model_dump(), title="Assembly candidate", selections=args["selections"]
                )
            )
        )
        seed = report.pop("seed", None)
        if not seed:
            return {"blocked": report}
        kind = "final"
        title = "Assembly candidate"
        purpose = report["summary"]
    elif op in ("subsystem", "prototype"):
        kind = op
        title = args["title"].strip()
        purpose = Goals(goal=args["goal"].strip()).goal
        seed = asyncio.run(copy_design(DesignCopy(**base.model_dump(), title=title)))
    else:
        raise ValueError("Unknown design operation.")
    link = {
        "kind": kind,
        "project": project,
        "branch": branch,
        "run": base.run,
        "parentTitle": doc.get("title") or project,
        "purpose": purpose,
    }
    if kind == "subsystem" or (
        kind == "prototype" and "submittedRuns" in (doc.get("designLink") or {})
    ):
        link["submittedRuns"] = []
    child = {
        "project": seed["project"],
        "branch": "main",
        "title": title,
        "messages": [],
        "isDraft": False,
        "options": [seed["option"]],
        "optionsTurn": seed["turn"],
        "designLink": link,
        "brief": str(doc.get("brief") or doc.get("title") or "")[:2400],
    }
    set_run(child, seed["option"]["id"])
    if kind == "final":
        message(child, purpose, cadRun=child["run"], details=report, progressUpdate=True)
    remember(child)
    return snapshot(child)


def open_printer(doc, args):
    """Copy a verified prepared file to the local handoff folder, never start a print."""
    import os
    import subprocess
    from pathlib import Path
    from uuid import uuid4

    from .api import outputs
    from .print_bed import executable
    from .windows_ui import checked_run
    from .windows_workbench import save_prepared

    run = checked_run(doc, args["run"])
    if not args.get("_approved") or run != doc.get("run"):
        raise ValueError("Open the current print receipt and confirm the handoff.")
    name = args["name"]
    ext = Path(name).suffix.lower()
    if ext == ".form":
        program = Path(os.environ["ProgramFiles"])
        apps = [program / "PreForm/PreForm.exe", program / "Formlabs/PreForm/PreForm.exe"]
        app = next((p for p in apps if p.is_file()), apps[0])
    elif ext in (".stl", ".3mf"):
        app = executable()
    else:
        raise ValueError("Choose a prepared STL, 3MF or FORM file.")
    if not app.is_file():
        raise ValueError("Install " + app.stem + " in Program Files to open this file.")
    path = outputs() / "desktop" / "printer-handoff" / (uuid4().hex + ext)
    path.parent.mkdir(exist_ok=True, parents=True)
    saved = save_prepared(doc, run, {**args, "_path": str(path)})
    subprocess.Popen(
        [str(app), str(path)],
        cwd=app.parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return saved
