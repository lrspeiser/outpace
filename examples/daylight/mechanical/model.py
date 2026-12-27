"""Build the enclosure using the same model as Outpace CAD Chat."""

import shutil
import sys
from pathlib import Path

from mccad.daylight_model import build

if __name__ == "__main__":
    dest = Path(sys.argv[1])
    shutil.copytree(Path(__file__).resolve().parents[1] / "board", dest / "board")
    build(dest)
