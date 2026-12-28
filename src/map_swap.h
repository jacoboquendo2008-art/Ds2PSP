#pragma once
#include <stdlib.h>
#include <string.h>

static void unload_pmap_raw(void **raw_ptr, void *map_struct, size_t struct_size) {
    if (raw_ptr && *raw_ptr) {
        free(*raw_ptr);
        *raw_ptr = NULL;
    }
    if (map_struct && struct_size > 0) {
        memset(map_struct, 0, struct_size);
    }
}
