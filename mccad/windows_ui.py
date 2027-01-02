"""Private stdio bridge for the Windows webview. Keep CAD and chat in the desktop engine."""

import asyncio
import base64
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from .desktop_bridge import VIEW_FILES
from .packages import materialize, verified_manifest
from .project_chat import ProjectChatLocation, conversation_folder, saved_project_chat
from .revisions import Materialize, Missing, Read, Write, load

ROOT = Path(__file__).resolve().parent.parent
TOKEN = re.compile("[a-f0-9]{32}")


def token(value):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError("Invalid project result")
    return value


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:
        json.dump(data, f, allow_nan=False)
    os.replace(f.name, path)


def remember(doc):
    doc["updated"] = time.time()
    key = ProjectChatLocation(project=doc["project"], branch=doc.get("branch", "main"))
    import fcntl

    path = conversation_folder() / key.project / f"{key.branch}.json"
    desktop = conversation_folder().parent
    desktop.mkdir(parents=True, exist_ok=True)
    with (desktop / ".conversation.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists() and json.loads(path.read_bytes()).get("sharedGeneration") != doc.get(
            "sharedGeneration"
        ):
            raise ValueError("A newer version arrived. Reopen this project before saving.")
        save(path, doc)


def message(doc, text, role="assistant", topic="design", **kw):
    doc["messages"].append(
        dict(role=role, text=text, topic=topic, recorded_at=time.time(), chatID=uuid4().hex, **kw)
    )


# Only recognize authentication failures reported by the provider itself. In
# particular a CAD tool mentioning credentials must not trigger a chat replay.
GUIDE_SIGN_IN = "Sign in to ChatGPT again, then retry the guide in Make."


def codex_login_needed(text):
    return any(
        reason in text.lower()
        for reason in (
            "your access token could not be refreshed",
            "refresh token has expired",
            "refresh token was already used",
            "refresh_token_reused",
            "sign into the codex app or run codex login",
            "please sign in to codex",
        )
    )


def recover_legacy(doc):
    """Recover the exact two-message failure written by Windows preview 3."""
    entries = doc.get("messages", [])
    if len(entries) < 2:
        return
    user, reply = entries[-2:]
    lines = reply.get("text", "").strip().splitlines()
    topic = user.get("topic", "design")
    if (
        user.get("role") == "user"
        and reply.get("role") == "assistant"
        and reply.get("topic", "design") == topic
        and len(lines) == 2
        and codex_login_needed(lines[0])
        and lines[1] == "ChatGPT through Codex did not complete. Open the trace for details."
        and not any(k in reply for k in ("work", "cadRun", "details"))
    ):
        doc.setdefault("codexDrafts", {})[topic] = {
            "text": user["text"],
            "id": str(user.get("recorded_at", "legacy")),
        }
        del entries[-2:]
        return True
    return False


