#pragma once

#include "esp_err.h"

typedef struct {
    float bus_voltage_v;
    float shunt_voltage_mv;
    float current_a;
    float power_w;
} ina219_measurement_t;

esp_err_t ina219_init(void);
esp_err_t ina219_read_measurement(ina219_measurement_t *measurement);
