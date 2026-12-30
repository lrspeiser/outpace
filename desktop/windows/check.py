"""Round trip core workflows in a clean, isolated workspace."""

import base64
import json
import os
import tempfile
from pathlib import Path

if __name__ == "__main__":
    temp = tempfile.TemporaryDirectory()
    root = Path(temp.name)
    os.environ["MCCAD_OUT"] = str(root / "Workspace")
    from mccad.windows_ui import ROOT, handle

    def go(action, **values):
        print(action, flush=True)
        return handle({"action": action, **values}, lambda e: None)

    def exercise():
        import subprocess

        from grotto_sdk import auth, crypto

        assert (
            subprocess.run(
                [auth.executable(), "--version"],
                capture_output=True,
                env=auth.environment(),
                check=False,
                timeout=10,
            ).returncode
            == 0
        )
        device = crypto.identity(root, 42, 1)[0]
        assert crypto.identity(root, 42, 1)[0] == device and (root / "42-1.key").stat().st_size > 64
        assert go("sharing", request={"action": "list"}) == {"projects": []}
        print("GitHub CLI, private device storage and local project list pass")
        print(go("init")["clients"])
        print("tools", len(go("tools")))
        proj = go("new", title="Assembly QA")["project"]
        d = go(
            "preview", project=proj, source=json.loads((ROOT / "examples/block.json").read_bytes())
        )
        assert d["view"]["solids"] == 2
        print("options", str(d["options"])[:350])
        d = go("apply", project=proj, id=d["run"])
        path = root / "fixture.mccad"
        go("save", project=proj, _path=path)
        loaded = go("new", _path=path)
        assert loaded["view"]["solids"] == 2
        print("native projects pass")
        source = json.loads((ROOT / "examples/block.json").read_bytes())
        source["graph"]["features"]["drill"]["radius"] = 4
        revised = go("preview", project=proj, source=source)
        revised = go("apply", project=proj, id=revised["run"])
        assert revised["revision"] != d["revision"]
        restored = go("restore", project=proj, revision=d["revision"])
        restored = go("apply", project=proj, id=restored["run"])
        assert len(restored["history"]) == 3
        print("revision edit and restore pass")
        p = go("new", title="Dimensions QA")["project"]
        d = go(
            "chat",
            project=p,
            provider="demo",
            text="Design an 80 x 45 x 8 mm plate with a 6 mm hole",
        )
        print(d["messages"][-1]["text"][:200])
        assert len(d["options"]) == 2
        d = go("apply", project=p, id=d["options"][1]["id"])
        print("history", len(d["history"]), d["view"]["files"][:13])
        assert len(d["history"]) == 1
        assert base64.b64decode(d["view"]["glb"])[:4] == b"glTF"
        go("brief", project=p, text="Fixture QA", version=d["version"])
        assert go("open", project=p)["brief"] == "Fixture QA"
        go("study", project=p, case={"engine": "interactive", "template": "drone"})
        print("inventory", str(go("inventory", project=p, run=d["run"]))[:160])
        for file in [
            "assembly.step",
            "bom.csv",
            next(f for f in d["view"]["files"] if f.endswith(".stl")),
        ]:
            go("export", project=p, run=d["run"], name=file, _path=root / file)
            assert (root / file).stat().st_size > 50
        imported = go("new", _path=root / "assembly.step")
        assert len(imported["assembly"]["items"]) == 1
        print("step imported", str(imported["assembly"]["items"][0])[:360])
        import time

        a = imported["assembly"]

        def board(op, **kw):
            return go(
                "board",
                project=imported["project"],
                command={"op": op, "revision": a["revision"], "view": "top", **kw},
            )

        pick = board("click", hits={"1.1": [1, 1]}, stroke=[[40, 22]])
        draft = board("preview", token=pick["token"], target="1.1", delta_mm=[5, 0, 0])
        print("path", str(board("sweep", token=draft["id"]))[:160])
        result = board("apply", token=draft["id"])
        for _ in range(40):
            time.sleep(0.5)
            result = board("status")
            if result["revision"] != a["revision"]:
                break
        print("placement", str(result.get("job"))[:320])
        assert result["revision"] != a["revision"]
        import cadquery as cq

        part = cq.importers.importStep(str(root / "assembly.step")).solids().val()
        assert abs(part.BoundingBox().zlen - 10) < 1e-4
        print("step dimensions pass")
        for ex in go("init")["examples"]:
            d = go("new", example=ex["id"])
            print("gallery", ex["id"], len(d["view"]["glb"]))
        from mccad.simulator_modules import Lever, Line, run_case

        lever = run_case(
            Lever(
                engine="pymunk",
                effort_arm_mm=100,
                contact_arm_mm=8,
                gap_mm=0.2,
                force_n=12,
                mass_kg=0.115,
            )
        )
        production = run_case(Line(engine="simpy", units=10, station_seconds=[25, 45, 15]))
        print(
            "lever deg", lever["contact_deg"], "production seconds", production["elapsed_seconds"]
        )
        assert abs(lever["contact_deg"] - 1.43254) < 0.003
        assert production["elapsed_seconds"] == 490
        from types import SimpleNamespace

        import mujoco as mj
        import numpy as np

        from mccad.robot_sim import trial

        print("physics", mj.__version__, mj.__file__)
        model = mj.MjModel.from_xml_string(
            '<mujoco><worldbody><geom type="plane" size="2 2 0.1"/><body name="ball" pos="0 0 1"><freejoint/><geom name="sphere" type="sphere" mass="1" size=".1"/></body></worldbody></mujoco>'
        )
        state = mj.MjData(model)
        mj.mj_step(model, state, nstep=50)
        assert abs(state.qpos[2] - 0.949969) < 1e-7
        mj.mj_step(model, state, nstep=950)
        force = np.zeros(6)
        assert state.ncon == 1 and model.geom("sphere").id == 1 and model.body("ball").id == 1
        mj.mj_contactForce(model, state, 0, force)
        print("resting contact N", force[0])
        assert abs(force[0] - 9.81) < 0.01
        drive = SimpleNamespace(
            auxiliary_a=5,
            free_speed_mps=4.8,
            stall_current_a=400,
            stall_force_n=950,
            current_limit_a=180,
        )
        robot = SimpleNamespace(track_mm=550, wheelbase_mm=600, drive=drive)
        task = SimpleNamespace(
            turn_deg=90, distance_m=4, rolling=0.02, friction=0.9, open_v=12.6, battery_mohm=13
        )
        for turn in (False, True):
            result, _ = trial(
                root,
                "turn" if turn else "straight",
                {"mass_kg": 50, "yaw_inertia_kg_m2": 5},
                robot,
                task,
                turn,
            )
            print("turn" if turn else "straight", result)
            assert result["consistent"]
        print("PASS")

    exercise()
