#include "app_config.h"
#include "ds18b20_sensor.h"
#include "mpu6050_fifo.h"
#include "rpm_capture.h"
#include "sample_buffer.h"
#include "fifo_timestamp.h"

#include <inttypes.h>
#include <stdbool.h>
#include <string.h>

#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mpu6050.h"

static const char *TAG = "mpu6050_fifo";
static mpu6050_dev_t s_mpu;
static TaskHandle_t s_acquisition_task;
static uint32_t s_fifo_overflow_total;
static uint32_t s_fifo_read_failures_total;
static bool s_calibration_valid;
static float s_accel_bias_g[3];

typedef struct {
    sample_buffer_pool_t *pool;
    industrial_sample_block_t *active_block;
    uint64_t next_sequence;
    uint32_t dropped_in_current_block;
    bool dropping_current_block;
} acquisition_state_t;

static void recover_fifo(acquisition_state_t *state,
                         bool overflow,
                         bool unknown_samples_lost)
{
    bool sequence_accounted = false;
    if (overflow) {
        ++s_fifo_overflow_total;
        ESP_LOGE(TAG, "MPU6050 FIFO overflow (event %" PRIu32 ")",
                 s_fifo_overflow_total);
    }

    if (state->active_block != NULL) {
        sample_buffer_record_drops(state->active_block->sample_count, 1);
        (void)sample_buffer_release(state->pool, state->active_block);
        state->active_block = NULL;
        ++state->next_sequence;
        sequence_accounted = true;
    } else if (state->dropping_current_block &&
               state->dropped_in_current_block > 0) {
        sample_buffer_record_drops(0, 1);
        ++state->next_sequence;
        sequence_accounted = true;
    }
    if (unknown_samples_lost && !sequence_accounted) {
        sample_buffer_record_drops(0, 1);
        ++state->next_sequence;
    }
    state->dropping_current_block = false;
    state->dropped_in_current_block = 0;

    esp_err_t err = mpu6050_set_fifo_enabled(&s_mpu, false);
    if (err == ESP_OK) {
        err = mpu6050_reset_fifo(&s_mpu);
    }
    if (err == ESP_OK) {
        err = mpu6050_set_fifo_enabled(&s_mpu, true);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "FIFO recovery failed: %s", esp_err_to_name(err));
    }
}

static void snapshot_block_metadata(industrial_sample_block_t *block)
{
    ds18b20_snapshot_t temperature = {0};
    rpm_snapshot_t rpm = {0};
    sample_buffer_stats_t stats = {0};

    ds18b20_sensor_get_snapshot(&temperature);
    rpm_capture_get_snapshot(&rpm);
    sample_buffer_get_stats(&stats);

    block->temperature_valid = temperature.valid;
    block->temperature_c = temperature.temperature_c;
    block->temperature_age_ms = temperature.age_ms;
    block->rpm_valid = rpm.valid;
    block->rpm = rpm.rpm;
    block->rpm_age_ms = rpm.age_ms;
    block->accepted_tach_pulses = rpm.accepted_pulses;
    block->fifo_overflow_total = s_fifo_overflow_total;
    block->fifo_read_failures_total = s_fifo_read_failures_total;
    block->dropped_samples_total = stats.dropped_samples;
    block->dropped_blocks_total = stats.dropped_blocks;
    block->accel_calibration_valid = s_calibration_valid;
    memcpy(block->accel_bias_g, s_accel_bias_g, sizeof(s_accel_bias_g));
}

static void complete_active_block(acquisition_state_t *state)
{
    industrial_sample_block_t *block = state->active_block;
    if (block == NULL) {
        return;
    }

    block->sample_count = INDUSTRIAL_BLOCK_SAMPLES;
    snapshot_block_metadata(block);
    esp_err_t err = sample_buffer_submit(state->pool, block);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Could not queue block %" PRIu64 ": %s",
                 block->sequence, esp_err_to_name(err));
        sample_buffer_record_drops(block->sample_count, 1);
        (void)sample_buffer_release(state->pool, block);
    }
    ++state->next_sequence;
    state->active_block = NULL;
}

