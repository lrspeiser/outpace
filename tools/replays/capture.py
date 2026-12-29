"""Record the real Mac app with an isolated native test user. Run from the repo root."""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "desktop/tests"))
import native_user_mcp as native


async def main():
    if len(sys.argv) < 3:
        raise SystemExit(
            "usage: capture.py OUTPUT/EXAMPLE Outpace.app [--paused] [--allow-verified-simulators]"
        )
    dest = Path(sys.argv[1]).resolve()
    app = Path(sys.argv[2]).resolve()
    name = dest.name
    prompts = json.loads((HERE / "prompts.json").read_text())[name]
    host = dest.parent / "host"
    if not (host / "test").is_file() or not (host / "WindowCapture").is_file():
        raise SystemExit("Build the native host and WindowCapture first.")
    dest.mkdir()
    shutil.copy2(host / "test", dest / "test")
    (dest / "Engine").symlink_to(app / "Contents/Resources/Engine")
    for resource in (app / "Contents/Resources").glob("Daylight*"):
        shutil.copy2(resource, dest)
    os.environ["OUTPACE_WINDOW_CAPTURE"] = "1"
    film = None
    with (dest / "timeline.jsonl").open("x") as log:

        async def go(event, **cmd):
            state = await asyncio.wait_for(native.packet(**cmd), timeout=180)
            print(json.dumps(dict(event=event, **state)), file=log, flush=True)
            if state.get("rejected") or state.get("error"):
                raise RuntimeError(state.get("rejected") or state["error"])
            return state

        async def wait_for_turn(tag):
            await asyncio.sleep(4)
            await go(tag + "-slow")
            (dest / "slow").touch()
            try:
                while True:
                    await asyncio.sleep(3.5)
                    state = await go(tag + "-wait")
                    if not state.get("running"):
                        break
            finally:
                (dest / "slow").unlink(missing_ok=True)
            await go(tag + "-fast")
            await asyncio.sleep(2)
            state = await go(tag + "-done")
            await asyncio.sleep(3)
            return not state.get("question")

        async def send(index):
            tag = f"turn{index}"
            await go(tag + "-begin")
            await go(tag + "-typed", typing=prompts[index - 1])
            await asyncio.sleep(1.5)
            state = await go(tag + "-submit", **{"return": True})
            if not state.get("running"):
                raise RuntimeError("Check the visible composer. The turn did not start.")
            return await wait_for_turn(tag)

        try:
            await go("quality", quality="balanced")
            await go("start", show=True)
            film = await asyncio.create_subprocess_exec(
                str(host / "WindowCapture"), str(native.host.pid), str(dest)
            )
            for _ in range(100):
                if film.returncode is not None:
                    raise RuntimeError("The Mac window capture stopped.")
                if list((dest / "frames").glob("*.jpg")):
                    break
                await asyncio.sleep(0.1)
            else:
                raise RuntimeError("No complete window capture. Check screen recording access.")
            await asyncio.sleep(2)
            if "--paused" not in sys.argv:
                if name in ("fixture", "wiring"):
                    filename = "fixture-overlap.step" if name == "fixture" else "Desk-lamp.step"
                    shutil.copyfile(ROOT / "website/assets" / filename, dest / filename)
                    await go("import", import_step=filename)
                    for _ in range(30):
                        await asyncio.sleep(2)
                        if not (await go("loading")).get("opening"):
                            break
                    else:
                        raise RuntimeError("STEP still loading")
                    await go("opened")
                    await asyncio.sleep(2)
                count = {"lift": 3, "daylight": 2, "bom": 2}.get(name, len(prompts))
                for index in range(1, count + 1):
                    if not await send(index):
                        break
            await go("pause")
            (dest / "ready").touch()
            while True:
                if film.returncode is not None:
                    raise RuntimeError("Recorder stopped")
                actions = dest / "action.json"
                if not actions.exists():
                    await asyncio.sleep(0.5)
                    continue
                sequence = json.loads(actions.read_text())
                actions.unlink()
                for command in sequence:
                    if "stop" in command:
                        return
                    if "sleep" in command:
                        await asyncio.sleep(command["sleep"])
                        continue
                    if "turn" in command:
                        await send(command["turn"])
                        continue
                    tag = command.pop("tag")
                    if "note" in command:
                        await go(tag, sketch_note=prompts[command["note"] - 1])
                    elif "wait_for" in command:
                        await wait_for_turn(command["wait_for"])
                    else:
                        allowed = {
                            "click_x",
                            "click_y",
                            "drag",
                            "show",
                            "close_lamp",
                            "lamp",
                            "reveal_visual",
                        }
                        if command.keys() - allowed:
                            raise ValueError("Unknown user gesture")
                        await go(tag, **command)
        finally:
            (dest / "end").touch()
            if native.host:
                native.host.stdin.close()
                if native.host.returncode is None:
                    native.host.terminate()
                await native.host.wait()
            if film:
                await film.wait()


if __name__ == "__main__":
    asyncio.run(main())
