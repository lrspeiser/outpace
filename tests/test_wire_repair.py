import numpy as np
import pytest
from pydantic import ValidationError

from mccad import assembly_edit, design_review
from mccad.wire_repair import Reroute, alternatives, repair

ARGS = {"run": "a" * 32, "wire": "wire_012", "report_sha256": "b" * 64, "trace_index": 1}


@pytest.mark.parametrize(
    "change",
    [
        {"run": "../other"},
        {"wire": "housing"},
        {"report_sha256": ""},
        {"trace_index": -1},
        {"trace_index": 70},
        {"clearance_mm": 0},
    ],
)
def test_selection_is_bounded_and_cannot_change_targets(change):
    with pytest.raises(ValidationError):
        Reroute(**(ARGS | change))


def test_elbows_retain_pins_and_tangents():
    path = np.array([[0, 0, 0], [0, 30, 0], [50, 30, 0], [50, 30, 45], [90, 30, 45]])
    candidates = list(alternatives(path, [48, 30, 0], 12, 3))
    assert any(not np.allclose(q, path) for q in candidates)
    for q in candidates:
        assert np.array_equal(q[[0, -1]], path[[0, -1]])
        assert np.array_equal(q[1, [0, 2]], [0, 0]) and q[1, 1] > 0
        assert np.array_equal(q[-2, 1:], [30, 45]) and q[-2, 0] < 90
    assert not list(alternatives(path[:3], path[0], 12, 3))


def test_wrong_report_unmarked_and_unsupported_rejected_before_edit(monkeypatch):
    monkeypatch.setattr(design_review, "local_handle", lambda run: run)
    row = {"name": "wire_012", "trace_mm": [[0, 0, 0], [2, 3, 5]]}
    report = {"routes": [row]}
    monkeypatch.setattr(
        assembly_edit, "signed_tree", lambda _, name: ({"sha256": {name: "b" * 64}}, report)
    )
    for change, message in [
        ({"report_sha256": "e" * 64}, "report changed"),
        ({"trace_index": 2}, "modeled wire"),
        ({"wire": "wire_099"}, "modeled wire"),
    ]:
        with pytest.raises(ValueError, match=message):
            repair(Reroute(**(ARGS | change)))
    for field in ("blocked", "loop_mm"):
        row[field] = 1
        with pytest.raises(ValueError, match="fully routed"):
            repair(Reroute(**ARGS))
        del row[field]
