#pragma once
#include <stdint.h>

#define PMAP_MAGIC   0x50414D50u
#define PMAP_VERSION 2u

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) PmapVertex;

typedef struct {
    uint32_t tex_index;
    uint32_t start_vertex;
    uint32_t vertex_count;
    uint32_t pad;
} PmapBatch;

typedef struct {
    uint32_t magic;
    uint32_t version;
    uint32_t fog_color;
    float fog_near;
    float fog_far;
    uint32_t vertex_count;
    uint32_t col_tri_count;
    uint32_t batch_count;
    uint32_t tex_count;
    uint32_t tex_size;
    uint32_t vertex_offset;
    uint32_t col_offset;
    uint32_t batch_offset;
    uint32_t tex_offset;
    uint32_t pad0;
    uint32_t pad1;
} PmapHeader;
