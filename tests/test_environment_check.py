import pytest

from mccad.chat_results import receipts
from mccad.environment_check import groups, measure
from mccad.review_export import motion_receipt


def test_environment_gaps_contacts_penetration_and_exclusions():
    cq = pytest.importorskip("cadquery")
    plan = {
        "model": {
            "occurrences": {
                "piece": {},
                "room": {"role": "surroundings"},
                "reserve": {"role": "keep_out"},
                "bit": {"role": "tooling"},
                "load": {"role": "payload"},
            }
        }
    }
    block = cq.Workplane("XY").box(4, 4, 4).val()
    objects = {
        "piece": block,
        "reserve": block,
        "bit": block.translate((50, 0, 0)),
        "load": block.translate((-50, 0, 0)),
    }
    for offset, status in [(5, "gap"), (4, "contact"), (3, "overlap")]:
        objects["room"] = block.translate((offset, 0, 0))
        result = measure(plan, objects)
        assert result["pairs"] == 3
        assert result["status"] == status
        assert result["nearest"] == ["piece", "room"]
    assert result["overlaps"][0]["volume_mm3"] == pytest.approx(16)
    objects["room"] = cq.Workplane("XY").box(1, 1, 1).val()
    assert measure(plan, objects)["overlap_count"] == 1
    with pytest.raises(ValueError, match="environment"):
        groups({"model": {"occurrences": {"widget": {}}}})


def test_link_the_measurement_without_showing_local_ids_in_fields():
    result = motion_receipt(
        {
            "motion": {"status": "blocked", "unit": "mm", "witness": {"pair": ["bar", "pin"]}},
            "selected": "a" * 32,
            "run": "b" * 32,
            "revision": "c" * 64,
        }
    )
    result["test_setup"] = "The hinge should swing the cover clear of its stop."
    (row,) = receipts("preview_sweep", result)
    assert row["motionRun"] == "b" * 32
    assert "a" * 32 not in str(row["fields"]) and "b" * 32 not in str(row["fields"])
    assert {"label": "Test setup", "value": result["test_setup"]} in row["fields"]
    result["motion_run"] = "../bogus"
    assert "motionRun" not in next(receipts("preview_sweep", result))
