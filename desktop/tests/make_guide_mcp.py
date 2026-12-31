"""Exercise the Make button in an isolated native project with a completed CAD preview."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(app, root, generate, guided=False):
    assert (root / "workspace").is_dir() and (root / "test").is_file()
    host = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("native_user_mcp.py")), str(root), str(app)],
    )
    backend = StdioServerParameters(
        command=str(app / "Contents/MacOS/McCAD"),
        args=["--mcp"],
        env={"MCCAD_OUT": str(root / "workspace"), "MCCAD_STUDIO_DIR": str(root / "studio")},
    )
    async with (
        stdio_client(host) as native,
        ClientSession(*native) as user,
        stdio_client(backend) as io,
        ClientSession(*io) as mcp,
    ):
        await user.initialize()
        await mcp.initialize()

        async def call(tool, **args):
            local = tool.startswith("user_")
            result = await (user if local else mcp).call_tool(
                tool, args if local else {"request": args}
            )
            assert not result.isError, result.content[0].text[:250]
            return result.structuredContent or json.loads(result.content[0].text)

        async def read_chat():
            page = await call("project_chat_read", **key)
            offset = page.get("next_offset")
            while offset is not None:
                more = await call("project_chat_read", **key, offset=offset)
                page["messages"].extend(more["messages"])
                offset = more.get("next_offset")
            return page

        first = await call("user_view")
        if guided:
            await call("user_mode", mode="guided")
            first = await call("user_view")
            assert first["mode"] == "guided"
        key = {"project": first["project"], "branch": "main"}
        chat = await read_chat()
        assert (
            not first["running"] and first.get("draftBytes", 0) == 0 and len(chat["options"]) == 1
        )
        target = {**key, "run": chat["options"][0]["id"]}
        before = await call("make_guide_read", **target)
        print(
            "Model",
            key["project"],
            len(before["items"]),
            sum(i["quantity"] for i in before["items"]),
        )
        if generate:
            await call("user_preview", run=target["run"], capture="before-guide")
            for _ in range(20):
                if (await call("viewer_context")).get("run") == target["run"]:
                    break
                await asyncio.sleep(0.5)
            else:
                raise ValueError("Open the saved preview in the test project")
            packet = await call("viewer_make_guide", **target, confirm=True)
        else:
            packet = await call("workflow_focus", **key, panel="assembly")
        for _ in range(25):
            await asyncio.sleep(0.5)
            r = (await call("viewer_context", command=packet["command"]))["receipt"]
            if r["status"] != "queued":
                break
        assert r["status"] == "applied", r
        start = time.monotonic()
        print("Command", r["status"])
        while (state := await call("user_view"))["running"]:
            await asyncio.sleep(3)
            assert time.monotonic() - start < 1560
        assert not state.get("error"), state
        await asyncio.sleep(10)
        state = await call("user_view", capture="guide" if generate else "reopened")
        assert state["panel"] == "assembly", state
        assert state["mode"] == first["mode"]
        data = await call("make_guide_read", **target)
        result = await read_chat()
        assert chat["options"] == result["options"] and chat.get("revision") == result.get(
            "revision"
        )
        assert sum(m["role"] == "user" for m in result["messages"]) == sum(
            m["role"] == "user" for m in chat["messages"]
        ) + int(generate)
        if generate:
            assert data["saved_at"] != before["saved_at"]
        guide = data["guide"]
        assert guide and not data["stale"] and not data["partial"]
        assert sorted(k for line in guide["instructions"] for k in line["items"]) == sorted(
            row["id"] for row in data["items"]
        )
        assert guide["steps"] and all(step["check"] for step in guide["steps"])
        pages = data["illustrations"]
        assert len(pages) == len(guide["steps"])
        assert any(page["visible"] for page in pages)
        for step, page in zip(guide["steps"], pages):
            if step.get("occurrences") is not None:
                assert set(step["occurrences"]) == set(page["visible"])
            if step.get("add_occurrences") is not None:
                assert set(step["add_occurrences"]) == set(page["added"])
            assert set(page["added"]) <= set(page["visible"])
        if not generate:
            assert guide == before["guide"]
        print(
            "Verified Make guide",
            len(data["items"]),
            "lines",
            len(guide["steps"]),
            "steps, CAD unchanged",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--generate", action="store_true", help="Use one real CAD Chat turn")
    parser.add_argument("--guided", action="store_true", help="Run from Guided chat mode")
    args = parser.parse_args()
    asyncio.run(check(args.app.resolve(), args.folder.resolve(), args.generate, args.guided))
