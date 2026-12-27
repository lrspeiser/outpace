#!/bin/bash
# Run from the repository root after record.py has finished.
set -euo pipefail
session=${1:?Supply an isolated native recording directory}
work=${2:?Supply a fresh output directory}
voice=${3:?Supply the original ElevenLabs audio or the already timed master mix}
dir=examples/daylight/video
ffmpeg=${FFMPEG:-ffmpeg}
mkdir "$work"
"$ffmpeg" -loglevel error -i "$voice" -ac 1 -ar 44100 -c:a pcm_s16le "$work/take.wav"
python3 - "$work" <<'PY'
from pathlib import Path
import sys
import wave
root = Path(sys.argv[1])
with wave.open(str(root / "take.wav")) as source, wave.open(str(root / "voice.wav"), "wb") as target:
    target.setparams(source.getparams())
    duration = source.getnframes()/44100
    if abs(duration-90.36)<.1:
        # Add time to watch the agent, read the test result and inspect each view.
        for stop, pause in [(27.7,2.3),(50.65,1.4),(66.13,1.6),(76.79,1.5),(82.45,1.4)]:
            target.writeframes(source.readframes(round(stop*44100)-source.tell()))
            target.writeframes(b'\0\0'*round(pause*44100))
    elif abs(duration-98.56)>.12:
        raise SystemExit("New take. Retiming the cuts, captions and chapters is required.")
    target.writeframes(source.readframes(source.getnframes()))
PY
node "$dir/render.cjs" "$session" "$work/frames"
"$ffmpeg" -loglevel error -framerate 12 -i "$work/frames/%04d.jpg" -i "$work/voice.wav" \
  -vf 'fps=24,format=yuv420p' -c:v libx264 -preset fast -crf 19 -c:a aac -b:a 128k \
  -movflags +faststart -shortest "$work/daylight.mp4"
"$ffmpeg" -loglevel error -i "$work/frames/0480.jpg" -frames:v 1 -q:v 2 "$work/daylight.jpg"
cp website/assets/daylight.vtt "$work/daylight.vtt"
