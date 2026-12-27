"""Build only in a fresh work directory. See README for the AVR and KiCad prerequisites."""

import argparse
import csv
import hashlib
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from mccad import eda

from .mechanical.model import build as mechanical

HERE = Path(__file__).resolve().parent


def build(work):
    root = work.resolve() / "Daylight"
    root.mkdir(parents=True)
    os.environ.update(MCCAD_OUT=str(root.parent / "runs"), MCCAD_TOKEN=secrets.token_hex(32))
    for name in ["buy.csv", "wires.csv", "BUILD.md"]:
        shutil.copyfile(HERE / name, root / name)
    with (root / "buy.csv").open() as stream, (root / "DigiKey.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["Manufacturer Part Number", "Quantity", "Reference Designator"])
        for row in csv.DictReader(stream):
            if row["Supplier URL"].startswith("https://www.digikey.com/"):
                writer.writerow(
                    [row["Manufacturer part number"], row["Quantity"], row["Reference"]]
                )
    shutil.copytree(
        HERE / "board",
        root / "board",
        ignore=shutil.ignore_patterns(".*", "*.kicad_prl", "*.json", "*backups*"),
    )
    board = root / "board"
    result = eda.import_bytes(
        (board / "board.kicad_pcb").read_bytes(), (board / "board.kicad_sch").read_bytes()
    )
    request = eda.ExportBoard(
        handle=result["handle"],
        manufacturing=True,
        layers=["F.Cu", "B.Cu", "F.Mask", "B.Mask", "F.Silkscreen", "Edge.Cuts"],
    )
    export = eda.eda_export(request)
    report = export["export"]
    if report["issues"] or report["kicad"]["status"] != "checked":
        raise RuntimeError("Board check failed")
    files = Path(os.environ["MCCAD_OUT"]) / "v2" / export["run"]
    with ZipFile(root / "Daylight-fabrication.zip", "w", ZIP_DEFLATED) as z:
        for f in report["fabrication_files"]:
            z.write(files / f, f)
    for f in ["kicad-erc.json", "kicad-drc.json", "board.step"]:
        shutil.copyfile(files / f, root / f)
    (root / "electrical-checks.json").write_text(json.dumps(report, indent=2) + "\n")
    cc = root / "firmware"
    cc.mkdir()
    for name in ["Makefile", "test.c", "daylight.c", "control.h"]:
        shutil.copyfile(HERE / "firmware" / name, cc / name)
    subprocess.run(["make", "check"], cwd=cc, check=True)
    (cc / "test-control").unlink()
    extra = ["-B" + os.environ["AVRBIN"]] if "AVRBIN" in os.environ else []
    subprocess.run(
        [
            "avr-gcc",
            *extra,
            "-mmcu=attiny85",
            "-std=c11",
            "-Os",
            "-Wall",
            "-Wextra",
            "-Werror",
            "daylight.c",
            "-o",
            "daylight.elf",
        ],
        cwd=cc,
        check=True,
    )
    subprocess.run(["avr-size", "daylight.elf"], cwd=cc, check=True)
    subprocess.run(
        ["avr-objcopy", "-O", "ihex", "-R", ".eeprom", "daylight.elf", "daylight.hex"],
        cwd=cc,
        check=True,
    )
    (cc / "daylight.elf").unlink()
    mechanical(root)
    shutil.copyfile(HERE / "mechanical/model.py", root / "model.py")
    hashes = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }
    (root / "manifest.json").write_text(
        json.dumps({"sha256": hashes, "status": "prototype"}, indent=2) + "\n"
    )
    with ZipFile(root.parent / "daylight-kit.zip", "w", ZIP_DEFLATED) as z:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(root.parent))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    build(parser.parse_args().work)
