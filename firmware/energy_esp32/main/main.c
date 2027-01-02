#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "driver/gpio.h"
#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_sntp.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "ina219.h"
#include "mqtt_client.h"
#include "nvs_flash.h"

#define RELAY_1_FEEDBACK_GPIO GPIO_NUM_34
#define RELAY_2_FEEDBACK_GPIO GPIO_NUM_35
#define WIFI_CONNECTED_BIT BIT0
#define MQTT_CONNECTED_BIT BIT1
#define TELEMETRY_PERIOD_MS 1000
#define PAYLOAD_CAPACITY 768

static const char *TAG = "energy_raw_v1";
static EventGroupHandle_t s_network_events;
static esp_mqtt_client_handle_t s_mqtt_client;
static bool s_mqtt_started;
static uint32_t s_sequence_number;
static uint64_t s_boot_id;
static char s_topic[128];
static char s_payload[PAYLOAD_CAPACITY];

static bool valid_topic_id(const char *value)
{
    if (value == NULL || value[0] == '\0' || strlen(value) > 32) {
        return false;
    }
    for (const char *p = value; *p != '\0'; ++p) {
        if (!((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') ||
              (*p >= '0' && *p <= '9') || *p == '-' || *p == '_')) {
            return false;
        }
    }
    return true;
}

static bool valid_mqtt_uri(const char *uri)
{
    return uri != NULL &&
           (strncmp(uri, "mqtt://", 7) == 0 ||
            strncmp(uri, "mqtts://", 8) == 0);
}

static esp_err_t configure_feedback_inputs(void)
{
    gpio_config_t config = {
        .pin_bit_mask = (1ULL << RELAY_1_FEEDBACK_GPIO) |
                        (1ULL << RELAY_2_FEEDBACK_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    return gpio_config(&config);
}

static bool read_feedback_state(gpio_num_t pin)
{
    bool active = gpio_get_level(pin) != 0;
#if CONFIG_URJASETU_RELAY_STATE_ACTIVE_LOW
    active = !active;
#endif
    return active;
}

static bool format_capture_timestamp(char *buffer, size_t capacity)
{
    struct timeval now = {0};
    if (gettimeofday(&now, NULL) != 0 || now.tv_sec < 1577836800) {
        return false;
    }
    struct tm utc = {0};
    if (gmtime_r(&now.tv_sec, &utc) == NULL) {
        return false;
    }
    int written = snprintf(
        buffer, capacity, "%04d-%02d-%02dT%02d:%02d:%02d.%06ldZ",
        utc.tm_year + 1900, utc.tm_mon + 1, utc.tm_mday,
        utc.tm_hour, utc.tm_min, utc.tm_sec, (long)now.tv_usec);
    return written > 0 && (size_t)written < capacity;
}

static bool wait_for_clock_sync(void)
{
    sntp_setoperatingmode(SNTP_OPMODE_POLL);
    sntp_setservername(0, CONFIG_URJASETU_NTP_SERVER);
    sntp_init();
    while (true) {
        time_t now = time(NULL);
        if (now >= 1577836800) {
            return true;
        }
        ESP_LOGW(TAG, "Waiting for timezone-aware UTC clock synchronization");
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

static void mqtt_event_handler(void *handler_args,
                               esp_event_base_t base,
                               int32_t event_id,
                               void *event_data)
{
    (void)handler_args;
    (void)base;
    (void)event_data;
    if (event_id == MQTT_EVENT_CONNECTED) {
        ESP_LOGI(TAG, "Connected; publishing Energy raw-v1 to %s", s_topic);
        xEventGroupSetBits(s_network_events, MQTT_CONNECTED_BIT);
    } else if (event_id == MQTT_EVENT_DISCONNECTED) {
        ESP_LOGW(TAG, "MQTT disconnected; telemetry is not buffered offline");
        xEventGroupClearBits(s_network_events, MQTT_CONNECTED_BIT);
    }
}

static void network_event_handler(void *handler_args,
                                  esp_event_base_t base,
                                  int32_t event_id,
                                  void *event_data)
{
    (void)handler_args;
    if (base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        ESP_ERROR_CHECK(esp_wifi_connect());
    } else if (base == WIFI_EVENT &&
               event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_network_events, WIFI_CONNECTED_BIT);
        ESP_LOGW(TAG, "Wi-Fi disconnected; reconnecting");
        esp_err_t err = esp_wifi_connect();
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "Wi-Fi reconnect failed: %s", esp_err_to_name(err));
        }
    } else if (base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_network_events, WIFI_CONNECTED_BIT);
        if (!s_mqtt_started) {
            esp_err_t err = esp_mqtt_client_start(s_mqtt_client);
            if (err != ESP_OK) {
                ESP_LOGE(TAG, "MQTT start failed: %s", esp_err_to_name(err));
            } else {
                s_mqtt_started = true;
            }
        }
    }
}

static esp_err_t initialize_network(void)
{
    if (CONFIG_URJASETU_WIFI_SSID[0] == '\0' ||
        !valid_mqtt_uri(CONFIG_URJASETU_MQTT_URI) ||
        CONFIG_URJASETU_NTP_SERVER[0] == '\0' ||
        !valid_topic_id(CONFIG_URJASETU_NODE_ID) ||
        !valid_topic_id(CONFIG_URJASETU_DEVICE_ID)) {
        ESP_LOGE(TAG, "Configure Wi-Fi, MQTT URI, NTP server, and valid IDs");
        return ESP_ERR_INVALID_ARG;
    }
    int topic_length = snprintf(
        s_topic, sizeof(s_topic),
        "urjasetu/energy/%s/%s/raw/v1",
        CONFIG_URJASETU_NODE_ID, CONFIG_URJASETU_DEVICE_ID);
    if (topic_length < 0 || (size_t)topic_length >= sizeof(s_topic)) {
        return ESP_ERR_INVALID_SIZE;
    }

    s_network_events = xEventGroupCreate();
    if (s_network_events == NULL) {
        return ESP_ERR_NO_MEM;
    }
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if (esp_netif_create_default_wifi_sta() == NULL) {
        return ESP_FAIL;
    }

    wifi_init_config_t wifi_init = WIFI_INIT_CONFIG_DEFAULT();
    esp_err_t err = esp_wifi_init(&wifi_init);
    if (err != ESP_OK) {
        return err;
    }
    err = esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                     network_event_handler, NULL);
    if (err == ESP_OK) {
        err = esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                         network_event_handler, NULL);
    }
    if (err != ESP_OK) {
        return err;
    }

    wifi_config_t wifi_config = {0};
    size_t ssid_length = strlen(CONFIG_URJASETU_WIFI_SSID);
    size_t password_length = strlen(CONFIG_URJASETU_WIFI_PASSWORD);
    if (ssid_length > sizeof(wifi_config.sta.ssid) ||
        password_length >= sizeof(wifi_config.sta.password)) {
        return ESP_ERR_INVALID_SIZE;
    }
    memcpy(wifi_config.sta.ssid, CONFIG_URJASETU_WIFI_SSID, ssid_length);
    memcpy(wifi_config.sta.password, CONFIG_URJASETU_WIFI_PASSWORD,
           password_length);
    wifi_config.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    wifi_config.sta.pmf_cfg.capable = true;
    wifi_config.sta.pmf_cfg.required = false;

    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err == ESP_OK) {
        err = esp_wifi_set_config(WIFI_IF_STA, &wifi_config);
    }
    if (err != ESP_OK) {
        return err;
    }

    esp_mqtt_client_config_t mqtt_config = {
        .broker.address.uri = CONFIG_URJASETU_MQTT_URI,
        .credentials.username = CONFIG_URJASETU_MQTT_USERNAME,
        .credentials.authentication.password = CONFIG_URJASETU_MQTT_PASSWORD,
        .credentials.client_id = CONFIG_URJASETU_DEVICE_ID,
        .session.protocol_ver = MQTT_PROTOCOL_V_3_1_1,
        .session.keepalive = 60,
        .network.timeout_ms = 5000,
        .buffer.size = 1024,
    };
    mqtt_config.broker.verification.crt_bundle_attach = esp_crt_bundle_attach;
    s_mqtt_client = esp_mqtt_client_init(&mqtt_config);
    if (s_mqtt_client == NULL) {
        return ESP_FAIL;
    }
    err = esp_mqtt_client_register_event(s_mqtt_client, MQTT_EVENT_ANY,
                                         mqtt_event_handler, NULL);
    if (err == ESP_OK) {
        err = esp_wifi_start();
    }
    return err;
}

