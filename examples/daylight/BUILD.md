# Daylight • 5 V desktop lamp prototype

Build one small demonstration lamp with a single indicator LED. The dial sets a brightness ceiling. A sensor above the shade reduces the output when the room gets brighter. The display reports **PWM output**, from 0 to 100 percent. The web example also gives the reduction from full output. This design has no mains circuitry or high-power driver. It will not light a workbench like a commercial desk lamp.

The STEP model, printed parts, board and firmware have been checked digitally. Nobody has yet verified the physical fit, soldering, display, brightness, thermal behavior or stability of a complete build. Start with one prototype. Use only regulated, current-limited 5 V DC. Disconnect power for every wiring change.

### 1. Review and source

Open `assembly.step` in Outpace. The wiring and **Build** views use the same assembly as the STEP and printable parts. **Ghost shell** makes the printed parts transparent. The colored paths illustrate wire routing. The six electronics models are envelopes. Loose wires, component leads, adhesive and hardware require a dry fit. See `mechanical-checks.json` for the exact pairs tested.

Use `buy.csv` for quantities, manufacturer numbers and supplier links. For a DigiKey list, import `DigiKey.csv` into [myLists](https://www.digikey.com/en/mylists), map the manufacturer part number and quantity columns, then check packaging and stock. The Adafruit lines and generic supplies are separate. Confirm the display revision, bushing, shaft, lead diameters and programmer before ordering. Use the pot's own knurled shaft. Have calipers, a soldering iron, eye protection, ventilation, heat shrink, flush cutters, a multimeter, a small screwdriver and a current-limited bench supply available.

### 2. Order a bare board

Upload **only** `Daylight-fabrication.zip` to the board house. It contains six Gerber layers, a drill file and the job file. Specify one rectangular two-layer FR-4 board, 55.88 × 35.56 mm, 1.6 mm nominal thickness, 1 oz copper, both solder masks, top silkscreen and plated through holes. Standard lead-free HASL is suitable for the prototype. No stencil or placement service is needed. The design uses adhesive supports instead of mounting holes.

Review the fab preview at 1:1 before paying. Check for one closed perimeter, 29 plated 0.90 mm drills centered on the lands, readable top references and both copper faces. Check tolerances with the fabricator. The board job's bounding box can include the 0.05 mm outline stroke. Use the outline centerline for size. Read `electrical-checks.json` for the actual checks and their limits. To change the board, open `board/board.kicad_pro` with the local libraries next to it. Recheck ERC, DRC, schematic parity and fabrication files after every change.

### 3. Print and fit

Print each file in `print/` once in millimeters, as oriented, at 100% scale. A 160 × 160 mm bed or larger fits the longest part. Start with PETG, 0.4 mm nozzle, 0.2 mm layers, four perimeters and 25% infill. Use the filament maker's temperature settings. The housing prints top down, the arm with its channel up, and the shade with the small flat end down. Check the slicer preview. Add a brim for the shade if needed. The widest part is 122 mm.

Dry-fit the 16 × 18 mm arm in the 16.7 × 18.7 mm housing slot with the shoulder resting on top. The removable channel cover faces rearward. Test-fit the shade, sensor and LED before joining anything. Clear stringing from the 5.8 mm sensor hole, 5.5 mm LED hole, 8.4 mm dial hole and 2.6 mm screw pilots. Fit the pot using its nut and washer, placing the anti-rotation tab in a small relief filed to suit the actual part. Align the OLED behind the 30 × 12 mm opening. If a part binds, adjust the model or print a fit coupon before forcing it.

### 4. Program U1

Use an unmodified ATtiny85-20PU with the factory 1 MHz clock. Place the loose chip in the programmer with the pin-one mark aligned. Follow the [SparkFun Tiny AVR Programmer guide](https://learn.sparkfun.com/tutorials/tiny-avr-programmer-hookup-guide/all). Keep it separate from the lamp and its supply. With AVRDUDE and a USBtiny programmer, run this in the firmware folder.

```sh
avrdude -c usbtiny -p t85 -U flash:w:daylight.hex:i
avrdude -c usbtiny -p t85 -U flash:v:daylight.hex:i
```

The included HEX needs no bootloader or fuse changes. To rebuild from source use AVR GCC, AVR Libc, AVR binutils, a host C compiler and Make. Run `make -B check daylight.hex`. The host test checks the controller math. It cannot verify the timer, bus or assembled wiring.

### 5. Assemble the electronics

1. With the board unpowered, solder R1 and R3 (10 kΩ), R2 (330 Ω), C1 (100 nF nonpolar) and the DIP socket. Align the socket notch toward the end with the square pin-one pad. Trim joints below the board to less than 3 mm. Inspect for bridges. Leave the chip out.
2. Solder flexible wires directly to the numbered J pads. Square pads are pin 1. See `board/README.md` for the pin table and `wires.csv` for individual endpoints. Label both ends and leave a service loop before trimming. The LED's long lead is the anode. Verify polarity with a meter. Sleeve all exposed joints individually. For J4 follow the module's printed **VIN, GND, SCL, SDA** labels. Its physical pin order can differ from J4. The specified #4440 includes reset circuitry. Leave unrelated pins open.
3. Mount the photocell facing up above the shade. Route the two sensor leads and LED pair down the open arm. Insert the LED from above the shade, lens pointing down. The flange seats inside the larger recess under the arm. Check that the two soldered pairs clear one another. Keep the photocell shielded from the LED. Route all four leads into the housing. Dry-fit the cover, then secure the arm, shade, LED, photocell and cover with small beads of neutral-cure adhesive after testing. Keep glue off optics and wire ends.
4. Connect the 10 kΩ dial wiper to J3 pin 2, clockwise end to pin 1 and counterclockwise end to pin 3. Secure the display by its PCB edges. Run the USB pigtail through the rear slot, with slack inside. Use the two floor slots to tie the jacket down. Trim the jumpers, individually cap both data conductors, and confirm red +5 V and black ground by measurement before soldering J1.
5. Locate the board on the two narrow rails between the stops, with J1 toward the left rear. Secure it only along clear board edges. Keep the solder tails and cable clear of the floor. Leave space for the wire loops and the four screw bosses. Do not seal the enclosure yet.

### 6. Bench test before closing

1. Check for shorts with power disconnected. Leave the USB plug disconnected when supplying the board from the bench. Start at 5 V with a 100 mA limit. With U1 absent, check pin 8 against pin 4 for +5 V. Pin 2 should rise as you illuminate the photocell. Pin 3 should sweep with the dial. Disconnect power before inserting U1.
2. Align pin 1, set the dial near 90%, then power up. Check the OLED for **A**. Cover the photocell and then shine a light at it. The displayed percentage and LED output should decrease as light increases. Compare the direction with the simulation. Exact thresholds depend on the individual photocell.
3. For manual mode, start with the dial fully down (ADC ≤ 20), then raise it. The screen should show **M** and hold output as the sensor changes. Restart above that threshold for automatic mode. The software switch in the demo models this choice. Tune `control.h` only after measuring the installed sensor.
4. If the current limit trips, a part warms unexpectedly, the display is blank or the lamp flickers, disconnect and inspect. Check I²C address 0x3C, ground, LED orientation, the 1 MHz clock and the pin map. Verify strain relief, clearance and stability. Once the adhesive has fully cured and checks pass, secure the base from below with four M3 × 10 thread-forming screws. Stop at snug. Add four non-slip feet taller than the screw heads. Repeat the tests after closing.

Do not use a mains bulb, high-current LED or a second supply with this circuit. The result is a functional prototype plan, pending a real build and review.
