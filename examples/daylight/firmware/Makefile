.PHONY: check
daylight.hex: daylight.c control.h
	avr-gcc $(AVRFLAGS) -mmcu=attiny85 -std=c11 -Os -Wall -Wextra -Werror daylight.c -o daylight.elf
	avr-size daylight.elf
	avr-objcopy -O ihex -R .eeprom daylight.elf daylight.hex

check: test.c control.h
	$(CC) -std=c11 -Wall -Wextra -Werror test.c -o test-control
	./test-control
