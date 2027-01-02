"""Project-scoped adapters for the same manufacturing and review tools as macOS."""

import json
import os
import re
import tempfile
import time
from pathlib import Path

from .api import outputs
from .revisions import Missing, Read, load


def revision(doc, args):
    scope = {"project": doc["project"], "branch": doc.get("branch", "main")}
    head = load(Read(**scope))["revision"]
    if head != args.get("revision"):
        raise ValueError("Reopen the latest saved revision first.")
    return {**scope, "revision": head}


def generate(doc, args):
    source = revision(doc, args)
    op = args["action"]
    if op == "drawing":
        from .drawings import Drawings, generate_drawing

        return generate_drawing(
            Drawings(source={"kind": "native", **source}, sheets=args["sheets"])
        )
    if op == "motion":
        from .native_motion import MotionCase, run

        return run(
            MotionCase(
                **source, tracks=args["tracks"], times_s=args["times"], clearance_mm=args["gap"]
            )
        )
    from .wiring import HarnessAssembly, harness_assembly

    return harness_assembly(HarnessAssembly(**source, wiring=args.get("wiring")))


def plate(doc, args):
    from .parts_plate import PartsPlate, prepare_parts_plate
    from .windows_ui import board_view, checked_run

    if doc.get("board"):
        key = doc["project"]
        current = board_view(key, {"op": "status"})["revision"]
        if current != args.get("step_revision"):
            raise ValueError("The STEP placement changed. Reopen the design.")
    else:
        key = checked_run(doc, args["run"])
        current = None
    write = args["action"] == "exportPlate"
    result = prepare_parts_plate(
        PartsPlate(
            run=key,
            step_revision=current,
            occurrences=args["items"],
            machine=args["machine"],
            export=write,
        )
    )
    if write:
        from .packages import sha

        receipt = result["receipt"]
        file = receipt["files"][0]
        src = outputs() / "desktop" / "manufacturing" / receipt["folder"] / file["filename"]
        dst = Path(args["_path"])
        if dst.suffix.lower() != ".3mf" or src.is_symlink():
            raise ValueError("Choose a 3MF file.")
        with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
            copy = Path(tmp) / "plate.3mf"
            copy.write_bytes(src.read_bytes())
            if sha(copy) != file["sha256"]:
                raise ValueError("Print plate changed. Rebuild before saving.")
            os.replace(copy, dst)
    return result


def trash(args=None):
    from .project_chat import ProjectChatLocation
    from .windows_ui import save

    path = outputs() / "desktop" / "file-trash.json"
    state = json.loads(path.read_bytes()) if path.is_file() else {"entries": []}
    if args:
        scope = ProjectChatLocation(project=args["project"], branch=args.get("branch", "main"))
        project = scope.project
        key = "design/" + project + "/" + scope.branch
        entries = [e for e in state["entries"] if e["id"] != key]
        if args["action"] == "trash":
            entries.append(
                {
                    "id": key,
                    "project": project,
                    "branch": scope.branch,
                    "title": args["title"][:160],
                    "deleted": time.time(),
                }
            )
        state["entries"] = entries
        save(path, state)
    return [e for e in state["entries"] if e["id"].startswith("design/")]


def commands(doc, args):
    import base64

    from .design_review import local_handle
    from .viewer import ViewStyle, mailbox, verified_view
    from .windows_ui import checked_run, payload, save, token

    if args["action"] == "ack":
        key = token(args["id"])
        f = mailbox() / (key + ".json")
        if f.is_file():
            save(
                f.with_suffix(".receipt"),
                {
                    "id": key,
                    "status": "applied" if args["ok"] else "failed",
                    "message": str(args.get("message", ""))[:200],
                },
            )
            f.unlink(missing_ok=True)
        return {}
    directory = mailbox()
    for path in sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            key = token(path.stem)
            if path.is_symlink() or path.stat().st_size > 1000000:
                continue
            item = json.loads(path.read_bytes())
            op = item["action"]
            if item["id"] != key or time.time() - item["created"] > 300:
                continue
            if op in ("style", "highlight"):
                if item["run"] != doc.get("run"):
                    continue
                checked_run(doc, item["run"])
                if op == "style":
                    ViewStyle.model_validate({"run": item["run"], **item["style"]})
                return item
            if op not in ("open", "compare"):
                continue
            views = (
                [item["target"]]
                if op == "open"
                else [item["report"][k] for k in ("baseline", "candidate")]
            )
            models = []
            for view in views:
                run = token(view["run"])
                _, manifest, official = verified_view(local_handle(run))
                if run not in doc.get("runs", []) and (
                    manifest.get("project") != doc["project"]
                    or manifest.get("branch", "main") != doc.get("branch", "main")
                ):
                    break
                if view["manifest_sha256"] != official["manifest_sha256"]:
                    break
                models.append(base64.b64encode(payload(run, official["viewer_file"])).decode())
            if len(models) == len(views):
                return {**item, "models": models}
        except (KeyError, ValueError, TypeError, OSError, Missing):
            continue
    return None


