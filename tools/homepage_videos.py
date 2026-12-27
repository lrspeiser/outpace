"""Check the actual homepage playlist and extract a production script for each film."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "website"


def seconds(stamp):
    n = 0
    for field in stamp.split(":"):
        n = 60 * n + float(field)
    return round(n, 3)


class Playlist(HTMLParser):
    def __init__(self):
        super().__init__()
        self.films = {}
        self.links = {}
        self.current = None
        self.chapter = None
        self.playlist = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav" and a.get("class") == "playlist":
            self.playlist = True
        if self.playlist and tag == "a" and "data-film" in a:
            self.links[a["data-film"]] = a["href"]
        if tag == "article" and "data-player" in a:
            key = a["data-player"]
            if key in self.films:
                raise ValueError("Duplicate film " + key)
            self.current = {"chapters": [], "references": []}
            self.films[key] = self.current
        if self.current is None:
            return
        if tag == "video":
            self.current.update(video=a["src"], poster=a["poster"], title=a["aria-label"])
        if tag == "track" and a["kind"] == "captions":
            self.current["captions"] = a["src"]
        if tag == "a" and a["href"] != self.current.get("video"):
            self.current["references"].append(a["href"])
        if tag == "button" and "data-seek" in a:
            self.chapter = {
                "start": float(a["data-seek"]),
                "label": "",
                "direction": a["data-tip"],
                "prompt": a.get("data-prompt"),
            }
            self.current["chapters"].append(self.chapter)

    def handle_data(self, data):
        if self.chapter:
            self.chapter["label"] += data

    def handle_endtag(self, tag):
        if tag == "nav":
            self.playlist = False
        if tag == "button":
            self.chapter = None
        if tag == "article":
            self.current = None


def read_cues(path):
    header, *blocks = re.split(r"\n\s*\n", path.read_text().strip())
    if header.strip() != "WEBVTT":
        raise ValueError(path)
    cues = []
    for block in blocks:
        lines = block.splitlines()
        if lines[0].isdigit():
            lines.pop(0)
        start, end = map(seconds, lines.pop(0).split(" --> "))
        if not lines or start < 0 or end <= start or (cues and start < cues[-1]["end"]):
            raise ValueError(f"Review cue {start} in {path}")
        cues.append({"start": start, "end": end, "line": " ".join(lines)})
    return cues


def check(key, film, decode):
    paths = {name: WEB / film[name].lstrip("/") for name in ("video", "poster", "captions")}
    for ref in film["references"]:
        if ref.startswith("/") and not (WEB / ref[1:]).is_file():
            raise FileNotFoundError(ref)
    film["sha256"] = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}
    film["cues"] = read_cues(paths["captions"])
    args = [
        os.environ.get("FFMPEG", "ffmpeg"),
        "-nostdin",
        "-hide_banner",
        "-xerror",
        "-i",
        str(paths["video"]),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
    ]
    if not decode:
        args.extend(["-t", "0.05"])
    result = subprocess.run([*args, "-f", "null", "-"], capture_output=True, text=True, check=True)
    duration = seconds(re.search(r"Duration: ([\d:.]+)", result.stderr)[1])
    film["duration"] = duration
    starts = [s["start"] for s in film["chapters"]]
    if not starts or starts[0] != 0 or starts != sorted(set(starts)) or starts[-1] >= duration:
        raise ValueError(f"Review {key} chapters")
    if not film["cues"] or film["cues"][-1]["end"] > duration + 0.05:
        raise ValueError(f"Review {key} caption duration")
    print(f"{key:10} {duration:7.2f}s  {len(starts):2} chapters  {len(film['cues']):3} cues")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="Scratch folder for JSON shot lists and narration"
    )
    parser.add_argument("--decode", action="store_true", help="Decode every frame and audio stream")
    args = parser.parse_args()
    index = Playlist()
    index.feed((WEB / "index.html").read_text())
    if not index.films or index.links != {k: v["video"] for k, v in index.films.items()}:
        raise ValueError("Playlist and player links differ")
    args.output.mkdir(exist_ok=True, parents=True)
    for name, film in index.films.items():
        check(name, film, args.decode)
        (args.output / f"{name}.json").write_text(
            json.dumps(film, indent=2, ensure_ascii=False) + "\n"
        )
        speech = "\n".join(cue["line"] for cue in film["cues"])
        (args.output / f"{name}.txt").write_text(speech + "\n")


if __name__ == "__main__":
    main()
