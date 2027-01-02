#include "ina219.h"

#include <math.h>
#include <stdbool.h>
#include <stdint.h>

#include "driver/i2c.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"

#define I2C_PORT I2C_NUM_0
#define I2C_SDA_GPIO 21
#define I2C_SCL_GPIO 22
#define INA219_ADDRESS 0x40
#define INA219_REG_CONFIG 0x00
#define INA219_REG_SHUNT_VOLTAGE 0x01
#define INA219_REG_BUS_VOLTAGE 0x02
#define INA219_REG_POWER 0x03
#define INA219_REG_CURRENT 0x04
#define INA219_REG_CALIBRATION 0x05
#define INA219_CONFIG_32V_320MV_12BIT_CONTINUOUS 0x399F
#define INA219_CALIBRATION_100UA_PER_BIT 4096
#define INA219_CURRENT_LSB_A 0.0001f
#define INA219_POWER_LSB_W 0.002f

static const char *TAG = "energy_ina219";
static bool s_configured;

static esp_err_t write_register(uint8_t reg, uint16_t value)
{
    uint8_t data[] = {reg, (uint8_t)(value >> 8), (uint8_t)value};
    return i2c_master_write_to_device(
        I2C_PORT, INA219_ADDRESS, data, sizeof(data), pdMS_TO_TICKS(100));
}

static esp_err_t read_register(uint8_t reg, uint16_t *value)
{
    uint8_t data[2] = {0};
    esp_err_t err = i2c_master_write_read_device(
        I2C_PORT, INA219_ADDRESS, &reg, 1, data, sizeof(data),
        pdMS_TO_TICKS(100));
    if (err == ESP_OK) {
        *value = ((uint16_t)data[0] << 8) | data[1];
    }
    return err;
}

esp_err_t ina219_init(void)
{
    i2c_config_t config = {
        .mode = I2C_MODE_MASTER,
        .sda_io_num = I2C_SDA_GPIO,
        .scl_io_num = I2C_SCL_GPIO,
        .sda_pullup_en = GPIO_PULLUP_ENABLE,
        .scl_pullup_en = GPIO_PULLUP_ENABLE,
        .master.clk_speed = 100000,
    };
    esp_err_t err = i2c_param_config(I2C_PORT, &config);
    if (err != ESP_OK) {
        return err;
    }
    err = i2c_driver_install(I2C_PORT, I2C_MODE_MASTER, 0, 0, 0);
    if (err != ESP_OK) {
        return err;
    }
    vTaskDelay(pdMS_TO_TICKS(2));

    err = write_register(INA219_REG_CONFIG,
                         INA219_CONFIG_32V_320MV_12BIT_CONTINUOUS);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Could not configure INA219: %s", esp_err_to_name(err));
        return err;
    }
    err = write_register(INA219_REG_CALIBRATION,
                         INA219_CALIBRATION_100UA_PER_BIT);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Could not calibrate INA219: %s", esp_err_to_name(err));
        return err;
    }
    s_configured = true;
    return ESP_OK;
}

esp_err_t ina219_read_measurement(ina219_measurement_t *measurement)
{
    if (measurement == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    if (!s_configured) {
        return ESP_ERR_INVALID_STATE;
    }

    uint16_t bus_raw = 0;
    uint16_t shunt_raw = 0;
    uint16_t current_raw = 0;
    uint16_t power_raw = 0;
    esp_err_t err = read_register(INA219_REG_BUS_VOLTAGE, &bus_raw);
    if (err == ESP_OK) {
        err = read_register(INA219_REG_SHUNT_VOLTAGE, &shunt_raw);
    }
    if (err == ESP_OK) {
        err = read_register(INA219_REG_CURRENT, &current_raw);
    }
    if (err == ESP_OK) {
        err = read_register(INA219_REG_POWER, &power_raw);
    }
    if (err != ESP_OK) {
        return err;
    }

    if ((bus_raw & 0x0002U) != 0U) {
        return ESP_ERR_INVALID_RESPONSE;
    }

    measurement->bus_voltage_v = (float)(bus_raw >> 3) * 0.004f;
    measurement->shunt_voltage_mv =
        (float)(int16_t)shunt_raw * 0.01f;
    measurement->current_a =
        (float)(int16_t)current_raw * INA219_CURRENT_LSB_A;
    measurement->power_w = (float)power_raw * INA219_POWER_LSB_W;

    const float maximum_power_w =
        measurement->bus_voltage_v * fabsf(measurement->current_a);
    const float tolerance_w =
        fmaxf(0.05f, maximum_power_w * 0.1f);
    if (!isfinite(measurement->bus_voltage_v) ||
        !isfinite(measurement->shunt_voltage_mv) ||
        !isfinite(measurement->current_a) ||
        !isfinite(measurement->power_w) ||
        measurement->bus_voltage_v < 0.0f ||
        measurement->bus_voltage_v > 6.0f ||
        fabsf(measurement->shunt_voltage_mv) > 320.0f ||
        fabsf(measurement->current_a) > 3.2f ||
        fabsf(measurement->power_w) > maximum_power_w + tolerance_w) {
        return ESP_ERR_INVALID_RESPONSE;
    }
    return ESP_OK;
}
