"""Read original chat artifacts and export an offline, read-only review."""

import hashlib
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import Field

from .api import outputs
from .chat_iterations import ChatPreview, Token, project_chat_preview
from .delivery import signed_bytes
from .design_review import local_handle
from .design_workflow import FileID, WorkflowProject, blob, workflow_read
from .make_guide import GuideTarget, snapshot
from .packages import Artifact, artifact, publish_files, verified_manifest
from .project_chat import ProjectChatRead, saved_project_chat
from .travel import Motion, require_solver, run_sweep


class ChatArtifact(ChatPreview):
    name: Annotated[str, Field(pattern="^[a-z][a-z0-9_.-]{0,80}$")]
    offset: int = Field(ge=0, default=0)
    limit: int = Field(ge=1, le=65536, default=65536)


class Export(ChatPreview):
    references: list[FileID] = Field(default_factory=list, max_length=8)
    include_chat: bool = True
    motion_runs: list[Token] = Field(default_factory=list, max_length=16)


def project_chat_artifact(request: ChatArtifact) -> dict[str, object]:
    """Read an original preview file by visible chat run ID, preserving its recorded digest. No rebuild or approval."""
    project_chat_preview(request)
    return artifact(
        Artifact(
            handle=local_handle(request.run),
            name=request.name,
            offset=request.offset,
            limit=request.limit,
        )
    )


