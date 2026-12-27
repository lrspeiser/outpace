# Daylight

Choose **File → Auto-dimming Lamp Example…** or follow the link in a sensor diagram. The example opens in a separate window and keeps the active project intact. Drag to rotate the lamp and use the ambient-light presets to compare the LED and the display. Select LIGHT in the PCB view to trace the photocell input.

Run `python3 examples/daylight/package.py out` from the repository root to make a standalone HTML file and the editable [KiCad project](board/README.md). Both are packaged by the Mac build. The viewer works offline with WebGL 2. KiCad is optional for viewing the example.

The schematic is a cropped KiCad SVG export of the supplied sheet. The PCB drawing and 3D header locations share the 1.27 mm grid in `layout.json`. Run `python -m pytest tests/test_daylight.py` to compare every pad and track against the imported board and to invoke the Outpace KiCad checks if available. On a Mac, `desktop/test-sensor-diagram.sh /path/to/new-directory` also tests the WebKit view.

The offline renderer includes Three.js 0.180.0 with OrbitControls under the [MIT license](THREE-LICENSE.txt). To refresh the compressed bundle, copy `vendor.js` to an empty directory, then run the following there and copy the resulting gzip file back here.

```sh
npm install --no-save three@0.180.0 esbuild@0.25.10
./node_modules/.bin/esbuild vendor.js --bundle --minify --format=iife --global-name=THREE --outfile=three.js
gzip -n -9 -c three.js > three.js.gz
```