static void process_sample(acquisition_state_t *state,
                           int16_t x,
                           int16_t y,
                           int16_t z,
                           int64_t sample_mono_us_est)
{
    if (state->dropping_current_block) {
        ++state->dropped_in_current_block;
        sample_buffer_record_drops(1, 0);
        if (state->dropped_in_current_block >= INDUSTRIAL_BLOCK_SAMPLES) {
            sample_buffer_record_drops(0, 1);
            ++state->next_sequence;
            state->dropped_in_current_block = 0;
            state->dropping_current_block = false;
        }
        return;
    }

    if (state->active_block == NULL) {
        if (!sample_buffer_acquire_free(state->pool, &state->active_block)) {
            state->dropping_current_block = true;
            state->dropped_in_current_block = 1;
            sample_buffer_record_drops(1, 0);
            ESP_LOGW(TAG, "No free block; counting samples as dropped");
            return;
        }
        state->active_block->sequence = state->next_sequence;
        state->active_block->sample_count = 0;
        state->active_block->capture_start_mono_us_est = sample_mono_us_est;
    }

    uint32_t index = state->active_block->sample_count;
    state->active_block->xyz[index][0] = x;
    state->active_block->xyz[index][1] = y;
    state->active_block->xyz[index][2] = z;
    ++state->active_block->sample_count;

    if (state->active_block->sample_count == INDUSTRIAL_BLOCK_SAMPLES) {
        complete_active_block(state);
    }
}

static void drain_fifo(acquisition_state_t *state)
{
    uint8_t interrupt_status = 0;
    esp_err_t err = mpu6050_get_int_status(&s_mpu, &interrupt_status);
    if (err != ESP_OK) {
        ++s_fifo_read_failures_total;
        ESP_LOGE(TAG, "MPU6050 interrupt status read failed: %s",
                 esp_err_to_name(err));
        recover_fifo(state, false, true);
        return;
    }
    if ((interrupt_status & MPU6050_INT_FIFO_OFLOW) != 0) {
        recover_fifo(state, true, true);
        return;
    }

    uint16_t fifo_count = 0;
    err = mpu6050_get_fifo_count(&s_mpu, &fifo_count);
    if (err != ESP_OK) {
        ++s_fifo_read_failures_total;
        ESP_LOGE(TAG, "MPU6050 FIFO count read failed: %s",
                 esp_err_to_name(err));
        recover_fifo(state, false, true);
        return;
    }
    if (fifo_count >= INDUSTRIAL_FIFO_BYTES) {
        recover_fifo(state, true, true);
        return;
    }

    const size_t fifo_sample_count = fifo_count / 6;
    const int64_t fifo_snapshot_mono_us = esp_timer_get_time();
    size_t fifo_sample_index = 0;

    if (fifo_count % 6 != 0) {
        ESP_LOGW(TAG, "FIFO count is not XYZ-frame aligned (%u bytes); "
                      "leaving incomplete bytes for the next drain",
                 fifo_count);
    }

    size_t remaining = fifo_count - (fifo_count % 6);
    uint8_t bytes[INDUSTRIAL_FIFO_CHUNK_BYTES];
    while (remaining >= 6) {
        size_t chunk_size = remaining < sizeof(bytes) ? remaining : sizeof(bytes);
        chunk_size -= chunk_size % 6;
        err = mpu6050_get_fifo_bytes(&s_mpu, bytes, chunk_size);
        if (err != ESP_OK) {
            ++s_fifo_read_failures_total;
            ESP_LOGE(TAG, "MPU6050 FIFO read failed: %s", esp_err_to_name(err));
            recover_fifo(state, false, true);
            return;
        }

        uint8_t post_read_status = 0;
        err = mpu6050_get_int_status(&s_mpu, &post_read_status);
        if (err != ESP_OK) {
            ++s_fifo_read_failures_total;
            sample_buffer_record_drops(chunk_size / 6, 0);
            ESP_LOGE(TAG, "MPU6050 post-drain status read failed: %s",
                     esp_err_to_name(err));
            recover_fifo(state, false, true);
            return;
        }
        if ((post_read_status & MPU6050_INT_FIFO_OFLOW) != 0) {
            sample_buffer_record_drops(chunk_size / 6, 0);
            recover_fifo(state, true, true);
            return;
        }

        for (size_t i = 0; i < chunk_size; i += 6) {
            int16_t x = (int16_t)(((uint16_t)bytes[i] << 8) | bytes[i + 1]);
            int16_t y = (int16_t)(((uint16_t)bytes[i + 2] << 8) | bytes[i + 3]);
            int16_t z = (int16_t)(((uint16_t)bytes[i + 4] << 8) | bytes[i + 5]);
            int64_t sample_mono_us_est =
                industrial_fifo_sample_time_estimate_us(
                    fifo_snapshot_mono_us, fifo_sample_count,
                    fifo_sample_index, INDUSTRIAL_SAMPLE_PERIOD_US);
            process_sample(state, x, y, z, sample_mono_us_est);
            ++fifo_sample_index;
        }
        remaining -= chunk_size;
    }
}

