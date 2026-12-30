"""Reference AP242 snapshot. Never use ordinal IDs on another export."""

import json
from functools import cache
from pathlib import Path

SOURCE = "b84943ea2ab40927f759cea914361e7311c412dcc257de2fee8204ab2021cb51"


@cache
def qualification_profile():
    """Only the reviewed geometry for the pinned STEP may supply occurrence IDs."""
    path = Path(__file__).with_name("simulators") / (SOURCE + ".json")
    profile = json.loads(path.read_bytes())
    if profile["survey"]["source"] != SOURCE:
        raise ValueError("Qualification profile does not match the STEP")
    return profile["qualification"]
