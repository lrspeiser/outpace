from copy import deepcopy

import cadquery as cq
import pytest

from mccad.assembly_inspection import inspect_solids
from mccad.mount_move import inspect_mount, move
from mccad.sharing.collaboration import message_hash
from mccad.sharing.comparison import compare_chat


@pytest.fixture
def stack():
    return {
        "kind": "custom.v1",
        "graph": {
            "unit": "mm",
            "version": "model.v1",
            "frames": {"row": {"origin": [0, 10, 0]}},
            "features": {
                "rod": {"op": "cylinder", "radius": 1, "height": 10, "origin": [0, 0, 0]},
                "blank": {"op": "box", "size": [20, 12, 2], "origin": [-10, -6, 0]},
                "hole": {"op": "cylinder", "origin": [0, 0, -1], "radius": 1.25, "height": 4},
                "drilled": {"op": "cut", "stock": "blank", "tool": "hole"},
            },
            "parts": {"post": {"body": "rod"}, "plate": {"body": "drilled"}},
            "occurrences": {
                "one": {"part": "post", "origin": [0, 0, 0]},
                "two": {"part": "plate", "origin": [0, 0, 0]},
                "three": {"part": "plate", "origin": [0, 0, 8]},
                "spare": {"part": "plate", "frame": "row", "origin": [0, 0, 0]},
            },
        },
    }


def test_only_relocate_matching_bores(stack):
    copy = deepcopy(stack)
    revised, report = move(stack, "one", [2, 3, 0])
    assert stack == copy
    assert set(report) == {"two", "three"}
    g = revised["graph"]
    assert g["occurrences"]["one"]["origin"] == [2, 3, 0]
    assert g["occurrences"]["spare"]["part"] == "plate"
    assert g["features"]["hole"]["origin"] == [0, 0, -1]
    for key in report:
        body = g["parts"][g["occurrences"][key]["part"]]["body"]
        cutter = g["features"][body]["tool"]
        assert g["features"][cutter]["origin"] == [2, 3, -1]
    assert move(stack, "one", [0, 0, 1])[1] == {}


@pytest.mark.parametrize("offset", [[9, 0, 0], [0, 0, 0], [float("nan"), 0, 0], [0, 0]])
def test_reject_breakout_and_invalid_input(stack, offset):
    with pytest.raises(ValueError):
        move(stack, "one", offset)


def test_protect_references_and_rotated_frames(stack):
    item = stack["graph"]["occurrences"]["one"]
    item["role"] = "keep_out"
    with pytest.raises(ValueError):
        move(stack, "one", [1, 0, 0])
    item.update(role="product", frame="row")
    stack["graph"]["frames"]["row"]["rotation"] = [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]
    with pytest.raises(ValueError):
        move(stack, "one", [1, 0, 0])


def test_step_measurement_rejects_ambiguous_centres():
    post = cq.Workplane("XY").circle(1).extrude(8).val()
    plate = cq.Workplane("XY").rect(10, 10).circle(1.25).extrude(2).val()
    props = {"occurrences": {"post": {"center_mm": [0, 0, 4]}, "plate": {"center_mm": [0, 0, 1]}}}
    check = inspect_mount([post, plate], props, ["post", "plate"])
    assert check["summary"]["gaps_mm"] == {"plate": 0.25}
    with pytest.raises(ValueError):
        inspect_mount([post, plate, plate], props, ["post", "plate"])


def test_large_check_distinguishes_contact_and_interference():
    cube = cq.Workplane("XY").box(1, 1, 1).val()
    objects = [cube.translate((x, 0, 0)) for x in range(97)]
    report = inspect_solids(objects, {})["summary"]
    assert report["positive_volume_pairs"] == 0 and report["pairs_screened"] == 4656
    objects[0] = cube.translate((0.5, 0, 0))
    report = inspect_solids(objects, {})["summary"]
    assert report["positive_volume_pairs"] == 1
    assert report["largest_mm3"][0][2] == pytest.approx(0.5)


def test_two_edits_to_one_chat_message_are_not_independent_appends():
    old = {"chatID": "original", "text": "Black"}
    first = {"messages": [{**old, "text": "Teal"}, {"text": "One"}]}
    second = {"messages": [{**old, "text": "Gray"}, {"text": "Two"}]}
    rows = compare_chat(first, second, {"sent": {"original": message_hash(old)}})
    assert len(rows) == 3
    assert rows[0]["conflict"] and "Teal" in rows[0]["before"] and "Gray" in rows[0]["after"]
    assert rows[1]["after"] == rows[2]["before"] == ""
