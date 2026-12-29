"""Mix timed ElevenLabs narration over full-window cuts without changing any video frames."""

import argparse
import base64
import json
import os
import re
import subprocess
import textwrap
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
from encode import stamp

VOICE = "rPZcDAY6w7P5W4oOXZYc"  # Old Man Storyteller
RATE = 44100
FF = os.environ.get("FFMPEG", "ffmpeg")
SCORE = Path(__file__).with_name("voice.json")


def request(path, data=None):
    url = "https://api.elevenlabs.io/v1/" + path
    req = Request(
        url,
        data=json.dumps(data).encode() if data else None,
        headers={
            "xi-api-key": os.environ["ELEVENLABS_API_KEY"],
            "Content-Type": "application/json",
        },
    )
    with urlopen(req, timeout=240) as response:
        return json.load(response)


def take(folder, name, text, generate):
    track = folder / (name + ".mp3")
    meta = track.with_suffix(".json")
    spec = {
        "text": text,
        "model_id": "eleven_v4",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        "apply_text_normalization": "auto",
    }
    if not meta.exists() and not track.exists() and generate:
        sub = request("user/subscription")
        if sub["character_limit"] - sub["character_count"] < len(text) * 2:
            raise ValueError("Check included ElevenLabs credits before generating another take.")
        reply = request(
            "text-to-speech/" + VOICE + "/with-timestamps?output_format=mp3_44100_128", spec
        )
        track.write_bytes(base64.b64decode(reply.pop("audio_base64")))
        meta.write_text(json.dumps({"request": spec, "voice": VOICE, **reply}))
    if not meta.exists() or not track.exists():
        raise ValueError(f"Missing take for {name}. Use --generate for paid synthesis.")
    data = json.loads(meta.read_text())
    alignment = data["alignment"]
    if (
        data["request"] != spec
        or data.get("voice", VOICE) != VOICE
        or "".join(alignment["characters"]) != text
    ):
        raise ValueError(f"Stale or misaligned take for {name}. Use a fresh take directory.")
    pcm = subprocess.check_output(
        [FF, "-v", "error", "-i", str(track), "-ar", str(RATE), "-ac", "1", "-f", "f32le", "-"]
    )
    return np.frombuffer(pcm, dtype="<f4"), alignment


def paragraphs(lines, alignment, samples):
    # Search for a quiet interval at each aligned paragraph break. Keep all audio.
    starts = alignment["character_start_times_seconds"]
    ends = alignment["character_end_times_seconds"]
    cursor = left = 0
    for i, line in enumerate(lines):
        end = cursor + len(line["say"])
        right = len(samples)
        if i + 1 < len(lines):
            a, b = ends[end - 1], starts[end + 2]
            candidates = range(int((a - 0.09) * RATE), int((b + 0.09) * RATE), 80)
            right = min(candidates, key=lambda x: np.mean(samples[x - 410 : x + 410] ** 2))
        if not left < right <= len(samples):
            raise ValueError("Alignment outside the take")
        yield left, right, cursor
        left = right
        cursor = end + 2


def space_sentences(lines, sections, target, sync, samples):
    """Distribute long agent waits across natural sentence breaks, preserving each word."""
    for i, (line, section, when) in enumerate(zip(lines, sections, target, strict=True)):
        a, b, start = section
        budget = target[i + 1] - when - (b - a) / RATE if i + 1 < len(target) else 0
        splits = [(0, a)]
        if budget > 4.8:
            for m in re.finditer(r"[.?!] ", line["say"]):
                offset = start + m.end()
                t = sync["character_start_times_seconds"][offset]
                pauses = range(int((t - 0.22) * RATE), int((t + 0.03) * RATE), 80)
                point = min(pauses, key=lambda x: np.mean(samples[x - 440 : x + 440] ** 2))
                if (
                    point - splits[-1][1] > RATE
                    and b - point > RATE
                    and np.max(np.abs(samples[point - 200 : point + 200])) < 0.015
                ):
                    splits.append((m.end(), point))
        gap = min(2.1, (budget - 2.5) / max(1, len(splits) - 1))
        for n, (pos, left) in enumerate(splits):
            finish, right = splits[n + 1] if n + 1 < len(splits) else (len(line["say"]), b)
            at = when + (left - a) / RATE + n * gap
            yield left, right, start + pos, line["say"][pos:finish].strip(), at


