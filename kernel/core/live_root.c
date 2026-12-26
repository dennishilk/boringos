#include <boring/live_root.h>
#include <boring/elf_loader.h>
#include <boring/ram_block.h>

static bool equal(const char *text, const char *expected) {
    size_t i = 0U;
    if (text == NULL) {
        return false;
    }
    while (expected[i] != '\0') {
        if (text[i] != expected[i]) {
            return false;
        }
        ++i;
    }
    return text[i] == '\0';
}

bool live_root_find_modules(const struct boring_limine_module_response *response,
                            struct live_root_modules *out) {
    struct live_root_modules found = {0};
    uintptr_t init_address, root_address;
    size_t i;
    if (out == NULL) {
        return false;
    }
    *out = (struct live_root_modules){0};
    if ((response == NULL) || (response->modules == NULL) ||
        (response->module_count != 2ULL)) {
        return false;
    }
    for (i = 0U; i < 2U; ++i) {
        const struct boring_limine_file *module = response->modules[i];
        if ((module == NULL) || (module->address == NULL) ||
            (module->size == 0ULL) ||
            (module->size > (uint64_t)(UINTPTR_MAX - (uintptr_t)module->address))) {
            return false;
        }
        if (equal(module->path, LIVE_INIT_PATH) &&
            equal(module->string, LIVE_INIT_TAG)) {
            if ((found.init != NULL) ||
                (module->size > BORING_ELF_MODULE_MAX_SIZE)) {
                return false;
            }
            found.init = (const uint8_t *)module->address;
            found.init_size = (size_t)module->size;
        } else if (equal(module->path, LIVE_ROOT_PATH) &&
                   equal(module->string, LIVE_ROOT_TAG)) {
            if ((found.root != NULL) || (module->size > RAM_BLOCK_MAX_BYTES) ||
                ((module->size % RAM_BLOCK_SECTOR_SIZE) != 0ULL)) {
                return false;
            }
            found.root = (const uint8_t *)module->address;
            found.root_size = (size_t)module->size;
        } else {
            return false;
        }
    }
    if ((found.init == NULL) || (found.root == NULL)) {
        return false;
    }
    init_address = (uintptr_t)found.init;
    root_address = (uintptr_t)found.root;
    if ((init_address + found.init_size > root_address) &&
        (root_address + found.root_size > init_address)) {
        return false;
    }
    *out = found;
    return true;
}
