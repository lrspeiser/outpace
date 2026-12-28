"""Read only the two pinned snapshots. Never check out a review branch to diff it."""

import base64
import io
import json
from collections import Counter
from zipfile import ZipFile

from grotto_sdk.crypto import sha

from ..project_versions import affected, delta
from ..revisions import Read, load
from . import collaboration as work
from .github import Changed


def differences(left, right, baseline=None):
    """Pair edits by stable message id. Never pair unrelated appends by line number."""
    old = (baseline or {}).get("sent", {})
    match = Counter(work.message_hash(m) for m in right)
    only = []
    for m in left:
        digest = work.message_hash(m)
        if match[digest]:
            match[digest] -= 1
        else:
            only.append(m)
    return only, {
        m["chatID"]
        for m in only
        if m.get("chatID") and m["chatID"] in old and old[m["chatID"]] != work.message_hash(m)
    }


def compare_chat(a, b, baseline):
    x, y = (d.get("messages", []) for d in (a, b))
    one, i = differences(x, y, baseline)
    two, j = differences(y, x, baseline)

    def line(m):
        user = m.get("sharedAuthor") or ("You" if m.get("role") == "user" else "Outpace")
        return (
            str(user)
            + " · "
            + str(m.get("text") or m.get("resultTitle") or "Attached result")[:1200]
        )

    rows = []
    index = {m.get("chatID"): n for n, m in enumerate(two) if m.get("chatID")}
    used = set()
    for msg in one:
        key = msg.get("chatID")
        if key in index:
            n = index[key]
            used.add(n)
            rows.append(
                {
                    "path": "Same message edited on both sides"
                    if key in i & j
                    else "Message changed",
                    "before": line(msg),
                    "after": line(two[n]),
                    "conflict": key in i & j,
                }
            )
        else:
            rows.append({"path": "Chat · only on this Mac", "before": line(msg), "after": ""})
    rows.extend(
        {"path": "Chat · only in shared copy", "before": "", "after": line(m)}
        for n, m in enumerate(two)
        if n not in used
    )
    return rows


def model(doc, key, archive=None):
    from ..project_archive import read_archive

    chat = doc.get("chat") or {}
    options = chat.get("options", [])
    runs = doc.get("runs", {})
    ids = [o["id"] for o in options if o.get("id") in runs]
    view = chat.get("viewedRun")
    run = (view if view in ids else ids[-1]) if ids and not chat.get("applied") else None
    rev = doc.get("revision")
    data = {}

    def asset(name, digest):
        if archive is None:
            body = work.local(f"v2/{run}/{name}").read_bytes()
        else:
            body = archive.read(digest)
        if sha(body) != digest:
            raise Changed("A preview changed. Sync again before choosing a copy.")
        return body

    if run:
        manifest = json.loads(asset("manifest.json", runs[run]))
        # Revision builds keep ownership in the checked provenance file.
        owner = work.result_owner(manifest, lambda digest: asset("provenance.json", digest))
        if owner != key or manifest.get("run") != run:
            raise Changed("Preview does not belong to this project")
        files = manifest["sha256"]
        if "source.json" in files:
            data["source"] = json.loads(asset("source.json", files["source.json"]))
        if "command.json" in files:
            data["metadata"] = json.loads(asset("command.json", files["command.json"])).get(
                "metadata"
            )
    elif rev:
        if archive is None:
            record = load(Read(project=key, revision=rev))
        else:
            with ZipFile(io.BytesIO(archive.read(key + ".mccad"))) as history:
                index, _, records, _ = read_archive(history, None)
                if index.project != key or index.head != rev:
                    raise Changed("Shared design history changed")
                record = records[-1]
        data = {k: record.get(k) for k in ("source", "metadata")}
    return data, run or rev


def describe_change(row, before, after):
    """Put dimensions next to the previews. Never assign units to a raw parameter."""
    fields = row["path"].strip("/").split("/")
    if len(fields) != 6 or fields[:3] != ["source", "graph", "features"]:
        return
    name, kind, index = fields[3:]
    if kind not in {"size", "origin"} or index not in {"0", "1", "2"}:
        return
    axis = "XYZ"[int(index)]
    label = name.replace("_", " ")
    what = "position" if kind == "origin" else "size"
    row["path"] = f"{label[:1].upper() + label[1:]} · {what} along {axis}"
    for side, data in (("before", before), ("after", after)):
        graph = (data.get("source") or {}).get("graph") or {}
        if graph.get("unit") == "mm" and row[side] != "absent":
            row[side] += " mm"


