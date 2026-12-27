"""Install the checked robot and lamp examples as read-only app resources."""

import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZipFile

FILES = (
    "manifest.json",
    "assembly.step",
    "robot.glb",
    "plan.json",
    "decision.json",
    "properties.json",
    "buy.csv",
    "make.csv",
    "drill.csv",
    "shop.pdf",
    "payload-check.json",
    "cargo_deck.dxf",
    "cargo-post.pdf",
)
SAMPLES = (
    ("first-design", "Cargo robot", "First design · 4.76 mm deck"),
    ("stiffer-platform", "Stiffer platform", "Revision · 6.35 mm deck"),
)


def sample(repo, destination):
    lamp = destination / "daylight"
    lamp.mkdir(parents=True, exist_ok=True)
    with ZipFile(repo / "website/assets/daylight-kit.zip") as archive:
        for name in ("manifest.json", "assembly.step", "assembly.glb", "buy.csv", "make.csv"):
            data = archive.read("Daylight/" + name)
            if name == "manifest.json":
                hashes = json.loads(data)["sha256"]
            elif hashlib.sha256(data).hexdigest() != hashes[name]:
                raise ValueError("Modified lamp sample " + name)
            (lamp / name).write_bytes(data)
    (lamp / "sample.json").write_text(
        json.dumps(
            {"title": "Daylight desk lamp", "subtitle": "5 V · 3D printing, light sensor and PCB"}
        )
    )
    for key, title, subtitle in SAMPLES:
        root = destination / key
        root.mkdir(parents=True, exist_ok=True)
        with ZipFile(repo / "examples" / "robot-trial" / "results" / (key + ".zip")) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            for name in FILES:
                contents = archive.read(name)
                if (
                    name != "manifest.json"
                    and hashlib.sha256(contents).hexdigest() != manifest["sha256"][name]
                ):
                    raise ValueError(f"modified sample {key}/{name}")
                (root / name).write_bytes(contents)
        (root / "sample.json").write_text(json.dumps({"title": title, "subtitle": subtitle}) + "\n")


if __name__ == "__main__":
    sample(Path(sys.argv[1]), Path(sys.argv[2]))
