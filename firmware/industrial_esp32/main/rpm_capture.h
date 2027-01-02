#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

typedef struct {
    bool valid;
    float rpm;
    uint32_t age_ms;
    uint64_t accepted_pulses;
} rpm_snapshot_t;

esp_err_t rpm_capture_init(void);
void rpm_capture_get_snapshot(rpm_snapshot_t *snapshot);
