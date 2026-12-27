# Rebuilding the Outpace homepage videos

Start with the [playlist](https://outpace.is/#tutorials). Each of the nine films has a finished MP4, a JPEG poster and timed English narration in [website/assets](../website/assets). The [homepage](../website/index.html) holds the chapter times, shot instructions, copyable prompts and example links. The [player](../website/site.js) handles seeking, pause after each step, copying and deep links.

Daylight has a [scripted renderer](../examples/daylight/video). The earlier eight films have finished masters and the reconstruction notes below. The checkout does not contain their original edit timelines, private chat sessions or separate voice stems. Reuse their audio for a recut, or record a fresh session and update the narration to match what actually happened. Expect model replies and timings to vary.

## Recover every script, prompt and cut point

Run at the repository root with Python 3.11 or 3.12 and FFmpeg on PATH.

```sh
work=$(mktemp -d)
python3 tools/homepage_videos.py "$work/briefs" --decode
cat "$work/briefs/wiring.txt"
cat "$work/briefs/wiring.json"
```

[homepage_videos.py](../tools/homepage_videos.py) reads the live source files, so the briefs follow any edits to the website. It writes one plain narration transcript and one JSON production sheet per player ID. Read `chapters` in order for the shot list, exact prompt if present, instruction and start in seconds. Use `cues` for narration in and out points. A null prompt marks a demonstration or an action in the UI. Each sheet includes the asset paths, references, duration and hashes. The check requires a matching playlist link, ordered chapters starting at zero, audio and video streams, valid caption ranges and local reference files. Use `--decode` before publishing to check the full streams.

## What to record for each film

The names below are player IDs. Select the linked captions for the full spoken script, then use the corresponding JSON for the exact on-screen direction and prompts.

### 1. [Phone lift](https://outpace.is/#lift) · `lift` · [script](../website/assets/phone-lift.vtt)

Use `phone-lift` as the asset basename. The reference session used Outpace 0.19.98 and ChatGPT. Start a clean project with the folding iPhone and Model Y charging problem. Show source links, compare both sketches and pick the removable bar. Show the contact check, including the rounding follow-up. In Drawing, circle the scoop and keep phone height fixed while deepening it. Compare both versions. Open Make, review printer, nozzle and material, then Slice locally in Bambu Studio. Stop before sending a print. Keep the fit and charging caveat. The original session took about 17 minutes with waits removed. Refresh the three workflow stills `research.jpg`, `sketch.jpg` and `slice.jpg` and their `data-time` links if these shots move.

### 2. [Daylight lamp](https://outpace.is/#daylight) · `daylight` · [script](../website/assets/daylight.vtt)

Follow the [three prompts](../examples/daylight/README.md#rebuild-it-in-design-chat). Start in an empty local project and preserve the visible prompts, the transition from six to eleven solids, and the two clicks on **Open wiring & build kit**. Use the actual checkpoint mesh for both the opaque and transparent views. Show the board and dimming results before exploring the circuit and kit. Explain that this is a fixed template with a supplied circuit and dimensions. Agent waits can be shortened. The 5 V lamp still needs a physical build and bench test.

### 3. [Robot battery](https://outpace.is/#chassis) · `chassis` · [script](../website/assets/chassis.vtt)

Start with the [fitted drive brief](../examples/outfit/drive.json), [generation instructions](outfit.md) and [earlier assembly sequence](../examples/milestones/11-outfit.mp4). Introduce the frame and drive modules. Hide the electronics, isolate both straps and highlight the four brace crossings. Recheck the revised geometry at the same angle. The reference clearance is 28.4 mm. Restore the control decks, disconnect and bumpers. Reopen the exported assembly. Verify tool access and describe the remaining buckle check. Retarget the three hero pins in `website/index.html` when the drive, strap or bumper cut changes.

### 4. [Overlapping plates](https://outpace.is/#fixture) · `fixture` · [script](../website/assets/fixture.vtt)

Open [fixture-overlap.step](../website/assets/fixture-overlap.step). Use the two prompts at Start and Move. Isolate the red interference strip and capture the measured 4 mm overlap. Keep the front plate fixed while moving the rear one 10 mm. Recheck the resulting 6 mm clearance against [fixture-clear.step](../website/assets/fixture-clear.step). The historical closing comparison mentions 640 layouts. Retain that statement only with corresponding study evidence.

### 5. [Pickup arm](https://outpace.is/#motion) · `motion` · [script](../website/assets/motion.vtt)

Use the [motion study](intake-motion.md) and [trace archive](../examples/intake-motion.zip). The linked milestone films 75–78 supply reference views. Keep the side view and floor fixed. Follow the orange roller to the white tube, show the extra roller travel and compare the shorter swing. Cut to the first swap's unsupported handoff, then the reverse swap's blocked path. Distinguish the modeled path and contact from actual grip.

### 6. [Desk lamp cable](https://outpace.is/#wiring) · `wiring` · [script](../website/assets/wiring.vtt)

This is the earlier battery-powered routing example. Start from [Desk-lamp.step](../website/assets/Desk-lamp.step) with the [imported wiring guide](imported-wiring.md). Record Front and Iso, the battery and shade tabs, then the routing prompt and clearance over the book. The second prompt is a recovery for part IDs in 0.19.98. Use it only if the error recurs. Compare the shortest path with the path through three guides per lead. Open Review electrical findings, show the inferred connections and follow them in Open routed CAD. Explain the six joins and remaining clip and bend checks.

### 7. [Pottery wheel pedal](https://outpace.is/#sim) · `sim` · [script](../website/assets/sim.vtt)

Follow the [simulator guide](../mccad/simulators.md). Show the verified simulator downloads setting and disclose if already enabled. Ask for a three-way comparison with example dimensions. Record the enlarged original, double-force and lower-stop cases. Scrub first contact, compare the final angles and toe travel, then show the Pymunk version and inputs under Open in Simulation. The current film uses a rigid lever. The earlier SimPy clip in Git history is a different experiment.

### 8. [Flower press quantities](https://outpace.is/#bom) · `bom` · [script](../website/assets/bom.vtt)

Use the [parts guide](vendor-bom.md) and both prompts in the brief. Start with one two-board press and preserve this project for the next film. Open Order Parts and locate the washer in CAD. Enlarge the one-versus-ten comparison. Confirm 20 boards, 40 bolts, 40 washers and 40 wing nuts for the reference class set. Record the washer detail and save the one-press CSV. Keep those quantities distinct. Stop before ordering.

### 9. [Flower press assembly](https://outpace.is/#assembly) · `assembly` · [script](../website/assets/assembly.vtt)

Reopen the same press revision, request one illustrated step at a time and open Assembly. Record the teal bottom board, bolt entering from below, seated head and washer placement. Compare Exploded with In place, then Detail for the wing nut. Open Checks and use Return. Verify the entry direction, hand access and washer position. The 0.19.99 reference has 27 steps and an illustrated side view for bolt entry. Adjust both the count and captions for a new sequence.

For prior cuts use `git log --oneline -- website/assets/<name>.mp4`. The follow-along redesign is in `390b0a7`, parts and assembly in `f37c83b`, revised lamp routing and pedal in `becd40a` and the bolt illustration in `9cdb391`.

## Voice and edit

For an unchanged script, reuse the finished track. The MP4 contains the full mix. Listen for other sound before treating an older track as clean speech.

```sh
ffmpeg -i website/assets/daylight.mp4 -map 0:a:0 -c:a pcm_s16le "$work/voice.wav"
```

For new lines, use ElevenLabs Text to Speech in the team's account. **Old Man Storyteller** is the voice used for Daylight and the earlier wiring and pedal examples. The Daylight take used Eleven v4, stability 50%, similarity 75%, automatic language and MP3 at 44.1 kHz, 128 kbps. Other older sessions may have different settings. Use the original audio as the reference. Keep credentials and account history out of Git.

Read the transcript in natural paragraphs. For Daylight spell out “L E D”, write “ninety percent”, “fifty three”, “twenty nine” and “forty five”, and read LIGHT as “Light”. Check the pronunciation of Outpace and KiCad. Keep symbols and digits in the captions. A new take changes timing. Align the speech first, then adjust the shots, VTT cue boundaries, chapter buttons, cross-links and displayed duration together. No background music is used in Daylight.

For a fresh screen recording use a clean demo workspace, hide notifications and personal details, and capture one readable action per shot at 16:10. Keep error recovery where it explains a result. Shorten waits and disclose the edit. Lock the picture to the spoken action. Export the silent edited picture and a timed voice track separately. For example, with matching durations, run the following in a scratch directory.

```sh
ffmpeg -i picture.mov -i voice.wav -map 0:v:0 -map 1:a:0 \
  -vf 'scale=1280:800:force_original_aspect_ratio=decrease,pad=1280:800:(ow-iw)/2:(oh-ih)/2,fps=24,format=yuv420p' \
  -c:v libx264 -crf 19 -preset slow -c:a aac -b:a 128k -movflags +faststart film.mp4
ffmpeg -ss 5 -i film.mp4 -frames:v 1 -q:v 2 film.jpg
```

## Render Daylight again

Use the Mac development build from this checkout, a graphical session, the project Python environment and a signed-in ChatGPT via Codex account. This recording makes **three real agent turns** and consumes plan usage. Use the same KiCad version as the film (10.0.9) and run the [kit and Mac checks](../examples/daylight/README.md#reproduce-the-mac-tests) first. A standalone UI build lacks the engine. Use [build-mac.sh](../desktop/build-mac.sh) for a complete development app, or point `app` at an existing scratch build with a matching engine. Never modify an installed or signed copy for filming.

Run from the repo root. Keep the capture private. Raw recordings may include account status and local paths. Review frames before publishing. The isolated test window uses the native composer, current engine, model responses, CAD renderer and project storage. [record.py](../examples/daylight/video/record.py) sends the three prompts, records timestamped frames and clicks both visible checkpoint buttons. It stops on an unexpected build or a window without the eleven-part chat mesh.

```sh
work=$(mktemp -d)
app="$work/Outpace.app"
bash desktop/build-mac.sh "$app"
bash desktop/prepare-user-mcp.sh "$app" "$work/session"
cp "$app"/Contents/Resources/Daylight* "$work/session/"
# If the CLI is outside the standard Mac search locations, set MCCAD_KICAD_CLI to its absolute path.
python examples/daylight/video/record.py "$work/session" "$app"
```

Review `base.png`, `assembly.png`, `test.png` and the event log `timeline.jsonl`. Ensure the final checkpoint provides the actual test readback. Keep `frames/` and `workspace/` with the session. Timing depends on model speed. If the agent asks a question, investigate the prompt and record a fresh session. Never substitute a fabricated reply. Edit the shared prompts in the recorder and homepage together.

[render.cjs](../examples/daylight/video/render.cjs) crops and times the original native screen recordings. It compresses waits marked **Sped up**. For the two viewer cutaways, offline Chrome opens the same packaged page with the source GLB and ZIP from the respective recorded checkpoint. The script clicks the real controls, checks the local simulation and board results, then compares the downloaded kit byte for byte with the final checkpoint. The heading, pointer in the web view and last file list are editorial aids. [Capture.swift](../examples/daylight/video/Capture.swift) is an optional utility for the earlier installer cut. The current cut starts with KiCad installed.

Use Chrome, Node, FFmpeg with H.264 and `unzip`. Set `CHROME` or `FFMPEG` for alternative paths. The following command reuses the existing narration without a new synthesis charge.

```sh
npm install --prefix "$work/deps" playwright-core@1.56.1
export NODE_PATH="$work/deps/node_modules"
ffmpeg -i website/assets/daylight.mp4 -map 0:a:0 -c:a pcm_s16le "$work/voice.wav"
node examples/daylight/video/render.cjs "$work/session" "$work/stills" preview
bash examples/daylight/video/build.sh "$work/session" "$work/render" "$work/voice.wav"
# After reviewing the MP4, captions and poster
cp "$work/render/daylight.mp4" "$work/render/daylight.jpg" "$work/render/daylight.vtt" website/assets/
```

[build.sh](../examples/daylight/video/build.sh) accepts the 98.56-second timed mix or the original 90.36-second ElevenLabs take. It adds listening pauses only to the raw take. For a new read, adjust those pauses, the renderer’s cuts and duration, the VTT cues, the cues check and the homepage chapter times together. Captions are copied from the existing track. They are not transcribed automatically. Watch the final encode at normal speed. Check prompt readability, window transitions, scale references and the sensor location. Verify that the chapter prompts still match the recorder with `python -m pytest -q tests/test_daylight.py`.

## Check and publish

1. In [index.html](../website/index.html), pair each `data-player` article with exactly one playlist `data-film` entry. Keep a native MP4 link, poster, captions track, chapter tips, optional prompts and related downloads. Preserve IDs so `#daylight` and `#daylight-51.3` still resolve. Update README links and this guide when adding a film.
2. Run the catalog check again. Serve the site with byte-range support for seeking. With the project environment active run the first command below from the repository root. Use another shell with the same `NODE_PATH` for the second command.
3. Listen through the end, inspect captions and test Pause after each step, Next step and any copy prompts. Check the desktop and mobile layout. The [browser smoke test](../tools/check_homepage.cjs) exercises all nine deep links and the Daylight captions, seeks, simulation, PCB, assembly and download bytes at both widths.
4. Commit the production assets and source changes together. Leave scratch frames and account data outside the repository. After the production deployment run the same browser test against `https://outpace.is/` and compare downloaded media hashes with the catalog. The Mac app has a separate signing and release process.

```sh
python -c "import uvicorn; from starlette.staticfiles import StaticFiles; uvicorn.run(StaticFiles(directory='website', html=True), host='127.0.0.1', port=8368)"
NODE_PATH="$work/deps/node_modules" node tools/check_homepage.cjs http://127.0.0.1:8368/
```
