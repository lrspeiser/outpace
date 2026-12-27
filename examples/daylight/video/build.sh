#!/bin/bash
# Run at the repository root. Use a fresh scratch folder and a separate narration file.
set -euo pipefail
work=${1:?Supply a new folder}
voice=${2:?Supply the timed narration}
dir=examples/daylight/video
ffmpeg=${FFMPEG:-ffmpeg}
mkdir "$work"
python3 examples/daylight/package.py "$work"
swiftc -swift-version 5 -parse-as-library desktop/Sources/{DaylightExample,KiCadInstall}.swift \
  "$dir/Capture.swift" -o "$work/capture"
"$work/capture" "$work/Daylight-KiCad.zip"
node "$dir/render.cjs" "$work/Daylight.html" "$work/frames"
"$ffmpeg" -loglevel error -framerate 12 -i "$work/frames/%04d.jpg" -i "$voice" \
  -vf 'fps=24,format=yuv420p' -c:v libx264 -preset slow -crf 19 -c:a aac -b:a 128k \
  -movflags +faststart -shortest "$work/daylight.mp4"
"$ffmpeg" -loglevel error -i "$work/frames/0290.jpg" -frames:v 1 -q:v 2 "$work/daylight.jpg"
cp website/assets/daylight.vtt "$work/daylight.vtt"
