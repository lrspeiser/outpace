"""Local, review-only Formlabs preparation. Each request owns its own server and scene."""

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from pydantic import Field

from .api import outputs
from .delivery import signed_bytes
from .design_review import project
from .design_workflow import WorkflowProject
from .packages import save, sha
from .project_parts import stored_result


class PreparationError(ValueError):
    pass


def executable():
    if sys.platform == "darwin":
        for parent in (Path("/Applications"), Path.home() / "Applications"):
            app = parent / "PreFormServer.app"
            if app.is_dir():
                requirement = (
                    '=anchor apple generic and certificate leaf[subject.OU] = "KVPE3R79SR" '
                    'and identifier "com.formlabs.PreFormServer"'
                )
                check = subprocess.run(
                    [
                        "/usr/bin/codesign",
                        "--verify",
                        "--strict",
                        "--deep",
                        "-R",
                        requirement,
                        str(app),
                    ],
                    check=False,
                    capture_output=True,
                    timeout=25,
                )
                if check.returncode == 0:
                    return app / "Contents/MacOS/PreFormServer"
    elif sys.platform == "win32":
        path = Path(os.environ["ProgramFiles"]) / "PreFormServer/PreFormServer.exe"
        if path.is_file():
            return path
    raise PreparationError(
        "Install Formlabs’ signed PreForm Server from Settings → Equipment, then ask again."
    )


# Deliberately exclude upload, network printer control and login from this client.
CHECKS = ("cups", "minima", "supportedness", "manifoldness", "in-bounds")
ALLOWED = {
    "",
    "print-setting/list",
    "device/list",
    "scene/create",
    "scene/get",
    "scene/open",
    "scene/model/import",
    "scene/model/auto-support",
    "scene/model/auto-orient",
    "scene/model/auto-layout",
    "scene/save",
    "scene/calculate-print-time",
    "scene/render",
} | {"scene/model/validate/" + name for name in CHECKS}


def call(client, operation, **body):
    if operation not in ALLOWED:
        raise PreparationError("Only local print preparation is available.")
    path = operation + "/" if operation else ""
    response = (
        client.get(path) if operation in ("", "device/list") else client.post(path, json=body)
    )
    if response.status_code not in (200, 201, 204):
        raise PreparationError(
            f"PreForm could not finish {operation} (HTTP {response.status_code})."
        )
    if not response.content:
        return {}
    if operation == "scene/render":
        return response.content
    return response.json()


@contextmanager
def server():
    program = executable()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with subprocess.Popen(
        [str(program), "--port", str(port)],
        env={**os.environ, "DISABLE_PREFORMSERVER_TELEMETRY": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}/v1/",
                trust_env=False,
                timeout=httpx.Timeout(360, connect=2),
            ) as client:
                end = time.monotonic() + 50
                while proc.poll() is None and time.monotonic() < end:
                    try:
                        call(client, "")
                    except httpx.ConnectError:
                        time.sleep(0.2)
                        continue
                    if proc.poll() is None:
                        yield client
                        return
                raise PreparationError(
                    "PreForm Server didn’t start. Check the installation under Equipment."
                )
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


# Only direct, single-action requests are local. Questions, edits, named parts and
# combinations stay with the design agent. A generic request never picks a fleet.
INTENT = re.compile(
    r"(?:(?:can|could|would|will) you )?(?:please )?(?:3d[ -]?)?print "
    r"(?:it|this|that|(?:this|that|the|my|our) (?:one|part|design|model|version|preview))"
    r"(?: (?:on|with|using|for|to) (?:the |my |our |a )?"
    r"(?:form ?labs? (?=form))?"
    r"(?P<printer>form ?studio ?1|form ?[234](?:b?l|b|\+)?|form ?labs?|preform)"
    r"(?: (?:machine|printer))?)?(?: please)?[.!?]*",
    re.IGNORECASE,
)


