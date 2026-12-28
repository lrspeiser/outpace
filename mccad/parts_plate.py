"""Create an editable, unsliced 3MF from the selections in Parts & cost."""

import os
import re
import tempfile
from pathlib import Path

from . import print_bed
from .project_parts import stored_result
from .validation import Strict
from .workshop import Machine, centered_plate


class PartsPlate(Strict):
    run: str
    occurrences: print_bed.Names
    machine: Machine
    step_revision: int | None = None
    export: bool = False


def step_meshes(request):
    from .studio import board
    from .studio.session import load

    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", request.run):
        raise ValueError("Select a saved STEP assembly.")
    with board.board_lock(request.run) as directory:
        state = load(directory / "state.json")
        if not state or state["revision"] != request.step_revision:
            raise ValueError("Reopen Parts & cost for the current STEP revision.")
        if state.get("draft") or (state.get("job") or {}).get("status") in board.PENDING:
            raise ValueError("Finish the pending move before preparing a plate.")
        index = board.index_at(str(board.source_cache(state["source"])), state["sha"])
        positions = {item["id"]: i for i, item in enumerate(index["items"])}
        if not set(request.occurrences) <= positions.keys():
            raise ValueError("Select individual STEP parts on this board.")
        bodies = board.bodies(state["source"], index)
        result = {}
        with tempfile.TemporaryDirectory() as temp:
            for key in request.occurrences:
                shape = bodies[positions[key]]
                if not shape.Solids() or not shape.isValid():
                    raise ValueError("Print plates need valid solid parts.")
                path = Path(temp) / f"part-{positions[key]}.stl"
                shape.exportStl(str(path), tolerance=0.05, angularTolerance=0.1, relative=False)
                if path.stat().st_size + sum(map(len, result.values())) > 250_000_000:
                    raise ValueError("Select a smaller plate of parts.")
                result[key] = path.read_bytes()
        return result


def prepare_parts_plate(request):
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Prepare print files in a local workspace.")
    keys = request.occurrences
    if request.machine.process != "print" or len(set(keys)) != len(keys):
        raise ValueError("Choose a printer and distinct copies of each part.")
    if request.step_revision is not None:
        meshes = step_meshes(request)
        revision = str(request.step_revision)
    else:
        if not re.fullmatch("[a-f0-9]{32}", request.run):
            raise ValueError("Select a saved CAD version.")
        root, manifest = stored_result(request.run)
        revision = manifest.get("revision") or ""
        if manifest.get("status") == "example":
            from .example_parts import inventory, kit

            with kit(root, manifest) as archive:
                _, paths = inventory(archive)
                if not set(keys) <= paths.keys():
                    raise ValueError("Select parts with meshes in this kit.")
                if sum(archive.getinfo(paths[k]).file_size for k in keys) > 250_000_000:
                    raise ValueError("Select a smaller plate of parts.")
                meshes = {k: archive.read(paths[k]) for k in keys}
        else:
            if manifest.get("status") == "preview" or not revision:
                raise ValueError("Accept a CAD revision before exporting a plate.")
            meshes = print_bed.inputs(root, manifest, keys)
    return centered_plate(request.run, revision, request.machine, meshes, request.export)
