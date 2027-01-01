"""Native-only Formlabs review and one-shot queue approval. Never registered as an MCP tool."""

import hashlib
import hmac
import json
import re
import tempfile
from pathlib import Path

import httpx

from . import preform
from .api import outputs
from .packages import save, sha
from .revisions import sign


def seal(root):
    # This proof stays on the machine that prepared the file.
    (root / "review.proof").write_text(sign("form-review:" + sha(root / "review.json")))


def verified(folder, digest, run):
    if not re.fullmatch("[0-9a-f]{32}", folder):
        raise ValueError("Select a local print receipt.")
    base = (outputs() / "desktop/manufacturing").resolve()
    root = base / folder
    data = root / "review.json"
    model = root / "Supported-model.form"
    if root.is_symlink() or model.is_symlink() or data.is_symlink():
        raise ValueError("Recreate this print review locally.")
    if not (root / "review.proof").is_file():
        raise ValueError("Use PreForm to send this earlier print or prepare it again in chat.")
    proof = (root / "review.proof").read_text()
    raw = data.read_bytes()

    if not hmac.compare_digest(proof, sign("form-review:" + hashlib.sha256(raw).hexdigest())):
        raise ValueError("The review changed. Prepare it again.")
    review = json.loads(raw)
    receipt = review["receipt"]
    if (
        receipt["folder"] != folder
        or review["run"] != run
        or receipt["files"][0]["sha256"] != digest
        or sha(model) != digest
        or sha(root / "Review.png") != review.get("image_sha256")
    ):
        raise ValueError("This build no longer matches the saved review. Prepare it again.")
    return root, review


def job(request):
    root, review = verified(request["folder"], request["digest"], request["run"])
    lock = root / "upload-started"
    allowed = not review["issues"] and not preform.problems(review["after"]) and not lock.exists()
    if request.get("confirm_queue") is not True:
        return {
            "serial": review["printer_id"],
            "allowed": allowed,
            "already_requested": lock.exists(),
            "label": review["profile"],
            "summary": review["receipt"]["warning"],
            "image": review["image_sha256"],
        }
    if not allowed or request.get("serial") != review["printer_id"]:
        raise ValueError(
            "This job needs review or was already requested. Check PreForm before retrying."
        )
    try:
        with tempfile.TemporaryDirectory() as work, preform.server() as client:
            model = Path(work) / "Approved.form"
            model.write_bytes((root / "Supported-model.form").read_bytes())
            if sha(model) != request["digest"]:
                raise ValueError("This job changed. Generate a new review.")
            opened = preform.call(client, "scene/open", file=str(model))["scenes"]
            if len(opened) != 1:
                raise ValueError("Expected a single plate. Review in PreForm.")
            scene_id = opened[0]["scene_id"]
            scene, checks = preform.check(client, scene_id)
            if preform.problems(checks) or scene["scene_settings"] != review["settings"]:
                raise ValueError("PreForm no longer confirms this build. Prepare it again.")
            devices = preform.call(client, "device/list")["devices"]
            physical = [device for device in devices if device["id"] == review["printer_id"]]
            _, _, profile = preform.choose(
                physical, "", preform.call(client, "print-setting/list")["printer_types"]
            )
            if any(str(scene["scene_settings"][k]) != str(v) for k, v in profile.items()):
                raise ValueError("The printer or resin changed. Prepare the job again.")
            # Never retry after an ambiguous upload response. A second click, even
            # from another window, must not submit the same print a second time.
            lock.touch(exist_ok=False)
            response = client.post(
                "scene/print/",
                json={
                    "scene_id": scene_id,
                    "printer": review["printer_id"],
                    "job_name": "Outpace " + request["run"][:8],
                    "print_now": False,
                },
            )
            response.raise_for_status()
            result = {"job_id": response.json()["job_id"]}
            save(root, "queued.json", result)
            return result
    except (httpx.HTTPError, OSError, KeyError, ValueError) as exc:
        if lock.exists():
            raise ValueError(
                "Check the printer queue before doing anything else. This job will not be resent automatically."
            ) from exc
        raise ValueError(
            "I couldn’t recheck the printer, resin and supports. Nothing was sent. Check PreForm."
        ) from exc