def intent(text, default=False):
    text = " ".join(text.lower().split())
    match = INTENT.fullmatch(text)
    if not match:
        return None
    printer = match["printer"]
    if not printer:
        return "" if default else None
    name = printer.replace(" ", "")
    return "" if name in ("formlab", "formlabs", "preform") else name


class PrintChat(WorkflowProject):
    text: str = Field(min_length=1, max_length=200)
    confirm: bool = False


def viewer_print_chat(request: PrintChat) -> dict[str, object]:
    """Send a confirmed user print request such as 'Print it on my Form Studio 1' into the active Outpace chat. Requires the matching open project. Prepares a local review only. Never sends a printer job."""
    from .desktop_bridge import desktop_context
    from .printers import bambu_intent
    from .viewer import enqueue

    if not request.confirm or (intent(request.text) is None and bambu_intent(request.text) is None):
        raise ValueError("Confirm a direct print request naming the Formlabs or Bambu printer.")
    view = desktop_context()
    run = view.get("run")
    if not view.get("viewer_open") or not run:
        raise ValueError("Open the version to print in Outpace first.")
    source(run, request.project, request.branch)
    return enqueue(
        "print_chat",
        run=run,
        project=request.project,
        branch=request.branch,
        print_text=request.text,
    )


def source(run, name, branch):
    if not run or not re.fullmatch("[0-9a-f]{32}", run):
        raise PreparationError("Select a CAD preview in this project, then ask again.")
    root, manifest = stored_result(run)
    if project(root, manifest) != (name, branch) or not manifest.get("revision"):
        raise PreparationError("Open the matching project and CAD version first.")
    if "model.stl" in manifest["sha256"]:
        return root, manifest, "model.stl"
    if "assembly.step" in manifest["sha256"]:
        return root, manifest, "assembly.step"
    raise PreparationError(
        "This version has no printable geometry. Open a solid CAD or mesh preview."
    )


def choose(devices, target, types, *, selected=None):
    candidates = [
        d
        for d in devices
        if d.get("is_connected") is True
        and d.get("connection_type") in {"USB", "WIFI", "ETHERNET"}
        and d["product_name"].startswith("Form ")
        and (not target or d["product_name"].lower().replace(" ", "") == target)
    ]
    if len(candidates) != 1:
        raise PreparationError(
            "Several matching printers are connected. Leave one connected or select the printer in PreForm."
            if candidates
            else "I couldn’t find that Formlabs printer. Check power and Wi-Fi or USB, then ask again."
        )
    device = candidates[0]
    if selected is not None:
        selected["printer_id"] = device["id"]
    tank = device.get("tank_material_code")
    cartridges = {
        row["cartridgeMaterialCode"]
        for row in device.get("cartridge_data", {}).values()
        if row.get("cartridgeMaterialCode")
    }
    if not tank or cartridges != {tank}:
        raise PreparationError(
            "Check the tank and cartridge in PreForm. I couldn’t confirm one matching resin."
        )
    for printer in types:
        if device["product_name"] not in printer["supported_product_names"]:
            continue
        for material in printer["materials"]:
            options = [
                opt["scene_settings"]
                for opt in material["material_settings"]
                if opt["scene_settings"]["material_code"] == tank
                and opt["scene_settings"]["print_setting"] == "DEFAULT"
                and isinstance(opt["scene_settings"]["layer_thickness_mm"], (float, int))
            ]
            if options:
                return (
                    device["product_name"],
                    material["label"],
                    min(options, key=lambda o: abs(o["layer_thickness_mm"] - 0.1)),
                )
    raise PreparationError(
        "PreForm has no compatible default profile for the connected printer’s tank."
    )


