#ifndef BORING_RAM_BLOCK_H
#define BORING_RAM_BLOCK_H

#include <boring/block_device.h>

#define RAM_BLOCK_NAME "ramroot"
#define RAM_BLOCK_SECTOR_SIZE 512U
/* Leave substantial capacity in the current 16 MiB kernel heap. */
#define RAM_BLOCK_MAX_BYTES (8U * 1024U * 1024U)

struct ram_block {
    struct block_device device;
    uint8_t *bytes;
    size_t size;
};

/*
 * Boot-time registration only. The caller supplies distinct, valid buffers
 * and keeps the RAM storage and descriptor alive until shutdown. Only the
 * destination is used after registration; the immutable seed is not retained.
 * No disk operations or fallback devices are involved.
 */
enum block_device_result ram_block_register(
    struct ram_block *ram, const void *seed, size_t seed_size,
    void *storage, size_t storage_size);

#endif
