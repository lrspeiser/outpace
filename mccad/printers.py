"""Local printer setup shared by Equipment and MCP. No credentials, uploads or machine controls."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Literal
from uuid import uuid4
from xml.etree import ElementTree as ET

import httpx
from pydantic import Field

from . import guide_plate, preform, print_bed
from .api import outputs
from .delivery import signed_bytes
from .packages import sha
from .validation import Strict


class PrinterSetup(Strict):
    vendor: Literal["bambu", "preform"]
    action: Literal["status", "check", "connect", "forget"] = "status"
    confirm: bool = False
    target: str = Field(default="", pattern=r"^(?:formstudio1|form[234](?:b?l|b|\+)?)?$")


def record(vendor):
    if vendor not in {"bambu", "preform"}:
        raise ValueError("Choose a supported printer.")
    base = outputs().resolve() / "desktop"
    path = base / f"printer-{vendor}.json"
    if base.is_symlink() or path.is_symlink():
        raise ValueError("Use local printer settings.")
    return path


def saved(vendor):
    path = record(vendor)
    if not path.exists():
        return {}
    if path.stat().st_size > 5000:
        raise ValueError("Reset printer setup in Settings → Equipment.")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or not re.fullmatch("[0-9a-f]{64}", str(data.get("identity"))):
        raise ValueError("Check the saved printer in Settings → Equipment.")
    return data


def describe_bambu(presets):
    info = print_bed.saved_profile(presets)
    if not info:
        raise preform.PreparationError(
            "In Bambu Studio choose a stock printer, nozzle, filament, plate and process. Save and check again."
        )
    return (
        f"{info['printer']} · {info['filament'].split(' @')[0]} · "
        f"{info['layer_mm']:g} mm layers · {presets['process']['curr_bed_type']}"
    )


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def sample_file():
    import trimesh

    return trimesh.creation.box(extents=(12, 10, 4)).export(file_type="stl")


def bambu_plate(folder, presets, raw, key):
    options = print_bed.BedOptions(occurrences=[key])
    names = ["01-model.stl"]
    objects, orientation = guide_plate.studio_setup(folder, presets, {key: raw}, names, False)
    file = folder / "plate.3mf"
    guide_plate.verify_studio_metadata(file)
    with zipfile.ZipFile(file) as archive:
        info = print_bed.report(archive, objects, options, filenames=names)
        guide_plate.verify_settings(archive, info, presets, print_bed.saved_profile(presets))
        warnings = guide_plate.preview_file(
            archive, folder / "plate.gcode.3mf", info, presets["machine"]
        )
    if any(r["method"] == "Flat face fallback" for r in orientation.values()):
        warnings.append("Review placement. Studio used the flat face fallback.")
    return info, orientation, warnings


def check(request):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        if request.vendor == "bambu":
            presets = print_bed.settings()
            label = describe_bambu(presets)
            sample = ""
            if request.action == "connect":
                info, _, warnings = bambu_plate(folder, presets, sample_file(), "Sample")
                sample = f"Test slice · {info['total_time']} · {info['grams']:g} g."
                if warnings:
                    sample += (
                        " Studio flagged " + ", ".join(w.replace("_", " ") for w in warnings) + "."
                    )
                if presets != print_bed.settings():
                    raise preform.PreparationError("Studio settings changed. Check again.")
            return {
                "label": label,
                "identity": signature(presets["machine"]["name"]),
                "sample": sample,
                "connection": "Studio preset",
                "target": "",
                "detail": "Slicing is local. Confirm the physical printer in Bambu Studio → Device before sending.",
            }
        with preform.server() as client:
            label, settings, selected = preform.detect(client, request.target)
            sample = ""
            if request.action == "connect":
                file = folder / "model.stl"
                file.write_bytes(sample_file())
                result = preform.candidate(
                    client, settings, label, file, folder, lambda _: None, True
                )
                sample = f"Test build · {result['ml']:.1f} mL. "
                sample += (
                    ("Review " + ", ".join(result["issues"]))
                    if result["issues"]
                    else "PreForm checks passed."
                )
            return {
                "label": label,
                "identity": signature(selected["printer_id"]),
                "target": request.target,
                "sample": sample,
                "connection": "Physical printer",
                "detail": "Checked in PreForm with matching tank and cartridge. Every job is checked again before review.",
            }


def printer_setup(request: PrinterSetup) -> dict[str, object]:
    """Get saved local setup, check, connect with a local sample, or forget. Bambu verifies Studio presets only. Formlabs verifies a physical printer. Connect/forget need explicit consent. Never sends or queues anything."""
    path = record(request.vendor)
    if request.action in ("forget", "connect") and not request.confirm:
        raise ValueError("Confirm the printer setup change first.")
    if request.action == "forget":
        path.unlink(missing_ok=True)
    old = saved(request.vendor) if request.action != "connect" else {}
    result = {"vendor": request.vendor, "saved": bool(old), "checked": False, "ready": False}
    if request.action in ("status", "forget"):
        return result | {k: v for k, v in old.items() if k != "identity"}
    try:
        data = check(request)
    except (preform.PreparationError, ValueError) as exc:
        return result | {"detail": str(exc)}
    except (
        OSError,
        KeyError,
        TypeError,
        IndexError,
        httpx.HTTPError,
        zipfile.BadZipFile,
        ET.ParseError,
        subprocess.TimeoutExpired,
    ):
        return result | {
            "detail": "Couldn’t finish the test. Check the printer app, selected settings and connection, then retry."
        }
    if request.action == "connect":
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as root:
            tmp = Path(root) / "settings"
            tmp.write_text(json.dumps(data))
            os.replace(tmp, path)
        result["saved"] = True
    data.pop("identity")
    return result | data | {"checked": True, "ready": True}


BAMBU = re.compile(
    r"(?:(?:can|could|would|will) you )?(?:please )?(?:3d[ -]?)?print "
    r"(?:it|this|that|(?:this|that|the|my|our) (?:one|part|design|model|version|preview))"
    r"(?: (?:on|with|using|for|to) (?:the |my |our |a )?"
    r"(?P<brand>bambu(?: ?lab)?(?: studio)?)(?: (?P<model>[apxh]\d[a-z0-9]*))?"
    r"(?: (?:machine|printer))?)?(?: please)?[.!?]*"
)


def bambu_intent(text, default=False):
    match = BAMBU.fullmatch(" ".join(text.lower().split()))
    if match and (match["brand"] or default):
        return match["model"] or ""
    return None


def prepare_bambu(context, target, status):
    run = context.viewed_run
    root, manifest, filename = preform.source(run, context.project, context.branch)
    if filename != "model.stl":
        raise preform.PreparationError(
            "Select the parts to print in Make → 3D print, then choose Slice in Bambu Studio."
        )
    raw = signed_bytes(root, manifest, filename)
    presets = print_bed.settings()
    label = describe_bambu(presets)
    machine = presets["machine"]["name"]
    previous = saved("bambu")
    if previous and previous["identity"] != signature(machine):
        raise preform.PreparationError(
            "Studio’s printer or nozzle changed. Test and save the new setup in Settings → Equipment."
        )
    if target and target not in machine.lower().split():
        raise preform.PreparationError(
            f"Studio is set to {machine}. Choose your {target.upper()} in Studio first."
        )
    status("Using " + label + ". Check the physical printer in Studio before sending.")
    base = outputs().resolve() / "desktop" / "manufacturing"
    if base.resolve() != base:
        raise preform.PreparationError("Use the local manufacturing folder.")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as temp:
        folder = Path(temp)
        process = dict(presets["process"])
        if not print_bed.saved_profile(presets)["supports"]:
            process.update(enable_support="1", support_type="tree(auto)")
            status(
                "Trying Studio’s automatic tree supports for this plate only. Saved presets stay unchanged."
            )
        status("Bambu Studio is orienting, arranging and slicing the selected model.")
        try:
            info, orientation, warnings = bambu_plate(
                folder, presets | {"process": process}, raw, "Model"
            )
        except (zipfile.BadZipFile, ET.ParseError, IndexError) as exc:
            raise preform.PreparationError(
                "Studio generated an incomplete file. Review the model in Bambu Studio and retry."
            ) from exc
        if print_bed.settings() != presets:
            raise preform.PreparationError("Studio settings changed. Please retry.")
        status("Checking the sliced plate, settings and toolpath.")
        out = folder / "review"
        out.mkdir()
        token = uuid4().hex
        entries = []
        for ext in ["gcode.3mf", "3mf"]:
            item = out / ("Outpace-" + token[:10] + "." + ext)
            (folder / ("plate." + ext)).rename(item)
            entries.append(
                {"filename": item.name, "sha256": sha(item), "bytes": item.stat().st_size}
            )
        warn = " ".join(w.replace("_", " ") + ". " for w in warnings)
        support = "supports generated" if info["support"] else "no support material reported"
        warning = warn + "Review supports, plate and printer in Bambu Studio before sending."
        receipt = {
            "run": run,
            "revision": manifest["revision"],
            "folder": token,
            "process": "print",
            "label": f"{machine} · {info['total_time']} · {info['grams']:g} g · {support}",
            "warning": warning,
            "files": entries,
            "needsAttention": bool(warnings),
            "plate": {
                k: info[k]
                for k in (
                    "printer",
                    "parts",
                    "total_time",
                    "grams",
                    "bed",
                    "filament",
                    "gcode_sha256",
                )
            },
        }
        (out / "review.json").write_text(
            json.dumps(
                {
                    "source_sha256": manifest["sha256"][filename],
                    "orientation": orientation,
                    "receipt": receipt,
                    "layers": info["layers"],
                }
            )
        )
        out.rename(base / token)
        status(warning + " Nothing sent.")
        return receipt
