#include "raw_mqtt.h"

#include "app_config.h"

#include <ctype.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "mbedtls/base64.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include "esp_netif_ip_addr.h"
#include "lwip/ip4_addr.h"

#define MQTT_CONNECTED_BIT BIT0
#define RAW_PAYLOAD_CAPACITY 10240
#define MQTT_OUTBOX_LIMIT_BYTES (2 * RAW_PAYLOAD_CAPACITY)

static const char *TAG = "raw_mqtt";
static EventGroupHandle_t s_mqtt_events;
static esp_mqtt_client_handle_t s_mqtt_client;
static sample_buffer_pool_t *s_pool;
static bool s_mqtt_started;
static char s_topic[160];
static char s_payload[RAW_PAYLOAD_CAPACITY];
static uint64_t s_publish_failures;
static uint64_t s_boot_id;

#if CONFIG_URJASETU_MQTT_CUSTOM_CA
extern const uint8_t broker_ca_pem_start[] asm("_binary_broker_ca_pem_start");
#endif

static bool valid_topic_segment(const char *value)
{
    if (value == NULL || value[0] == '\0') {
        return false;
    }
    for (const unsigned char *p = (const unsigned char *)value; *p != '\0'; ++p) {
        if (!isalnum(*p) && *p != '-' && *p != '_') {
            return false;
        }
    }
    return true;
}

static bool local_broker_uri(const char *uri)
{
    if (uri == NULL) {
        return false;
    }
    if (strncmp(uri, "mqtt://", 7) != 0 &&
        strncmp(uri, "mqtts://", 8) != 0) {
        return false;
    }
    const char *host_start = strstr(uri, "://");
    if (host_start == NULL) {
        return false;
    }
    host_start += 3;
    const char *host_end = strpbrk(host_start, ":/?#");
    size_t host_len = host_end != NULL ? (size_t)(host_end - host_start)
                                       : strlen(host_start);
    if (host_len == 0 || host_len >= 64) {
        return false;
    }

    char host[64];
    memcpy(host, host_start, host_len);
    host[host_len] = '\0';
    ip4_addr_t address;
    if (!ip4addr_aton(host, &address)) {
        return false;
    }
    uint8_t first = ip4_addr1(&address);
    uint8_t second = ip4_addr2(&address);
    return first == 10 ||
           (first == 172 && second >= 16 && second <= 31) ||
           (first == 192 && second == 168) ||
           (first == 169 && second == 254);
}

static bool appendf(char *buffer,
                    size_t capacity,
                    size_t *offset,
                    const char *format,
                    ...)
{
    if (*offset >= capacity) {
        return false;
    }
    va_list args;
    va_start(args, format);
    int written = vsnprintf(buffer + *offset, capacity - *offset, format, args);
    va_end(args);
    if (written < 0 || (size_t)written >= capacity - *offset) {
        return false;
    }
    *offset += (size_t)written;
    return true;
}