def review(sync):
    sync.key()
    local = sync.local
    pin = local.get("conflict") or {}
    marker = sync.header["marker"]
    if not pin or marker != pin["remote"]:
        raise Changed("New shared edits arrived. Sync again to review both copies.")
    p, b = local["project"], local["branch"]
    left = work.capture(p, b, local["include"])
    if work.marker(left) != pin["local"]:
        raise Changed("This Mac has newer edits. Sync again to review both copies.")
    path = work.local("sharing/saved/" + marker + ".outpace")
    raw = path.read_bytes()
    right = work.inspect(raw, marker)
    if (right["project"], right["branch"]) != (p, b):
        raise Changed("The shared copy belongs to a different project")
    result = []
    bases = local.get("design_markers") or {}
    with ZipFile(io.BytesIO(raw)) as archive:
        for key in sorted(
            left["designs"].keys() | right["designs"].keys(), key=lambda k: (k != p, k)
        ):
            a, both = (side["designs"].get(key, {}) for side in (left, right))
            x, y = (d.get("chat") or {} for d in (a, both))
            one, two = (
                {
                    k: v
                    for k, v in d.items()
                    if k
                    not in ("messages", "viewedRun", "turn", "options", "optionsTurn", "revision")
                }
                for d in (x, y)
            )
            messages = compare_chat(x, y, (local.get("chat_bases") or {}).get(key))
            rows = delta(one, two, "/Project") + delta(
                a.get("workflow", {}), both.get("workflow", {}), "/Environment"
            )
            before, ref = model(a, key)
            after, other = model(both, key, archive)
            cad = delta(before, after, "", 121)
            # Surface the part envelope before secondary feature locations.
            cad.sort(key=lambda row: "/size/" not in row["path"])
            for row in cad[:120]:
                row["focus"] = sorted(affected(before, row["path"]) | affected(after, row["path"]))[
                    :60
                ]
                describe_change(row, before, after)
            for name in ("sketches", "runs", "receipts"):
                if a.get(name) != both.get(name):
                    if name == "runs" and cad and len(a.get(name, {})) == len(both.get(name, {})):
                        continue
                    rows.append(
                        {
                            "path": {
                                "sketches": "Drawings",
                                "runs": "CAD and results",
                                "receipts": "Saved checks",
                            }[name],
                            "before": str(len(a.get(name, []))) + " saved",
                            "after": str(len(both.get(name, []))) + " saved",
                        }
                    )
            if x.get("options", []) != y.get("options", []):
                rows.append(
                    {
                        "path": "Design options",
                        "before": ", ".join(
                            o.get("label", "Preview") for o in x.get("options", [])
                        )[:500],
                        "after": ", ".join(o.get("label", "Preview") for o in y.get("options", []))[
                            :500
                        ],
                    }
                )
            base = bases.get(key)
            changed = [
                work.design_markers({"designs": {key: d}})[key] != base if d else bool(base)
                for d in (a, both)
            ]
            if not any(changed) and not rows and not messages and not cad:
                continue
            item = {
                "title": x.get("title") or y.get("title") or key,
                "project": key,
                "both": bool(base and all(changed)),
                "local": ref,
                "remote": other,
                "rows": cad[:120] + messages[:60] + rows[:100],
                "limited": len(messages) > 60 or len(cad) > 120 or len(rows) > 100,
                "counts": [len(x.get("messages", [])), len(y.get("messages", []))],
            }
            if len(result) == 0 and other and other in both.get("runs", {}):

                def checked(digest):
                    body = archive.read(digest)
                    if sha(body) != digest:
                        raise Changed("Shared preview changed")
                    return body

                files = json.loads(checked(both["runs"][other]))["sha256"]
                if (
                    "assembly.glb" in files
                    and archive.getinfo(files["assembly.glb"]).file_size <= 6_000_000
                ):
                    item["shared_glb"] = base64.b64encode(checked(files["assembly.glb"])).decode(
                        "ascii"
                    )
            result.append(item)
    return {
        "state": "review",
        "local_marker": pin["local"],
        "remote_marker": marker,
        "designs": result,
    }
