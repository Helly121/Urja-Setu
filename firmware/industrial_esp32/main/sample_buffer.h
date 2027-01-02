#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"

#include "app_config.h"

typedef struct {
    int16_t xyz[INDUSTRIAL_BLOCK_SAMPLES][3];
    uint64_t sequence;
    int64_t capture_start_mono_us_est;
    uint32_t sample_count;
    bool temperature_valid;
    float temperature_c;
    uint32_t temperature_age_ms;
    bool rpm_valid;
    float rpm;
    uint32_t rpm_age_ms;
    uint64_t accepted_tach_pulses;
    uint32_t fifo_overflow_total;
    uint32_t fifo_read_failures_total;
    uint64_t dropped_samples_total;
    uint64_t dropped_blocks_total;
    bool accel_calibration_valid;
    float accel_bias_g[3];
} industrial_sample_block_t;

typedef struct {
    QueueHandle_t free_blocks;
    QueueHandle_t ready_blocks;
} sample_buffer_pool_t;

typedef struct {
    uint64_t dropped_samples;
    uint64_t dropped_blocks;
} sample_buffer_stats_t;

esp_err_t sample_buffer_pool_init(sample_buffer_pool_t *pool);
bool sample_buffer_acquire_free(sample_buffer_pool_t *pool,
                                industrial_sample_block_t **block);
esp_err_t sample_buffer_submit(sample_buffer_pool_t *pool,
                               industrial_sample_block_t *block);
bool sample_buffer_receive_ready(sample_buffer_pool_t *pool,
                                 industrial_sample_block_t **block,
                                 TickType_t wait_ticks);
esp_err_t sample_buffer_release(sample_buffer_pool_t *pool,
                                industrial_sample_block_t *block);
void sample_buffer_record_drops(uint64_t samples, uint64_t blocks);
void sample_buffer_get_stats(sample_buffer_stats_t *stats);