def project_review_export(request: Export) -> dict[str, object]:
    """Create a local offline ZIP of the chosen CAD, guide, decisions and conversation. Only specify references you are allowed to share. Conversation can contain excerpts. Never sends files."""
    chosen = project_chat_preview(request)
    root, manifest, *_ = verified_manifest(local_handle(request.run))
    key = {"project": request.project, "branch": request.branch}
    state = workflow_read(WorkflowProject(**key))
    rows = {r["id"]: r for r in state.get("attachments", [])}
    if set(request.references) - rows.keys():
        raise ValueError("Select references attached to this project")
    messages = (
        (saved_project_chat(ProjectChatRead(**key)) or {}).get("messages", [])
        if request.include_chat
        else []
    )
    conversation = [
        {
            k: m[k]
            for k in (
                "role",
                "text",
                "visual",
                "topic",
                "recorded_at",
                "iteration",
                "cadRun",
                "research",
                "guideReady",
                "diagram",
            )
            if k in m
        }
        for m in messages
    ]
    info = {
        k: state.get(k)
        for k in ("brief_version", "review", "decision", "decision_answers", "notes")
    }
    guide = None
    if not manifest.get("iteration_phase"):
        data = snapshot(GuideTarget(**key, run=request.run), read_printer=False)
        guide = {
            k: data.get(k)
            for k in (
                "revision",
                "guide",
                "partial",
                "stale",
                "items",
                "saved_at",
                "draft_updated_at",
            )
        }

    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode()

    with TemporaryDirectory(dir=outputs() / "v2") as folder:
        dest = Path(folder)
        with ZipFile(dest / "review.zip", "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
            hashes = {}

            def add(name, content):
                hashes[name] = hashlib.sha256(content).hexdigest()
                z.writestr(name, content)

            for name in (
                "assembly.step",
                "assembly.glb",
                "source.json",
                "plan.json",
                "bom.csv",
                "brief-check-plan.json",
                "brief-checks.json",
                "properties.json",
                "provenance.json",
            ):
                if name in manifest["sha256"]:
                    add(name, signed_bytes(root, manifest, name))
            add("selection.json", encode(chosen))
            add("conversation.json", encode(conversation))
            add("decisions.json", encode(info))
            if guide:
                add("guide.json", encode(guide))
            for rid in sorted(set(request.references)):
                row = rows[rid]
                content = blob(row).read_bytes()
                if hashlib.sha256(content).hexdigest() != rid:
                    raise ValueError("Attachment changed")
                add("references/" + rid + row["extension"], content)
            automatic, status, latest = review_files(add, encode, root, manifest, messages, state)
            checks = []
            for motion_id in dict.fromkeys([*request.motion_runs, *automatic]):
                motion_root, case, *_ = verified_manifest(local_handle(motion_id))
                if (
                    case.get("status") != "preview_motion"
                    or case.get("selected") != request.run
                    or case.get("step_sha256") != manifest["sha256"]["assembly.step"]
                ):
                    raise ValueError("Only include motion runs on this exact preview")
                links = []
                for item in ("motion-case.json", "motion.json", "witness.svg"):
                    if item in case["sha256"]:
                        name = f"motion/{motion_id}/{item}"
                        add(name, signed_bytes(motion_root, case, item))
                        links.append(
                            f'<img src="{name}" width="100%" alt="Overlap section">'
                            if item.endswith(".svg")
                            else f'<a href="{name}">{item}</a>'
                        )
                checks.append(
                    "<p><b>"
                    + escape(motion_receipt(case)["summary"])
                    + "</b><br>"
                    + " · ".join(links)
                    + "</p>"
                )
            page = [
                """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Outpace review</title>
<style>body{font:17px/1.45 system-ui;color:#dae7ec;background:#10191e;margin:4% auto;padding:0 5%;max-width:900px;overflow-wrap:anywhere}a,b,h2{color:#62dbca}p,article{white-space:pre-wrap;background:#17262d;padding:16px;border-radius:9px}iframe{width:100%;height:450px;border:0}</style>
<h1>Outpace · CAD review</h1>Preview only · Physical operation unverified""",
                "<p>"
                + escape(str(manifest.get("label", request.run)))
                + " · "
                + request.run
                + "<br>STEP SHA-256 "
                + hashes.get("assembly.step", "unavailable")
                + "</p>",
                overview(status, latest),
                "<h2>Files</h2>",
                " · ".join(f'<a href="{escape(n)}">{escape(n)}</a>' for n in hashes),
                "<h2>Checks</h2>",
            ]
            if "diagram.svg" in hashes:
                page.append(
                    '<h2>Conceptual wiring</h2><img alt="Proposed connections" src="diagram.svg" width="100%">'
                )
            page.extend(checks)
            for c in (manifest.get("brief_checks") or {}).get("checks", []):
                page.append(
                    "<p><b>"
                    + escape(c["status"] + " · " + c["label"])
                    + "</b><br>"
                    + escape(c["detail"])
                    + "</p>"
                )
            if guide and guide.get("guide"):
                page.append(
                    "<h2>Assembly · " + ("partial" if guide["partial"] else "draft") + "</h2>"
                )
                for limit in guide["guide"].get("limits", []):
                    page.append("<p>" + escape(limit) + "</p>")
                for i, step in enumerate(guide["guide"]["steps"], 1):
                    page.append(
                        f"<article><b>{i} · "
                        + escape(step["title"])
                        + "</b><br>"
                        + escape(step["action"])
                        + "<br>"
                        + escape(step["check"])
                        + "<br>"
                        + escape(", ".join(step.get("occurrences") or step["items"]))
                        + "</article>"
                    )
            page.append("<h2>Conversation</h2>")
            for m in conversation:
                page.append(
                    "<p><b>"
                    + escape(m.get("role", ""))
                    + (" · " + escape(m["cadRun"][:8]) if m.get("cadRun") else "")
                    + (" · Other version" if m.get("cadRun") and m["cadRun"] != request.run else "")
                    + "</b><br>"
                    + escape(m.get("text", ""))
                    + "</p>"
                )
                if m.get("visual"):
                    policy = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">"""
                    page.append(
                        '<iframe sandbox="allow-scripts" srcdoc="'
                        + escape(policy + m["visual"])
                        + '"></iframe>'
                    )
            add("index.html", "".join(page).encode())
            z.writestr("sha256.json", encode(hashes))
        with ZipFile(dest / "review.zip") as archive:
            for name, expected in hashes.items():
                with archive.open(name) as entry:
                    if hashlib.file_digest(entry, "sha256").hexdigest() != expected:
                        raise ValueError(f"Offline review failed verification at {name}")
        return publish_files(
            dest,
            {
                "status": "review_copy",
                "name": "review.zip",
                "selected": request.run,
                "revision": manifest.get("revision"),
                "step_sha256": hashes.get("assembly.step"),
            },
        )


class PreviewMotion(ChatPreview):
    motion: Motion
    resume: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}[.][0-9a-f]{64}$")


def project_chat_motion(request: PreviewMotion) -> dict[str, object]:
    """Sweep the exact original STEP of a visible chat preview. Check explicit joints, nested slides and keepouts without creating a revision. A clear sweep does not establish working hardware."""
    require_solver()
    project_chat_preview(request)
    root, manifest, *_ = verified_manifest(local_handle(request.run))
    record = {
        "revision": manifest["revision"],
        "plan": json.loads(signed_bytes(root, manifest, "plan.json")),
    }
    return run_sweep(request, record, (root, manifest))


