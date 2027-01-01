#include "ds18b20_sensor.h"
#include "mpu6050_fifo.h"
#include "raw_mqtt.h"
#include "rpm_capture.h"
#include "sample_buffer.h"

#include <stdlib.h>

#include "esp_err.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"

static const char *TAG = "urjasetu_industrial";
static sample_buffer_pool_t s_sample_pool;

void app_main(void)
{
    ESP_LOGI(TAG, "Starting UrjaSetu Industrial raw acquisition firmware");
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(sample_buffer_pool_init(&s_sample_pool));
    ESP_ERROR_CHECK(ds18b20_sensor_init());
    ESP_ERROR_CHECK(rpm_capture_init());
    ESP_ERROR_CHECK(raw_mqtt_init(&s_sample_pool));

    BaseType_t task_err = xTaskCreatePinnedToCore(
        mpu6050_fifo_task, "mpu_fifo", 6144, &s_sample_pool, 20, NULL, 1);
    if (task_err != pdPASS) {
        ESP_LOGE(TAG, "Could not create MPU6050 acquisition task");
        abort();
    }
    task_err = xTaskCreate(ds18b20_sensor_task, "ds18b20", 4096, NULL, 4, NULL);
    if (task_err != pdPASS) {
        ESP_LOGE(TAG, "Could not create DS18B20 task");
        abort();
    }
    task_err = xTaskCreate(raw_mqtt_task, "raw_mqtt", 8192, &s_sample_pool, 5,
                           NULL);
    if (task_err != pdPASS) {
        ESP_LOGE(TAG, "Could not create MQTT publisher task");
        abort();
    }
}
