# Recording the Outpace robot lessons

The [thirteen REBUILT lessons](https://outpace.is/#tutorials) use the same 2026 game and several design studies. The two capacity studies answer a field question. The more detailed three-ball robot is the example for wiring, team changes, assembly and purchasing. Keep those results separate. The site includes a [starting assembly](../website/assets/REBUILT.step), [merged assembly](../website/assets/REBUILT-merged.step), [quantity list](../website/assets/REBUILT-BOM.csv) and [unsliced sample](../website/assets/REBUILT-bridge.3mf).

The films show the native Outpace Mac views from the 0.19.136 codebase with the Mac app’s engine. The routing review shows the updated 0.19.137 build, with the same proposed nets replayed through Outpace MCP. Lessons 11–13 use the 0.19.138 changes. We used the test user over MCP, recorded individual windows, shortened waits and added chapter headings, pointer cues and ElevenLabs narration. The filenames start with `rebuilt-`. Use the [homepage](../website/index.html) and the extraction command below to recover the current prompt, tip and narration for each chapter.

## What to reproduce

1. Show the Codex, Claude Code and Gemini setup screens with an account for each provider. Verify the connection you intend to use.
2. Start with a fresh project and the [FIRST manual](https://firstfrc.blob.core.windows.net/frc2026/Manual/2026GameManual.pdf). Check the nominal opening against the field checklist. Test the extra ball and the scoring clock.
3. Compare the low and high versions over a common trip. Show the assumptions alongside the timing. These are estimates from an interactive model.
4. Import the starting assembly and ask for a physical route. Open the routed CAD. Compare Before, Together and Additions. Select Right supply. Trace the [proposed connection](../website/assets/REBUILT-schematic.svg) from the distribution hub to the right motor. Show where the white shortcut crosses the red deck and the teal wire goes around it. Inspect a gold tie pad on the back of the tray. Compare [the routed assembly](../website/assets/REBUILT-routed.step) with the [wire list](../website/assets/REBUILT-connections.csv). Recheck clearance and bend warnings. The pin assignments, fastening and service slack need verification. No holes were cut.
5. Use two independent sessions for the hopper and intake roles. Compare variations, resolve the title, then review and merge each as a working preview. Verify the taller tray sides and the wider ramp in the resulting CAD and repeat clearance checks before building.
6. Keep field elements out of the order. Check unpriced items. The CSV is a count from CAD. Supplier estimates are in the purchasing conversation.
7. Open the merged robot and ask for just the hopper assembly instructions. Follow the seven tray parts through the numbered views. Review the tools, two fit gaps and missing fastener information. Stop at a dry fit.
8. Run the local test for each printer. Review the Bambu 3MF in Studio and inspect the supported single-part job from PreForm. Stop before dispatch.
9. Show the Onshape connection and transfer controls. Import the linked local STEP and stop before uploading to a cloud document.
10. Demonstrate the sharing scope on a local robot project. Explain the invitation and device approval separately. This recording stops before creating a repository or inviting a teammate.
11. In [Fix a tight bend](https://outpace.is/#reroute), choose Right supply in the routed pin study. Circle the teal bend over the deck and select Fix and recheck. Compare the [measurements](../website/assets/REBUILT-bend-checks.csv) with the [revised STEP](../website/assets/REBUILT-revised.step). Only one path changed. The two rollers were each sampled separately at 25 positions. A STEP file alone does not contain the signed routing report needed to repeat the repair.
12. In [Recover a version](https://outpace.is/#restore), compare the robot from before the first merge. Check both the intake and hopper. Preview the result and confirm the reviewed ticket through MCP in the demo project. Verify the new version matches the old feature graph and that Earlier versions still lists the merged one.
13. In [Shop drawings](https://outpace.is/#drawings), work from the taller merged hopper. Use Make and inspect the [PDF](../website/assets/REBUILT-tray-side.pdf) under Generated files. Compare the full-size [DXF outline](../website/assets/REBUILT-tray-side.dxf) and [STEP](../website/assets/REBUILT-tray-side.step) against the selected side. Two panels are needed. Stock, material, finish and tolerances need shop review.

Start with [the native recording tools](../tools/replays) and the [timed voice workflow](#narrate-the-full-window-films). Check every shot for account names, private projects, login codes, local paths and machine identifiers before publishing. Keep raw recordings and credentials out of the site. The earlier examples below document the original capture process and use different project inputs.

## Recover every script, prompt and cut point

Run at the repository root with Python 3.11 or 3.12 and FFmpeg on PATH.

```sh
work=$(mktemp -d)
python3 tools/homepage_videos.py "$work/briefs" --decode
cat "$work/briefs/wiring.txt"
cat "$work/briefs/wiring.json"
```

[homepage_videos.py](../tools/homepage_videos.py) reads the live source files, so the briefs follow any edits to the website. It writes one plain narration transcript and one JSON production sheet per player ID. Read `chapters` in order for the shot list, exact prompt if present, instruction and start in seconds. Use `cues` for narration in and out points. A null prompt marks a demonstration or an action in the UI. Each sheet includes the asset paths, references, duration and hashes. The check requires a matching playlist link, ordered chapters starting at zero, audio and video streams, valid caption ranges and local reference files. Use `--decode` before publishing to check the full streams.

## Archived reference films before the full-window recordings

The names below are player IDs. Select the linked captions for the full spoken script, then use the corresponding JSON for the exact on-screen direction and prompts.

### 1. [Phone lift](https://outpace.is/#lift) · `lift` · [script](../website/assets/phone-lift.vtt)

Use `phone-lift` as the asset basename. The reference session used Outpace 0.19.98 and ChatGPT. Start a clean project with the folding iPhone and Model Y charging problem. Show source links, compare both sketches and pick the removable bar. Show the contact check, including the rounding follow-up. In Drawing, circle the scoop and keep phone height fixed while deepening it. Compare both versions. Open Make, review printer, nozzle and material, then Slice locally in Bambu Studio. Stop before sending a print. Keep the fit and charging caveat. The original session took about 17 minutes with waits removed. Refresh the three workflow stills `research.jpg`, `sketch.jpg` and `slice.jpg` and their `data-time` links if these shots move.

### 2. [Daylight lamp](https://outpace.is/#daylight) · `daylight` · [script](../website/assets/daylight.vtt)

Follow the [three prompts](../examples/daylight/README.md#rebuild-it-in-design-chat). Start in an empty local project and preserve the visible prompts, the transition from six to eleven solids, and the two clicks on **Open wiring & build kit**. Use the actual checkpoint mesh for both the opaque and transparent views. Show the board and dimming results before exploring the circuit and kit. Explain that this is a fixed template with a supplied circuit and dimensions. Agent waits can be shortened. The 5 V lamp still needs a physical build and bench test.

### 3. [Robot battery](https://outpace.is/#chassis) · `chassis` · [script](../website/assets/chassis.vtt)

Start with the [fitted drive brief](../examples/outfit/drive.json), [generation instructions](outfit.md) and [earlier assembly sequence](../examples/milestones/11-outfit.mp4). Introduce the frame and drive modules. Hide the electronics, isolate both straps and highlight the four brace crossings. Recheck the revised geometry at the same angle. The reference clearance is 28.4 mm. Restore the control decks, disconnect and bumpers. Reopen the exported assembly. Verify tool access and describe the remaining buckle check. Retarget the three hero pins in `website/index.html` when the drive, strap or bumper cut changes.

### 4. [Overlapping plates](https://outpace.is/#fixture) · `fixture` · [script](../website/assets/fixture.vtt)

Open [fixture-overlap.step](../website/assets/fixture-overlap.step) and choose Iso. The blue and tan plates are separate occurrences. Ask the first question in [the replay prompts](../tools/replays/prompts.json). Wait for the red stripes over the solid intersection. They show a 4 mm overlap through the full thickness of the plates (1,152 mm³). Ask for a small gap, then choose Preview move. The green rear plate has moved 4.5 mm and the label shows a 0.5 mm gap. Switch to Top and choose Check & apply. Reopen the saved STEP as a separate import and ask “Are the plates clear of each other in this exported STEP? Measure the gap.” Compare with [fixture-clear.step](../website/assets/fixture-clear.step). This checks the final position only. The recording shortens model waits and uses the original narration and captions.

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

## Earlier trial at 3d5a2a0

For a new recording, treat the numbers above as observations from the previous cuts. Record the actual results of the new run before writing narration. The following procedure was exercised at `3d5a2a0` with eight isolated projects for the nine lessons.

Start with a development app containing the matching engine. Use one output directory per project and the [native test driver](../desktop/tests/native_user_mcp.py). This launches the real desktop window with isolated project and Studio storage. Keep the two flower press lessons together. For a manual recording, use separate new projects in the same order.

```sh
app="/path/to/Outpace.app"
lab=$(mktemp -d)
bash desktop/prepare-user-mcp.sh "$app" "$lab/press"
python3 desktop/tests/native_user_mcp.py "$lab/press" "$app"
```

The last command starts an MCP server over standard input and output. Connect the driver to an MCP client, or follow the [Daylight recorder](../examples/daylight/video/record.py) to send native packets. Use the ordinary composer and Return. Keep the camera on the submitted text and shorten only the waiting and navigation. No hidden design instructions are needed. The pedal trial had verified simulators enabled. Leave optional steering questions at their announced defaults. Real provider use counts toward the signed-in account.

Use the copyable messages from the website briefs. These two projects lack copyable prompts, so the review used the following inputs.

- **Battery** — “Build a swerve drive base for a competition robot with a battery in the middle, two straps underneath, controls and bumpers. Check whether the braces get in the way and fix any clashes. Show me how I can reach the disconnect.”
- **Pickup** — “Build a robot pickup arm that rolls a hollow tube in from the floor. Show me how it moves and where it might jam.”
- **Pickup follow-up** — “Try a shorter swing. Would it still pick up the tube? What could go wrong if we moved the arm to a different robot?”

| Lesson | What to capture in this interface |
|---|---|
| Lift | Use Drawing → Mark up view on the actual preview. Keep the user's note with the drawing. After “Print it”, verify which revision and single part appear in Make. Distinguish the centered 3MF from a sliced job. |
| Daylight | Use the existing three-turn recorder and the actual template assembly. Match the two wiring clicks to the recorded checkpoints. Check loudness against the rest of the playlist before export. |
| Battery | Hide the scale object and the environment. Rotate to the underside. Open Show or isolate groups and focus the battery bay. Verify actual interference pairs and distinguish a static fit from a complete steering test. |
| Plates | Import only the overlapping STEP. If chat gives instructions, film the operator selecting the rear plate, using Move, dragging and choosing Check & apply. Measure the exported gap separately. |
| Pickup | Show both generated interactive views. Identify whether the load was held during a sweep. Keep a failed clearance test and any unverified grip in the cut. |
| Desk lamp | Open Sensors & wiring → Results. Compare the earliest and latest electrical results using Open routed CAD. Separate the unchanged imported file, proposed connection diagram and routed copy. |
| Pedal | Compare the simulation evidence with the animation. Disclose example dimensions and the model assumptions. |
| Parts | Compare the one-press export, preview occurrences and ten-press checklist. Verify washers on both sides. In Parts & cost, expand a row and choose Show in CAD. Flag any conflict with chat's buying recommendation. |
| Assembly | Open the actual generated step for the first bolt. Show Exploded, In place, Detail and Checks. Update chapter numbers to match this revision. |

For new footage, use the full-window procedure below. Distinguish generated illustrations from CAD measurements and simulation evidence. Keep raw sessions, private documents, credentials and supplier CAD out of the public film package. Cross-check the full MP4 decode, closed captions, chapter jumps, mobile layout and offline player before replacing a master.

## Record all nine lessons with the full window

These commands describe the earlier set of examples. Use the REBUILT prompts above for the current series.

Use this workflow for the next review or replacement of any homepage film. Keep the complete active Outpace window, including its title bar, throughout every scene. Enlarge an illustration with its own control inside Outpace. When Daylight opens its own window, follow that window. Keep the chat prompt, the result in context and the transition into any detail view. Do not insert a standalone render, a reconstructed screen, a simulated pointer or an offline copy of the viewer.

Use a graphical Mac session with Screen Recording permission, the project Python environment, Swift, FFmpeg with H.264 and a signed-in provider. Allow verified simulators for the pedal. For Daylight install KiCad or set `MCCAD_KICAD_CLI` to the local executable. Build the app and native test host from the same checkout. The host uses isolated storage and the app's engine. Ordinary chat requests consume plan usage.

```sh
run=$(mktemp -d)
app="$run/Outpace.app"
bash desktop/build-mac.sh "$app"
bash desktop/prepare-user-mcp.sh "$app" "$run/host"
swiftc -parse-as-library tools/replays/WindowCapture.swift -o "$run/host/WindowCapture"
echo "$run"
python tools/replays/capture.py "$run/sim" "$app" --allow-verified-simulators
```

Use the printed path as `run` in a second terminal. Replace `sim` with the project key for each new recording. The output directory must be new. [capture.py](../tools/replays/capture.py) uses balanced quality, the ordinary composer, Return and the [frozen prompt list](../tools/replays/prompts.json). With `--paused` it opens a blank session without importing or sending anything. [WindowCapture.swift](../tools/replays/WindowCapture.swift) records only the active large window of that test process. Keep the app unobstructed and check the first JPEG before continuing. The helper slows capture during long waits.

| Directory | Automatic start | Operator actions after the initial turns |
|---|---|---|
| `lift` | First three messages | Open Drawing and Mark up view. Circle the scoop with the pen. Send message 4 as a drawing note. Then send turn 5. Inspect the selected part and plate in Make. |
| `daylight` | First two messages | Open wiring from chat, explore the actual lamp window and close it. Send turn 3, reopen the lamp and verify dimming, schematic, PCB, checks and build views. |
| `chassis` | One message | Show the access illustration in context, orbit the model, and identify the exact scope of the clearance check. |
| `fixture` | Import fixture-overlap.step and send two messages | Inspect Preview move, then Check & apply. Measure both exported solids again. |
| `motion` | Both messages | Compare both versions, vary the pivot height and explain assumptions about contact. |
| `wiring` | Import Desk-lamp.step and send one message | Open Sensors & wiring and Open routed CAD. Show Before, Paths and each net. Read the warnings. |
| `sim` | One message | Enlarge the in-chat result, play and scrub all cases together. |
| `bom` | First two messages | Compare 1 and 10, inspect sourcing and prices. End the parts cut here. Continue in this session with turn 3 for the separate `assembly` cut. Walk through the generated steps and open checks. |

When `ready` appears, inspect the latest frame and `timeline.jsonl`. The recorder waits for an array of actions. Write atomically, send one batch at a time and check the prior batch's final event before continuing. The following example reveals the latest drawing and ends a session. Finish any desired interactions before sending the stop command.

```sh
session="$run/sim"
printf '%s\n' '[{"tag":"inline","reveal_visual":"drawing"},{"sleep":2},{"stop":true}]' > "$session/actions.tmp"
mv "$session/actions.tmp" "$session/action.json"
```

Use unique event tags for editing. A click has `tag`, `click_x` and `click_y` in points from the content's upper left. A drag has `tag` and `drag` with a list of [x, y] pairs. Read coordinates from this run because chat height and generated controls vary. Add `"lamp":true` for a gesture inside Daylight. Use `{"tag":"return","close_lamp":true}` to close it. Send `{"turn":3}` to enter the next saved message for Daylight or assembly. For lift markup, use `{"tag":"typed","note":4}`, click the visible Send button with tag `turn4-submit`, then use `{"tag":"checked","wait_for":"turn4"}` before `{"turn":5}`. If a steering question appears, inspect it and respect the displayed default. Record interruptions and fresh starts. Never supply hidden design instructions.

### Edit and verify a full-window cut

Create a JSON file such as `$run/sim.cut.json`. Each row contains the first event, end event, output seconds and caption. Zero keeps elapsed time. Event names accept offsets such as `turn1-fast+1.2`. Keep intervals chronological. Shorten slow waits and note this in captions. Adapt each line to the actual observed result.

```json
{
  "title": "Pottery pedal",
  "clips": [
    ["first", "turn1-begin", 0, "Start in a blank project."],
    ["turn1-begin", "turn1-submit", 0, "Compare a harder push with a lower stop."],
    ["turn1-submit", "turn1-fast", 15, "Outpace runs the simulation. The wait is shortened."],
    ["turn1-fast", "last", 0, "Review the result in Outpace."]
  ]
}
```

```sh
python tools/replays/encode.py "$run/sim" "$run/sim.cut.json" "$run/cuts/sim.mp4"
ffmpeg -v error -xerror -i "$run/cuts/sim.mp4" -map 0:v:0 -f null -
```

[encode.py](../tools/replays/encode.py) uses the original JPEG sequence in time order. It produces a silent 12 fps H.264 review copy with selectable English subtitles, a matching VTT and a JSON record of the actual first and last JPEG per scene. The canvas is 1420 × 932. A smaller window is centered with padding. If display scaling produces larger captures, enlarge the even-sized canvas to contain all source frames. Never crop controls to fit.

Compare the saved user messages with the prompt list, including punctuation. Decode every frame, check the frame count against the last cue end multiplied by 12 and compare both boundaries of each scene to the named captures. Allow for compression and centered padding. Inspect transitions, chapter seeks, phone and desktop playback, account details and any visible local paths. Preserve the raw sessions privately. Keep the review cuts separate from production. For approved replacements record a new voice pass matched to the observed run, update captions and chapters, then follow the publishing checks below.

## Narrate the full-window films

The nine current masters use the same ElevenLabs voice, **Old Man Storyteller** (`rPZcDAY6w7P5W4oOXZYc`). Use Eleven v4, stability 0.50, similarity 0.75 and MP3 at 44.1 kHz, 128 kbps. The [narration score](../tools/replays/voice.json) holds the spoken text per lesson. Each `at` is the time in seconds of a visual cue in the reviewed cut. Adjust those anchors after recording new footage. The [original prompt list](../tools/replays/prompts.json) contains the 18 messages in eight fresh projects. The third press turn starts the assembly video.

Use Python 3.12 with NumPy and FFmpeg on PATH. Keep the review MP4 and its encoder JSON side by side in `$run/cuts` for every lesson. The input basenames are `lift`, `daylight`, `chassis`, `fixture`, `motion`, `wiring`, `sim`, `bom` and `assembly`. Keep credentials, raw recordings, takes and provider responses outside Git. For a new take load `ELEVENLABS_API_KEY` from the team's credential store in the shell. Check available credits first. The first command spends credits for missing takes. The second remixes existing ones locally.

```sh
python tools/replays/narrate.py "$run/cuts" "$run/takes" "$run/masters" --generate
python tools/replays/narrate.py "$run/cuts" "$run/takes" "$run/masters"
```

Use `--only sim` to test a single lesson. The [mixer](../tools/replays/narrate.py) requests timestamped speech once per film. It uses the original character alignment, finds quiet breaks and spaces complete sentences over the relevant actions. It normalizes the voice to a target of −16 LUFS, encodes mono AAC and copies the entire original video stream. The public VTT contains the spoken words. The silent review track stays in the private source MP4. A script change requires a new take. Timing-only edits can reuse unchanged audio.

Listen for word boundaries, names and units. Confirm the output includes the end of each explanation and that captions match. Compare the two video hashes below. They should match because the picture is copied.

```sh
ffmpeg -v error -i "$run/cuts/lift.mp4" -map 0:v:0 -c:v copy -f hash -
ffmpeg -v error -i "$run/masters/phone-lift.mp4" -map 0:v:0 -c:v copy -f hash -
```

For the current posters, extract the complete window at the seconds in this table. The three lift workflow stills use 30, 92 and 136 seconds. Pick new timestamps if the action moves. Review the cuts for private information before publication.

| Website basename | Poster second | What the film demonstrates |
|---|---:|---|
| phone-lift | 91 | Send a drawing note and export the single support on an unsliced P1S plate. |
| daylight | 84 | Follow the app into its lamp window, simulate light changes and review KiCad checks. |
| chassis | 44 | Inspect brace clearance and rear access. Distinguish the envelope from a steering sweep. |
| fixture | 46 | Preview the proposed translation and verify the final 0.5 mm gap. |
| motion | 75 | Compare two swing lengths and test pivot height. |
| wiring | 55 | Switch between the imported STEP and proposed leads, then isolate each net. |
| sim | 47 | Compare force with stop position in the interactive replay. |
| bom | 65 | Compare 18 and 180 parts. Check missing prices. |
| assembly | 74 | Walk through all 21 steps and the draft checks on the same press. |

```sh
ffmpeg -ss 91 -i "$run/masters/phone-lift.mp4" -frames:v 1 -q:v 2 "$run/masters/phone-lift.jpg"
```

Copy reviewed MP4, VTT and JPEG files to `website/assets`. Update chapter times and tips, playlist durations, the hero links, workflow images and related downloads together. Preserve the authoring context for the lift's fourth prompt and the press continuation. Leave the Mac download version alone until the signed release ships.


## Reproduce the archived Daylight edit

This older recipe uses crops and viewer cutaways. Keep it for reproducing the archived master only. For new footage, follow [the full-window workflow](#record-all-nine-lessons-with-the-full-window).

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
3. Listen through the end, inspect captions and test Pause after each step, Next step and any copy prompts. Check the desktop and mobile layout. The [browser smoke test](../tools/check_homepage.cjs) exercises all nine deep links, captions, chapter seeks, original prompts and pause controls at both widths. It also compares the Daylight kit downloads and checks the simulation, PCB and assembly.
4. Commit the production assets and source changes together. Leave scratch frames and account data outside the repository. After the production deployment run the same browser test against `https://outpace.is/` and compare downloaded media hashes with the catalog. The Mac app has a separate signing and release process.

```sh
python -c "import uvicorn; from starlette.staticfiles import StaticFiles; uvicorn.run(StaticFiles(directory='website', html=True), host='127.0.0.1', port=8368)"
NODE_PATH="$work/deps/node_modules" node tools/check_homepage.cjs http://127.0.0.1:8368/
```
