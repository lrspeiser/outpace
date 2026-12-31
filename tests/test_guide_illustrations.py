import pytest

from mccad.guide_illustrations import seats
from mccad.make_guide import Guide, review_illustrations, validate


@pytest.fixture
def joint():
    identity = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    model = {
        "features": {
            "block": {"op": "rectangle_extrude", "size": [100, 50], "height": 10},
            "pocket": {"op": "box", "origin": [10, -1, -1], "size": [8, 52, 4]},
            "socket": {
                "op": "feature_stack",
                "base": "block",
                "steps": [{"operation": {"kind": "cut", "tool": "pocket"}}],
            },
            "tongue": {"op": "box", "size": [8, 50, 33]},
        },
        "occurrences": {"fixed": {"part": "a"}, "insert": {"part": "b"}},
        "parts": {"a": {"body": "socket"}, "b": {"body": "tongue"}},
    }
    plan = {
        "model": model,
        "placements": {
            "fixed": {"origin": [20, 5, 40], "rotation": identity},
            "insert": {"origin": [30, 5, 10], "rotation": identity},
        },
    }
    items = [
        {"id": key, "item": key.title(), "method": "make", "occurrences": [name]}
        for key, name in [("a", "fixed"), ("b", "insert")]
    ]
    step = {
        "items": ["a", "b"],
        "title": "Fit tongue",
        "action": "Seat the tongue",
        "check": "Flush",
        "callouts": [{"label": "Slot", "occurrence": "insert", "anchor": [0.5, 0.5, 0.5]}],
        "add_occurrences": ["fixed", "insert"],
        "underside_up": False,
    }
    guide = Guide.model_validate(
        {
            "purpose": "Fit",
            "supplies": [],
            "limits": ["Test fit only"],
            "instructions": [{"items": ["a", "b"], "route": "make", "detail": "Mill to drawing"}],
            "steps": [
                step,
                dict(
                    step,
                    title="Check",
                    action="Inspect",
                    add_occurrences=[],
                    requires=["fixed", "insert"],
                    callouts=[],
                ),
            ],
        }
    )
    return guide, items, plan


@pytest.mark.parametrize("face", [None, "+Z", "-X"])
def test_repairs_wrong_receiver_motion_and_target_once(joint, face):
    guide, items, plan = joint
    first, last = guide.steps
    first.insert_from = face
    assert [x["step"] for x in review_illustrations(guide, items, plan)] == [1, 2]
    validate(guide, items)
    assert first.add_occurrences == ["insert"] and first.insert_from == "-Z"
    assert first.underside_up and first.callouts[0].occurrence == "fixed"
    assert first.callouts[0].anchor == pytest.approx([0.14, 0.85, 0])
    assert last.requires == ["insert"] and last.add_occurrences == [] and last.insert_from is None
    assert last.callouts and review_illustrations(guide, items, plan) == []


def test_rotated_joint_uses_world_bounds(joint):
    guide, items, plan = joint
    for pose in plan["placements"].values():
        pose["rotation"] = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]
        x, y, z = pose["origin"]
        pose["origin"] = [z, y, -x]
    review_illustrations(guide, items, plan)
    step = guide.steps[0]
    assert step.insert_from == "-X"
    assert step.callouts[0].anchor == pytest.approx([0, 0.15, 0.86])


@pytest.mark.parametrize(
    "kind", ["suppressed", "through", "gap", "oblique", "ambiguous", "wrong_size"]
)
def test_no_guessed_motion(joint, kind):
    guide, items, plan = joint
    f = plan["model"]["features"]
    ops = f["socket"]["steps"]
    if kind == "suppressed":
        ops[0]["suppressed"] = True
    if kind == "through":
        f["pocket"]["size"][2] = 12
    if kind == "gap":
        f["tongue"]["size"][2] = 31
    if kind == "oblique":
        plan["placements"]["insert"]["rotation"] = [[0.8, 0.6, 0], [-0.6, 0.8, 0], [0, 0, 1]]
    if kind == "ambiguous":
        ops.extend(ops[:])
    if kind == "wrong_size":
        f["tongue"]["size"][0] = 12
    assert not seats(plan, items)
    review_illustrations(guide, items, plan)
    assert guide.steps[0].insert_from is None


def test_unrelated_occurrence_and_missing_receiver_are_blocked(joint):
    guide, items, plan = joint
    step = guide.steps[0]
    step.add_occurrences = ["foreign"]
    with pytest.raises(ValueError, match="unique additions"):
        review_illustrations(guide, items, plan)
    step.items = ["b"]
    step.add_occurrences = ["insert"]
    with pytest.raises(ValueError, match="receiving parts"):
        review_illustrations(guide, items, plan)


def test_pair_is_ordered_by_geometry_and_only_inserts_move(joint):
    guide, items, plan = joint
    model = plan["model"]
    f = model["features"]
    f["other"] = {**f["pocket"], "origin": [75, -1, -1]}
    f["socket"]["steps"].insert(0, {"operation": {"kind": "cut", "tool": "other"}})
    model["occurrences"]["another"] = {"part": "b"}
    plan["placements"]["another"] = {**plan["placements"]["insert"], "origin": [95, 5, 10]}
    items[1]["occurrences"].insert(0, "another")
    for step in guide.steps:
        step.occurrences = ["another", "fixed", "insert"]
    first, last = guide.steps
    first.add_occurrences = list(first.occurrences)
    last.requires = list(first.occurrences)
    last.callouts = [first.callouts[0].model_copy(update={"occurrence": "nonexistent"})]
    edits = review_illustrations(guide, items, plan)
    validate(guide, items)
    assert edits[0]["changes"]["callouts"]["before"][0]["occurrence"] == "insert"
    assert [c.label for c in first.callouts] == ["Left groove", "Right groove"]
    assert [c.anchor[0] for c in first.callouts] == pytest.approx([0.14, 0.79])
    assert all(c.occurrence == "fixed" for c in first.callouts)
    assert first.add_occurrences == last.requires == ["another", "insert"]
    assert last.callouts and all(c.occurrence in last.occurrences for c in last.callouts)
    assert review_illustrations(guide, items, plan) == []
