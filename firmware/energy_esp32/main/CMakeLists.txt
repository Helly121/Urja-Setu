idf_component_register(
    SRCS
        "main.c"
        "ina219.c"
    INCLUDE_DIRS "."
    REQUIRES
        driver
        esp_event
        esp_netif
        esp_wifi
        lwip
        mbedtls
        mqtt
        nvs_flash
)