def sign_in(notify, name="codex"):
    """The installed client owns the browser and credentials. Never log its output."""
    from .codex_chat import codex_binary, signed_in_cli
    from .provider_setup import CLIENTS, client_env

    binary = codex_binary() if name == "codex" else client(name)
    env = client_env(binary)
    for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN"):
        env.pop(key, None)
    notify(
        {"event": "status", "text": "Finish signing in to " + PROVIDERS[name] + " in your browser."}
    )
    try:
        login = subprocess.run(
            [binary, *CLIENTS[name].login],
            env=env,
            cwd=Path.home(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=300,
            check=False,
        )
        if login.returncode:
            raise ValueError("Sign-in did not finish.")
        if name == "codex":
            asyncio.run(signed_in_cli())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise ValueError(
            "Sign-in did not finish. Try again, or sign in through your Windows client."
        ) from error
    return {"status": "Sign-in complete."}


def project_threads(row):
    """Return titles and counts only. Opening the library never opens a project."""
    from collections import Counter

    names = {c["id"]: c["name"] for c in row.get("customChats") or []}
    counts = Counter()
    for message in row.get("messages", []):
        topic = message.get("topic") or "design"
        counts[topic] += 1
        if label := message.get("threadTitle"):
            names.setdefault(topic, label)
    return [
        {"id": topic, "title": names.get(topic) or topic.capitalize(), "count": counts[topic]}
        for topic in dict.fromkeys(["design", *counts, *names, *(row.get("codexDrafts") or {})])
    ]


def project_pictures(names):
    """Index local CAD once per catalog, keeping geometry out of the list response."""
    from .api import outputs
    from .sharing.collaboration import result_owner
    from .studio.session import root

    for (project, _), item in names.items():
        if item.get("board"):
            state = root() / "boards" / project / "state.json"
            if state.is_file() and not state.is_symlink():
                item["picture"] = f"step-{state.stat().st_mtime_ns}"
    best = {}
    for path in (outputs() / "v2").glob("*/manifest.json"):
        run = path.parent.name
        if (
            not TOKEN.fullmatch(run)
            or path.is_symlink()
            or path.parent.is_symlink()
            or (path.parent / "provenance.json").is_symlink()
        ):
            continue
        try:
            manifest = json.loads(path.read_bytes())
            if not any(name in manifest["sha256"] for name in VIEW_FILES):
                continue
            owner = result_owner(
                manifest, lambda _, path=path: (path.parent / "provenance.json").read_bytes()
            )
            key = owner, manifest.get("branch", "main")
            item = names.get(key)
            if not item or item.get("board") or manifest.get("expires_at_unix") is not None:
                continue
            selected = run == item.get("selectedRun")
            if (
                not selected
                and item.get("revision")
                and manifest.get("revision") != item["revision"]
            ):
                continue
            score = selected, path.stat().st_mtime_ns
            if key not in best or score > best[key]:
                best[key] = score
                item["picture"] = run
        except (KeyError, OSError, ValueError, TypeError):
            continue


def cached_step_picture(state):
    """Read the editor cache only. Never prepare or tessellate a STEP on a list visit."""
    from hashlib import sha256

    from .studio.board import source_cache

    def read(path, limit=16):
        if (
            path.is_symlink()
            or path.parent.is_symlink()
            or not path.is_file()
            or path.stat().st_size > limit * 1024**2
        ):
            raise ValueError("Open the STEP assembly to refresh its preview.")
        return path.read_bytes()

    try:
        placement = json.loads(read(state))
        cache = source_cache(placement["source"])
        mesh = json.loads(read(cache / "mesh-v1.json"))
        index = json.loads(read(cache / "index.json"))
        if (
            index["sha256"] != placement["sha"]
            or index["geometry_sha256"] != mesh["source"]
            or not 0 < len(index["items"]) <= 20000
        ):
            return {}
        data = read(cache / "mesh-v1.bin", 64)
        if mesh["size"] != len(data) or mesh["sha"] != sha256(data).hexdigest():
            return {}
        return {
            "assembly": {
                "mesh": mesh,
                "geometry": base64.b64encode(data).decode(),
                "items": index["items"],
                "offsets": placement["offsets"],
            }
        }
    except (ValueError, KeyError, OSError, TypeError):
        return {}


def project_picture(key, picture):
    from .sharing.collaboration import result_owner

    if picture.startswith("step-"):
        from .studio.session import root

        doc = saved_project_chat(key)
        state = root() / "boards" / key.project / "state.json"
        if (
            not doc
            or not doc.get("board")
            or key.branch != "main"
            or picture != f"step-{state.stat().st_mtime_ns}"
        ):
            return {}
        return cached_step_picture(state)
    _, manifest = bundle(picture)
    if (
        manifest.get("branch", "main") != key.branch
        or result_owner(manifest, lambda _: payload(picture, "provenance.json")) != key.project
    ):
        return {}
    filename = next((name for name in VIEW_FILES if name in manifest["sha256"]), None)
    if not filename:
        return {}
    return {"glb": base64.b64encode(payload(picture, filename)).decode()}


def catalog():
    from .example_gallery import load_index
    from .project_history import ProjectList, projects
    from .windows_review import recent_projects

    names = {}
    for path in conversation_folder().glob("*/*.json"):
        try:
            row = json.loads(path.read_bytes())
            if row["project"] == path.parent.name and row.get("branch", "main") == path.stem:
                recover_legacy(row)
                names[row["project"], path.stem] = {
                    "branch": path.stem,
                    "designLink": row.get("designLink"),
                    "savedRequest": bool(row.get("codexDrafts")),
                    "threads": project_threads(row),
                    "board": bool(row.get("board")),
                    "revision": row.get("revision"),
                    "selectedRun": row.get("viewedRun")
                    or row.get("run")
                    or next((option["id"] for option in row.get("options") or []), None),
                    "project": row["project"],
                    "title": row.get("title") or row["project"],
                    "updated": row.get("updated", path.stat().st_mtime),
                }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    after = None
    while True:
        batch = projects(ProjectList(after=after, limit=100))
        for item in batch["projects"]:
            names.setdefault((item["project"], "main"), item)
        after = batch.get("next_after")
        if not after:
            break
    from .windows_workbench import trash

    removed = trash()
    for item in removed:
        names.pop(tuple(item["id"].split("/")[1:]), None)
    project_pictures(names)
    examples, _ = load_index(False)
    return {
        "trash": removed,
        "projects": recent_projects(names),
        "examples": [
            {"id": item.id, "title": item.title, "description": item.description}
            for item in examples.projects
        ],
        "clients": {name: bool(client(name)) for name in ("codex", "claude", "gemini")},
    }


def client(name):
    from .client_chat import locate
    from .codex_chat import codex_binary

    try:
        return codex_binary() if name == "codex" else locate(name)
    except ValueError:
        return None


def bundle(run):
    from .design_review import local_handle

    return verified_manifest(local_handle(token(run)))[:2]


def payload(run, name):
    from .delivery import signed_bytes

    if not name or Path(name).name != name or name in (".", "..") or ":" in name:
        raise ValueError("Invalid artifact name")
    root, manifest = bundle(run)
    if (root / name).is_symlink():
        raise ValueError("Invalid artifact")
    return signed_bytes(root, manifest, name)


def review(run):
    root, m = bundle(run)
    files = sorted(m["sha256"])
    result = {
        k: m[k]
        for k in (
            "revision",
            "status",
            "mass_g",
            "solids",
            "can_commit",
            "interference_count",
            "issues",
            "assembly_check",
            "brief_checks",
            "drawings",
            "native_motion",
            "branch_harness",
            "scope",
            "warnings",
        )
        if k in m
    }
    result.update(run=run, files=files)
    filename = next((f for f in VIEW_FILES if f in files), None)
    if filename:
        result["glb"] = base64.b64encode(payload(run, filename)).decode()
    if "bom.csv" in files:
        result["bom"] = list(
            csv.DictReader(io.StringIO(payload(run, "bom.csv").decode("utf-8-sig")))
        )[:5000]
    for f, k in [("source.json", "source"), ("properties.json", "properties")]:
        if f in files and (root / f).stat().st_size < 2_000_000:
            result[k] = json.loads(payload(run, f))
    for file, key in (
        ("motion-frames.json", "motion"),
        ("motion.json", "clearance"),
        ("drawing-report.json", "drawing"),
        ("wiring.json", "wiring"),
        ("trial-wiring.json", "wiring"),
        ("wire-review.json", "conductors"),
    ):
        if file in files and (root / file).stat().st_size < 8_000_000:
            result[key] = json.loads(payload(run, file))
    return result


def board_view(project, cmd):
    from .studio import board

    state = board.handle(project, board.Command.model_validate(cmd))
    if "mesh" in state:
        data = board.source_cache(state["source"]) / "mesh-v1.bin"
        state["geometry"] = base64.b64encode(data.read_bytes()).decode()
    return state


def snapshot(doc):
    from .design_workflow import WorkflowProject, workflow_read
    from .project_history import RevisionList, history

    p = doc["project"]
    scope = {"project": p, "branch": doc.get("branch", "main")}
    wf = workflow_read(WorkflowProject(**scope))
    # Handoffs can finish just before Stop or while a different window is open.
    seen = {m.get("activityID") for m in doc.get("messages", [])}
    for activity in wf.get("activity", []):
        identity = activity.get("id", "")
        if identity.startswith("handoff-") and identity not in seen:
            message(
                doc,
                activity["text"],
                topic=activity["panel"],
                activityID=identity,
                client=activity.get("client"),
            )
            seen.add(identity)
            if (doc.get("handoff") or {}).get("id") == identity.removeprefix("handoff-"):
                doc.pop("handoff", None)
            remember(doc)
    try:
        ledger = history(RevisionList(**scope, limit=100))
    except Missing:
        ledger = {"history": [], "revision": None}
    state = {
        **doc,
        **ledger,
        "brief": wf["notes"],
        "conceptReview": wf.get("review"),
        "reviewVersion": wf.get("review_version"),
        "reviewStale": bool(
            wf.get("review") and wf.get("review_brief_version") != wf.get("brief_version")
        ),
        "evidence": {
            k: v.get("run")
            for k, v in wf.get("evidence", {}).items()
            if v.get("review_version") == wf.get("review_version")
        },
        "version": wf["version"],
        "references": wf.get("sources", []),
    }
    from .windows_review import stages

    state["stages"] = [] if doc.get("board") else stages(doc)
    if doc.get("board"):
        state["assembly"] = board_view(p, {"op": "resume"})
    elif doc.get("run"):
        state["view"] = review(doc["run"])
    return state


def checked_run(doc, run):
    if run not in [doc.get("run"), *doc.get("runs", [])]:
        raise ValueError("Open a result from this project")
    return token(run)


def set_run(doc, run):
    doc["viewedRun"] = doc["run"] = token(run)
    if run not in doc.setdefault("runs", []):
        doc["runs"].append(run)


def new_project(args):
    from .desktop_project import open_file
    from .example_gallery import cache, load_index, open_example, verified
    from .example_gallery import remember as cache_file
    from .studio.session import root

    p = "design-" + uuid4().hex[:16]
    title = str(args.get("title") or "Untitled design").strip()[:120]
    doc = {
        "project": p,
        "branch": "main",
        "title": title,
        "messages": [],
        "runs": [],
        "options": [],
    }
    if item_id := args.get("example"):
        items, _ = load_index(False)
        item = next(item for item in items.projects if item.id == item_id)
        path = ROOT / item.archive
        if path.is_file() and verified(item, path.read_bytes()):
            cache_file(cache() / (item.sha256 + ".zip"), path.read_bytes())
        opened = open_example(item, True)
        doc.update(project=opened["project"], title=item.title)
        set_run(doc, opened["run"])
        message(doc, item.description)
    elif args.get("fixture") or args.get("_path"):
        path = (
            ROOT / "examples/sensor-fixture.mccad" if args.get("fixture") else Path(args["_path"])
        )
        doc["title"] = path.stem
        if path.suffix.lower() == ".mccad":
            result = open_file(path, p)
            if result.get("run"):
                set_run(doc, result["run"])
        elif path.suffix.lower() in {".step", ".stp"}:
            if path.stat().st_size > 512 * 1024**2:
                raise ValueError("Choose a STEP below 512 MiB.")
            source = uuid4().hex
            directory = root() / "imports"
            directory.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, directory / (source + ".step"))
            board_view(p, {"op": "open", "source": source, "title": path.stem})
            doc["board"] = True
        else:
            raise ValueError("Open a .mccad, .step or .stp file")
    if not doc.get("board"):
        try:
            doc["revision"] = load(Read(project=doc["project"]))["revision"]
        except Missing:
            pass
    remember(doc)
    return snapshot(doc)


