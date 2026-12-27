#pragma once
#include <stdint.h>

#define PMAP_MAGIC   0x50414D50u /* "PMAP" */
#define PMAP_VERSION 1u

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) PmapVertex; /* GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D */

typedef struct {
    float min[3];
    float max[3];
    char target_map[32];
    float spawn_pos[3];
    float spawn_yaw;
} PmapTrigger;

typedef struct {
    uint32_t magic;
    uint32_t version;
    uint32_t fog_color;
    float fog_near;
    float fog_far;
    uint32_t vertex_count;
    uint32_t col_tri_count;
    uint32_t trigger_count;
    uint32_t tex_width;
    uint32_t tex_height;
    uint32_t vertex_offset;   /* 16-byte aligned */
    uint32_t col_offset;      /* 16-byte aligned */
    uint32_t trigger_offset;  /* 16-byte aligned */
    uint32_t tex_offset;      /* 16-byte aligned: RGBA8888 (GU_PSM_8888) */
} PmapHeader;
