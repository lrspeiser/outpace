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

Use the [Daylight project](../examples/daylight/README.md) and the scripted build below. The camera assembles the STEP-derived parts in order, then switches to the illustrative ghost view for the wiring. Show the dial at 90%, Night, Office, Sunlight, then manual override. Trace J2 and R1 through LIGHT to U1. Use the actual setup controls and results from the isolated KiCad run. Read back the fabrication and mechanical reports. Show the inner fabrication ZIP, component lists and firmware. End on the planned bench test, clearly labeled as simulated. Repeat the hardware tests in [BUILD.md](../examples/daylight/BUILD.md) before claiming a physical result.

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

Use a Mac with a graphical session, Swift, Google Chrome, Node, FFmpeg with libx264, and a detected KiCad CLI. Set `CHROME` or `FFMPEG` for alternate executable paths. Run the [kit and Mac checks](../examples/daylight/README.md) first. Use the narration WAV extracted above or an aligned replacement.

```sh
npm install --prefix "$work/deps" playwright-core@1.56.1
export NODE_PATH="$work/deps/node_modules"
bash examples/daylight/video/build.sh "$work/render" "$work/voice.wav"
```

[build.sh](../examples/daylight/video/build.sh) packages the actual sample. [Capture.swift](../examples/daylight/video/Capture.swift) renders both native footer states with an empty search and the installed CLI. It never downloads KiCad. [render.cjs](../examples/daylight/video/render.cjs) orbits the two WebGL scenes, moves real mesh instances, drives the controls, selects LIGHT and composes the setup recap with [story.css](../examples/daylight/video/story.css). The setup sequence is an edited summary. Verify the numbers in the cards against the current reports. For a timing change, adjust the storyboard, held shots, 85.5-second frame budget and poster selection. The current cut uses 12 unique frames per second during motion, a 24 fps H.264 export and frame 290 for the poster. The build copies the manually aligned VTT. It does not transcribe a new take.

```sh
node examples/daylight/video/render.cjs "$work/render/Daylight.html" "$work/stills" preview
# After reviewing the film, captions, mix and poster
cp "$work/render/daylight.mp4" "$work/render/daylight.jpg" "$work/render/daylight.vtt" website/assets/
```

## Check and publish

1. In [index.html](../website/index.html), pair each `data-player` article with exactly one playlist `data-film` entry. Keep a native MP4 link, poster, captions track, chapter tips, optional prompts and related downloads. Preserve IDs so `#daylight` and `#daylight-51.3` still resolve. Update README links and this guide when adding a film.
2. Run the catalog check again. Serve the site with byte-range support for seeking. With the project environment active run the first command below from the repository root. Use another shell with the same `NODE_PATH` for the second command.
3. Listen through the end, inspect captions and test Pause after each step, Next step and any copy prompts. Check the desktop and mobile layout. The [browser smoke test](../tools/check_homepage.cjs) exercises all nine deep links and the Daylight captions, seeks, simulation, PCB, assembly and download bytes at both widths.
4. Commit the production assets and source changes together. Leave scratch frames and account data outside the repository. After the production deployment run the same browser test against `https://outpace.is/` and compare downloaded media hashes with the catalog. The Mac app has a separate signing and release process.

```sh
python -c "import uvicorn; from starlette.staticfiles import StaticFiles; uvicorn.run(StaticFiles(directory='website', html=True), host='127.0.0.1', port=8368)"
NODE_PATH="$work/deps/node_modules" node tools/check_homepage.cjs http://127.0.0.1:8368/
```