static bool serialize_observation(const ina219_measurement_t *measurement,
                                  bool measurement_valid,
                                  char *timestamp,
                                  size_t timestamp_capacity,
                                  uint32_t sequence)
{
    if (!format_capture_timestamp(timestamp, timestamp_capacity)) {
        return false;
    }
    int length;
    if (measurement_valid) {
        length = snprintf(
            s_payload, sizeof(s_payload),
            "{\"schema_version\":\"energy.raw.v1\","
            "\"node_id\":\"%s\",\"device_id\":\"%s\","
            "\"boot_id\":\"%016" PRIx64 "\","
            "\"sequence_number\":%" PRIu32 ","
            "\"capture_timestamp\":\"%s\","
            "\"bus_voltage_v\":%.6f,\"shunt_voltage_mv\":%.6f,"
            "\"current_a\":%.6f,\"power_w\":%.6f,"
            "\"relay_1_state\":%s,\"relay_2_state\":%s,"
            "\"measurement_valid\":true,\"is_simulated\":false}",
            CONFIG_URJASETU_NODE_ID, CONFIG_URJASETU_DEVICE_ID,
            s_boot_id, sequence, timestamp,
            measurement->bus_voltage_v, measurement->shunt_voltage_mv,
            measurement->current_a, measurement->power_w,
            read_feedback_state(RELAY_1_FEEDBACK_GPIO) ? "true" : "false",
            read_feedback_state(RELAY_2_FEEDBACK_GPIO) ? "true" : "false");
    } else {
        length = snprintf(
            s_payload, sizeof(s_payload),
            "{\"schema_version\":\"energy.raw.v1\","
            "\"node_id\":\"%s\",\"device_id\":\"%s\","
            "\"boot_id\":\"%016" PRIx64 "\","
            "\"sequence_number\":%" PRIu32 ","
            "\"capture_timestamp\":\"%s\","
            "\"bus_voltage_v\":null,\"shunt_voltage_mv\":null,"
            "\"current_a\":null,\"power_w\":null,"
            "\"relay_1_state\":%s,\"relay_2_state\":%s,"
            "\"measurement_valid\":false,\"is_simulated\":false}",
            CONFIG_URJASETU_NODE_ID, CONFIG_URJASETU_DEVICE_ID,
            s_boot_id, sequence, timestamp,
            read_feedback_state(RELAY_1_FEEDBACK_GPIO) ? "true" : "false",
            read_feedback_state(RELAY_2_FEEDBACK_GPIO) ? "true" : "false");
    }
    return length > 0 && (size_t)length < sizeof(s_payload);
}

