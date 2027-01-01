#include "ds18b20_sensor.h"

#include "app_config.h"

#include <math.h>

#include "ds18b20.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "freertos/task.h"
#include "onewire_bus.h"

static const char *TAG = "ds18b20";
static onewire_bus_handle_t s_bus;
static ds18b20_device_handle_t s_device;
static bool s_available;
static bool s_last_valid;
static float s_last_temperature_c;
static int64_t s_last_success_us;
static portMUX_TYPE s_snapshot_lock = portMUX_INITIALIZER_UNLOCKED;

esp_err_t ds18b20_sensor_init(void)
{
    onewire_bus_config_t bus_config = {
        .bus_gpio_num = DS18B20_DATA_GPIO,
        .flags.en_pull_up = false,
    };
    onewire_bus_rmt_config_t rmt_config = {
        .max_rx_bytes = 10,
    };
    esp_err_t err = onewire_new_bus_rmt(&bus_config, &rmt_config, &s_bus);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "1-Wire bus initialization failed: %s",
                 esp_err_to_name(err));
        return err;
    }

    onewire_device_iter_handle_t iterator = NULL;
    err = onewire_new_device_iter(s_bus, &iterator);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "1-Wire enumeration initialization failed: %s",
                 esp_err_to_name(err));
        return err;
    }

    onewire_device_t candidate;
    while ((err = onewire_device_iter_get_next(iterator, &candidate)) == ESP_OK) {
        ds18b20_config_t device_config = {0};
        err = ds18b20_new_device_from_enumeration(
            &candidate, &device_config, &s_device);
        if (err == ESP_OK) {
            onewire_device_address_t address;
            ESP_ERROR_CHECK(ds18b20_get_device_address(s_device, &address));
            ESP_LOGI(TAG, "DS18B20 found (address 0x%016llX)",
                     (unsigned long long)address);
            s_available = true;
            break;
        }
        ESP_LOGW(TAG, "Ignoring non-DS18B20 device at 0x%016llX",
                 (unsigned long long)candidate.address);
    }

    esp_err_t iter_err = onewire_del_device_iter(iterator);
    if (iter_err != ESP_OK) {
        ESP_LOGE(TAG, "Failed to release 1-Wire iterator: %s",
                 esp_err_to_name(iter_err));
        return iter_err;
    }
    if (err != ESP_ERR_NOT_FOUND && err != ESP_OK) {
        ESP_LOGE(TAG, "1-Wire enumeration failed: %s", esp_err_to_name(err));
        return err;
    }
    if (!s_available) {
        ESP_LOGE(TAG, "No DS18B20 found; temperature will be invalid");
    }
    return ESP_OK;
}

void ds18b20_sensor_task(void *arg)
{
    (void)arg;
    if (!s_available) {
        vTaskDelete(NULL);
        return;
    }

    while (true) {
        esp_err_t err = ds18b20_trigger_temperature_conversion_for_all(s_bus);
        if (err != ESP_OK) {
            portENTER_CRITICAL(&s_snapshot_lock);
            s_last_valid = false;
            portEXIT_CRITICAL(&s_snapshot_lock);
            ESP_LOGE(TAG, "Temperature conversion trigger failed: %s",
                     esp_err_to_name(err));
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        vTaskDelay(pdMS_TO_TICKS(780));
        float temperature_c = NAN;
        err = ds18b20_get_temperature(s_device, &temperature_c);
        if (err != ESP_OK || !isfinite(temperature_c)) {
            portENTER_CRITICAL(&s_snapshot_lock);
            s_last_valid = false;
            portEXIT_CRITICAL(&s_snapshot_lock);
            ESP_LOGE(TAG, "Temperature read failed: %s",
                     err == ESP_OK ? "non-finite sensor value"
                                   : esp_err_to_name(err));
        } else {
            portENTER_CRITICAL(&s_snapshot_lock);
            s_last_temperature_c = temperature_c;
            s_last_success_us = esp_timer_get_time();
            s_last_valid = true;
            portEXIT_CRITICAL(&s_snapshot_lock);
        }
        vTaskDelay(pdMS_TO_TICKS(220));
    }
}

void ds18b20_sensor_get_snapshot(ds18b20_snapshot_t *snapshot)
{
    if (snapshot == NULL) {
        return;
    }

    int64_t now_us = esp_timer_get_time();
    portENTER_CRITICAL(&s_snapshot_lock);
    int64_t age_us = s_last_success_us > 0 ? now_us - s_last_success_us : 0;
    snapshot->valid = s_last_valid && age_us <= 2500000;
    snapshot->temperature_c = s_last_temperature_c;
    snapshot->age_ms = s_last_success_us > 0
                           ? (uint32_t)(age_us / 1000)
                           : UINT32_MAX;
    portEXIT_CRITICAL(&s_snapshot_lock);
}
