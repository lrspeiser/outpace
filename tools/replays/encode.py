"""Cut an isolated window capture by event. All pictures are complete OS captures."""

import argparse
import bisect
import json
import math
import os
import re
import subprocess
from pathlib import Path

FPS = 12


def stamp(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def encode(folder, spec, dest):
    events = {}
    for raw in (folder / "timeline.jsonl").read_text().splitlines():
        info = json.loads(raw)
        if "uptime" in info:
            events[info["event"]] = info["uptime"]
    photos = sorted((folder / "frames").glob("*.jpg"), key=lambda p: float(p.stem))
    times = [float(p.stem) for p in photos]
    events.update(first=times[0], last=times[-1])

    def point(key):
        if isinstance(key, (float, int)):
            return key
        if key in events:
            return events[key]
        m = re.fullmatch(r"(.+?)([+-]\d+(?:\.\d+)?)", key)
        if not m:
            raise ValueError("Missing event " + key)
        return events[m[1]] + float(m[2])

    picks = []
    cues = []
    for a, b, duration, label in spec["clips"]:
        start, end = point(a), point(b)
        if start >= end or start < times[0] - 2 or end > times[-1] + 4:
            raise ValueError((a, b, start, end, times[0], times[-1]))
        count = max(1, round((duration or end - start) * FPS))
        at = len(picks)
        for i in range(count):
            t = start + (end - start) * i / count
            j = max(0, bisect.bisect_right(times, t) - 1)
            picks.append(j)
        cues.append(
            {
                "start": at / FPS,
                "end": len(picks) / FPS,
                "text": label,
                "first": photos[picks[at]].name,
                "last": photos[picks[-1]].name,
            }
        )
    if picks != sorted(picks):
        raise ValueError("Keep all clips in chronological order.")
    if not all(math.isfinite(c["end"]) for c in cues):
        raise ValueError("Invalid timeline")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.with_suffix(".json").write_text(json.dumps(cues, indent=2, ensure_ascii=False))
    vtt = dest.with_suffix(".vtt")
    vtt.write_text(
        "WEBVTT\n\n"
        + "".join(
            f"{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n\n" for c in cues if c["text"]
        )
    )
    cmd = [
        os.getenv("FFMPEG", "ffmpeg"),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-threads",
        "2",
        "-f",
        "mjpeg",
        "-framerate",
        str(FPS),
        "-i",
        "pipe:0",
        "-i",
        str(vtt),
        "-map",
        "0:v",
        "-map",
        "1:s",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=eng",
        "-disposition:s:0",
        "0",
        "-vf",
        "pad=1420:932:(ow-iw)/2:(oh-ih)/2:color=0x101519,setsar=1,format=yuv420p",
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-crf",
        "15",
        "-preset",
        "fast",
        "-movflags",
        "+faststart",
        "-metadata",
        "title=" + spec["title"],
        str(dest),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        last = None
        for j in picks:
            if j != last:
                jpeg = photos[j].read_bytes()
                if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
                    raise ValueError(str(photos[j]))
                last = j
            proc.stdin.write(jpeg)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Encoding failed")
    print(dest.name, len(picks), round(len(picks) / FPS, 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("recipe", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    encode(args.capture, json.loads(args.recipe.read_text()), args.output)
