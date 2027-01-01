"""No real account, credential vault, network, or billable calls."""

import asyncio
import io
import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from mccad import codex_chat, desktop_connection, model_quality, provider_setup, windows_ui
from mccad import openai_key as keys
from mccad.desktop_chat import Prompt


@pytest.fixture()
def store(monkeypatch, tmp_path):
    values = {}
    key = "sk-proj-" + uuid4().hex

    def vault(action, data=b""):
        if action == "load":
            return values["key"]
        if action == "save":
            values["key"] = data
            return b"ciphertext"
        if action == "remove":
            values.clear()

    def get(url, **kwargs):
        assert url == "https://api.openai.com/v1/models"
        assert kwargs["headers"]["Authorization"] == "Bearer " + key
        assert not kwargs["follow_redirects"] and not kwargs["trust_env"]
        return httpx.Response(200, json={"data": [{"id": v} for v in keys.MODELS.values()]})

    monkeypatch.setenv("MCCAD_OUT", str(tmp_path / "workspace"))
    monkeypatch.setattr(keys, "directory", lambda: tmp_path / "local")
    monkeypatch.setattr(keys, "_vault", vault)
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(codex_chat, "codex_binary", lambda: "codex")
    return key


@pytest.mark.parametrize("model", list(keys.MODELS))
def test_metered_route(store, model, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.invalid")
    monkeypatch.setenv("CODEX_API_KEY", "ambient-key")
    keys.activate("  " + store + "\n", model)
    assert store.encode() not in (keys.directory() / "credential").read_bytes()
    req = Prompt(
        action="prompt",
        provider="codex",
        context={"project": "a-design"},
        text="Design a bracket",
        turn=uuid4().hex,
        quality="best",
        agent_mode=True,
        personal_context=True,
        parallel_design=True,
    )
    routed = model_quality.desktop_selection(req)
    assert not routed.personal_context and not routed.parallel_design
    assert routed.model == keys.MODELS[model]
    flags = codex_chat.cli_arguments(
        keys.directory(),
        req.turn,
        "Outpace",
        keys.directory(),
        model=routed.model,
        quality=routed.quality,
    )
    assert routed.model in flags and 'model_reasoning_effort="high"' in flags
    assert store not in str(flags)
    _, env = asyncio.run(codex_chat.signed_in_cli())
    assert env["CODEX_API_KEY"] == store and "OPENAI_BASE_URL" not in env
    assert str(keys.directory()) in env["CODEX_HOME"]
    assert store not in env["CODEX_HOME"]
    assert env["CODEX_HOME"] != keys.environment({}, store + "a")["CODEX_HOME"]
    receipt = asyncio.run(desktop_connection.verify("codex"))
    assert receipt["api"] and store not in str(receipt)
    keys.remove()
    assert keys.load() is None and not keys.active()
    assert model_quality.desktop_selection(req).quality == "best"


@pytest.mark.parametrize("status", [301, 401, 403, 429, 500, 200])
def test_failed_replacement_preserves_existing_key(store, monkeypatch, status):
    keys.activate(store, "sol")
    candidate = "sk-proj-" + uuid4().hex
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **k: httpx.Response(
            status, json={"error": candidate, "data": [{"id": "unrelated"}]}
        ),
    )
    with pytest.raises(keys.KeyProblem) as e:
        keys.activate(candidate, "terra")
    assert candidate not in str(e.value)
    assert keys.load() == store and keys.settings()["model"] == "sol"


def test_mac_setup_stdio(store, monkeypatch, capsys):
    monkeypatch.setattr(provider_setup, "find", lambda name: "codex")
    monkeypatch.setattr(sys, "argv", ["setup", "activateKey", "codex"])
    packet = json.dumps({"key": store, "model": "luna"}).encode()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(packet)))
    provider_setup.main()
    assert json.loads(capsys.readouterr().out) == {"state": "keyReady"}
    assert provider_setup.inspect_client("codex")["state"] == "keyReady"
    monkeypatch.setattr(sys, "argv", ["setup", "removeKey", "codex"])
    provider_setup.main()
    assert json.loads(capsys.readouterr().out) == {"state": "removed"}
    assert not keys.active()


def test_windows_first_run(store, monkeypatch):
    from mccad.mcp import server

    async def tools():
        return [SimpleNamespace(name="outpace_connect")]

    monkeypatch.setattr(server, "list_tools", tools)
    monkeypatch.setattr(windows_ui, "client", lambda _: "codex")
    app = windows_ui.DesktopSession()

    def check(action, **data):
        result = app.dispatch({"action": action, "provider": "codex", **data}, lambda _: None)
        assert store not in str(result)
        return result

    assert check("activateKey", key="bad", model="astra")["issue"] == "invalid"
    assert app.provider is None
    assert check("activateKey", key=store, model="terra")["connected"]
    assert store.encode() not in app.preference.read_bytes()
    assert check("account")["api"]
    assert check("signIn")["issue"] == "key"
    assert check("removeKey") and not keys.active()
    assert app.provider is None


def test_agent_refuses_wrong_auth_and_redacts(store):
    class Server:
        async def call(self, method, **params):
            if method == "account/login/start":
                assert params == {"type": "apiKey", "apiKey": store}
                return {}
            return {"account": {"type": "chatgpt"}}

    with pytest.raises(keys.KeyProblem) as e:
        asyncio.run(keys.login(Server(), store))
    assert store not in str(e.value)
    assert store not in str(keys.failure("invalid_api_key " + store))


def test_corrupt_credential_fails_closed(store):
    keys.activate(store, "sol")
    (keys.directory() / "credential").write_text("{}")
    with pytest.raises(keys.KeyProblem):
        asyncio.run(codex_chat.signed_in_cli())
    keys.remove()
    assert not keys.active()
