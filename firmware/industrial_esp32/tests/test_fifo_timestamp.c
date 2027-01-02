#include <assert.h>
#include <stdint.h>

#include "../main/fifo_timestamp.h"

int main(void)
{
    assert(industrial_fifo_sample_time_estimate_us(10000, 1, 0, 1000) ==
           9500);
    assert(industrial_fifo_sample_time_estimate_us(10000, 5, 0, 1000) ==
           5500);
    assert(industrial_fifo_sample_time_estimate_us(10000, 5, 2, 1000) ==
           7500);
    assert(industrial_fifo_sample_time_estimate_us(10000, 5, 4, 1000) ==
           9500);
    return 0;
}
