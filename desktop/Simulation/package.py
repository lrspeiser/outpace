"""Bundle the same offline controls in the desktop workspace and embedded examples."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = ROOT.parents[1] / "mccad/simulators/studies"


def script_data(value):
    return json.dumps(value).replace("<", r"\u003c")


def build(dest):
    models = {p.stem: json.loads(p.read_text()) for p in sorted(MODELS.glob("*.json"))}
    css = (ROOT / "study.css").read_text()
    js = (ROOT / "study.js").read_text()
    html = (ROOT / "index.html").read_text()
    html = html.replace("@@CSS@@", css).replace("@@JS@@", js)
    (dest / "Simulation.html").write_text(html.replace("@@STUDIES@@", script_data(models)))
    return css, js, models
