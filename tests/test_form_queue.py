"""Offline queue confirmation tests. Never use a live printer or a live PreForm server."""

from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest

from mccad import form_queue as queue
from mccad.packages import save, sha


@pytest.fixture
def review(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    folder = "a" * 32
    run = "e" * 32
    root = tmp_path / "desktop" / "manufacturing" / folder
    root.mkdir(parents=True)
    model = root / "Supported-model.form"
    model.write_bytes(b"test fixture")
    picture = root / "Review.png"
    picture.write_bytes(b"render")
    request = {"folder": folder, "digest": sha(model), "run": run}
    settings = {
        "machine_type": "Example",
        "material_code": "A",
        "print_setting": "DEFAULT",
        "layer_thickness_mm": 0.1,
    }
    checks = {
        "in_bounds": True,
        "has_supports": True,
        "is_manifold": True,
        "cup_count": 0,
        "percent_unsupported": 0,
        "minima_count": 0,
    }
    receipt = {"folder": folder, "warning": "check material", "files": [{"sha256": sha(model)}]}
    payload = {
        "receipt": receipt,
        "after": checks,
        "profile": "test",
        "image_sha256": sha(picture),
        "run": run,
        "printer_id": "Test-1",
        "issues": [],
        "settings": settings,
    }
    save(root, "review.json", payload)
    queue.seal(root)
    device = {
        "product_name": "Form Studio 1",
        "connection_type": "USB",
        "is_connected": True,
        "id": "Test-1",
        "tank_material_code": "A",
        "cartridge_data": {"one": {"cartridgeMaterialCode": "A"}},
    }
    material = {"label": "Example", "material_settings": [{"scene_settings": settings}]}
    reply = {
        "scene/open": {"scenes": [{"scene_id": "draft"}]},
        "print-setting/list": {
            "printer_types": [
                {"supported_product_names": ["Form Studio 1"], "materials": [material]}
            ]
        },
        "device/list": {"devices": [device]},
    }
    calls = []

    def post(path, json):
        calls.append((path, json))
        return httpx.Response(
            200, json={"job_id": "one"}, request=httpx.Request("POST", "https://example.invalid")
        )

    client = SimpleNamespace(post=post)
    monkeypatch.setattr(queue.preform, "server", lambda: nullcontext(client))
    monkeypatch.setattr(queue.preform, "call", lambda _, path, **kw: reply[path])
    monkeypatch.setattr(queue.preform, "check", lambda *_: ({"scene_settings": settings}, checks))
    return SimpleNamespace(
        root=root,
        request=request,
        approved={**request, "serial": "Test-1", "confirm_queue": True},
        payload=payload,
        device=device,
        checks=checks,
        calls=calls,
        client=client,
    )


def test_review_is_read_only_and_upload_is_one_shot(review):
    assert queue.job(review.request)["allowed"] and not review.calls
    with pytest.raises(ValueError):
        queue.job({**review.approved, "serial": "other"})
    assert not review.calls
    assert queue.job(review.approved) == {"job_id": "one"}
    assert review.calls == [
        (
            "scene/print/",
            {
                "scene_id": "draft",
                "job_name": "Outpace eeeeeeee",
                "printer": "Test-1",
                "print_now": False,
            },
        )
    ]
    assert not queue.job(review.request)["allowed"]
    with pytest.raises(ValueError):
        queue.job(review.approved)
    assert len(review.calls) == 1


@pytest.mark.parametrize(
    "change", ["resin", "device", "virtual", "supports", "model", "proof", "preview", "warning"]
)
def test_changed_or_unverified_build_is_blocked(review, change):
    if change == "resin":
        review.device["tank_material_code"] = "B"
    if change == "device":
        review.device["id"] = "other"
    if change == "virtual":
        review.device["connection_type"] = "VIRTUAL"
    if change == "supports":
        review.checks["minima_count"] = 1
    if change == "model":
        (review.root / "Supported-model.form").write_bytes(b"altered")
    if change == "proof":
        (review.root / "review.proof").write_text("invalid")
    if change == "preview":
        (review.root / "Review.png").write_bytes(b"other")
    if change == "warning":
        save(review.root, "review.json", {**review.payload, "issues": ["unsupported"]})
        queue.seal(review.root)
        assert not queue.job(review.request)["allowed"]
    with pytest.raises(ValueError):
        queue.job(review.approved)
    assert not review.calls


def test_ambiguous_response_cannot_upload_twice(review):
    def lost(*a, **k):
        review.calls.append(True)
        raise httpx.ReadTimeout("unknown delivery")

    review.client.post = lost
    for _ in range(2):
        with pytest.raises(ValueError):
            queue.job(review.approved)
    assert len(review.calls) == 1