def check(client, scene_id):
    data = call(client, "scene/get", scene_id=scene_id)
    if len(data["models"]) != 1:
        raise PreparationError(
            "Select one printable part. Separate an assembly into parts in Make first."
        )
    model = data["models"][0]
    results = {}
    for kind in CHECKS:
        values = call(client, "scene/model/validate/" + kind, scene_id=scene_id)[
            "per_model_results"
        ]
        results.update(values[model["id"]])
    results["has_supports"] = model["has_supports"]
    return data, results


def problems(values):
    issues = []
    if not values["has_supports"]:
        issues.append("missing supports")
    if not values["in_bounds"]:
        issues.append("outside the build volume")
    if not values["is_manifold"]:
        issues.append("mesh needs repair")
    if values["minima_count"]:
        issues.append(
            f"{values['minima_count']} unsupported low point"
            + ("s" if values["minima_count"] != 1 else "")
        )
    if values["percent_unsupported"] > 0:
        issues.append(f"{values['percent_unsupported']:.3g}% undersupported")
    if values["cup_count"]:
        issues.append(f"{values['cup_count']} suction cups")
    return issues


def detect(client, target):
    types = call(client, "print-setting/list")["printer_types"]
    # Let the new server finish finding physical printers on the LAN.
    selected = {}
    for n in range(6):
        devices = call(client, "device/list")["devices"]
        try:
            printer, material, settings = choose(devices, target, types, selected=selected)
            break
        except PreparationError:
            if n == 5:
                raise
            time.sleep(1)
    label = f"{printer} · {material} · {settings['layer_thickness_mm']:g} mm"
    return label, settings, selected


def build(client, target, file, folder, status):
    label, settings, selected = detect(client, target)
    from .printers import saved, signature

    previous = saved("preform")
    if previous and previous["identity"] != signature(selected["printer_id"]):
        raise PreparationError(
            "A different Formlabs printer is connected. Check it in Settings → Equipment before continuing."
        )
    status("Checking the selected CAD with " + label)
    candidates = []
    for automatic in (True, False):
        title = "PreForm orientation" if automatic else "Original orientation"
        status(
            "Trying " + title.lower().replace("preform", "PreForm") + " on a separate print plate."
        )
        with tempfile.TemporaryDirectory(dir=folder) as work:
            directory = Path(work)
            try:
                report = candidate(client, settings, label, file, directory, status, automatic)
            except (PreparationError, httpx.HTTPError) as error:
                if not automatic and not candidates:
                    raise
                status(
                    title
                    + " could not be verified. "
                    + (
                        str(error)
                        if isinstance(error, PreparationError)
                        else "The slicer did not respond."
                    )
                )
                continue
            report["orientation"] = title
            issues = ", ".join(report["issues"]) or "checks passed"
            status(f"{title} · {issues} · {report['ml']:.1f} mL including supports.")
            if not candidates or rank(report) < min(map(rank, candidates)):
                for name in ("Supported-model.form", "Review.png"):
                    dest = folder / name
                    dest.unlink(missing_ok=True)
                    if (directory / name).is_file():
                        (directory / name).replace(dest)
            candidates.append(report)
    best = min(candidates, key=rank)
    alternatives = [
        {
            key: r[key]
            for key in ("orientation", "ml", "estimate_seconds", "issues", "angles", "trials")
        }
        for r in candidates
    ]
    return {**best, **selected, "comparisons": alternatives}


def rank(report):
    # Never trade build validity for speed or resin. Prefer lower material use
    # among equally supported candidates. Time only breaks material ties.
    result = report["after"]
    return (
        bool(report["issues"]),
        not result["in_bounds"],
        not result["is_manifold"],
        result["cup_count"],
        result["minima_count"],
        result["percent_unsupported"],
        round(report["ml"], 1),
        report["estimate_seconds"] or float("inf"),
    )


