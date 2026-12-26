#include <boring/ram_block.h>

static bool disjoint(const void *left, size_t left_size,
                     const void *right, size_t right_size) {
    const uintptr_t a = (uintptr_t)left;
    const uintptr_t b = (uintptr_t)right;
    if ((left_size > UINTPTR_MAX - a) ||
        (right_size > UINTPTR_MAX - b)) {
        return false;
    }
    return (a + left_size <= b) || (b + right_size <= a);
}

static bool byte_range(const struct ram_block *ram, uint64_t first,
                       uint32_t count, size_t *offset, size_t *length) {
    uint64_t sectors;
    if ((ram == NULL) || (ram->bytes == NULL) || (count == 0U) ||
        (ram->size == 0U) || (ram->size > RAM_BLOCK_MAX_BYTES) ||
        ((ram->size % RAM_BLOCK_SECTOR_SIZE) != 0U)) {
        return false;
    }
    sectors = (uint64_t)(ram->size / RAM_BLOCK_SECTOR_SIZE);
    if ((first >= sectors) || ((uint64_t)count > sectors - first)) {
        return false;
    }
    *offset = (size_t)first * RAM_BLOCK_SECTOR_SIZE;
    *length = (size_t)count * RAM_BLOCK_SECTOR_SIZE;
    return true;
}

static void copy_bytes(uint8_t *dst, const uint8_t *src, size_t length) {
    size_t i;
    for (i = 0U; i < length; ++i) {
        dst[i] = src[i];
    }
}

static enum block_device_result read_ram(void *context, uint64_t first,
                                         uint32_t count, void *buffer) {
    struct ram_block *ram = (struct ram_block *)context;
    size_t offset, length;
    if (buffer == NULL) {
        return BLOCK_DEVICE_RESULT_INVALID_ARGUMENT;
    }
    if (!byte_range(ram, first, count, &offset, &length)) {
        return BLOCK_DEVICE_RESULT_OUT_OF_RANGE;
    }
    if (!disjoint(buffer, length, ram->bytes, ram->size)) {
        return BLOCK_DEVICE_RESULT_INVALID_ARGUMENT;
    }
    copy_bytes((uint8_t *)buffer, ram->bytes + offset, length);
    return BLOCK_DEVICE_RESULT_OK;
}

static enum block_device_result write_ram(void *context, uint64_t first,
                                          uint32_t count, const void *buffer) {
    struct ram_block *ram = (struct ram_block *)context;
    size_t offset, length;
    if (buffer == NULL) {
        return BLOCK_DEVICE_RESULT_INVALID_ARGUMENT;
    }
    if (!byte_range(ram, first, count, &offset, &length)) {
        return BLOCK_DEVICE_RESULT_OUT_OF_RANGE;
    }
    if (!disjoint(buffer, length, ram->bytes, ram->size)) {
        return BLOCK_DEVICE_RESULT_INVALID_ARGUMENT;
    }
    copy_bytes(ram->bytes + offset, (const uint8_t *)buffer, length);
    return BLOCK_DEVICE_RESULT_OK;
}

static enum block_device_result flush_ram(void *context) {
    const struct ram_block *ram = (const struct ram_block *)context;
    /* Writes already reached RAM synchronously. No persistence is promised. */
    return ((ram != NULL) && (ram->bytes != NULL)) ?
        BLOCK_DEVICE_RESULT_OK : BLOCK_DEVICE_RESULT_INVALID_ARGUMENT;
}

static const struct block_device_ops ram_ops = {
    .read = read_ram, .write = write_ram, .flush = flush_ram
};

enum block_device_result ram_block_register(
    struct ram_block *ram, const void *seed, size_t seed_size,
    void *storage, size_t storage_size) {
    enum block_device_result result;
    size_t i;
    if ((ram == NULL) || (seed == NULL) || (storage == NULL) ||
        (seed_size == 0U) || (seed_size != storage_size) ||
        (seed_size > RAM_BLOCK_MAX_BYTES) ||
        ((seed_size % RAM_BLOCK_SECTOR_SIZE) != 0U) ||
        !disjoint(seed, seed_size, storage, storage_size) ||
        !disjoint(ram, sizeof(*ram), seed, seed_size) ||
        !disjoint(ram, sizeof(*ram), storage, storage_size)) {
        return BLOCK_DEVICE_RESULT_INVALID_ARGUMENT;
    }
    /* Reject before changing a descriptor already visible to the registry. */
    for (i = 0U; i < block_device_count(); ++i) {
        if (block_device_get(i) == &ram->device) {
            return BLOCK_DEVICE_RESULT_ALREADY_REGISTERED;
        }
    }
    if (block_device_find(RAM_BLOCK_NAME) != NULL) {
        return BLOCK_DEVICE_RESULT_ALREADY_REGISTERED;
    }
    if (block_device_count() >= BLOCK_DEVICE_MAX_DEVICES) {
        return BLOCK_DEVICE_RESULT_REGISTRY_FULL;
    }

    ram->bytes = (uint8_t *)storage;
    ram->size = storage_size;
    ram->device = (struct block_device){
        .name = RAM_BLOCK_NAME,
        .logical_block_size = RAM_BLOCK_SECTOR_SIZE,
        .block_count = (uint64_t)(storage_size / RAM_BLOCK_SECTOR_SIZE),
        .read_only = false,
        .context = ram,
        .ops = &ram_ops
    };
    result = block_device_register(&ram->device);
    if (result != BLOCK_DEVICE_RESULT_OK) {
        return result;
    }
    copy_bytes(ram->bytes, (const uint8_t *)seed, seed_size);
    return BLOCK_DEVICE_RESULT_OK;
}
