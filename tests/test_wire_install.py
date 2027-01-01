from types import SimpleNamespace

import cadquery as cq
import numpy as np

from mccad.wire_install import anchors, direct_path
from mccad.wire_supports import fixture_candidate


def test_passage_uses_actual_shape_not_just_the_bounding_box():
    panel = cq.Workplane("XY").box(48, 48, 2)
    hole = panel.faces(">Z").workplane().hole(10).val()
    row = {"source": "plug", "target": "socket", "od_mm": 4}
    scene = SimpleNamespace(
        nearby=lambda lo, hi: ["plug", "socket", "panel"],
        rows={
            "panel": {
                "ref": 1,
                "names": ["test", "Base panel", "SOLID"],
                "bounds": [-24, -24, -1, 24, 24, 1],
            }
        },
        tree={"definitions": {1: {"kind": "Solid", "valid": True}}},
        body=lambda key: hole,
    )
    a, b = np.array([0.0, 0.0, -20]), np.array([0.0, 0.0, 20])
    clear = direct_path(scene, row, a, b, [1])
    assert not clear["through"] and not clear["incomplete"]
    # Centerline through the existing hole, but the outside of this wire clips its edge.
    offset = np.array([4.0, 0.0, 0.0])
    blocked = direct_path(scene, row, a + offset, b + offset, [1])
    assert blocked["through"][0]["part"] == "Base panel"
    assert direct_path(scene, row, a, b, [0])["incomplete"]


def test_fixed_span_cannot_borrow_slack_from_the_other_side_of_a_tie():
    row = {"source": "start", "target": "end", "start_pin": "A", "end_pin": "B", "extra_mm": 30}
    path = np.array([[0, 0, 0], [0, 10, 0], [10, 10, 0], [10, 0, 0], [20, 0, 0]], dtype=float)
    sweeps = [
        ("slide", {"end"}, [(0, np.eye(3), np.zeros(3)), (6, np.eye(3), np.array([6, 0, 0]))])
    ]
    pad = {"center_mm": path[3], "host": "base", "obstacles": [], "name": "tie"}
    assert anchors(row, path, [], sweeps)["short_mm"] == 0
    fixed = anchors(row, path, [pad], sweeps)
    assert fixed["short_mm"] == 6
    assert fixed["worst"] == {"study": "slide", "at": 6, "start": "tie", "end": "B"}
    assert pad["along_mm"] == 30
    assert not anchors(row, path, [pad], [])["moving"]
    assert anchors(row, path, [dict(pad, obstacles=["lid"])], sweeps)["short_mm"] == 0


def test_avoid_active_devices_as_hosts():
    assert fixture_candidate(["base", "deck", "SOLID"])
    for part in ["Drive_Motor_Right", "battery", "radio", "Fuse controller", "wheel-1"]:
        assert not fixture_candidate(["base", part, "SOLID"])
