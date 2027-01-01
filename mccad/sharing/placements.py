"""Portable STEP source, committed placements and chat. Never copy a cache or running job."""

import json
import os
import re
from contextlib import ExitStack
from zipfile import ZipFile

from grotto_sdk.crypto import encode, sha

from ..design_workflow import WorkflowProject, empty
from ..studio.session import root
from .github import Changed

FORMAT = "outpace.placement.1"


def chat_id(thread):
    if os.name == "nt":
        return thread
    return "step-" + sha(str(root() / thread).encode())[:32]


def chat_file(thread):
    from .collaboration import local

    base = "desktop" if os.name == "nt" else "placement-chats/desktop"
    return local(f"{base}/conversations/{chat_id(thread)}/main.json")


def studio_file(relative):
    path = root() / relative
    if path.resolve() != path or not path.is_relative_to(root()):
        raise ValueError("Unsafe STEP project folder")
    return path


def available(thread):
    return (
        bool(re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", thread))
        and studio_file(f"boards/{thread}/state.json").is_file()
    )


def check(info):
    if not (
        re.fullmatch("[0-9a-f]{32}", info["source"])
        and re.fullmatch("[0-9a-f]{64}", info["sha"])
        and isinstance(info["title"], str)
        and isinstance(info["offsets"], dict)
        and isinstance(info["history"], list)
        and isinstance(info["revision"], int)
        and isinstance(info.get("wires", []), list)
        and set(info) - {"wires"}
        == {"source", "sha", "revision", "title", "offsets", "history", "updated_at"}
    ):
        raise ValueError("Invalid shared STEP placement")
    for delta in info["offsets"].values():
        if (
            not isinstance(delta, list)
            or len(delta) != 3
            or not all(isinstance(x, (int, float)) and abs(x) < 1e9 for x in delta)
        ):
            raise ValueError("Invalid placement offset")


def capture(thread):
    from .collaboration import chat_document

    state = json.loads(studio_file(f"boards/{thread}/state.json").read_bytes())
    info = {
        k: state[k]
        for k in ("source", "sha", "revision", "title", "offsets", "history", "updated_at")
    }
    if state.get("wires"):
        info["wires"] = state["wires"]
    check(info)
    file = chat_file(thread)
    chat = json.loads(file.read_bytes()) if file.exists() else {}
    if chat and (
        chat.get("project") != chat_id(thread) or (os.name == "nt" and not chat.get("board"))
    ):
        raise Changed("A different project already uses this name")
    doc = chat_document(
        {
            "project": thread,
            "branch": "main",
            "title": info["title"],
            "messages": chat.get("messages", []),
        }
    )
    return {
        "format": FORMAT,
        "project": thread,
        "branch": "main",
        "include": False,
        "designs": {
            thread: {
                "placement": info,
                "chat": doc,
                "workflow": empty(WorkflowProject(project=thread)),
                "revision": None,
                "runs": {},
                "sketches": {},
                "receipts": {},
            }
        },
    }


def apply(data, bundle, stamp, expected, destination, reader):
    from ..studio.board import board_lock
    from .collaboration import local, marker, replace, restore_chat

    thread = bundle["project"]
    doc = bundle["designs"][thread]
    info = doc["placement"]
    check(info)
    file = chat_file(thread)
    source = studio_file("imports/" + info["source"] + ".step")
    from . import packed

    with ZipFile(packed.reader(data)) as z:
        if z.getinfo(info["sha"]).file_size > 512 * 1024**2:
            raise ValueError("STEP exceeds the workspace limit")
        body = z.read(info["sha"])
    if sha(body) != info["sha"]:
        raise ValueError("Damaged shared STEP source")
    state = studio_file(f"boards/{thread}/state.json")
    with board_lock(thread), ExitStack() as undo:
        prior = json.loads(file.read_bytes()) if file.exists() else {}
        if state.exists():
            current = marker(capture(thread))
            if current == stamp:
                return
            old = json.loads(state.read_bytes())
            if (
                not destination
                or current != expected
                or old["sha"] != info["sha"]
                or (old.get("job") or {}).get("status") == "checking"
            ):
                raise Changed("Local STEP placement changed. Keep both versions.")
        elif prior or destination:
            raise Changed("Local STEP project is missing or the name is already used")
        if source.exists():
            if sha(source.read_bytes()) != info["sha"]:
                raise Changed("Different local STEP source with this ID")
        else:
            replace(source, body, undo)
        chat = restore_chat(doc, thread, "main", stamp, prior, reader=reader)
        chat["project"] = chat_id(thread)
        if os.name == "nt":
            chat.update(board=True, updated=info["updated_at"])
        replace(file, encode(chat), undo)
        replace(state, encode(dict(info, job=None)), undo)
        replace(
            local("desktop/shared-arrival"),
            encode({"project": thread, "branch": "main", "generation": stamp}),
            undo,
        )
        undo.pop_all()
