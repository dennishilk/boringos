#ifndef BORING_LIVE_ROOT_H
#define BORING_LIVE_ROOT_H

#include <boring/boot_protocol.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define LIVE_INIT_PATH "/boot/user/boring-init.elf"
#define LIVE_INIT_TAG "boringos-boring-init"
#define LIVE_ROOT_PATH "/boot/user/live-root.bfs"
#define LIVE_ROOT_TAG "boringos-live-root"

struct live_root_modules {
    const uint8_t *init;
    size_t init_size;
    const uint8_t *root;
    size_t root_size;
};

/* Exactly two correctly identified, bounded, non-overlapping modules.
 * No disk lookup or alternative root selection is permitted here. */
bool live_root_find_modules(const struct boring_limine_module_response *response,
                            struct live_root_modules *out);

#endif