static bool serialize_block(const industrial_sample_block_t *block,
                            char *payload,
                            size_t capacity,
                            size_t *payload_length)
{
    size_t offset = 0;
    if (!appendf(payload, capacity, &offset,
                 "{\"schema\":\"industrial.raw.v2\","
                 "\"node_id\":\"%s\",\"device_id\":\"%s\","
                 "\"block_seq\":%" PRIu64 ","
                 "\"capture_start_mono_us_est\":%" PRId64 ","
                 "\"sample_rate_hz\":%u,\"sample_period_us\":%u,"
                 "\"sample_count\":%u,\"axis_order\":\"xyz\","
                 "\"accel_range_g\":4,\"counts_per_g\":8192,"
                 "\"encoding\":\"base64-int16-le-interleaved-xyz\","
                 "\"is_simulated\":false,\"provenance\":\"hardware\","
                 "\"boot_id\":\"%016" PRIX64 "\","
                 "\"accel_calibration_valid\":%s,\"accel_bias_g\":",
                 CONFIG_URJASETU_NODE_ID, CONFIG_URJASETU_DEVICE_ID,
                 block->sequence,
                 block->capture_start_mono_us_est,
                 INDUSTRIAL_SAMPLE_RATE_HZ,
                 INDUSTRIAL_SAMPLE_PERIOD_US,
                 block->sample_count,
                 s_boot_id,
                 block->accel_calibration_valid ? "true" : "false")) {
        return false;
    }

    if (block->accel_calibration_valid) {
        if (!appendf(payload, capacity, &offset, "[%.6f,%.6f,%.6f]",
                     block->accel_bias_g[0], block->accel_bias_g[1],
                     block->accel_bias_g[2])) {
            return false;
        }
    } else if (!appendf(payload, capacity, &offset, "[null,null,null]")) {
        return false;
    }

    if (!appendf(payload, capacity, &offset, ",\"samples_b64\":\"")) {
        return false;
    }

    size_t encoded_length = 0;
    int encode_err = mbedtls_base64_encode(
        (unsigned char *)payload + offset, capacity - offset, &encoded_length,
        (const unsigned char *)block->xyz, sizeof(block->xyz));
    if (encode_err != 0) {
        ESP_LOGE(TAG, "Base64 encoding failed: -0x%04X", -encode_err);
        return false;
    }
    offset += encoded_length;

    if (!appendf(payload, capacity, &offset,
                 "\",\"temperature_valid\":%s,\"temperature_c\":",
                 block->temperature_valid ? "true" : "false")) {
        return false;
    }
    if (block->temperature_valid) {
        if (!appendf(payload, capacity, &offset, "%.4f",
                     block->temperature_c)) {
            return false;
        }
    } else if (!appendf(payload, capacity, &offset, "null")) {
        return false;
    }

    if (!appendf(payload, capacity, &offset, ",\"temperature_age_ms\":")) {
        return false;
    }
    if (!(block->temperature_valid
              ? appendf(payload, capacity, &offset, "%u",
                        block->temperature_age_ms)
              : appendf(payload, capacity, &offset, "null"))) {
        return false;
    }
    if (!appendf(payload, capacity, &offset,
                 ",\"rpm_valid\":%s,\"rpm\":",
                 block->rpm_valid ? "true" : "false")) {
        return false;
    }
    if (block->rpm_valid) {
        if (!appendf(payload, capacity, &offset, "%.2f", block->rpm)) {
            return false;
        }
    } else if (!appendf(payload, capacity, &offset, "null")) {
        return false;
    }

    if (!appendf(payload, capacity, &offset, ",\"rpm_age_ms\":")) {
        return false;
    }
    if (!(block->rpm_valid
              ? appendf(payload, capacity, &offset, "%u", block->rpm_age_ms)
              : appendf(payload, capacity, &offset, "null"))) {
        return false;
    }
    if (!appendf(payload, capacity, &offset,
                 ","
                 "\"accepted_tach_pulses\":%" PRIu64 ","
                 "\"fifo_overflow_total\":%u,"
                 "\"fifo_read_failures_total\":%u,"
                 "\"dropped_samples_total\":%" PRIu64 ","
                 "\"dropped_blocks_total\":%" PRIu64 ","
                 "\"publish_failures_total\":%" PRIu64 "}",
                 block->accepted_tach_pulses,
                 block->fifo_overflow_total,
                 block->fifo_read_failures_total,
                 block->dropped_samples_total,
                 block->dropped_blocks_total,
                 s_publish_failures)) {
        return false;
    }

    *payload_length = offset;
    return true;
}

static void mqtt_event_handler(void *handler_args,
                               esp_event_base_t base,
                               int32_t event_id,
                               void *event_data)
{
    (void)handler_args;
    (void)base;
    esp_mqtt_event_handle_t event = event_data;
    if (event_id == MQTT_EVENT_CONNECTED) {
        ESP_LOGI(TAG, "Connected to local MQTT broker");
        xEventGroupSetBits(s_mqtt_events, MQTT_CONNECTED_BIT);
    } else if (event_id == MQTT_EVENT_DISCONNECTED) {
        ESP_LOGW(TAG, "MQTT disconnected; blocks remain bounded by RAM buffers");
        xEventGroupClearBits(s_mqtt_events, MQTT_CONNECTED_BIT);
    } else if (event_id == MQTT_EVENT_ERROR && event->error_handle != NULL) {
        ESP_LOGE(TAG, "MQTT error type=%d tls_err=%d tls_stack=%d "
                      "cert_flags=%d socket_errno=%d",
                 event->error_handle->error_type,
                 event->error_handle->esp_tls_last_esp_err,
                 event->error_handle->esp_tls_stack_err,
                 event->error_handle->esp_tls_cert_verify_flags,
                 event->error_handle->esp_transport_sock_errno);
    }
}

