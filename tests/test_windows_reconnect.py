"""Exercise login recovery without browser launches or user credentials."""

import io
import json
import subprocess
from types import SimpleNamespace

import pytest

from mccad import codex_chat
from mccad import windows_ui as ui

ERROR = "Your access token could not be refreshed. Please log out and sign in again."
TRACE = "ChatGPT through Codex did not complete. Open the trace for details."
PROMPT = "Raise a display above my laptop."


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    return ui.handle({"action": "new", "title": "Study"})["project"]


def worker(monkeypatch, *events):
    class Child:
        def __init__(self, *args, **kwargs):
            self.stdin = io.BytesIO()
            self.stdout = [json.dumps(e).encode() for e in events]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def wait(self):
            return 0

    monkeypatch.setattr(ui, "subprocess", SimpleNamespace(Popen=Child, PIPE=subprocess.PIPE))


def test_draft_and_retry(project, monkeypatch):
    request = {
        "action": "chat",
        "project": project,
        "text": PROMPT,
        "provider": "codex",
        "quality": "fast",
    }
    progress = []
    worker(
        monkeypatch, {"event": "provider_error", "text": ERROR}, {"event": "error", "text": TRACE}
    )
    failed = ui.handle(request, progress.append)
    assert not progress and not failed["messages"]
    draft = failed["codexDrafts"]["design"]
    assert draft["text"] == PROMPT and draft["quality"] == "fast"
    reopened = ui.handle({"action": "open", "project": project})
    assert reopened["codexDrafts"]["design"] == draft
    worker(monkeypatch, {"event": "delta", "text": "Which display?"})
    request["retry"] = draft["id"]
    sent = ui.handle(request)
    assert [m["text"] for m in sent["messages"]] == [PROMPT, "Which display?"]
    assert not sent["codexDrafts"]
    with pytest.raises(ValueError, match="already changed"):
        ui.handle(request)


def test_recover_preview_three_without_rewriting_history(project):
    doc = ui.handle({"action": "open", "project": project})
    ui.message(doc, PROMPT, "user")
    ui.message(doc, ERROR + "\n" + TRACE)
    ui.remember(doc)
    path = ui.conversation_folder() / project / "main.json"
    before = path.read_bytes()
    reopened = ui.handle({"action": "open", "project": project})
    assert reopened["codexDrafts"]["design"]["text"] == PROMPT
    assert not reopened["messages"]
    assert before == path.read_bytes()


def test_tool_activity_disables_replay(project, monkeypatch):
    worker(monkeypatch, {"event": "tool_start"}, {"event": "provider_error", "text": ERROR})
    result = ui.handle({"action": "chat", "project": project, "text": PROMPT, "provider": "codex"})
    assert not result.get("codexDrafts")
    assert result["messages"][0]["text"] == PROMPT
    assert "Check the results" in result["messages"][-1]["text"]


def test_cancelled_login_does_not_send(monkeypatch):
    calls = []
    monkeypatch.setattr(codex_chat, "codex_binary", lambda: "codex.exe")

    def fail(args, **kwargs):
        calls.append(args)
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(ValueError, match="did not finish"):
        ui.handle({"action": "signIn"})
    assert calls == [["codex.exe", "login"]]
