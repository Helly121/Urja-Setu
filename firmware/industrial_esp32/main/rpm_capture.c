#include "rpm_capture.h"

#include "app_config.h"

#include "driver/gpio.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"

static const char *TAG = "rpm";
static portMUX_TYPE s_rpm_lock = portMUX_INITIALIZER_UNLOCKED;
static int64_t s_last_edge_us;
static uint64_t s_period_us;
static uint64_t s_accepted_pulses;

static void IRAM_ATTR tach_edge_isr(void *arg)
{
    (void)arg;
    int64_t now_us = esp_timer_get_time();
    portENTER_CRITICAL_ISR(&s_rpm_lock);
    int64_t interval_us = s_last_edge_us > 0 ? now_us - s_last_edge_us : 0;
    if (s_last_edge_us == 0 ||
        interval_us >= CONFIG_URJASETU_RPM_MIN_EDGE_INTERVAL_US) {
        if (s_last_edge_us > 0) {
            s_period_us = (uint64_t)interval_us;
        }
        s_last_edge_us = now_us;
        ++s_accepted_pulses;
    }
    portEXIT_CRITICAL_ISR(&s_rpm_lock);
}

esp_err_t rpm_capture_init(void)
{
    gpio_config_t gpio_config = {
        .pin_bit_mask = 1ULL << TCRT5000_OUTPUT_GPIO,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_NEGEDGE,
    };
    esp_err_t err = gpio_config(&gpio_config);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "TCRT GPIO configuration failed: %s",
                 esp_err_to_name(err));
        return err;
    }

    err = gpio_install_isr_service(0);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "GPIO ISR service installation failed: %s",
                 esp_err_to_name(err));
        return err;
    }
    err = gpio_isr_handler_add(TCRT5000_OUTPUT_GPIO, tach_edge_isr, NULL);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "TCRT edge handler registration failed: %s",
                 esp_err_to_name(err));
        return err;
    }

    ESP_LOGI(TAG, "TCRT pulse capture active on GPIO%d",
             TCRT5000_OUTPUT_GPIO);
    return ESP_OK;
}

void rpm_capture_get_snapshot(rpm_snapshot_t *snapshot)
{
    if (snapshot == NULL) {
        return;
    }
    int64_t now_us = esp_timer_get_time();
    portENTER_CRITICAL(&s_rpm_lock);
    int64_t age_us = s_last_edge_us > 0 ? now_us - s_last_edge_us : 0;
    snapshot->valid =
        s_last_edge_us > 0 && s_period_us > 0 &&
        age_us <= (int64_t)CONFIG_URJASETU_RPM_STALE_TIMEOUT_MS * 1000;
    snapshot->rpm = snapshot->valid
                        ? (float)(60000000.0 / (double)s_period_us)
                        : 0.0f;
    snapshot->age_ms = s_last_edge_us > 0
                           ? (uint32_t)(age_us / 1000)
                           : UINT32_MAX;
    snapshot->accepted_pulses = s_accepted_pulses;
    portEXIT_CRITICAL(&s_rpm_lock);
}
