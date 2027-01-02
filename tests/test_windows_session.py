"""Windows startup uses live provider checks before any route to the workspace."""

import asyncio

import pytest

from mccad import desktop_connection as conn
from mccad import windows_ui as ui
from mccad.codex_chat import InspectionGuard
from mccad.plan_usage import PlanMonitor


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setenv("MCCAD_DESKTOP", "1")
    monkeypatch.setattr(ui, "client", lambda name: "client.exe")
    return ui.DesktopSession()


@pytest.mark.parametrize(
    "op", ["new", "init", "open", "openFile", "tools", "tool", "selection", "chat"]
)
def test_locked(session, op):
    with pytest.raises(ui.ConnectionRequired):
        session.dispatch({"action": op})


def test_stale_session(session, monkeypatch):
    async def denied(provider):
        raise ValueError("token rejected SECRET")

    monkeypatch.setattr(conn, "verify", denied)
    result = session.dispatch({"action": "account", "provider": "codex"})
    assert result["issue"] == "login" and "SECRET" not in result["status"]
    assert not session.provider


def test_first_run_offers_billing_choice_before_using_installed_codex(session, monkeypatch):
    monkeypatch.setattr("mccad.openai_key.active", lambda: False)
    assert session.dispatch({"action": "startup"}) == {
        "provider": "codex",
        "automatic": False,
        "hasKey": False,
    }
    monkeypatch.setattr("mccad.openai_key.active", lambda: True)
    state = session.dispatch({"action": "startup"})
    assert state["hasKey"] and not state["automatic"]
    assert not session.provider


def test_recheck(session, monkeypatch):
    from types import SimpleNamespace

    from mccad.mcp import server

    async def ready(provider):
        return {"status": "connected"}

    async def registry():
        return [SimpleNamespace(name="outpace_connect")]

    monkeypatch.setattr(server, "list_tools", registry)
    monkeypatch.setattr(conn, "verify", ready)
    assert session.dispatch({"action": "account", "provider": "codex"})["connected"]
    with pytest.raises(ui.ConnectionRequired):
        session.dispatch({"action": "chat", "provider": "claude"})
    next_session = ui.DesktopSession()
    assert next_session.dispatch({"action": "startup"})["automatic"]
    with pytest.raises(ui.ConnectionRequired):
        next_session.dispatch({"action": "init"})
    session.dispatch({"action": "disconnect"})
    assert not next_session.dispatch({"action": "startup"})["automatic"]


def test_account_read_is_insufficient():
    class Fixture:
        meter = PlanMonitor("codex", lambda *a, **k: None)

        async def send(self, packet):
            assert packet["method"] == "initialized"

        async def call(self, method, **kwargs):
            if method == "initialize":
                return {}
            if method == "account/read":
                return {"account": {"type": "chatgpt", "email": "fixture"}}
            assert method == "account/rateLimits/read"
            raise TimeoutError

    with pytest.raises(TimeoutError):
        asyncio.run(conn.check_account(Fixture()))


@pytest.mark.parametrize("kind", ["mcp_tool_call", "mcpToolCall"])
def test_repeated_checks(kind):
    guard = InspectionGuard()
    item = {
        "type": kind,
        "server": "mccad",
        "tool": "inspect_design_goals",
        "status": "completed",
        "result": {"ok": True},
    }
    for i in range(10):
        guard.completed(dict(item, arguments={"run": "same", "access": i}))
    for i in range(3):
        guard.completed(dict(item, arguments={"run": "same"}))
    with pytest.raises(ValueError, match="identical"):
        guard.completed(dict(item, arguments={"run": "same"}))