static void telemetry_task(void *arg)
{
    (void)arg;
    wait_for_clock_sync();
    while (true) {
        uint32_t sequence = s_sequence_number++;
        ina219_measurement_t measurement = {0};
        esp_err_t read_result = ina219_read_measurement(&measurement);
        bool measurement_valid = read_result == ESP_OK;
        if (!measurement_valid) {
            ESP_LOGW(TAG, "INA219 reading invalid: %s",
                     esp_err_to_name(read_result));
        }

        char timestamp[40] = {0};
        if (!serialize_observation(&measurement, measurement_valid,
                                   timestamp, sizeof(timestamp), sequence)) {
            ESP_LOGE(TAG, "Could not serialize raw-v1 observation");
        } else if ((xEventGroupGetBits(s_network_events) &
                    MQTT_CONNECTED_BIT) != 0) {
            int message_id = esp_mqtt_client_publish(
                s_mqtt_client, s_topic, s_payload, 0, 1, 0);
            if (message_id < 0) {
                ESP_LOGE(TAG, "MQTT publish failed for sequence %" PRIu32,
                         sequence);
            }
        } else {
            ESP_LOGW(TAG, "MQTT unavailable; dropping sequence %" PRIu32,
                     sequence);
        }
        vTaskDelay(pdMS_TO_TICKS(TELEMETRY_PERIOD_MS));
    }
}

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES ||
        err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    ESP_ERROR_CHECK(configure_feedback_inputs());
    err = ina219_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "INA219 unavailable at startup; measurements will be null: %s",
                 esp_err_to_name(err));
    }

    s_boot_id = ((uint64_t)esp_random() << 32) | esp_random();
    ESP_ERROR_CHECK(initialize_network());
    ESP_LOGI(TAG, "Boot ID %016" PRIx64, s_boot_id);
    xTaskCreate(telemetry_task, "energy_telemetry", 4096, NULL, 5, NULL);
}
