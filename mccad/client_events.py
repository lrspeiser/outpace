"""Mirror structured, project-scoped MCP progress into Outpace's existing chat UI."""

import json
import os
import time
from uuid import uuid4

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import TextContent


def with_turn_budget(name, result):
    """Give the agent time to deliver the saved work. Leave tool evidence unchanged."""
    deadline = os.getenv("OUTPACE_TURN_DEADLINE")
    if not deadline:
        return result
    try:
        remaining = int(float(deadline) - time.monotonic())
    except (ValueError, OverflowError):
        return result
    if remaining > 600:
        return result
    notice = (
        f"Outpace turn limit in at most {max(0, remaining)} seconds. "
        "Finish with the saved evidence. Leave inconclusive checks open. "
        "Do not start another long operation or retry."
    )
    if name != "export_review":
        notice += (
            " For a full build with a saved design, export the local review now if still needed."
        )
    extra = TextContent(type="text", text=notice)
    if isinstance(result, tuple) and len(result) == 2:
        return [*result[0], extra], result[1]
    if isinstance(result, list):
        return [*result, extra]
    return result


PREVIEW_IMAGES = {
    "mesh_compose", "iteration_preview", "change_preview", "plate_preview", "drawing_preview"
}


class ChatServer(FastMCP):
    async def _call_with_views(self, name, arguments):
        result = await super().call_tool(name, arguments)
        add = getattr(self, "preview_images", None)
        if add and name in PREVIEW_IMAGES:
            return add(result)
        return result

    async def call_tool(self, name, arguments):
        from .chat_tools import turn_path

        turn = os.getenv("OUTPACE_CHAT_EVENTS")
        if not turn:
            return with_turn_budget(name, await self._call_with_views(name, arguments))
        from .chat_agent import DISCOVERY_LABELS, LABELS, PLACEMENT_LABELS
        from .codex_session import AGENT_TOOLS, publish_result

        path = turn_path(turn) / "client-events"
        path.mkdir(exist_ok=True)
        call = uuid4().hex

        def record(event, **payload):
            temp = path / (uuid4().hex + ".tmp")
            temp.write_text(json.dumps([{"event": event, **payload}], allow_nan=False))
            temp.replace(path / f"{time.monotonic_ns()}-{call}.json")

        record("tool_start", tool=name, call_id=call)
        record(
            "status",
            text=(LABELS | DISCOVERY_LABELS | PLACEMENT_LABELS | AGENT_TOOLS).get(
                name, "Checking the design"
            ),
        )
        try:
            result = await self._call_with_views(name, arguments)
        except Exception:
            record("tool_finish", tool=name, call_id=call, outcome="failed")
            raise
        record("tool_finish", tool=name, call_id=call, outcome="completed")
        # FastMCP returns untyped dicts (including research cards) as JSON
        # text blocks and typed dicts as a content/structuredContent pair.
        value = result[1] if isinstance(result, tuple) and len(result) == 2 else None
        if (
            value is None
            and isinstance(result, list)
            and result
            and (len(result) == 1 or name in PREVIEW_IMAGES)
            and getattr(result[0], "type", None) == "text"
        ):
            try:
                value = json.loads(result[0].text)
            except ValueError:
                pass
        if isinstance(value, dict):
            publish_result(name, value, call, record)
        return result


def add_images(server, path):
    file = path / "client-images.json"
    if not file.exists():
        return
    images = json.loads(file.read_bytes())

    @server.tool()
    def view_reference(index: int) -> Image:
        """Look at an attached drawing or markup. Use the numbered image index in this turn."""
        if index < 1 or index > len(images):
            raise ValueError("Choose an image attached to the current request.")
        return Image(path=images[index - 1])
