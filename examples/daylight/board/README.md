# Daylight lamp controller

Open `board.kicad_pro` in KiCad with the symbol library, footprint directory and both library tables beside it. The 55.88 × 35.56 mm board uses two copper layers and through-hole parts. The square pad on each header is pin 1.

This is an educational 5 V, single-LED design. The Outpace example simulates the controller and display in software. The full build kit includes separate AVR firmware. Hardware testing is pending. The example has no mains interface or power lamp driver. KiCad 10.0.9 reported zero ERC and DRC errors or warnings, no unconnected pads and no schematic parity issues on the original project. Those checks cover the design files only.

| Header | Pin order | Purpose |
| --- | --- | --- |
| J1 | +5 V, ground | Regulated DC input |
| J2 | +5 V, LIGHT | Photocell above shade, facing away from LED |
| J3 | +5 V, LIMIT, ground | External 10 kΩ dial with center wiper |
| J4 | Ground, +5 V, SCL, SDA | Assumes a 5 V compatible I²C OLED module with pull-ups |
| J5 | LED_A, ground | One white LED, anode on pin 1, cathode on pin 2 |

U1 is an ATtiny85 in an 8-pin DIP. The photocell and R1 (10 kΩ to ground) form a divider feeding PB3/ADC3. PB4/ADC2 reads the dial. PB1/OC0B drives the LED through R2 (330 Ω). PB0 and PB2 carry the display data and clock. R3 pulls reset high and C1 bypasses the supply. See the [Microchip ATtiny25/45/85 pin diagram](https://ww1.microchip.com/downloads/en/devicedoc/atmel-2586-avr-8-bit-microcontroller-attiny25-attiny45-attiny85_datasheet.pdf#page=2).

## Simulated response

The ambient slider models a photocell that changes from 10 kΩ in darkness to 1 kΩ in bright light on a logarithmic scale. Its value is relative, without a lux calibration. The simulated 10-bit ADC reads 1023 × 10 / (10 + resistance in kΩ), rounded to the nearest integer.

Below 666 counts the lamp follows the dial. From 666 to 902 counts the output falls linearly to 6% of the dial setting and then stays there. Manual mode bypasses this reduction. The displayed output is the 8-bit PWM duty cycle. Dimming is the reduction from full duty. The current estimate assumes a 3 V LED drop, an ideal 5 V output and R2. Neither value measures perceived brightness.