static void fifo_overflow_gpio_isr(void *arg)
{
    (void)arg;
    BaseType_t task_woken = pdFALSE;
    if (s_acquisition_task != NULL) {
        vTaskNotifyGiveFromISR(s_acquisition_task, &task_woken);
    }
    if (task_woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

static void fifo_timer_callback(void *arg)
{
    (void)arg;
    if (s_acquisition_task != NULL) {
        xTaskNotifyGive(s_acquisition_task);
    }
}

static esp_err_t configure_mpu6050(void)
{
    esp_err_t err = i2cdev_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2C device layer initialization failed: %s",
                 esp_err_to_name(err));
        return err;
    }

    err = mpu6050_init_desc(&s_mpu, MPU6050_I2C_ADDRESS_LOW,
                            MPU6050_I2C_PORT, MPU6050_SDA_GPIO,
                            MPU6050_SCL_GPIO);
    if (err == ESP_OK) {
        err = mpu6050_init(&s_mpu);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "MPU6050 initialization failed: %s",
                 esp_err_to_name(err));
        return err;
    }

#if CONFIG_URJASETU_MPU_CALIBRATE_ON_BOOT
    ESP_LOGW(TAG, "Boot calibration enabled; motor must be stopped");
    float gyro_bias_dps[3];
    err = mpu6050_calibrate(&s_mpu, s_accel_bias_g, gyro_bias_dps);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "MPU6050 calibration failed: %s",
                 esp_err_to_name(err));
        return err;
    }
    s_calibration_valid = true;
#else
    ESP_LOGW(TAG, "MPU6050 calibration not applied; raw counts are uncalibrated");
#endif

    err = mpu6050_set_full_scale_accel_range(&s_mpu, MPU6050_ACCEL_RANGE_4);
    if (err == ESP_OK) {
        err = mpu6050_set_dlpf_mode(&s_mpu, MPU6050_DLPF_1);
    }
    if (err == ESP_OK) {
        err = mpu6050_set_rate(&s_mpu, 0);
    }
    if (err == ESP_OK) {
        err = mpu6050_set_fifo_enabled(&s_mpu, false);
    }
    if (err == ESP_OK) {
        err = mpu6050_reset_fifo(&s_mpu);
    }
    if (err == ESP_OK) {
        err = mpu6050_set_accel_fifo_enabled(&s_mpu, true);
    }
    if (err == ESP_OK) {
        err = mpu6050_set_int_enabled(&s_mpu, MPU6050_INT_FIFO_OFLOW);
    }
    if (err == ESP_OK) {
        err = mpu6050_set_fifo_enabled(&s_mpu, true);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "MPU6050 configuration failed: %s", esp_err_to_name(err));
        return err;
    }
    ESP_LOGI(TAG, "MPU6050 configured: +/-4 g, DLPF_CFG=1, ODR=1 kHz, XYZ FIFO");
    return ESP_OK;
}

void mpu6050_fifo_task(void *arg)
{
    sample_buffer_pool_t *pool = (sample_buffer_pool_t *)arg;
    if (pool == NULL) {
        ESP_LOGE(TAG, "Sample buffer pool is required");
        vTaskDelete(NULL);
        return;
    }
    s_acquisition_task = xTaskGetCurrentTaskHandle();

    esp_err_t err = configure_mpu6050();
    if (err != ESP_OK) {
        vTaskDelete(NULL);
        return;
    }

    gpio_config_t int_config = {
        .pin_bit_mask = 1ULL << MPU6050_INT_GPIO,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_POSEDGE,
    };
    err = gpio_config(&int_config);
    if (err == ESP_OK) {
        err = gpio_install_isr_service(0);
        if (err == ESP_ERR_INVALID_STATE) {
            err = ESP_OK;
        }
    }
    if (err == ESP_OK) {
        err = gpio_isr_handler_add(MPU6050_INT_GPIO,
                                   fifo_overflow_gpio_isr, NULL);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "MPU6050 INT GPIO setup failed: %s",
                 esp_err_to_name(err));
        vTaskDelete(NULL);
        return;
    }

    esp_timer_handle_t drain_timer = NULL;
    const esp_timer_create_args_t timer_args = {
        .callback = fifo_timer_callback,
        .name = "mpu_fifo_drain",
    };
    err = esp_timer_create(&timer_args, &drain_timer);
    if (err == ESP_OK) {
        err = esp_timer_start_periodic(drain_timer,
                                       INDUSTRIAL_FIFO_DRAIN_INTERVAL_US);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "FIFO drain timer setup failed: %s", esp_err_to_name(err));
        vTaskDelete(NULL);
        return;
    }

    acquisition_state_t state = {
        .pool = pool,
    };
    while (true) {
        (void)ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(100));
        drain_fifo(&state);
    }
}
