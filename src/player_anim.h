#pragma once
#include <pspkernel.h>
#include <pspctrl.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>
#include "pmap_format.h"

static int g_panm_tried = 0;
static uint32_t g_panm_frames = 0;
static uint32_t g_panm_verts = 0;
static float *g_panm_data = NULL;
static uint32_t g_panm_tick = 0;
static int g_panm_attack_timer = 0;

static void update_player_anim(PmapVertex *verts, uint32_t vert_count, const SceCtrlData *pad) {
    if (!verts || vert_count == 0) return;
    if (!g_panm_tried) {
        g_panm_tried = 1;
        FILE *fp = fopen("assets/player_anim.panm", "rb");
        if (fp) {
            uint32_t hdr[4];
            if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x4D4E4150u && hdr[1] == 1u &&
                hdr[2] >= 16u && hdr[3] > 0u) {
                size_t count = (size_t)hdr[2] * (size_t)hdr[3] * 3u;
                float *buf = (float *)memalign(16, count * sizeof(float));
                if (buf && fread(buf, sizeof(float), count, fp) == count) {
                    g_panm_frames = hdr[2];
                    g_panm_verts = hdr[3];
                    g_panm_data = buf;
                } else if (buf) {
                    free(buf);
                }
            }
            fclose(fp);
        }
    }
    if (!g_panm_data) return;

    if ((pad->Buttons & PSP_CTRL_SQUARE) && g_panm_attack_timer == 0) {
        g_panm_attack_timer = 20;
    }

    int dx = (int)pad->Lx - 128;
    int dy = (int)pad->Ly - 128;
    int moving = (dx * dx + dy * dy) > (24 * 24);

    uint32_t frame = 0;
    if (g_panm_attack_timer > 0) {
        uint32_t step = (uint32_t)((20 - g_panm_attack_timer) / 5);
        if (step > 3u) step = 3u;
        frame = 12u + step;
        g_panm_attack_timer--;
    } else if (moving) {
        frame = 4u + ((g_panm_tick / 4u) % 8u);
    } else {
        frame = (g_panm_tick / 15u) % 4u;
    }
    g_panm_tick++;

    uint32_t n = (g_panm_verts < vert_count) ? g_panm_verts : vert_count;
    const float *src = g_panm_data + (size_t)frame * (size_t)g_panm_verts * 3u;
    for (uint32_t i = 0; i < n; i++) {
        verts[i].x = src[i * 3u + 0u];
        verts[i].y = src[i * 3u + 1u];
        verts[i].z = src[i * 3u + 2u];
    }
    sceKernelDcacheWritebackRange(verts, (unsigned int)(n * sizeof(PmapVertex)));
}
