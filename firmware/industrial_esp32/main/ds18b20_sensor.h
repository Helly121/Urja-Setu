#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

typedef struct {
    bool valid;
    float temperature_c;
    uint32_t age_ms;
} ds18b20_snapshot_t;

esp_err_t ds18b20_sensor_init(void);
void ds18b20_sensor_task(void *arg);
void ds18b20_sensor_get_snapshot(ds18b20_snapshot_t *snapshot);
