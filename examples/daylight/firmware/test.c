#include <assert.h>
#include "control.h"

int main(void) {
    for (int limit=0; limit<=100; ++limit) {
        int prev=255;
        for (int adc=0; adc<=1023; ++adc) {
            int pwm = brightness(adc,limit,1);
            int offset = adc<=666 ? 0 : adc>=902 ? 236 : adc-666;
            assert(pwm == (int)((255LL*limit*(23600-94*offset)+1180000)/2360000));
            assert(pwm<=prev);
            assert(brightness(adc,limit,0)==(255*limit+50)/100);
            prev=pwm;
        }
    }
    assert(brightness(541,90,1)==230);
    assert(brightness(769,90,1)==135);
    assert(brightness(920,90,1)==14);
}
