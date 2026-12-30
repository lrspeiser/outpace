"""Check browse, read, revocation and path validation in an isolated local folder."""

import os
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    os.environ["MCCAD_OUT"] = str(root / "Workspace")
    from mccad.project_sources import ProjectSources, access
    from mccad.windows_ui import handle

    doc = handle({"action": "new", "title": "Source QA"})
    p = doc["project"]
    directory = root / "Drawings"
    directory.mkdir()
    (directory / "notes.txt").write_text("dimension 17")
    conn = handle({"action": "connectFolder", "project": p, "_path": str(directory)})
    source = conn["connected"]["source"]

    def read(action, path):
        query = ProjectSources(project=p, action=action, source=source, path=path)
        return access(query, query)

    assert read("browse", "")["entries"][0]["name"] == "notes.txt"
    assert read("read", "notes.txt")["untrusted_text"] == "dimension 17"
    for name in ("../other.txt", "notes.txt:other.txt", "NUL.txt"):
        try:
            read("read", name)
        except ValueError:
            continue
        raise AssertionError("Unexpected file access")
    handle({"action": "disconnectFolder", "project": p, "source": source})
    try:
        read("read", "notes.txt")
    except ValueError:
        print("PASS read-only folder, invalid paths and disconnect")
    else:
        raise AssertionError("Disconnected source still visible")