def candidate(client, settings, label, file, folder, status, automatic):
    scene_id = call(client, "scene/create", **settings)["scene_id"]
    call(
        client,
        "scene/model/import",
        scene_id=scene_id,
        file=str(file),
        units="MILLIMETERS",
        repair_behavior="ERROR",
    )
    if automatic:
        call(client, "scene/model/auto-orient", scene_id=scene_id)
    before, start = check(client, scene_id)
    if not start["is_manifold"]:
        raise PreparationError("The mesh needs repair. I left the original CAD unchanged.")
    count = start["minima_count"]
    status(
        (f"Found {count} unsupported low points. " if count else "")
        + "Generating supports for this angle."
    )
    trials = []
    scene_id, final, scene = support(client, scene_id, folder, status, trials)
    report = finish(client, scene_id, final, scene, before, start, settings, status, folder, label)
    return {
        **report,
        "angles": scene["models"][0]["orientation"],
        "settings": scene["scene_settings"],
        "trials": trials,
    }


def support(client, source_id, folder, status, trials=None):
    # Keep the original orientation and geometry. If PreForm reports residual islands,
    # retry with more contact points. Compare only independently reopened files.
    best = None
    output = folder / "Supported-model.form"
    strategies = [
        ("Material defaults", {}),
        (
            "More contacts",
            {"SupportsV2_touchpoint_density": 1.5, "internal_supports_enabled": True},
        ),
        (
            "Narrow edges",
            {
                "SupportsV2_touchpoint_density": 2.0,
                "SupportsV2_edge_offset_distance_mm": 0.1,
                "touchpoint_size_mm": 0.35,
                "internal_supports_enabled": True,
            },
        ),
        (
            "Tight spaces",
            {
                "SupportsV2_touchpoint_density": 2.6,
                "SupportsV2_edge_offset_distance_mm": 0.0,
                "touchpoint_size_mm": 0.30,
                "tooth_length_minimum_mm": 1.0,
                "internal_supports_enabled": True,
            },
        ),
        (
            "Dense contacts",
            {
                "SupportsV2_touchpoint_density": 3.5,
                "SupportsV2_edge_offset_distance_mm": 0.0,
                "internal_supports_enabled": True,
            },
        ),
    ]
    for attempt, (name, adjustments) in enumerate(strategies):
        if attempt:
            issue = ", ".join(problems(best[2]))
            status(
                f"Still seeing {issue}. Trying {name.lower()} ({attempt + 1} of {len(strategies)})."
            )
        trial = folder / f"attempt-{attempt}.form"
        try:
            scene_id, scene, final = support_once(client, source_id, trial, adjustments)
        except PreparationError:
            if best is None:
                raise
            trial.unlink(missing_ok=True)
            continue
        if trials is not None:
            trials.append(
                {"name": name, "checks": final, "volume_ml": scene["material_usage"]["volume_ml"]}
            )
        score = (
            not final["in_bounds"],
            not final["is_manifold"],
            not final["has_supports"],
            final["cup_count"],
            final["minima_count"],
            final["percent_unsupported"],
        )
        if best is None or score < best[0]:
            trial.replace(output)
            best = score, scene_id, final, scene
        else:
            trial.unlink(missing_ok=True)
        if not problems(final) or not (final["minima_count"] or final["percent_unsupported"]):
            break
    return best[1:]


def support_once(client, scene_id, output, settings):
    result = call(client, "scene/model/auto-support", scene_id=scene_id, settings=settings)
    if settings and {warning["setting"] for warning in result["warnings"]} >= settings.keys():
        raise PreparationError("This printer doesn’t support the alternate support settings.")
    if result["failed_models"] or not result["modified_model_ids"]:
        raise PreparationError("PreForm could not support this orientation. Review it in PreForm.")
    call(client, "scene/model/auto-layout", scene_id=scene_id, lock_rotation=True)
    call(
        client, "scene/save", scene_ids=[scene_id], file=str(output), project_name="Outpace review"
    )
    reopened = call(client, "scene/open", file=str(output))["scenes"]
    if len(reopened) != 1:
        raise PreparationError("The saved project did not reopen as one build plate.")
    scene_id = reopened[0]["scene_id"]
    scene, final = check(client, scene_id)
    return scene_id, scene, final


