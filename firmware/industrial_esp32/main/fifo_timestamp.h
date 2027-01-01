#pragma once

#include <stddef.h>
#include <stdint.h>

static inline int64_t industrial_fifo_sample_time_estimate_us(
    int64_t fifo_snapshot_mono_us,
    size_t fifo_sample_count,
    size_t fifo_sample_index,
    uint32_t sample_period_us)
{
    int64_t period_us = (int64_t)sample_period_us;
    return fifo_snapshot_mono_us -
           (int64_t)fifo_sample_count * period_us +
           period_us / 2 +
           (int64_t)fifo_sample_index * period_us;
}
