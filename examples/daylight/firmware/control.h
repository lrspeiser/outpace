#pragma once
#include <stdint.h>

// Integer PWM command for ADC3 (photocell), limit in percent, and mode.
static inline uint8_t brightness(uint16_t light, uint8_t limit, uint8_t automatic) {
    uint16_t offset = !automatic || light <= 666 ? 0 : light >= 902 ? 236 : light - 666;
    uint32_t gain = 23600UL - 94UL * offset;
    return (255UL * limit * gain + 1180000UL) / 2360000UL;
}
