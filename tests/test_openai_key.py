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
    from mccad import desktop_chat

    async def direct(request, command, args, emit, **kwargs):
        assert request == routed
        assert command == sys.executable
        assert args == ["-m", "mccad.chat_tools", req.turn]
        return "direct"

    monkeypatch.setattr(desktop_chat, "chat_turn", direct)
    monkeypatch.setattr(codex_chat, "codex_binary", lambda: pytest.fail("Codex invoked"))
    path = keys.directory() / "a" / req.turn
    path.mkdir(parents=True)
    assert asyncio.run(codex_chat.codex_turn(routed, path, None, None)) == "direct"
    receipt = asyncio.run(desktop_connection.verify("codex"))
    assert receipt["api"] and store not in str(receipt)
    keys.remove()
    with pytest.raises(ValueError, match="settings changed"):
        asyncio.run(codex_chat.codex_turn(routed, path, None, None))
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
    monkeypatch.setattr(provider_setup, "find", lambda name: None)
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
    monkeypatch.setattr(windows_ui, "client", lambda _: None)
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


def test_corrupt_credential_fails_closed(store):
    keys.activate(store, "sol")
    (keys.directory() / "credential").write_text("{}")
    with pytest.raises(keys.KeyProblem):
        asyncio.run(desktop_connection.verify("codex"))
    keys.remove()
    assert not keys.active()


def dispatch(store, monkeypatch, handler):
    from mccad import openai_direct

    keys.activate(store, "astra")
    req = model_quality.desktop_selection(
        Prompt(
            action="prompt",
            provider="codex",
            text="Read this design",
            turn=uuid4().hex,
            context={"project": "a-design"},
        )
    )
    events = []
    orig = httpx.AsyncClient

    def client(**options):
        assert not options["trust_env"] and not options["follow_redirects"]
        return orig(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setattr(httpx, "AsyncClient", client)

    class Session:
        async def list_tools(self):
            return SimpleNamespace(
                tools=[
                    SimpleNamespace(name=n, description=n, inputSchema={"type": "object"})
                    for n in ("revision_read", "arbitrary_shell")
                ]
            )

        async def call_tool(self, name, args):
            assert name == "revision_read" and not args
            return SimpleNamespace(
                isError=False, structuredContent={"revision": "saved"}, content=[]
            )

    asyncio.run(
        openai_direct.direct_turn(req, Session(), lambda kind, **data: events.append((kind, data)))
    )
    assert store not in str(events)
    return events


def test_direct_tool_loop(store, monkeypatch):
    seen = []

    def handler(request):
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["Authorization"] == "Bearer " + store
        body = json.loads(request.content)
        assert store not in str(body)
        assert body["store"] is False and body["model"] == keys.MODELS["astra"]
        assert [t["name"] for t in body["tools"]] == ["revision_read"]
        seen.append(body)
        if len(seen) == 1:
            output = [
                {"type": "reasoning", "encrypted_content": "opaque"},
                {
                    "type": "function_call",
                    "name": "revision_read",
                    "call_id": "abc",
                    "arguments": "{}",
                },
            ]
        else:
            assert body["input"][-3]["encrypted_content"] == "opaque"
            answer = body["input"][-1]
            assert (
                answer["call_id"] == "abc" and json.loads(answer["output"])["revision"] == "saved"
            )
            output = []
        data = {
            "type": "response.completed",
            "response": {"output": output, "usage": {"input_tokens": 11, "output_tokens": 3}},
        }
        return httpx.Response(200, text="data: " + json.dumps(data) + "\n\n")

    events = dispatch(store, monkeypatch, handler)
    usage = [d["counts"] for kind, d in events if kind == "model_usage"]
    assert len(seen) == 2 and [d["input"] for d in usage] == [11, 22] and usage[-1]["output"] == 6


@pytest.mark.parametrize(
    "status,code,match",
    [
        (401, "invalid_api_key", "key"),
        (403, "permission_denied", "permission"),
        (429, "api_key_spend_limit_exceeded", "spend limit"),
        (429, "rate_limit_exceeded", "rate limit"),
        (500, "other", "HTTP 500"),
        (200, "response.incomplete", "size limit"),
        (200, "unexpected", "ended early"),
    ],
)
def test_direct_error_redaction(store, monkeypatch, status, code, match):
    def handler(request):
        if status == 200:
            return httpx.Response(status, text="data: " + json.dumps({"type": code}) + "\n\n")
        return httpx.Response(status, json={"error": {"code": code, "message": store}})

    with pytest.raises(ValueError, match=match) as exc:
        dispatch(store, monkeypatch, handler)
    assert store not in str(exc.value)


def test_catalog_is_limited_to_project_profile(store):
    from mccad import openai_direct as direct

    request = Prompt(
        action="prompt",
        provider="codex",
        text="Check the fit",
        turn=uuid4().hex,
        context={"project": "a-design"},
    )
    names = (set(direct.LABELS) - {"assembly_verify"}) | {"arbitrary_shell"}
    tools = direct.ToolSet(
        request, [SimpleNamespace(name=n, description=n, inputSchema={}) for n in sorted(names)]
    )

    def load(names):
        call = {
            "name": "load_cad_tools",
            "arguments": json.dumps({"names": names}),
            "call_id": "test",
        }
        return json.loads(asyncio.run(tools.execute(None, call, None))["output"])

    assert "change_preview" not in tools.active
    assert "error" in load(["change_preview", "arbitrary_shell"])
    assert "error" in load(["assembly_verify"])
    assert "change_preview" not in tools.active
    assert load(["change_preview"]) == {"enabled": ["change_preview"]}
    assert "change_preview" in tools.active
    assert "arbitrary_shell" not in str(tools.definitions())