def sync_saved():
    """Run only explicit per-device subscriptions for the connected account."""
    from .sharing.network import GrottoRequest, grotto_project
    from .sharing.service import SharingRequest, listed, project_share

    links = [
        item
        for item in listed()["projects"]
        if item.get("auto_sync") is True and item.get("state") == "synced"
    ]
    if not links:
        return []
    account = grotto_project(GrottoRequest(action="account"))
    if account["state"] != "signed_in" or not account.get("id"):
        return []
    changes = []
    for item in links:
        if item.get("uid") != account["id"]:
            continue
        try:
            result = project_share(
                SharingRequest(
                    action="sync", repo=item["repo"], account_id=account["id"], confirm=True
                )
            )
            state = "received" if result.get("received_changes") else result["state"]
        except (OSError, ValueError, RuntimeError):
            state = "paused"
        if state != "current":
            changes.append(
                {"project": item["project"], "branch": item.get("branch", "main"), "state": state}
            )
    return changes


def purchasing_settings(bill, change=None):
    """Use the native Mac price preferences and per-version supplier links."""
    from .store_prices import SUPPORTED, preferences

    directory = outputs() / "desktop"
    path = directory / "supplier-links" / (bill["run"] + ".json")
    links = json.loads(path.read_bytes()) if path.is_file() else {}
    if change is not None:
        if "enabled" in change:
            enabled = set(change["enabled"])
            if not enabled <= SUPPORTED:
                raise ValueError("Choose supported suppliers.")
            dest = directory / "supplier-preferences.json"
            payload = {"enabled": sorted(enabled)}
        else:
            key = change["item"]
            if not any(row["id"] == key for row in bill["items"]):
                raise ValueError("Reopen Purchasing for the current part.")
            sku = change["sku"].strip()
            if sku:
                if change["vendor"] not in SUPPORTED or not re.fullmatch("[A-Za-z0-9-]{1,48}", sku):
                    raise ValueError("Choose a supported supplier and enter a valid SKU.")
                links[key] = {"vendor": change["vendor"], "sku": sku}
            else:
                links.pop(key, None)
            dest, payload = path, links
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            new = Path(tmp) / "settings.json"
            new.write_text(json.dumps(payload), encoding="utf8")
            os.replace(new, dest)
    return {"stores": sorted(SUPPORTED), "enabled": sorted(preferences()), "links": links}


def prepare_files(doc, run, args):
    from .make_guide import GuideTarget, make_guide_read
    from .manufacture import Export, export_manufacturing_files

    scope = {"project": doc["project"], "branch": doc.get("branch", "main"), "run": run}
    report = make_guide_read(GuideTarget(**scope))
    if args.get("revision") != report["revision"]:
        raise ValueError("The CAD version changed. Reopen Manufacturing.")
    if args.get("plate"):
        from .guide_plate import MakePlate, prepare_make_plate

        result = prepare_make_plate(
            MakePlate(
                **scope,
                revision=report["revision"],
                profile=args["profile"],
                occurrences=args["items"],
            )
        )
    else:
        result = export_manufacturing_files(Export(**scope, choice=args["choice"]))
    doc.setdefault("fabrication", []).append({k: v for k, v in result.items() if k != "paths"})
    return result


def save_prepared(doc, run, args):
    from .packages import sha

    folder, name = args["folder"], args["name"]
    receipt = next(
        (r for r in doc.get("fabrication", []) if r["run"] == run and r["folder"] == folder), None
    )
    entry = next((e for e in (receipt or {}).get("files", []) if e["filename"] == name), None)
    root = outputs() / "desktop" / "manufacturing"
    src = root / folder / name
    dst = Path(args["_path"])
    if (
        not entry
        or not re.fullmatch("[0-9a-f]{32}", folder)
        or Path(name).name != name
        or src.parent.parent != root
        or src.resolve() != src
        or src.suffix.lower()
        not in {".form", ".3mf", ".stl", ".step", ".pdf", ".csv", ".dxf", ".zip", ".svg"}
        or dst.suffix.lower() != src.suffix.lower()
    ):
        raise ValueError("Choose an original manufacturing file and keep its extension.")
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        import shutil

        file = Path(tmp) / name
        shutil.copyfile(src, file)
        if sha(file) != entry["sha256"]:
            raise ValueError("Manufacturing file changed. Prepare it again.")
        os.replace(file, dst)
    return {"saved": dst.name, "bytes": entry["bytes"]}
