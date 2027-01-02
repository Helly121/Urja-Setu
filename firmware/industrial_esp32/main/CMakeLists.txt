idf_component_register(
    SRCS
        "main.c"
        "ds18b20_sensor.c"
        "mpu6050_fifo.c"
        "raw_mqtt.c"
        "rpm_capture.c"
        "sample_buffer.c"
    INCLUDE_DIRS "."
    REQUIRES
        ds18b20
        esp_driver_gpio
        esp_driver_i2c
        esp_event
        esp_netif
        esp_timer
        esp_wifi
        i2cdev
        mbedtls
        mpu6050
        mqtt
        nvs_flash
        onewire_bus
)

if(CONFIG_URJASETU_MQTT_CUSTOM_CA)
    set(BROKER_CA_FILE "${CMAKE_CURRENT_LIST_DIR}/broker_ca.pem")
    if(NOT EXISTS "${BROKER_CA_FILE}")
        message(FATAL_ERROR
            "Custom MQTT CA is enabled, but main/broker_ca.pem is missing.")
    endif()
    target_add_binary_data(${COMPONENT_LIB} "broker_ca.pem" TEXT)
endif()