static void network_event_handler(void *handler_args,
                                  esp_event_base_t base,
                                  int32_t event_id,
                                  void *event_data)
{
    (void)handler_args;
    if (base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        esp_err_t err = esp_wifi_connect();
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "Wi-Fi connect request failed: %s",
                     esp_err_to_name(err));
        }
        return;
    }
    if (base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        ESP_LOGW(TAG, "Wi-Fi disconnected; reconnecting");
        esp_err_t err = esp_wifi_connect();
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "Wi-Fi reconnect request failed: %s",
                     esp_err_to_name(err));
        }
        return;
    }
    if (base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP && !s_mqtt_started) {
        esp_err_t err = esp_mqtt_client_start(s_mqtt_client);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "MQTT client start failed: %s", esp_err_to_name(err));
            return;
        }
        s_mqtt_started = true;
    }
    if (base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *event = event_data;
        ESP_LOGI(TAG, "Wi-Fi connected; local IP=" IPSTR,
                 IP2STR(&event->ip_info.ip));
    }
}

esp_err_t raw_mqtt_init(sample_buffer_pool_t *pool)
{
    if (pool == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    if (CONFIG_URJASETU_WIFI_SSID[0] == '\0' ||
        CONFIG_URJASETU_WIFI_PASSWORD[0] == '\0' ||
        CONFIG_URJASETU_MQTT_USERNAME[0] == '\0' ||
        CONFIG_URJASETU_MQTT_PASSWORD[0] == '\0') {
        ESP_LOGE(TAG, "Set Wi-Fi and MQTT credentials in local menuconfig");
        return ESP_ERR_INVALID_STATE;
    }
    if (!local_broker_uri(CONFIG_URJASETU_MQTT_URI)) {
        ESP_LOGE(TAG, "MQTT URI must use mqtt:// or mqtts:// and a private "
                      "IPv4 literal; public/cloud hostnames are rejected");
        return ESP_ERR_INVALID_ARG;
    }
    if (!valid_topic_segment(CONFIG_URJASETU_NODE_ID) ||
        !valid_topic_segment(CONFIG_URJASETU_DEVICE_ID)) {
        ESP_LOGE(TAG, "Node and device IDs may contain only letters, digits, "
                      "hyphens, and underscores");
        return ESP_ERR_INVALID_ARG;
    }

    int topic_len = snprintf(s_topic, sizeof(s_topic),
                             INDUSTRIAL_RAW_TOPIC_FORMAT,
                             CONFIG_URJASETU_NODE_ID,
                             CONFIG_URJASETU_DEVICE_ID);
    if (topic_len < 0 || (size_t)topic_len >= sizeof(s_topic)) {
        ESP_LOGE(TAG, "Configured IDs make the MQTT topic too long");
        return ESP_ERR_INVALID_SIZE;
    }

    s_pool = pool;
    s_boot_id = ((uint64_t)esp_random() << 32) | (uint64_t)esp_random();
    s_mqtt_events = xEventGroupCreate();
    if (s_mqtt_events == NULL) {
        ESP_LOGE(TAG, "MQTT event group allocation failed");
        return ESP_ERR_NO_MEM;
    }

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if (esp_netif_create_default_wifi_sta() == NULL) {
        ESP_LOGE(TAG, "Failed to create Wi-Fi station interface");
        return ESP_FAIL;
    }
    wifi_init_config_t wifi_init = WIFI_INIT_CONFIG_DEFAULT();
    esp_err_t err = esp_wifi_init(&wifi_init);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Wi-Fi initialization failed: %s", esp_err_to_name(err));
        return err;
    }
    err = esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                     network_event_handler, NULL);
    if (err == ESP_OK) {
        err = esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                         network_event_handler, NULL);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Wi-Fi event registration failed: %s",
                 esp_err_to_name(err));
        return err;
    }

    wifi_config_t wifi_config = {0};
    size_t ssid_len = strlen(CONFIG_URJASETU_WIFI_SSID);
    size_t wifi_password_len = strlen(CONFIG_URJASETU_WIFI_PASSWORD);
    if (ssid_len > sizeof(wifi_config.sta.ssid) ||
        wifi_password_len >= sizeof(wifi_config.sta.password)) {
        ESP_LOGE(TAG, "Wi-Fi SSID/password exceeds ESP32 limits");
        return ESP_ERR_INVALID_SIZE;
    }
    memcpy(wifi_config.sta.ssid, CONFIG_URJASETU_WIFI_SSID, ssid_len);
    memcpy(wifi_config.sta.password, CONFIG_URJASETU_WIFI_PASSWORD,
           wifi_password_len);
    wifi_config.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    wifi_config.sta.pmf_cfg.capable = true;
    wifi_config.sta.pmf_cfg.required = false;
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err == ESP_OK) {
        err = esp_wifi_set_config(WIFI_IF_STA, &wifi_config);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Wi-Fi station configuration failed: %s",
                 esp_err_to_name(err));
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
        .buffer.size = 2048,
        .buffer.out_size = RAW_PAYLOAD_CAPACITY,
        .outbox.limit = MQTT_OUTBOX_LIMIT_BYTES,
    };
