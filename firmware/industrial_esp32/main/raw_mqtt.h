#pragma once

#include "esp_err.h"
#include "sample_buffer.h"

esp_err_t raw_mqtt_init(sample_buffer_pool_t *pool);
void raw_mqtt_task(void *arg);