def chunk(data):
    print(json.dumps({"progress": data}), flush=True)


def conversation(doc, req, notify, draft=None):
    from .desktop_chat import Request, route_guide

    original = Request.validate_python(req)
    routed = route_guide(original)
    if routed is not original:
        req["context"]["goal_task"] = "make"
    recovering = False
    started_work = False
    if req["action"] == "prompt":
        message(doc, req["text"], "user", req["context"]["discussion_topic"])
        remember(doc)
    text = ""
    current_cad = None
    errors = []
    tool_errors = []
    making_guide = req.get("context", {}).get("goal_task") == "make"
    guide_saved = False
    topic = req.get("context", {}).get("discussion_topic", "design")
    with (
        tempfile.TemporaryFile() as log,
        subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "mccad.desktop_chat"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
        ) as child,
    ):
        child.stdin.write(json.dumps(req).encode() + b"\n")
        child.stdin.flush()
        if not req.get("live_input"):
            child.stdin.close()
        pending_feedback = {}
        for line in child.stdout:
            e = json.loads(line)
            kind = e["event"]
            if kind in {
                "tool_start",
                "tool_finish",
                "option",
                "iteration",
                "published",
                "work_result",
                "thread_post",
            }:
                started_work = True
            if (
                kind in {"provider_error", "error"}
                and req.get("provider") == "codex"
                and not e.get("tool")
                and codex_login_needed(e.get("text", ""))
            ):
                recovering = True
            if kind in ("steer_ready", "steer_reply", "steer_closed") and req.get("live_input"):
                if kind == "steer_ready":
                    from .windows_review import relay

                    relay(child.stdin, pending_feedback)
                if kind == "steer_reply":
                    feedback = pending_feedback.pop(e.get("id"), None)
                    if e.get("accepted") and feedback:
                        message(doc, feedback, "user", topic)
                        remember(doc)
                notify(e)
            if kind == "delta":
                text += e["text"]
            if kind in {
                "status",
                "delta",
                "tool_start",
                "tool_finish",
                "agent_update",
                "plan_usage",
            }:
                notify(e)
            if kind == "provider_error" and e.get("tool"):
                tool_errors.append(e["tool"])
                notify(
                    {"event": "status", "text": "Could not complete " + e["tool"].replace("_", " ")}
                )
            elif kind in {"error", "provider_error"}:
                errors.append(e.get("text", "Chat failed"))
            if kind == "agent_session" and req.get("agent_mode") and not making_guide:
                key = req["provider"] + "/" + topic
                doc.setdefault("windowsAgentLinks", {})[key] = token(e["link"])
            if kind == "option":
                option = e["option"]
                doc["options"].append({**option, "turn": req["turn"]})
                set_run(doc, option["id"])
                current_cad = option["id"]
                message(doc, option["label"], topic=topic, cadRun=current_cad)
            elif kind == "iteration":
                step = e["checkpoint"]
                set_run(doc, step["id"])
                message(
                    doc,
                    step.get("label", "Design checkpoint"),
                    topic=topic,
                    cadRun=step["id"],
                    iteration=step,
                )
            elif kind == "published":
                set_run(doc, e["run"])
            elif kind == "accepted":
                doc["options"] = []
            elif kind == "turn_replay":
                replay = e["replay"]
                message(
                    doc,
                    f"{replay['retained']} of {len(replay['loads'])} stayed on the platform.",
                    topic=topic,
                    turnReplay=replay,
                    cadRun=replay["run"],
                )
                remember(doc)
            elif kind == "manufacturing_files" and e.get("receipt"):
                receipt = e["receipt"]
                doc.setdefault("fabrication", []).append(receipt)
                message(doc, receipt["label"], topic=topic, fabricationRun=receipt["run"])
                remember(doc)
            elif kind == "make_guide_ready":
                guide_saved = True
                message(
                    doc,
                    e.get("text") or "Build guide saved. Open Make to review assembly steps.",
                    topic=topic,
                    guideRun=e["run"],
                )
            elif kind == "work_result":
                w = e["result"]
                if w.get("wiringRun"):
                    wire = token(w["wiringRun"])
                    if wire not in doc["runs"]:
                        doc["runs"].append(wire)
                dest = w.get("topic")
                message(
                    doc,
                    w["title"] + "\n" + w.get("summary", ""),
                    topic=topic if dest in (None, "inline") else dest,
                    work=w,
                    workTurn=req["turn"],
                    postedFrom=topic,
                )
            elif kind in ("thread_post", "team_post"):
                if e.get("thread_title") and not any(
                    c["id"] == e["topic"] for c in doc.get("customChats", [])
                ):
                    doc.setdefault("customChats", []).append(
                        {
                            "id": e["topic"],
                            "name": e["thread_title"],
                            "purpose": e.get("purpose", ""),
                        }
                    )
                message(
                    doc,
                    e["text"],
                    topic=e["topic"],
                    postTurn=req["turn"],
                    postedFrom=topic,
                    diagram=e.get("diagram"),
                    evidence=e.get("evidence_run"),
                )
            elif kind in {
                "subsystem_suggestions",
                "goal_proposal",
                "geometry_review",
                "engineering",
                "manufacturing_files",
                "make_plan",
                "research_finding",
                "questions",
                "decision",
                "goal",
                "brief",
                "agent_visual",
                "equipment_proposal",
            }:
                message(doc, kind.replace("_", " ").capitalize(), topic=topic, details=e)
            if kind in ("option", "iteration", "published"):
                # The Stop button may terminate this process at any point. Keep each
                # completed result independently reopenable, without approving CAD.
                remember(doc)
                try:
                    run = doc["run"]
                    _, manifest = bundle(run)
                    filename = next((f for f in VIEW_FILES if f in manifest["sha256"]), None)
                    if filename:
                        data = payload(run, filename)
                        if len(data) <= 12 * 1024**2:
                            label = (
                                e.get("checkpoint", e.get("option", {})).get("label") or "3D model"
                            )
                            notify(
                                {
                                    "event": "checkpoint",
                                    "text": label,
                                    "run": run,
                                    "view": {"glb": base64.b64encode(data).decode()},
                                }
                            )
                except (OSError, ValueError, KeyError):
                    pass
            elif kind in ("work_result", "thread_post", "team_post", "accepted"):
                remember(doc)
        if child.wait():
            log.seek(0)
            errors.append("Desktop chat stopped. " + log.read().decode(errors="replace")[-400:])
    if recovering and making_guide:
        errors = [GUIDE_SIGN_IN]
    elif recovering:
        if not started_work and not text and draft and doc["messages"][-1]["role"] == "user":
            doc["messages"].pop()
            doc.setdefault("codexDrafts", {})[topic] = draft
            remember(doc)
            return ["Your request is saved. Sign in to continue."]
        errors = ["ChatGPT disconnected after work started. Check the results before continuing."]
    elif len(errors) > 1:
        errors = [
            e
            for e in errors
            if e != "ChatGPT through Codex did not complete. Open the trace for details."
        ]
    if tool_errors and not guide_saved:
        failures = ", ".join(k.replace("_", " ") for k in dict.fromkeys(tool_errors))
        message(
            doc,
            "Some attempts did not complete. Review the evidence for " + failures + ".",
            topic="checks",
        )
        if not text and not errors and not doc.get("options"):
            errors.append("Some tools could not finish. Open Checks for details.")
    if making_guide and not guide_saved and not errors:
        errors.append("The AI did not save a guide. Retry to generate the steps.")
    if text or errors:
        message(
            doc,
            "\n".join([text, *errors]).strip(),
            topic=topic,
            **({"cadRun": current_cad} if current_cad else {}),
        )
    remember(doc)
    return errors