#if CONFIG_URJASETU_MQTT_CUSTOM_CA
    mqtt_config.broker.verification.certificate =
        (const char *)broker_ca_pem_start;
#else
    mqtt_config.broker.verification.crt_bundle_attach = esp_crt_bundle_attach;
#endif

    s_mqtt_client = esp_mqtt_client_init(&mqtt_config);
    if (s_mqtt_client == NULL) {
        ESP_LOGE(TAG, "MQTT client initialization failed");
        return ESP_FAIL;
    }
    err = esp_mqtt_client_register_event(s_mqtt_client, MQTT_EVENT_ANY,
                                         mqtt_event_handler, NULL);
    if (err == ESP_OK) {
        err = esp_wifi_start();
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Network startup failed: %s", esp_err_to_name(err));
        return err;
    }
    ESP_LOGI(TAG, "Publishing only to local topic %s", s_topic);
    return ESP_OK;
}

void raw_mqtt_task(void *arg)
{
    sample_buffer_pool_t *pool = (sample_buffer_pool_t *)arg;
    if (pool == NULL || pool != s_pool) {
        ESP_LOGE(TAG, "Publisher received an invalid buffer pool");
        vTaskDelete(NULL);
        return;
    }

    while (true) {
        (void)xEventGroupWaitBits(s_mqtt_events, MQTT_CONNECTED_BIT,
                                  pdFALSE, pdTRUE, portMAX_DELAY);

        industrial_sample_block_t *block = NULL;
        if (!sample_buffer_receive_ready(pool, &block, pdMS_TO_TICKS(1000))) {
            continue;
        }
        size_t payload_length = 0;
        if (!serialize_block(block, s_payload, sizeof(s_payload),
                             &payload_length)) {
            ESP_LOGE(TAG, "Serialization failed for block %" PRIu64,
                     block->sequence);
            ++s_publish_failures;
            sample_buffer_record_drops(block->sample_count, 1);
            (void)sample_buffer_release(pool, block);
            continue;
        }

        int message_id = esp_mqtt_client_publish(
            s_mqtt_client, s_topic, s_payload, (int)payload_length, 1, 0);
        if (message_id < 0) {
            ++s_publish_failures;
            ESP_LOGE(TAG, "Publish failed for block %" PRIu64
                          "; block is counted as dropped",
                     block->sequence);
            sample_buffer_record_drops(block->sample_count, 1);
        } else {
            ESP_LOGI(TAG, "Queued block %" PRIu64 " (%u samples, msg_id=%d)",
                     block->sequence, block->sample_count, message_id);
        }
        esp_err_t release_err = sample_buffer_release(pool, block);
        if (release_err != ESP_OK) {
            ESP_LOGE(TAG, "Could not release published buffer: %s",
                     esp_err_to_name(release_err));
        }
    }
}