def finish(client, scene_id, final, scene, before, start, settings, status, folder, label):
    if (
        any(str(scene["scene_settings"][k]) != str(v) for k, v in settings.items())
        or not final["has_supports"]
    ):
        raise PreparationError(
            "The saved printer settings or supports changed on reopen. Prepare again."
        )
    if (
        any(
            abs(
                (
                    before["models"][0]["orientation"][axis]
                    - scene["models"][0]["orientation"][axis]
                    + 180
                )
                % 360
                - 180
            )
            > 0.01
            for axis in "xyz"
        )
        or before["models"][0]["scale"] != scene["models"][0]["scale"]
    ):
        raise PreparationError("PreForm changed the orientation or scale. Review the source model.")
    usage = scene["material_usage"]
    ml, solid = usage["volume_ml"], usage["unsupported_volume_ml"]
    if not ml > solid > 0:
        raise PreparationError("PreForm did not confirm the support volume.")
    status("Reopened the supported file. Calculating print time and resin use.")
    seconds = None
    try:
        seconds = call(client, "scene/calculate-print-time", scene_id=scene_id)[
            "total_print_time_s"
        ]
    except (PreparationError, httpx.HTTPError):
        pass
    try:
        call(
            client,
            "scene/render",
            scene_id=scene_id,
            file=str(folder / "Review.png"),
            image_size_px=1024,
            crop_to_models=True,
        )
    except (PreparationError, httpx.HTTPError):
        pass
    return {
        "profile": label,
        "before": start,
        "after": final,
        "ml": ml,
        "solid_ml": solid,
        "estimate_seconds": seconds,
        "layers": scene["layer_count"],
        "issues": problems(final),
    }


def prepare(context, target, status):
    run = context.viewed_run
    root, manifest, filename = source(run, context.project, context.branch)
    status("Finding your Formlabs printer and checking the tank resin.")
    parent = outputs() / "desktop" / "manufacturing"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = parent.resolve() / uuid4().hex
    with tempfile.TemporaryDirectory(dir=parent.resolve()) as work:
        temp = Path(work)
        file = temp / filename
        file.write_bytes(signed_bytes(root, manifest, filename))
        with server() as client:
            review = build(client, target, file, temp, status)
        file.unlink()
        if review["issues"]:
            status("I found issues in the saved build. Check them in PreForm before sending.")
        else:
            status(
                "The saved build passed PreForm’s checks. Open it below to review the support contact points."
            )
        out = temp / "Supported-model.form"
        label = review["profile"]
        issues = review["issues"]
        text = (
            review["orientation"]
            + f" · {review['ml']:.1f} mL total, including {review['ml'] - review['solid_ml']:.1f} mL of supports."
        )
        if seconds := review["estimate_seconds"]:
            minutes = round(seconds / 60)
            text += f" About {minutes // 60} h {minutes % 60} min."
        if issues:
            text += " Review in PreForm before sending — " + ", ".join(issues) + "."
        else:
            text += " PreForm’s support, fit, mesh and suction checks passed. Review support removal and confirm the printer and resin before sending."
        receipt = {
            "run": run,
            "revision": manifest["revision"],
            "folder": folder.name,
            "label": label,
            "process": "preform",
            "warning": text,
            "files": [{"filename": out.name, "bytes": out.stat().st_size, "sha256": sha(out)}],
            "needsAttention": bool(issues),
        }
        picture = temp / "Review.png"
        if picture.is_file() and picture.stat().st_size:
            review["image_sha256"] = sha(picture)
        save(
            temp,
            "review.json",
            dict(review, run=run, source_sha256=manifest["sha256"][filename], receipt=receipt),
        )
        if review.get("image_sha256"):
            from .form_queue import seal

            seal(temp)
        temp.rename(folder)
    return receipt