def motion_receipt(result):
    m = result["motion"]
    witness = m.get("witness") or {}
    summary = {
        "clear": "Nominal sweep clear",
        "unresolved": "Motion unresolved",
        "blocked": "Clearance blocked",
    }[m["status"]]
    if pair := witness.get("pair"):
        summary += " · " + " × ".join(pair)
    if "at" in witness:
        summary += f" at {witness['at']:.4g} {m.get('unit', '')}"
    if interval := witness.get("pair_first_gap_loss"):
        summary += f" · this pair first loses required gap between {interval[0]:.6f} and {interval[1]:.6f} {m.get('unit', '')}"
    if "overlap_mm3" in witness:
        summary += (
            f" · {witness['overlap_mm3']:.4g} mm³ overlap"
            if witness["overlap_mm3"]
            else f" · {witness['gap_mm']:.4g} mm gap"
        )
    return {
        "summary": summary,
        **{k: v for k, v in m.items() if k not in ("moving", "dynamics", "status")},
        "run": result["selected"],
        "motion_run": result.get("run"),
        "revision": result["revision"],
    }


def table(rows):
    import csv
    import io

    out = io.StringIO()
    writer = csv.writer(out)
    for row in rows:
        writer.writerow(
            [
                (
                    "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                )
                for v in row
            ]
        )
    return out.getvalue().encode()


def electrical_review(diagram, occurrences):
    """Draw exactly the posted edges. Never infer a physical termination from a concept."""
    nodes = {row["label"]: row for row in diagram["blocks"]}
    issues = []
    lines = [
        [
            "source function",
            "source CAD",
            "port",
            "branch",
            "target function",
            "target CAD",
            "port",
            "signal",
            "status",
        ]
    ]
    drawing = []
    for i, link in enumerate(diagram["links"]):
        left, right = link["source"], link["target"]
        a, b = nodes[left], nodes[right]
        status = []
        for node in (a, b):
            if node.get("occurrence") not in occurrences:
                status.append(node["label"] + " unbound")
            elif node.get("proposed_mount"):
                status.append(node["label"] + " mount proposed")
        if not link.get("source_port") or not link.get("target_port"):
            status.append("terminals open")
        if status:
            issues.append({"pair": [left, right], "open": status})
        lines.append(
            [
                a.get("function_id") or left,
                a.get("occurrence"),
                link.get("source_port"),
                link.get("branch"),
                b.get("function_id") or right,
                b.get("occurrence"),
                link.get("target_port"),
                link["signal"],
                ", ".join(status) or "proposed",
            ]
        )
        y = i * 54 + 40
        for x, text in [(10, left), (810, right)]:
            drawing.append(
                f'<rect x="{x}" y="{y - 24}" width="380" height="38" rx="6" fill="#d3eee9"/><text x="{x + 190}" y="{y}">{escape(text)}</text>'
            )
        drawing.append(
            f'<path d="M390 {y}h420l-10 -5v10l10 -5" stroke="#106560" fill="#106560"/><text x="600" y="{y - 6}">{escape(link["signal"])}</text>'
        )
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="{len(drawing) * 18 + 30}" font-family="sans-serif" font-size="11" text-anchor="middle"><rect width="100%" height="100%" fill="white"/>{"".join(drawing)}</svg>'
    return table(lines), svg.encode(), issues


def review_files(add, encode, root, manifest, messages, state):
    from .project_parts import json_file, result_parts

    run = manifest["run"]
    home = outputs() / "review-index" / run
    current = state.get("brief_version")
    index = (
        json.loads((home / "sources.json").read_bytes()) if (home / "sources.json").exists() else {}
    )
    if index:
        add("sources.json", encode(index))
    evidence = {
        "run": run,
        "revision": manifest.get("revision"),
        "brief_version": index.get("brief_version"),
        "current_brief": current,
        "brief_changed": index.get("brief_version") != current,
        "readiness": "Local draft only. No approval, sharing permission or physical verification.",
        "topics": {},
        "other_versions": [],
    }
    for row in messages:
        if row.get("cadRun") == run:
            evidence["topics"][row.get("topic") or "design"] = run
        elif row.get("cadRun"):
            evidence["other_versions"].append(
                {"run": row["cadRun"], "topic": row.get("topic"), "status": "other version"}
            )
    plan = json_file(root, manifest, "plan.json", {})
    evidence["pose"] = plan.get("study_pose")
    occ = set(plan.get("model", {}).get("occurrences", {}))
    if "linked.json" in manifest["sha256"]:
        detail = json_file(root, manifest, "linked.json")
        occ = set(detail["instances"])
        records = {k: v["source"] for k, v in detail["sources"].items()}
        add("supplier-sources.json", encode(records))
        add(
            "supplier-fit.json",
            encode({k: v for k, v in detail.items() if k not in ("sources", "instances")}),
        )
        evidence["supplier"] = {
            "bought_instances": len(detail["links"]),
            "product_solids": detail["product.step"]["solids"],
            "scene_solids": detail["scene.step"]["solids"],
            "checked_interfaces": detail["checks"],
            "thread_contacts": len(detail["contacts"]),
            "unexpected": len(detail["unexpected"]),
            "scope": detail["scope"],
        }
        evidence["detail"] = (
            "Simplified STEP and display only. Retrieve original supplier files by digest to rebuild locally."
        )
    estimate = result_parts(root, manifest, False)
    add("purchase-preview.json", encode(estimate))
    add(
        "purchase-preview.csv",
        table(
            [["item", "quantity", "method", "vendor", "SKU", "date", "status"]]
            + [
                [
                    r["item"],
                    r["quantity"],
                    r["method"],
                    r.get("vendor"),
                    r.get("sku"),
                    r.get("observed_at"),
                    r.get("note", "Confirm before ordering"),
                ]
                for r in estimate["items"]
            ]
        ),
    )
    diagram = next(
        (
            row["diagram"]
            for row in reversed(messages)
            if row.get("cadRun") == run and row.get("diagram")
        ),
        None,
    )
    if diagram:
        from .sensor_diagram import SensorDiagram

        verified = SensorDiagram.model_validate(diagram).model_dump(exclude_none=True)
        csv, svg, issues = electrical_review(verified, occ)
        add("diagram.json", encode(verified))
        add("diagram.svg", svg)
        add("wiring.csv", csv)
        evidence["wiring_open"] = issues
    latest = {}
    audits = outputs() / "design-audits" / run
    for path in sorted(audits.glob("*.json"), key=lambda p: p.stat().st_mtime_ns):
        folder, receipt, *_ = verified_manifest(json.loads(path.read_bytes())["handle"])
        if (
            receipt.get("status") != "design_audit"
            or receipt["selected"] != run
            or receipt["revision"] != manifest["revision"]
        ):
            raise ValueError("Review is from another design")
        name = "audits/" + receipt["run"] + ".json"
        data = signed_bytes(folder, receipt, "review.json")
        latest = json.loads(data)["report"]
        if latest["run"] != run or latest["revision"] != manifest["revision"]:
            raise ValueError("Audit no longer matches this revision")
        add(name, data)
        for file in receipt["sha256"]:
            if file.startswith("pose-") and file.endswith(".json"):
                add("audits/" + receipt["run"] + "/" + file, signed_bytes(folder, receipt, file))
        evidence["latest_audit"] = name
    add("review-status.json", encode(evidence))
    motions = [
        p.stem.removeprefix("motion-") for p in home.glob("motion-*.json") if len(p.stem) == 39
    ]
    return motions, evidence, latest


def overview(status, latest):
    lines = ["<h2>Selected design</h2>"]
    if status["brief_version"] is None:
        lines.append("<p>Brief version unknown. Confirm which requirements apply.</p>")
    elif status["brief_changed"]:
        lines.append(
            "<p>The brief has changed since this version. Recheck the current requirements.</p>"
        )
    if status.get("pose"):
        lines.append("<p>Pose · " + escape(status["pose"]) + "</p>")
    if supplier := status.get("supplier"):
        lines.append(
            "<p><b>Supplier detail · local model</b><br>"
            f"{supplier['product_solids']} product solids · {supplier['scene_solids']} in the scene<br>"
            f"{supplier['checked_interfaces']} candidate pairs · {supplier['thread_contacts']} thread contacts · "
            f"{supplier['unexpected']} unresolved pairs<br>"
            + escape(supplier["scope"])
            + "<br>"
            + escape(status["detail"])
            + "</p>"
        )
    if status.get("wiring_open"):
        lines.append(
            f"<p>{len(status['wiring_open'])} connections have unconfirmed terminals or mounts. "
            '<a href="wiring.csv">Review wiring</a></p>'
        )
    if latest:
        lines.append("<h2>Latest audit</h2><p>" + escape(latest["summary"]) + "</p>")
        for key, title in [("assumptions", "Assumptions"), ("outstanding", "Still open")]:
            if latest.get(key):
                lines.append("<b>" + title + "</b><ul>")
                lines.extend("<li>" + escape(item) + "</li>" for item in latest[key])
                lines.append("</ul>")
        lines.append("<p><b>Next test</b><br>" + escape(latest["next_test"]) + "</p>")
    else:
        lines.append("<p>No design audit was recorded for this version.</p>")
    return "".join(lines)
