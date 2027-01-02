"""Physical and UI-contract controls for a generic parcel sorter with loose spheres."""

import hashlib
import json

import numpy as np
import pytest

from mccad.codex_session import publish_result
from mccad.payload_turn import solve

pytestmark = pytest.mark.motion


def carrier(folder, *, barriers, shape="sphere"):
    # A flat pallet in its own coordinate system, unrelated to any demo asset.
    elements = {
        "base": ([0, 0, 5], [300, 300, 10], "box"),
        "bead": ([0, 0, 35], [50, 50, 50], shape),
    }
    if barriers:
        for s in (-1, 1):
            elements[f"outer{s}"] = ([145 * s, 0, 60], [10, 300, 100], "box")
            elements[f"end{s}"] = ([0, 145 * s, 60], [280, 10, 100], "box")
    poses, bounds, parts, occ, features = {}, {}, {}, {}, {}
    for k, (p, size, op) in elements.items():
        poses[k] = {"origin": p, "rotation": np.eye(3).tolist()}
        bounds[k] = np.r_[
            np.array(p) - np.array(size) / 2, np.array(p) + np.array(size) / 2
        ].tolist()
        parts[k] = {"body": k}
        occ[k] = {"part": k, "mass_g": 60}
        features[k] = {"op": op, "radius": 25, "size": size}
    plan = {
        "model": {"features": features, "parts": parts, "occurrences": occ},
        "placements": poses,
    }
    props = {"occurrences": occ, "bounds_mm": bounds, "reference_roles": {"bead": "payload"}}
    manifest = {"run": "sorter", "sha256": {}}
    for name, value in [("plan.json", plan), ("properties.json", props)]:
        data = json.dumps(value).encode()
        (folder / name).write_bytes(data)
        manifest["sha256"][name] = hashlib.sha256(data).hexdigest()
    return manifest


@pytest.mark.parametrize("side,sign", [("left", 1), ("right", -1)])
def test_follow_real_contacts(tmp_path, side, sign):
    pytest.importorskip("mujoco")
    base = carrier(tmp_path, barriers=False)
    a = solve(tmp_path, base, direction=side)
    fine = solve(tmp_path, base, direction=side, dt=0.00025)
    assert a["retained"] == 0 and a["first_exit_s"]["bead"] == pytest.approx(
        fine["first_exit_s"]["bead"], abs=0.004
    )
    assert a["frames"][-1][1] == pytest.approx(sign * 90, abs=0.01)
    kept = solve(tmp_path, carrier(tmp_path, barriers=True), direction=side)
    assert kept["retained"] == 1 and not kept["first_exit_s"]
    assert "outer" + str(-sign) in kept["first_contact_s"]
    assert a["frames"][0] == kept["frames"][0]
    events = []
    publish_result(
        "test_payload_turn", kept, "trial", lambda name, **args: events.append((name, args))
    )
    assert ("turn_replay", {"replay": kept}) in events


def test_reject_bad_turn(tmp_path):
    pytest.importorskip("mujoco")
    base = carrier(tmp_path, barriers=False)
    for kwargs in [
        {"speed": 10},
        {"direction": "up"},
        {"floor": "missing"},
        {"loads": ["base"]},
    ]:
        with pytest.raises(ValueError):
            solve(tmp_path, base, **kwargs)
    with pytest.raises(ValueError, match="solid round"):
        solve(tmp_path, carrier(tmp_path, barriers=True, shape="box"))
    with pytest.raises(ValueError, match="changed"):
        solve(tmp_path, base)