def captions(text, cursor, alignment, shift, left, right):
    # Break at complete sentences where possible, with no more than two short lines.
    for sentence in re.finditer(r"\S.*?(?:[.!?](?=\s|$)|$)", text):
        words = list(re.finditer(r"\S+", sentence[0]))
        while words:
            start = words[0].start()
            count = len(words)
            while count > 1:
                part = sentence[0][start : words[count - 1].end()]
                if len(textwrap.wrap(part, 39, break_on_hyphens=False)) <= 2 and count <= 13:
                    break
                count -= 1
            if len(words) - count in (1, 2) and count >= 5:
                count -= 2
            last = words[count - 1].end()
            offset = cursor + sentence.start()
            t0 = alignment["character_start_times_seconds"][offset + start] + shift
            t1 = alignment["character_end_times_seconds"][offset + last - 1] + shift
            yield (
                max(t0, left),
                min(t1, right),
                textwrap.fill(sentence[0][start:last], 39, break_on_hyphens=False),
            )
            words = words[count:]


def render(name, lines, opt):
    source = opt.films / (name + ".mp4")
    cues = json.loads(source.with_suffix(".json").read_text())
    duration = cues[-1]["end"]
    pcm, sync = take(opt.takes, name, "\n\n".join(line["say"] for line in lines), opt.generate)
    sections = list(paragraphs(lines, sync, pcm))
    # Prefer the picture cue. Borrow space from nearby pauses for a long phrase.
    target = [line["at"] + 0.26 for line in lines]
    if target != sorted(set(target)) or target[-1] >= duration:
        raise ValueError("Review narration anchors")
    limit = duration - 0.12
    for i in range(len(target) - 1, -1, -1):
        a, b, _ = sections[i]
        target[i] = min(target[i], limit - (b - a) / RATE)
        limit = target[i] - 0.08
    mix = np.zeros(round(duration * RATE), dtype="<f4")
    subs, schedule = [], []
    previous = 0
    if any(abs(when - line["at"]) > 1.1 for line, when in zip(lines, target, strict=True)):
        raise ValueError(f"Review narration timing for {name}")
    for a, b, cursor, words, when in space_sentences(lines, sections, target, sync, pcm):
        x = round(when * RATE)
        y = x + b - a
        if x < previous or y > len(mix):
            raise ValueError(f"Review overlapping narration for {name} at {when:.2f}")
        piece = pcm[a:b].copy()
        ramp = np.linspace(0, 1, 170)
        piece[:170] *= ramp
        piece[-170:] *= ramp[::-1]
        mix[x:y] = piece
        subs.extend(captions(words, cursor, sync, (x - a) / RATE, x / RATE, y / RATE))
        schedule.append([round(x / RATE, 3), round(y / RATE, 3), round((x - previous) / RATE, 3)])
        previous = y

    dest = opt.output / (("phone-lift" if name == "lift" else name) + ".mp4")
    vtt = "WEBVTT\n\n"
    for i, (start, end, text) in enumerate(subs):
        stop = subs[i + 1][0] if i + 1 < len(subs) else duration
        end = min(stop, max(start + 1, end + 0.11))
        if end <= start:
            raise ValueError("Bad caption timing")
        vtt += f"{stamp(start)} --> {stamp(end)}\n{text}\n\n"
    for spoken, label in [("P one S", "P1S"), ("three M F", "3MF")]:
        vtt = vtt.replace(spoken, label)
    dest.with_suffix(".vtt").write_text(vtt.rstrip() + "\n")
    (opt.takes / (name + ".timing.json")).write_text(json.dumps(schedule))
    # Two-pass EBU R128 normalization, using identical PCM in both passes.
    raw = [FF, "-hide_banner", "-nostdin", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-"]
    norm = "loudnorm=I=-16:LRA=8:TP=-2"
    log = subprocess.run(
        raw + ["-af", norm + ":print_format=json", "-f", "null", "-"],
        input=mix.tobytes(),
        stderr=subprocess.PIPE,
        check=True,
    ).stderr.decode()
    stats = json.JSONDecoder().raw_decode(log[log.rindex("{") :])[0]
    filt = (
        norm + ":linear=true:measured_I={input_i}:measured_LRA={input_lra}"
        ":measured_TP={input_tp}:measured_thresh={input_thresh}:offset={target_offset}"
    ).format(**stats)
    subprocess.run(
        raw
        + [
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-map",
            "1:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "copy",
            "-af",
            filt,
            "-ar",
            "48000",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-metadata:s:a:0",
            "language=eng",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        input=mix.tobytes(),
        check=True,
    )
    print(name, len(subs), "cues, longest pause", max(s[2] for s in schedule), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("films", "takes", "output"):
        ap.add_argument(arg, type=Path)
    ap.add_argument(
        "--generate", action="store_true", help="Spend ElevenLabs credits for missing takes"
    )
    ap.add_argument("--only", nargs="+")
    opt = ap.parse_args()
    opt.takes.mkdir(parents=True, exist_ok=True)
    opt.output.mkdir(parents=True, exist_ok=True)
    score = json.loads(SCORE.read_text())
    for name in opt.only or score:
        render(name, score[name], opt)