async def tools(args):
    from .mcp import server

    if args["action"] == "tools":
        return [
            {"name": t.name, "description": t.description, "schema": t.inputSchema}
            for t in await server.list_tools()
        ]
    result = await server.call_tool(args["name"], args.get("args", {}))
    if isinstance(result, tuple):
        return result[1]
    return [getattr(item, "text", "") for item in result]


def handle(args, notify=chunk):
    op = args["action"]
    from . import windows_workbench as workbench

    if op in ("trash", "undelete"):
        workbench.trash(args)
        return {}
    if op in ("printerSetup", "profilePreview"):
        from .windows_review import device

        return device(args)
    if op == "equipment":
        from .workshop import Equipment, workshop_read, workshop_save

        if "list" in args:
            workshop_save(Equipment.model_validate(args["list"]))
        return workshop_read()
    if op == "init":
        return catalog()
    if op == "new":
        return new_project(args)
    if op == "agentSetup":
        from .api import outputs

        name = args["provider"]
        prefix = {
            "codex": "codex mcp add outpace --",
            "claude": "claude mcp add --scope user outpace --",
            "gemini": "agy mcp add outpace --",
        }[name]
        # Point clients at a persistent launcher which resolves the installed version at use time.
        launcher = ROOT.parent / "Outpace-MCP.cmd"
        if not launcher.is_file():
            launcher = ROOT / "Outpace-MCP.cmd"
        response = {"command": prefix + " cmd.exe /d /c '" + str(launcher).replace("'", "''") + "'"}
        directory = outputs() / "desktop"
        request = directory / "connection-request.json"
        if args.get("verify"):
            code = args["verify"]
            from .first_run import pending

            if pending(code) != (name, False):
                raise ValueError("The selected client changed.")
            receipt = directory / ("connection-" + code + ".json")
            if not receipt.is_file() or json.loads(receipt.read_bytes()) != {
                "client": name,
                "code": code,
            }:
                raise ValueError(
                    "Waiting for this client. Run the displayed connection check from your agent."
                )
            receipt.unlink()
            request.unlink()
            return {"verified": True}
        code = uuid4().hex[:12]
        save(request, {"code": code, "client": name, "expires": time.time() + 1800})
        return {**response, "code": code}
    if op == "tools":
        return asyncio.run(tools(args))
    if op == "signIn":
        return sign_in(notify)
    if op == "librarySettings":
        from .sharing.library import configure, settings

        uid = args["account_id"]
        if type(uid) is not int or uid <= 0:
            raise ValueError("Choose a connected account")
        if "enabled" in args:
            if args.get("confirm") is not True or type(args["enabled"]) is not bool:
                raise ValueError("Confirm library settings")
            return configure(uid, args["enabled"])
        return {"enabled": settings(uid).get("enabled", False)}
    if op == "subscriptions":
        from .sharing.service import listed

        return listed()["projects"]
    if op == "syncSaved":
        return workbench.sync_saved()
    if op == "updates":
        from .windows_release import check

        try:
            return check(args.get("mode", "check"))
        except BlockingIOError as error:
            raise ValueError("An update is in progress. Try again in a moment.") from error
        except Exception as error:
            raise ValueError(
                "Outpace couldn't verify an update. Your current version is unchanged."
            ) from error
    if op == "sharing":
        from .sharing.service import SharingRequest, project_share

        return project_share(SharingRequest.model_validate(args["request"]))
    if op == "github":
        from .sharing.network import GrottoRequest, grotto_project

        return grotto_project(GrottoRequest.model_validate(args["request"]))
    if op == "simulation":
        from .interactive import InteractiveCase, run

        return run(InteractiveCase.model_validate(args["case"]))
    key = ProjectChatLocation(project=args["project"], branch=args.get("branch", "main"))
    scope = {"project": key.project, "branch": key.branch}
    p = key.project
    if op == "projectPicture":
        return project_picture(key, args["picture"])
    if op == "selection":
        from .api import outputs
        from .desktop_bridge import Selection

        part = args.get("part")
        state = Selection(
            project=p,
            branch=key.branch,
            title=args["title"],
            run=args.get("run"),
            revision=args.get("revision"),
            part=part
            if isinstance(part, str) and re.fullmatch("[A-Za-z0-9_.:-]{1,200}", part)
            else None,
            updated=time.time(),
        )
        save(outputs() / "desktop" / "selection.json", state.model_dump(mode="json"))
        return {"updated": state.updated}
    doc = saved_project_chat(key)
    if not doc:
        doc = {
            "project": p,
            "title": p,
            "branch": key.branch,
            "messages": [],
            "runs": [],
            "options": [],
        }
    if doc["project"] != p or doc.get("branch", "main") != key.branch:
        raise ValueError("Project identity mismatch")
    legacy = recover_legacy(doc)
    try:
        base = load(Read(**scope))["revision"]
    except Missing:
        base = None
    doc.setdefault("runs", [])
    doc.setdefault("options", [])
    # A Mac conversation can name its active preview without Windows run
    # history. Resolve the same saved selection on every RPC, including Make.
    if not doc.get("board"):
        active = doc.get("viewedRun") or doc.get("run")
        if not active and doc["options"]:
            active = doc["options"][0]["id"]
        from .windows_review import restore

        restore(doc, active)
    if op == "printerOpen":
        from .windows_review import open_printer

        return open_printer(doc, args)
    if op == "formReview":
        from .windows_review import print_review

        return print_review(doc, args)
    if op == "subsystem":
        from .windows_review import subsystem

        return subsystem(doc, args)
    if op == "teamVersions":
        from .windows_review import team

        return team(doc, args, base)
    if op == "repairWire":
        from .windows_review import repair

        repair(doc, args)
        remember(doc)
        return snapshot(doc)
    if op == "branches":
        from .revision_graph import BranchList, branches

        return branches(BranchList(project=p))
    if op == "fork":
        from .revision_graph import CreateBranch, create_branch

        if not base or args.get("revision") != base:
            raise ValueError("Reopen the latest revision before creating a branch.")
        result = create_branch(CreateBranch(project=p, name=args["name"], revision=base))
        return handle({"action": "open", "project": p, "branch": result["branch"]}, notify)
    if op == "open":
        if key.branch != "main" and not base:
            raise ValueError("Unknown project branch.")
        if doc.get("revision") and doc["revision"] != base and not doc["options"] and base:
            set_run(doc, materialize(Materialize(**scope, revision=base))["run"])
            doc["revision"] = base
            remember(doc)
        if base:
            doc["revision"] = base
        if legacy or doc.get("run") or doc.get("viewedRun"):
            # Opening an existing failed turn is read-only until the user edits or retries.
            return snapshot(doc)
        if not doc.get("run") and base:
            set_run(doc, materialize(Materialize(**scope, revision=base))["run"])
    elif op == "assembly":
        data = payload(checked_run(doc, args["run"]), "assembly.step")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Assembly.step"
            path.write_bytes(data)
            opened = new_project({"_path": path})
            return handle(
                {
                    "action": "rename",
                    "project": opened["project"],
                    "title": doc["title"][:100] + " · STEP",
                },
                notify,
            )
    elif op == "rename":
        name = args["title"].strip()
        if not 1 <= len(name) <= 120:
            raise ValueError("Enter a short project name")
        doc["title"] = name
    elif op == "agentTask":
        from pydantic import TypeAdapter

        from .handoff_session import REPO
        from .project_chat import DiscussionTopic, ProjectHandoff, project_handoff

        task = args["task"].strip()
        repository = args.get("repository", "").strip()
        agent = args["provider"]
        if not task or len(task) > 4000 or agent not in ("codex", "claude") or not client(agent):
            raise ValueError("Choose an installed client and a task of up to 4,000 characters.")
        if repository and (
            not REPO.fullmatch(repository) or repository.split("/")[1] in (".", "..")
        ):
            raise ValueError("Enter a GitHub owner and repository, for example owner/repo.")
        topic = TypeAdapter(DiscussionTopic).validate_python(args.get("topic", "design"))
        ticket = ProjectHandoff(**scope, id=uuid4().hex)
        doc["handoff"] = {
            "id": ticket.id,
            "task": task,
            "created": time.time(),
            "client": "Codex" if agent == "codex" else "Claude Code",
            "topic": topic,
        }
        if repository:
            doc["handoff"]["repository"] = repository
        message(doc, task, "user", topic)
        remember(doc)
        with subprocess.Popen(
            [
                sys.executable,
                "-X",
                "utf8",
                "-u",
                "-m",
                "mccad.handoff_session",
                "run",
                p,
                key.branch,
                ticket.id,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as job:
            for line in job.stdout:
                notify(
                    {"event": "status", "text": line.decode("utf8", errors="replace").strip()[:220]}
                )
        if project_handoff(ticket)["status"] != "posted":
            doc.pop("handoff", None)
            message(
                doc,
                "No reply received. Check the selected client and its access, then retry.",
                topic=topic,
            )
    elif op == "resetThread":
        doc.get("windowsAgentLinks", {}).pop(args["provider"] + "/" + args["topic"], None)
    elif op == "optionInfo":
        candidate = args["run"]
        from .design_workflow import WorkflowProject, workflow_read

        wf = workflow_read(WorkflowProject(**scope))
        linked = any(
            row.get("run") == candidate and row.get("review_version") == wf.get("review_version")
            for row in wf.get("evidence", {}).values()
        )
        if not linked and not any(item["id"] == candidate for item in doc["options"]):
            raise ValueError("This option is no longer available.")
        _, manifest = bundle(candidate)
        if manifest.get("project") != p or manifest.get("branch", "main") != key.branch:
            raise ValueError("This option belongs to another project.")
        if args.get("open"):
            set_run(doc, candidate)
            remember(doc)
            return snapshot(doc)
        data = review(candidate)
        return {
            k: data[k]
            for k in (
                "glb",
                "mass_g",
                "solids",
                "interference_count",
                "issues",
                "brief_checks",
                "status",
            )
            if k in data
        }
    elif op == "chat":
        provider = args["provider"]
        ctx = {**scope, "discussion_topic": args.get("topic", "design")}
        if doc.get("board"):
            state = board_view(p, {"op": "status"})
            ctx["placement"] = {"thread": p, "sha": state["sha"], "revision": state["revision"]}
        else:
            ctx.update(base=base, viewed_run=doc.get("run"), selection=args.get("selection"))
        if task := args.get("conceptTask"):
            from .design_workflow import WorkflowProject, workflow_read

            wf = workflow_read(WorkflowProject(**scope))
            if (
                doc.get("board")
                or args.get("version") != wf["version"]
                or task not in ("concepts", "draft")
            ):
                raise ValueError("Reopen Options to use the current brief.")
            ctx["discussion_topic"] = "options"
            if task == "draft":
                concept = args.get("concept")
                if not any(
                    c["id"] == concept for c in (wf.get("review") or {}).get("concepts", [])
                ) or wf.get("review_brief_version") != wf.get("brief_version"):
                    raise ValueError("Refresh the concepts for this brief.")
                ctx["chosen_concept"] = concept
            if (
                not base
                and not doc.get("run")
                and not wf.get("evidence")
                and (task == "draft" or not wf.get("review"))
            ):
                ctx.update(goal_task=task, intake_version=wf["version"])
        guide = bool(args.get("guide"))
        if guide:
            if args["run"] != doc.get("run"):
                raise ValueError("The displayed design changed. Reopen Make for this version.")
            ctx["discussion_topic"] = "assembly"
            ctx["goal_task"] = "make"
            ctx["viewed_run"] = checked_run(doc, args["run"])
        if not guide and args.get("strokes"):
            from .sketch_chat import SketchInput, sketch_submit

            ctx["sketch"] = sketch_submit(
                SketchInput(**scope, width=960, height=600, base=base, strokes=args["strokes"])
            )["sketch"]
        topic = ctx["discussion_topic"]
        pending = doc.get("codexDrafts", {}).get(topic)
        if args.get("retry") and (not pending or args["retry"] != pending["id"]):
            raise ValueError("This request has already changed. Reopen the project to review it.")
        draft = {
            k: args[k] for k in ("text", "quality", "strokes", "agent", "selection") if k in args
        }
        draft["id"] = uuid4().hex
        if not guide:
            doc.get("codexDrafts", {}).pop(topic, None)
        prior = [
            {"role": m["role"], "content": m["text"][:2000]}
            for m in doc["messages"]
            if m.get("topic", "design") == ctx["discussion_topic"]
            and m["role"] in ("assistant", "user")
        ][-8:]
        first_message = len(doc["messages"])
        errors = conversation(
            doc,
            {
                "action": "prompt",
                "turn": uuid4().hex,
                "provider": provider,
                "text": args["text"],
                "context": ctx,
                "history": prior,
                "quality": args.get("quality"),
                "agent_mode": guide or args.get("agent", False),
                "live_input": bool(
                    sys.argv[1:] == ["--turn"]
                    and provider == "codex"
                    and args.get("agent")
                    and not guide
                    and not args.get("strokes")
                    and not ctx.get("goal_task")
                ),
                "agent_link": doc.get("windowsAgentLinks", {}).get(provider + "/" + topic)
                if not guide and args.get("agent")
                else None,
            },
            notify,
            draft=None if guide else draft,
        )
        if errors:
            return {**snapshot(doc), "sendError": errors[0]}
        if any(
            m.get("guideRun") == doc.get("run") and m.get("guideRun")
            for m in doc["messages"][first_message:]
        ):
            return {**snapshot(doc), "generatedGuideRun": doc["run"]}
    elif op in {"preview", "restore", "extrude", "merge"}:
        from .change import preview

        if doc.get("board"):
            raise ValueError("Create a design project for parametric solids")
        reference = None
        if op == "extrude":
            from .chat_tools import Context
            from .sketch_chat import SketchInput, profile_command, sketch_submit

            if base:
                raise ValueError("Start a new project to extrude a blank sketch.")
            ink = sketch_submit(
                SketchInput(**scope, width=960, height=600, strokes=args["strokes"])
            )
            request, reference = profile_command(
                Context(**scope, sketch=ink["sketch"]), args["width"], args["thickness"]
            )
        elif op == "merge":
            from .revisions import Merge

            if args["base"] != base:
                raise ValueError("Reopen the latest revision before merging.")
            request = Merge(
                **scope,
                base=base,
                key=uuid4().hex,
                source_branch=args["source"],
                source_head=args["head"],
                resolutions=args.get("resolutions", {}),
            )
        elif op == "restore":
            from .revisions import Restore

            request = Restore(**scope, key=uuid4().hex, base=base, revision=args["revision"])
        else:
            request = Write(
                **scope,
                key=uuid4().hex,
                base=base,
                source=args.get("source"),
                operations=args.get("operations", []),
            )
        if op == "merge":
            from .change import preview_merge

            result = preview_merge(request)
            if result.get("conflicts"):
                return {"conflicts": result["conflicts"]}
        else:
            result = preview(request, picture_reference=reference)
        set_run(doc, result["run"])
        doc["options"].append(
            {
                "id": doc["run"],
                "label": args.get("label", "CAD preview")[:80],
                "revision": result["revision"],
                "ready": result["can_commit"],
                "preview": result["handle"],
            }
        )
    elif op == "apply":
        item = next((o for o in doc["options"] if o["id"] == args["id"]), None)
        if not item or not item.get("ready"):
            raise ValueError("Choose a checked preview first.")
        _, manifest = bundle(item["id"])
        if manifest.get("branch", "main") != key.branch or manifest.get("project") != p:
            raise ValueError("This preview belongs to a different project or branch.")
        if item.get("desktopPreview"):
            from .design_review import local_handle

            item["preview"] = local_handle(item["id"])
        if "turn" in item or (doc.get("optionsTurn") and not item.get("preview")):
            conversation(
                doc,
                {
                    "action": "apply",
                    "turn": item.get("turn") or doc["optionsTurn"],
                    "option": item["id"],
                },
                notify,
            )
        else:
            from .change import Accept, accept

            accept(Accept(preview=item["preview"], project=p, revision=item["revision"]))
            set_run(doc, item["id"])
            doc["options"] = []
        if not doc["options"]:
            doc["revision"] = load(Read(**scope))["revision"]
            message(doc, "Applied " + item["label"], cadRun=doc["run"])
    elif op == "view":
        set_run(doc, checked_run(doc, args["run"]))
    elif op == "revision":
        result = materialize(Materialize(**scope, revision=args["revision"]))
        set_run(doc, result["run"])
    elif op == "save":
        from .desktop_project import save as save_as

        if not base:
            raise ValueError("Apply a preview to save a native project.")
        return save_as(Read(**scope, revision=base), Path(args["_path"]), replace=True)
    elif op == "export":
        data = payload(checked_run(doc, args["run"]), args["name"])
        dst = Path(args["_path"])
        if dst.suffix.lower() != Path(args["name"]).suffix.lower():
            raise ValueError("Keep the original file extension.")
        with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
            stage = Path(tmp) / "file"
            stage.write_bytes(data)
            os.replace(stage, dst)
        return {"saved": dst.name, "bytes": len(data)}
    elif op == "brief":
        from .design_workflow import WorkflowNotes, workflow_save_notes

        workflow_save_notes(
            WorkflowNotes(**scope, notes=args["text"], expected_version=args["version"])
        )
    elif op in {"connectFolder", "disconnectFolder", "sources"}:
        from .project_sources import configure

        return configure(
            {
                "scope": {"project": p, "branch": key.branch},
                "operation": {
                    "connectFolder": "connect",
                    "disconnectFolder": "disconnect",
                    "sources": "list",
                }[op],
                "source": args.get("source"),
                "provider": "Local folder",
            },
            args.get("_path"),
        )
    elif op == "attach":
        from .design_workflow import AttachmentName, upload_attachment

        path = Path(args["_path"])
        if path.stat().st_size > 64 * 1024**2:
            raise ValueError("Attachment exceeds 64 MiB")
        upload_attachment(AttachmentName(**scope, filename=path.name), path.read_bytes())
        message(doc, "Attached " + path.name)
    elif op == "board":
        if not doc.get("board"):
            raise ValueError("Open a STEP first")
        cmd = args["command"]
        if cmd["op"] not in {
            "preview",
            "undo",
            "sweep",
            "apply",
            "click",
            "select",
            "wire",
            "unwire",
            "explore",
            "status",
            "parts",
        }:
            raise ValueError("Unknown assembly action")
        return board_view(p, cmd)
    elif op == "tool":
        result = asyncio.run(tools(args))
        if (
            isinstance(result, dict)
            and args["name"] == "run_simulator"
            and result.get("engine") == "interactive"
        ):
            from .interactive import receipt

            work = receipt(result)
            message(
                doc,
                work["title"] + "\n" + work["summary"],
                topic="simulate",
                work=work,
                workTurn=uuid4().hex,
            )
            remember(doc)
            return result
        if isinstance(result, dict) and result.get("run") and TOKEN.fullmatch(str(result["run"])):
            _root, m = bundle(result["run"])
            if m.get("project") == p and m.get("branch", "main") == key.branch:
                set_run(doc, result["run"])
        message(doc, args["name"].replace("_", " ").capitalize(), topic="checks", details=result)
        remember(doc)
        return result
    elif op == "study":
        from .interactive import InteractiveCase, receipt, run

        result = run(InteractiveCase.model_validate(args["case"]))
        w = receipt(result)
        message(
            doc, w["title"] + "\n" + w["summary"], topic="simulate", work=w, workTurn=uuid4().hex
        )
    elif op in ("plate", "exportPlate"):
        return workbench.plate(doc, args)
    elif op in ("drawing", "motion", "harness"):
        result = workbench.generate(doc, args)
        if op == "drawing":
            run = token(result["run"])
            if run not in doc.setdefault("runs", []):
                doc["runs"].append(run)
            doc.setdefault("drawings", {})[args["revision"]] = run
            message(doc, "Shop drawings saved.", drawingRun=run, topic="checks")
            remember(doc)
            return snapshot(doc)
        set_run(doc, result["run"])
        label = {"drawing": "Shop drawings", "motion": "Motion study", "harness": "Cable routing"}[
            op
        ]
        message(
            doc,
            label + " · Open the result to review the evidence.",
            cadRun=doc["run"],
            topic="electrical" if op == "harness" else "checks",
        )
    elif op in ("commands", "ack"):
        return workbench.commands(doc, args)
    elif op == "slice":
        from .print_bed import LocalPrintBed, desktop_print_bed

        return desktop_print_bed(
            LocalPrintBed(run=checked_run(doc, args["run"]), occurrences=args["items"])
        )
    elif op == "versions":
        from .project_versions import VersionRequest, project_versions

        if doc.get("board"):
            raise ValueError("Create variations from a native CAD project.")
        if doc.get("revision") != base:
            # Backfill the saved head for projects created by older Windows builds.
            if doc.get("revision"):
                raise ValueError("Reopen this project before comparing versions.")
            doc["revision"] = base
            remember(doc)
        if key.branch != "main":
            raise ValueError("Use History on the main branch for project variations.")
        return project_versions(VersionRequest(project=p, **args["request"]))
    elif op == "drawingResult":
        return review(checked_run(doc, args["run"]))
    elif op == "guide":
        from .make_guide import GuideTarget, make_guide_read

        return make_guide_read(GuideTarget(**scope, run=checked_run(doc, args["run"])))
    elif op in ("manufacture", "savePrepared"):
        run = checked_run(doc, args["run"])
        if op == "savePrepared":
            return workbench.save_prepared(doc, run, args)
        if run != doc.get("run"):
            raise ValueError("Reopen Manufacturing for the current model.")
        receipt = workbench.prepare_files(doc, run, args)
        message(
            doc,
            receipt.get("label", "Plate") + " · " + str(len(receipt["files"])) + " files prepared.",
            topic="make",
            fabricationRun=run,
        )
        remember(doc)
        return receipt
    elif op in ("parts", "partsCsv", "purchasing"):
        from .project_parts import LocalPartsRequest, desktop_parts

        bill = desktop_parts(
            LocalPartsRequest(run=checked_run(doc, args["run"]), refresh=args.get("refresh", False))
        )
        if op == "purchasing":
            settings = workbench.purchasing_settings(bill, args.get("settings"))
            return {**bill, "settings": settings}
        if op == "parts":
            return bill
        fields = [
            "item",
            "quantity",
            "method",
            "vendor",
            "sku",
            "ordered_units",
            "currency",
            "unit_minor",
            "total_minor",
            "basis",
            "product_url",
            "note",
        ]
        if rows := args.get("comparison"):
            if len(rows) > 50000 or not all(isinstance(r, dict) for r in rows):
                raise ValueError("Choose fewer options to export.")
            bill["items"] = rows
            fields = [
                "item",
                "quantity",
                "volume",
                "required",
                "method",
                "selected",
                "ordered_units",
                "unit_usd",
                "batch_usd",
                "days",
                "basis",
                "vendor",
                "sku",
                "product_url",
                "note",
            ]
        dst = Path(args["_path"])
        if dst.suffix.lower() != ".csv":
            raise ValueError("Choose a CSV file.")
        with tempfile.TemporaryDirectory(dir=dst.parent) as folder:
            tmp = Path(folder) / "parts.csv"
            with tmp.open("w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                writer.writerow(fields)
                for part in bill["items"]:
                    row = [part.get(k, "") for k in fields]
                    writer.writerow(
                        [
                            "'" + v
                            if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                            else v
                            for v in row
                        ]
                    )
            os.replace(tmp, dst)
        return {"saved": dst.name}
    elif op == "inspect":
        run = checked_run(doc, args["run"])
        name = args["name"]
        suffix = Path(name).suffix.lower()
        data = payload(run, name)
        if len(data) > 32 * 1024**2:
            raise ValueError("Save this large file to inspect it locally.")
        if suffix in (".png", ".jpg", ".jpeg", ".svg", ".glb", ".pdf"):
            return {"base64": base64.b64encode(data).decode()}
        if suffix in (".csv", ".txt", ".json", ".md", ".log", ".gcode", ".dxf"):
            return {
                "text": data[: 256 * 1024].decode("utf-8-sig", errors="replace"),
                "truncated": len(data) > 256 * 1024,
            }
        raise ValueError("Save this format to view it in its own application.")
    elif op == "handoff":
        from .api import outputs

        target = outputs() / "desktop" / "present.json"
        if not target.is_file() or target.is_symlink() or target.stat().st_size > 131072:
            return None
        data = json.loads(target.read_bytes())
        if data["updated"] <= args["since"]:
            return None
        run = token(data["run"])
        _, manifest = bundle(run)
        if run not in doc.get("runs", []) and (
            manifest.get("project") != p or manifest.get("branch", "main") != key.branch
        ):
            return None
        name = data["viewer_file"]
        if not name.endswith(".glb"):
            raise ValueError("This result needs a 3D model.")
        return {**data, "glb": base64.b64encode(payload(run, name)).decode()}
    elif op in ("inventory", "count", "mesh"):
        from .make import MakeRequest, make_action

        scope = (
            {"thread": p, "revision": board_view(p, {"op": "status"})["revision"]}
            if doc.get("board")
            else {"run": checked_run(doc, args["run"])}
        )
        if op == "count":
            return make_action(
                MakeRequest(op="count", item=args["item"], pieces=args.get("pieces"), **scope)
            )
        if op == "mesh":
            result = make_action(
                MakeRequest(
                    op="stl", target=args.get("target"), filename=args.get("filename"), **scope
                )
            )
            dst = Path(args["_path"])
            if dst.suffix.lower() != ".stl":
                raise ValueError("Choose an STL file.")
            data = payload(result["run"], "model.stl")
            with tempfile.TemporaryDirectory(dir=dst.parent) as folder:
                tmp = Path(folder) / "model.stl"
                tmp.write_bytes(data)
                os.replace(tmp, dst)
            return {"saved": dst.name, "bytes": len(data)}
        return make_action(MakeRequest(op="inventory", **scope))
    else:
        raise ValueError("Unknown action")
    remember(doc)
    return snapshot(doc)


PROVIDERS = {"codex": "ChatGPT", "claude": "Claude", "gemini": "Gemini"}


class DesktopSession:
    """One verified client per engine process. The file only remembers a preference."""

    def __init__(self):
        from .api import outputs

        self.preference = outputs() / "desktop" / "agent-choice.json"
        self.provider = None
        self.picture_task = None
        self.sync_task = None
        self.next_sync = 0

    def picture(self, args):
        # Loading and verifying large models can take time. Keep the bridge
        # available for user actions and allow at most one model in flight.
        from concurrent.futures import ThreadPoolExecutor

        key = args["project"], args.get("branch", "main"), args["picture"]
        if self.picture_task:
            prior, task = self.picture_task
            if not task.done():
                return {"pending": True}
            self.picture_task = None
            if key == prior:
                return task.result()
        worker = ThreadPoolExecutor(max_workers=1)
        self.picture_task = key, worker.submit(handle, args)
        worker.shutdown(wait=False)
        return {"pending": True}

    def background_sync(self, busy=()):
        from concurrent.futures import ThreadPoolExecutor

        from .sharing.library import settings, tick
        from .sharing.network import GrottoRequest, grotto_project
        from .windows_workbench import sync_saved

        if self.sync_task is not None:
            if not self.sync_task.done():
                return []
            prior, self.sync_task = self.sync_task, None
            return prior.result()
        if time.monotonic() < self.next_sync:
            return []
        account = grotto_project(GrottoRequest(action="account"))
        if account["state"] != "signed_in":
            return []
        uid = account["id"]
        auto = settings(uid).get("enabled")
        if busy and not auto:
            return []
        self.next_sync = time.monotonic() + (15 if auto else 90)
        worker = ThreadPoolExecutor(max_workers=1)
        self.sync_task = worker.submit(tick, uid, busy=busy) if auto else worker.submit(sync_saved)
        worker.shutdown(wait=False)
        return []

    def connect(self, name, login, notify):
        from .desktop_connection import verify

        self.provider = None
        if name not in PROVIDERS:
            raise ValueError("Choose a supported client.")
        from . import openai_key

        direct = name == "codex" and openai_key.active()
        title = "OpenAI API" if direct else PROVIDERS[name]
        if not direct and not client(name):
            return {
                "issue": "missing",
                "status": "Install "
                + {"codex": "Codex", "claude": "Claude Code", "gemini": "the Antigravity CLI"}[name]
                + " for Windows, then try again.",
            }
        if login and direct:
            return {"issue": "key", "status": "Remove the saved API key to use ChatGPT sign-in."}
        if login:
            try:
                sign_in(notify, name)
            except ValueError:
                return {
                    "issue": "login",
                    "status": "Sign-in did not finish. Try again or sign in through your Windows client.",
                }
        notify({"event": "status", "text": "Checking your " + title + " connection…"})
        try:
            result = asyncio.run(verify(name))
        except openai_key.KeyProblem as error:
            return {"issue": "key", "status": str(error)}
        except Exception as error:  # noqa: BLE001 - never display raw client diagnostics or identifiers
            why = str(error).lower()
            if codex_login_needed(why) or any(
                word in why
                for word in (
                    "sign in",
                    "sign into",
                    "login",
                    "unauthorized",
                    "401",
                    "token",
                    "authentication",
                    "logged in",
                )
            ):
                return {
                    "issue": "login",
                    "status": "Sign in to "
                    + title
                    + " to continue. Your projects are saved on this computer.",
                }
            return {
                "issue": "connection",
                "status": "Couldn’t reach "
                + title
                + ". Check your internet connection and try again. If this continues, sign in again.",
            }
        if result.get("issue"):
            return result
        notify({"event": "status", "text": "Checking Outpace tools…"})
        from .mcp import server

        if "outpace_connect" not in {t.name for t in asyncio.run(server.list_tools())}:
            raise ValueError(
                "The Outpace tools did not load. Restart the app or reinstall Outpace."
            )
        save(self.preference, {"client": name})
        self.provider = name
        return {**result, "provider": name, "connected": True}

    def dispatch(self, args, notify=chunk):
        action = args["action"]
        if action == "updates":
            return handle(args, notify)
        if action == "startup":
            from . import openai_key

            self.provider = None
            try:
                choice = json.loads(self.preference.read_bytes())
                if not isinstance(choice, dict):
                    choice = {}
            except (OSError, ValueError):
                choice = {}
            name = choice.get("client")
            return {
                "provider": name if name in PROVIDERS else "codex",
                # First use must offer the billing choice even if Codex is already signed in.
                "automatic": name in PROVIDERS and not choice.get("signed_out", False),
                "hasKey": openai_key.active(),
            }
        if action in ("activateKey", "removeKey"):
            from . import openai_key

            self.provider = None
            try:
                if action == "removeKey":
                    openai_key.remove()
                    return {
                        "status": "API key removed from this PC. Choose an account to continue."
                    }
                openai_key.activate(args.pop("key", None), args.get("model"))
            except openai_key.KeyProblem as error:
                return {"issue": "key" if openai_key.active() else "invalid", "status": str(error)}
            except (OSError, ValueError):
                return {"issue": "key", "status": "Couldn’t access Windows protected storage."}
            return self.connect("codex", False, notify)
        if action == "disconnect":
            self.provider = None
            from .desktop_workflow import desktop_sign_out

            desktop_sign_out()
            return {}
        if action in ("account", "signIn"):
            return self.connect(args["provider"], action == "signIn", notify)
        if not self.provider or (
            action == "chat" and args.get("provider") not in (self.provider, "demo")
        ):
            raise ConnectionRequired("Check your AI connection before continuing.")
        if action == "projectPicture":
            return self.picture(args)
        if action == "syncSaved":
            return self.background_sync(args.get("busy", ()))
        if action == "librarySettings" and "enabled" in args:
            self.next_sync = 0
        result = handle(args, notify)
        if isinstance(result, dict) and result.get("project") and action not in ("open", "view"):
            self.next_sync = min(self.next_sync, time.monotonic() + 1)
        if (
            action == "chat"
            and result.get("sendError")
            and (
                result["sendError"] == GUIDE_SIGN_IN
                or result.get("codexDrafts", {}).get(args.get("topic", "design"))
            )
        ):
            self.provider = None
            result["reconnect"] = True
        return result


class ConnectionRequired(Exception):
    pass


def main():
    session = DesktopSession()
    for raw in sys.stdin.buffer:
        try:
            request = json.loads(raw)
            if sys.argv[1:] == ["--turn"]:
                # The verified window owns the provider, never the submitted prompt.
                provider, request = request["provider"], request["request"]
                if provider not in PROVIDERS or request.get("action") != "chat":
                    raise ConnectionRequired("Check your AI connection before continuing.")
                session.provider = provider
            result = session.dispatch(request)
            print(json.dumps({"result": result}, allow_nan=False), flush=True)
        except ConnectionRequired as error:
            print(json.dumps({"error": str(error), "locked": True}), flush=True)
        except Exception as error:  # noqa: BLE001 - isolate errors at the RPC boundary
            print(json.dumps({"error": str(error)[:1300] or type(error).__name__}), flush=True)
        if sys.argv[1:] == ["--turn"]:
            break


if __name__ == "__main__":
    main()
