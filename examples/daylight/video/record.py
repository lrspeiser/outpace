"""Record a real three-turn CAD Chat in an isolated native test workspace. Run from repo root."""

import asyncio
import json
import sys
import time
from pathlib import Path

PROMPTS = (
    "Use the Daylight lamp template. Build the base with the board, dial and display.",
    "Add the hollow arm, shade, LED and top sensor. Show me the wiring.",
    "Test auto-dimming at 90%, check the board in KiCad and prepare the build kit.",
)


async def main():
    sys.path.insert(0, str(Path.cwd() / "desktop/tests"))
    import native_user_mcp as native

    dest = Path(sys.argv[1]).resolve()
    if (dest / "timeline.jsonl").exists():
        raise RuntimeError("Use a fresh isolated test workspace")
    with (dest / "timeline.jsonl").open("x") as log:

        async def emit(event, **kwargs):
            state = await native.packet(**kwargs)
            print(json.dumps(dict(event=event, **state)), file=log, flush=True)
            print(
                event,
                state.get("uptime"),
                state.get("running"),
                str(state.get("status", ""))[:100],
                state.get("error", ""),
                state.get("viewedRun", ""),
                flush=True,
            )
            return state

        await emit("start", capture="start")
        await asyncio.sleep(1)
        await emit("record", record="frames")
        await asyncio.sleep(2)
        try:
            for stage, prompt in zip(("base", "assembly", "test"), PROMPTS):
                await emit(stage + "-begin")
                await emit(stage + "-typed", typing=prompt)
                await asyncio.sleep(2)
                await emit(stage + "-submit", **{"return": True})
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline:
                    await asyncio.sleep(3)
                    state = await emit(stage + "-wait")
                    if not state.get("running"):
                        break
                else:
                    raise TimeoutError(stage)
                await asyncio.sleep(3)
                state = await emit(stage + "-done", capture=stage)
                stages = {
                    json.loads(p.read_text()).get("stage")
                    for p in (dest / "workspace/v2").glob("*/source.json")
                }
                if state.get("error") or stage not in stages:
                    raise RuntimeError("Check the native conversation at " + stage)
                if stage != "base":
                    x, y = state["daylightPoint"]
                    await emit(stage + "-open", click_x=x, click_y=y)
                    await asyncio.sleep(3)
                    opened = await emit(stage + "-opened", close_lamp=True)
                    if opened.get("lampParts") != 11 or not opened.get("lampFromChat"):
                        raise RuntimeError("The Daylight window did not load the chat assembly")
                await asyncio.sleep(3)
        finally:
            await emit("stop", record="")
            native.host.stdin.close()


if __name__ == "__main__":
    asyncio.run(main())
