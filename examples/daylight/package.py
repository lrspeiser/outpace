"""Package the standalone example and the editable KiCad project for Outpace."""

import base64
import gzip
import io
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from desktop.Simulation import package as simulation


def build(dest):
    dest.mkdir(parents=True, exist_ok=True)
    project = io.BytesIO()
    with ZipFile(project, "w", ZIP_DEFLATED) as archive:
        board = ROOT / "board"
        files = [
            board / name
            for name in (
                "board.kicad_pro",
                "board.kicad_pcb",
                "board.kicad_sch",
                "README.md",
                "Daylight.kicad_sym",
                "fp-lib-table",
                "sym-lib-table",
            )
        ]
        for path in files + sorted((board / "Daylight.pretty").glob("*.kicad_mod")):
            name = "Daylight/" + path.relative_to(board).as_posix()
            archive.writestr(ZipInfo(name), path.read_bytes(), compress_type=ZIP_DEFLATED)
    (dest / "Daylight-KiCad.zip").write_bytes(project.getvalue())
    svg = (ROOT / "schematic.svg").read_text()
    kit = (ROOT.parents[1] / "website/assets/daylight-kit.zip").read_bytes()
    (dest / "Daylight-kit.zip").write_bytes(kit)
    with ZipFile(io.BytesIO(kit)) as archive:
        glb = archive.read("Daylight/assembly.glb")
    css, js, models = simulation.build(dest)
    html = (ROOT / "index.html").read_text()
    for token, data in {
        "@@CSS@@": css,
        "@@STUDY@@": js,
        "@@LAMP@@": simulation.script_data(models["lamp"]),
        "@@KIT@@": base64.b64encode(kit).decode(),
        "@@GLB@@": base64.b64encode(glb).decode(),
        "@@PROJECT@@": base64.b64encode(project.getvalue()).decode(),
        "@@SCHEMATIC@@": svg,
        "@@LAYOUT@@": json.dumps(json.loads((ROOT / "layout.json").read_text())),
        "@@THREE@@": "/* "
        + (ROOT / "THREE-LICENSE.txt").read_text()
        + " */\n"
        + gzip.decompress((ROOT / "three.js.gz").read_bytes()).decode(),
        "@@APP@@": (ROOT / "lamp.js").read_text(),
    }.items():
        html = html.replace(token, data)
    (dest / "Daylight.html").write_text(html)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
