"""Read a single native chat replay. Never write to its workspace or invoke CAD."""

import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile


def read(path):
    return json.loads(path.read_bytes())


def review(path):
    with ZipFile(path) as archive:
        hashes = json.loads(archive.read("sha256.json"))
        names = archive.namelist()
        if set(names) != set(hashes) | {"sha256.json"} or len(names) != len(set(names)):
            raise ValueError("Unexpected or duplicate offline review entries")
        for file, expected in hashes.items():
            digest = hashlib.sha256()
            with archive.open(file) as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(f"Review entry differs from index at {file}")
        status = json.loads(archive.read("review-status.json"))
        return {
            "package": path.parent.name,
            "indexed_files_checked": len(hashes),
            "run": status["run"],
            "brief_changed": status.get("brief_changed"),
            "wiring": "diagram.svg" in hashes,
            "supplier_fit": "supplier-fit.json" in hashes,
            "motion_cases": sum(n.endswith("/motion.json") for n in names),
            "latest_audit": json.loads(archive.read(status["latest_audit"]))["report"]
            if status.get("latest_audit")
            else None,
        }


def report(workspace):
    (trace,) = workspace.glob("desktop/traces/*.jsonl")
    events = list(map(json.loads, trace.read_text().splitlines()))
    start = events[0]
    # Native startup can create an empty draft before the replay starts.
    (history,) = (
        f
        for f in workspace.glob("desktop/conversations/*/main.json")
        if f.parent.name == start["project"]
    )
    chat = read(history)
    if start["event"] != "request" or start["project"] != chat["project"]:
        raise ValueError("Trace belongs to another project")
    elapsed = datetime.fromisoformat(events[-1]["time"]) - datetime.fromisoformat(start["time"])
    users = [m["text"] for m in chat["messages"] if m["role"] == "user"]
    calls = [e for e in events if e["event"] == "tool_finish"]
    completed = {e["call_id"] for e in calls if e.get("call_id")}
    errors = [e.get("text") or "Turn error" for e in events if e["event"] == "error"]
    replies = [e for e in events if e["event"] == "steer_reply" and e["accepted"]]
    runs = []
    for path in sorted(
        (workspace / "v2").glob("*/manifest.json"), key=lambda p: p.stat().st_mtime_ns
    ):
        manifest = read(path)
        if manifest.get("project") != chat["project"] or manifest.get("status") != "preview":
            continue
        row = {
            k: manifest.get(k)
            for k in (
                "run",
                "label",
                "revision",
                "iteration_phase",
                "solids",
                "interference_count",
                "supplier",
            )
        }
        row["brief"] = (manifest.get("brief_checks") or {}).get("status")
        if (path.parent / "linked.json").is_file():
            detail = read(path.parent / "linked.json")
            row["detail"] = {
                "links": list(detail["links"]),
                "product_solids": detail["product.step"]["solids"],
                "scene_solids": detail["scene.step"]["solids"],
                "supplier_solids": sum(bool(v["instance"]) for v in detail["instances"].values()),
                "asset_digests": list(detail["sources"]),
            }
        runs.append(row)
    packages = [
        review(f)
        for f in (workspace / "v2").glob("*/review.zip")
        if re.fullmatch("[0-9a-f]{32}", f.parent.name)
    ]
    return {
        "project": chat["project"],
        "provider": start["provider"],
        "model": start["model"],
        "elapsed_s": round(elapsed.total_seconds(), 1),
        "turn_finished": events[-1]["event"] == "done" and not errors,
        "errors": errors,
        "unfinished_tools": [
            e["tool"]
            for e in events
            if e["event"] == "tool_start" and e.get("call_id") and e["call_id"] not in completed
        ],
        "initial_prompt": users[0] if users else None,
        "user_messages": len(users),
        "steering_replies": len(replies),
        "one_prompt": len(users) == 1
        and not replies
        and not start.get("base")
        and sum(e["event"] == "request" for e in events) == 1,
        "choices_offered": sum(e["event"] == "provisional_choice" for e in events),
        "tools": Counter(e["tool"] for e in calls),
        "failures": [
            {"tool": e["tool"], "reason": e.get("reason")}
            for e in calls
            if e["outcome"] == "failed"
        ],
        "invalid_feature_plans": sum(
            m.get("work", {}).get("tool") == "feature_plan"
            and "Repair before building" in m["text"]
            for m in chat["messages"]
        ),
        "viewed": chat.get("viewedRun"),
        "options": [o["id"] for o in chat.get("options", [])],
        "previews": runs,
        "reviews": packages,
    }


if __name__ == "__main__":
    result = report(Path(sys.argv[1]))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result["one_prompt"] or not result["turn_finished"]:
        raise SystemExit(2)
