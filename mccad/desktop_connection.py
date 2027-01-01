"""Check the same local clients used by desktop chat, without opening a project."""

import asyncio
import tempfile

from .codex_chat import signed_in_cli


async def check_account(server):
    from .codex_session import identity
    from .plan_usage import describe

    await server.call(
        "initialize", clientInfo={"name": "outpace", "title": "Outpace", "version": "1"}
    )
    await server.send({"method": "initialized"})
    identity(await server.call("account/read", refreshToken=False))
    # login status and account/read can both succeed with stale local credentials.
    # Unlike the optional meter refresh during chat, require a live response.
    limits = await server.call("account/rateLimits/read")
    if not (limits.get("rateLimits") or limits.get("rateLimitsByLimitId")):
        raise ValueError("No usage response")
    server.meter.codex(limits)
    if server.meter.last:
        summary, detail = describe(server.meter.last, server.meter.last)
        try:
            server.meter.check_available()
        except ValueError:
            return {"issue": "limit", "status": "ChatGPT usage limit reached. " + detail}
        return {"status": "ChatGPT connected · " + summary, "detail": detail}
    return {"status": "ChatGPT connected"}


async def verify(provider):
    if provider in ("claude", "gemini"):
        from .client_chat import verify_client

        await verify_client(provider)
        return {"status": ("Claude" if provider == "claude" else "Gemini") + " connected"}
    if provider != "codex":
        raise ValueError("Unknown client")
    from .codex_session import Server

    binary, env = await signed_in_cli()
    if key := env.get("CODEX_API_KEY"):
        from .openai_key import settings, validate

        model = settings()["model"]
        await asyncio.to_thread(validate, key, model)
        return {"status": f"OpenAI API · {model.title()} High · Metered", "api": True, "model": model,
                "detail": "OpenAI bills your project key separately from ChatGPT."}
    with tempfile.TemporaryDirectory() as cwd:
        child = await asyncio.create_subprocess_exec(
            binary,
            "app-server",
            "--listen",
            "stdio://",
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=32 * 1024 * 1024,
        )
        try:
            async with asyncio.timeout(20):
                return await check_account(Server(child, lambda *a, **kw: None))
        finally:
            if child.returncode is None:
                child.stdin.close()
                try:
                    await asyncio.wait_for(child.wait(), 2)
                except TimeoutError:
                    if child.returncode is None:
                        child.kill()
                    await child.wait()
