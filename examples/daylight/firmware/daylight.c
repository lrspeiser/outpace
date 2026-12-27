// ATtiny85 DIP, factory 1 MHz clock. No bootloader. SSD1306 128x32 at 0x3c.
#define F_CPU 1000000UL
#include <avr/io.h>
#include <avr/pgmspace.h>
#include <util/delay.h>
#include "control.h"

#define DATA _BV(PB0)
#define CLOCK _BV(PB2)
#define LED _BV(PB1)
static void low(uint8_t pin) { DDRB |= pin; _delay_us(5); }
static void release(uint8_t pin) { DDRB &= ~pin; _delay_us(5); }

// Open drain, with pull-ups on the display. ACK cycles are never driven high.
static uint8_t put(uint8_t value) {
    for (uint8_t bit = 128; bit; bit >>= 1) {
        if (value & bit) release(DATA); else low(DATA);
        release(CLOCK);
        low(CLOCK);
    }
    release(DATA);
    release(CLOCK);
    uint8_t ok = !(PINB & DATA);
    low(CLOCK);
    return ok;
}
static uint8_t start(uint8_t mode) {
    release(DATA);
    release(CLOCK);
    low(DATA);
    low(CLOCK);
    return put(0x78) && put(mode);
}
static void stop(void) { low(DATA); release(CLOCK); release(DATA); }

static const uint8_t config[] PROGMEM = {
    0xae,0xd5,0x80,0xa8,31,0xd3,0,0x40,0x8d,0x14,0x20,0,0xa1,0xc8,
    0xda,0x02,0x81,0x78,0xd9,0xf1,0xdb,0x40,0xa4,0xa6,0xaf
};
static const uint8_t digits[][5] PROGMEM = {
    {62,65,65,65,62},{0,66,127,64,0},{98,81,73,73,70},{34,65,73,73,54},
    {24,20,18,127,16},{39,69,69,69,57},{60,74,73,73,48},{1,113,9,5,3},
    {54,73,73,73,54},{6,73,73,41,30},{35,19,8,100,98},{0,0,0,0,0},
    {126,9,9,9,126},{127,2,12,2,127}
};

static uint8_t initialize(void) {
    uint8_t ok = start(0);
    if (ok)
        for (uint8_t i = 0; i < sizeof(config); ++i) ok &= put(pgm_read_byte(config+i));
    stop();
    return ok;
}

// Five glyphs, each scaled four times. A or M shows the active mode.
static uint8_t show(uint8_t pwm, uint8_t automatic) {
    uint8_t p = (pwm * 100U + 127U) / 255U;
    uint8_t row[] = {p==100 ? 1 : 11, p>=10 ? (p/10)%10 : 11, p%10, 10, automatic ? 12:13};
    uint8_t ok = start(0);
    if (ok) { put(0x21); put(0); put(127); put(0x22); put(0); put(3); }
    stop();
    if (!ok) return 0;
    for (uint8_t page = 0; page < 4; ++page) {
        if (!start(0x40)) { stop(); return 0; }
        for (uint8_t x = 0; x < 128; ++x) {
            uint8_t c = x / 4, b = 0;
            if (c < 30 && c%6 < 5) b = pgm_read_byte(&digits[row[c/6]][c%6]) >> (2*page);
            ok &= put(((b&1) ? 15 : 0) | ((b&2) ? 240 : 0));
        }
        stop();
    }
    return ok;
}

static uint16_t read_adc(uint8_t channel) {
    ADMUX = channel;
    uint16_t total = 0;
    for (uint8_t i = 0; i < 9; ++i) {
        ADCSRA |= _BV(ADSC);
        while (ADCSRA & _BV(ADSC)) {}
        uint16_t v = ADC;
        if (i) total += v;
    }
    return (total + 4) / 8;
}

int main(void) {
    DDRB = LED;
    ADCSRA = _BV(ADEN) | _BV(ADPS1) | _BV(ADPS0);
    TCCR0B = _BV(CS00);
    _delay_ms(150);
    uint8_t automatic = read_adc(2) > 20;
    uint8_t ready = initialize(), last = 0;
    for (;;) {
        uint8_t limit = (100UL * read_adc(2) + 511) / 1023;
        uint8_t value = brightness(read_adc(3), limit, automatic);
        if (value == 0) {
            TCCR0A = 0;
            PORTB &= ~LED;
        } else {
            OCR0B = value;
            TCCR0A = _BV(COM0B1) | _BV(WGM01) | _BV(WGM00);
        }
        if (!ready) ready = initialize();
        if (ready && (last != value || last == 0)) ready = show(value,automatic);
        last = ready ? value : 0;
        _delay_ms(80);
    }
}
