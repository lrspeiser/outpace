"""Repeat the shared desktop release fixtures through Windows MCP in a disposable workspace."""

import asyncio
import json
import math
import os
import tempfile
from pathlib import Path
from zipfile import ZipFile

from examples.branch_merge import restore_archive
from examples.project_setup import verified_file
from examples.project_transfer import workspace
from examples.sheet_fold_demo import PROJECT as GUARD
from examples.sheet_fold_demo import check_flat
from examples.study_search import await_result
from examples.thermal_bench import PROJECT as SPREADER
from examples.thermal_bench import analysis, closed_form, source

ROOT = Path(__file__).resolve().parents[2]


async def qualify(path):
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PROGRAMDATA", "COMSPEC")
        if key in os.environ
    }
    env.update(PYTHONUTF8="1", MCCAD_DESKTOP="1")
    async with workspace(path, None, env=env) as call:
        caps = await call("workspace_capabilities", {})
        print("MCP profile", caps["mode"])
        assert caps["mode"] == "desktop"
        archive = path / "folded-electronics-guard.mccad"
        with ZipFile(ROOT / "examples/sheet-fold-guard.zip") as z:
            archive.write_bytes(z.read(archive.name))
        imported = await restore_archive(call, archive)
        guard = {"project": GUARD, "revision": imported["head"]}
        folded = await call("revision_build", guard)
        check_flat(path, folded, (20, 19, 46, 19, 20))
        fit = await call(
            "assembly_check_fit",
            guard | {"pairs": [{"first": "component", "second": "guard", "minimum_mm": 2.5}]},
        )
        gap = fit["fit"]["pairs"][0]["distance_mm"]
        print("folded guard clearance mm", gap)
        assert math.isclose(gap, 3, abs_tol=1e-6)
        draft = await call(
            "change_preview",
            {"project": SPREADER, "key": "release-heat-spreader", "source": source(16)},
        )
        revised = await call(
            "change_commit",
            {"project": SPREADER, "preview": draft["handle"], "revision": draft["revision"]},
        )
        thermal = await call(
            "thermal_case_plan",
            analysis({"kind": "native", "project": SPREADER, "revision": revised["revision"]}),
        )
        calculated = await call("thermal_run", {"plan": thermal["handle"]})
        result = await call("thermal_result", {"handle": calculated["handle"]})
        peak = result["summary"]["max_temperature_c"]
        print("thermal peak C", peak, "expected", closed_form(16))
        assert result["summary"]["status"] == "within_limits" and math.isclose(
            peak, closed_form(16), abs_tol=1e-6
        )
        for name in ("thermal-field.vtu", "thermal-view.glb"):
            verified_file(path, calculated, name)
        brief = json.loads((ROOT / "examples/stand/studio.json").read_bytes())["requirement"]
        study = await call(
            "study_define",
            {
                "project": "packaged-display-study",
                "requirement": brief,
                "screen_budget": 8192,
                "trial_budget": 1,
                "pareto_backend": "cpu",
            },
        )
        job = await call("study_submit", {"definition": study["handle"]})
        handle = await await_result(call, job["job"])
        rows = await call("study_results", {"handle": handle, "view": "pareto", "limit": 100})
        print("study", str(rows)[:160])
        print("PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(asyncio.wait_for(qualify(Path(folder)), timeout=300))
