# Daylight

[Try the sample](https://outpace.is/assets/daylight.html) · [Watch the film](https://outpace.is/#daylight) · [Get the kit](../../website/assets/daylight-kit.zip) · [Read the build guide](BUILD.md) · [Rebuild the video](../../docs/homepage-videos.md)

In Outpace for Mac, choose **Open Daylight lamp** on first run, **File → Auto-dimming Lamp Example…** later, or follow the link in a sensor diagram. No sign-in is needed to view this sample. The separate window keeps the active project intact. The bundled sample also supplies the assembly as a read-only review project. Mac 0.19.111 includes the earlier sample. The matching ghost shell and chat template require the newer development build.

Drag to rotate the 3D wiring study. Toggle **Ghost shell** to follow the wires. Set a 90% ceiling and try Night, Office and Sunlight. The simulated outputs are 90%, 53% and 5%. Turn Auto-dim off to restore 90%. In PCB layout, select LIGHT to trace J2.2 → R1.1 → U1.2. In **Build**, drag Separation to see the printable geometry. Both tabs read the same eleven meshes from the assembly GLB. Ghost shell changes the opacity of the five printable parts. Wires, light spill, labels and display readout are overlays. Check the physical wire run and bend clearance during a dry fit.

**KiCad project** exports the editable [board and schematic](board/README.md). **Build kit** includes these files, five oriented STL parts, the STEP assembly, a bare-board fabrication archive, parts lists, wiring table, firmware source and HEX, reports and bench instructions. This is a small 5 V single-LED prototype. Hardware performance remains unverified.

## Rebuild it in Design chat

Use the Mac development build with Agent mode and ChatGPT via Codex. Start a fresh local project and wait for each reply before sending the next prompt. To repeat the board check, install KiCad first from the sample window if necessary. Leave the same chat open throughout.

1. `Use the Daylight lamp template. Build the base with the board, dial and display.`

   Check for six solids and a 122 mm base. The coin is a scale reference.

2. `Add the hollow arm, shade, LED and top sensor. Show me the wiring.`

   Expect eleven solids. The mug is a scale reference. Click **Open wiring & build kit** on the new result. Toggle **Ghost shell** twice. Follow J2 up to the top sensor and J5 to the LED, then close the window. **Sensors & wiring** also has a block diagram.

3. `Test auto-dimming at 90%, check the board in KiCad and prepare the build kit.`

   Look for the dimming values and KiCad report on the latest result. Open that result to test the presets and save **Build kit**. The ZIP from this checkpoint adds `simulation.json` and, on success, the new board exports. The bundled browser sample opens a finished assembly. It cannot run a local KiCad installation.

The [template tool](../../mccad/daylight.py) uses the [enclosure generator](../../mccad/daylight_model.py) and the supplied KiCad circuit, firmware and sourcing list. It rebuilds the requested stage from the template each time. These are local preview checkpoints. They do not carry edits from one checkpoint to the next. A different ceiling changes the simulation, while the physical dial still sets the hardware limit. Without KiCad the report says the local recheck is unavailable and the kit keeps the bundled fabrication files. The original prompts are also in [the recording script](video/record.py). Replies, timing and scale references can vary.

## KiCad on macOS

Open the example to detect the CLI. The Mac window checks an absolute `MCCAD_KICAD_CLI` override, executable directories on PATH, then both `/Applications` and `~/Applications` for `KiCad/KiCad.app` or `KiCad.app`. Use **Detect again** after moving an installation. **Check lamp in KiCad** runs schematic ERC and board DRC including schematic parity against a fresh copy of the bundled project. Use the [EDA workflow](../../docs/eda-fit.md) for other boards. Older CLIs can fail to read KiCad 10 files. The installer leaves an existing copy alone.

If absent, **Download & Install KiCad** fetches the pinned [official universal Mac release](https://www.kicad.org/download/macos/) and runs those checks after installation. Allow 1.41 GB for the download and at least 7.5 GB free during installation. [KiCadInstall.swift](../../desktop/Sources/KiCadInstall.swift) checks length and SHA-256 before mounting read-only, verifies the copied app's code signature and CLI version, then moves the staged directory into `~/Applications/KiCad`. It requests no administrator privileges and never replaces a pre-existing folder. To update the pin, verify the [release assets](https://github.com/KiCad/kicad-source-mirror/releases/tag/10.0.9) and update version, URL, size, digest, UI text and test evidence together. Keep the app's normal macOS security checks enabled.

### Reproduce the Mac tests

Run these from the repo root with the development Python environment active. The last command performs a **real download and installation** in a fresh scratch folder, rejects a truncated image first, runs the same controller as the button twice and checks that detection reuses the installation. Clean up that isolated folder after review.

```sh
work=$(mktemp -d)
python examples/daylight/package.py "$work/example"
desktop/test-sensor-diagram.sh "$work/native"
swiftc -swift-version 5 -parse-as-library desktop/Sources/{DaylightExample,KiCadInstall}.swift \
  desktop/tests/KiCadInstallCheck.swift -o "$work/check"
"$work/check" "$work/Applications" "$work/example/Daylight-KiCad.zip"
```

For a local UI smoke test build a scratch app with `bash desktop/build-mac-ui.sh "$work/Preview.app"`. Run `python desktop/install_samples.py "$PWD" "$work/Preview.app/Contents/Resources/Samples"` and `MCCAD_OUT="$work/workspace" "$work/Preview.app/Contents/MacOS/McCAD" --viewer-check`. Expect the lamp and both robot samples. Production distribution still needs the normal signed Mac release.

## Rebuild the kit

Use the project Python dependencies, Trimesh 5.2.6, KiCad CLI 10.0.9, Make, a host C compiler, AVR GCC (tested with 14.4), AVR Libc and AVR binutils. Use a disposable build folder. The [enclosure generator](mechanical/model.py) reads the KiCad board. Run it inside this checkout for the `mccad` modules. For the standalone kit's `model.py`, put this repo root on PYTHONPATH and pass a new output directory.

```sh
work=$(mktemp -d)
python -m examples.daylight.build_kit "$work"
cat "$work/Daylight/mechanical-checks.json"
cat "$work/Daylight/electrical-checks.json"
# After reviewing the reports and fabrication preview
cp "$work/daylight-kit.zip" website/assets/
python examples/daylight/package.py "$work/example"
cp "$work/example/Daylight.html" website/assets/daylight.html
python -m pytest -q tests/test_daylight.py tests/test_eda.py tests/test_sensor_diagram.py
```

The [kit builder](build_kit.py) uses Outpace's board import and manufacturing export, builds the firmware and runs the host controller test. The original reports cover 29 drill positions and 45 copper segments, 55 nominal pairwise intersections, 11 reimported STEP solids and five closed printable meshes. The digital checks exclude manufacturing tolerances, wires, solder and real-world operation. The [photocell](https://www.adafruit.com/product/161), [panel dial](https://www.adafruit.com/product/562) and [display](https://www.adafruit.com/product/4440) have supplier dimensions and nominal characteristics. Verify the components in hand before fixing their positions.

`package.py` only needs Python's standard library and the checked kit. It makes a standalone HTML file and both ZIP downloads. The Mac build packages all three. The viewer works offline with WebGL 2. KiCad is optional for viewing the example. Keep `website/assets/daylight.html` synchronized with the release kit and viewer. The tests compare these bytes, the report hashes and the pad and track data in `layout.json`. When editing the schematic, export an updated cropped KiCad SVG to `schematic.svg` too.

## Refresh the viewer dependency

The offline renderer includes Three.js 0.180.0 with OrbitControls under the [MIT license](THREE-LICENSE.txt). To refresh the compressed bundle, copy `vendor.js` to an empty directory, then run the following there and copy the resulting gzip file back here.

```sh
npm install --no-save three@0.180.0 esbuild@0.25.10
./node_modules/.bin/esbuild vendor.js --bundle --minify --format=iife --global-name=THREE --outfile=three.js
gzip -n -9 -c three.js > three.js.gz
```
