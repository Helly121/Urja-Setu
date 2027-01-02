#include "sample_buffer.h"

#include <string.h>

#include "esp_err.h"
#include "esp_log.h"
#include "freertos/portmacro.h"

static const char *TAG = "sample_buffer";
static industrial_sample_block_t s_blocks[INDUSTRIAL_BLOCK_COUNT];
static portMUX_TYPE s_stats_lock = portMUX_INITIALIZER_UNLOCKED;
static sample_buffer_stats_t s_stats;

esp_err_t sample_buffer_pool_init(sample_buffer_pool_t *pool)
{
    if (pool == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    pool->free_blocks = xQueueCreate(INDUSTRIAL_BLOCK_COUNT,
                                    sizeof(industrial_sample_block_t *));
    pool->ready_blocks = xQueueCreate(INDUSTRIAL_BLOCK_COUNT,
                                     sizeof(industrial_sample_block_t *));
    if (pool->free_blocks == NULL || pool->ready_blocks == NULL) {
        if (pool->free_blocks != NULL) {
            vQueueDelete(pool->free_blocks);
            pool->free_blocks = NULL;
        }
        if (pool->ready_blocks != NULL) {
            vQueueDelete(pool->ready_blocks);
            pool->ready_blocks = NULL;
        }
        return ESP_ERR_NO_MEM;
    }

    memset(&s_stats, 0, sizeof(s_stats));
    for (size_t i = 0; i < INDUSTRIAL_BLOCK_COUNT; ++i) {
        industrial_sample_block_t *block = &s_blocks[i];
        if (xQueueSend(pool->free_blocks, &block, 0) != pdTRUE) {
            ESP_LOGE(TAG, "Failed to seed free-block queue");
            return ESP_FAIL;
        }
    }
    return ESP_OK;
}

bool sample_buffer_acquire_free(sample_buffer_pool_t *pool,
                                industrial_sample_block_t **block)
{
    return pool != NULL && block != NULL &&
           xQueueReceive(pool->free_blocks, block, 0) == pdTRUE;
}

esp_err_t sample_buffer_submit(sample_buffer_pool_t *pool,
                               industrial_sample_block_t *block)
{
    if (pool == NULL || block == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    return xQueueSend(pool->ready_blocks, &block, 0) == pdTRUE
               ? ESP_OK
               : ESP_ERR_TIMEOUT;
}

bool sample_buffer_receive_ready(sample_buffer_pool_t *pool,
                                 industrial_sample_block_t **block,
                                 TickType_t wait_ticks)
{
    return pool != NULL && block != NULL &&
           xQueueReceive(pool->ready_blocks, block, wait_ticks) == pdTRUE;
}

esp_err_t sample_buffer_release(sample_buffer_pool_t *pool,
                                industrial_sample_block_t *block)
{
    if (pool == NULL || block == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    if (xQueueSend(pool->free_blocks, &block, 0) != pdTRUE) {
        ESP_LOGE(TAG, "Free-block queue full; refusing to overwrite a block");
        return ESP_ERR_INVALID_STATE;
    }
    return ESP_OK;
}

void sample_buffer_record_drops(uint64_t samples, uint64_t blocks)
{
    portENTER_CRITICAL(&s_stats_lock);
    s_stats.dropped_samples += samples;
    s_stats.dropped_blocks += blocks;
    portEXIT_CRITICAL(&s_stats_lock);
}

void sample_buffer_get_stats(sample_buffer_stats_t *stats)
{
    if (stats == NULL) {
        return;
    }
    portENTER_CRITICAL(&s_stats_lock);
    *stats = s_stats;
    portEXIT_CRITICAL(&s_stats_lock);
}
