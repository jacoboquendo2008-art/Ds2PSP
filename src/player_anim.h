#pragma once
#include <pspkernel.h>
#include <pspctrl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static float *g_panm_frames = NULL;
static uint32_t g_panm_nframes = 0u;
static uint32_t g_panm_nverts = 0u;
static int g_panm_tried = 0;

static uint32_t g_panm_tick = 0u;
static uint32_t g_circle_hold = 0u;
static int g_roll_timer = 0;
static int g_item_timer = 0;
static int g_atk_timer = 0;
static unsigned int g_prev_anim_btns = 0u;

static void ensure_panm_loaded(void) {
    if (g_panm_tried) return;
    g_panm_tried = 1;
    FILE *fp = fopen("assets/player_anim.panm", "rb");
    if (!fp) return;
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x4D4E4150u && hdr[2] > 0u && hdr[3] > 0u) {
        size_t floats = (size_t)hdr[2] * (size_t)hdr[3] * 3u;
        g_panm_frames = (float *)malloc(floats * sizeof(float));
        if (g_panm_frames && fread(g_panm_frames, sizeof(float), floats, fp) == floats) {
            g_panm_nframes = hdr[2];
            g_panm_nverts = hdr[3];
        } else if (g_panm_frames) {
            free(g_panm_frames);
            g_panm_frames = NULL;
        }
    }
    fclose(fp);
}

static void update_player_anim(void *player_verts, uint32_t vert_count, const SceCtrlData *pad) {
    ensure_panm_loaded();
    if (!g_panm_frames || !player_verts || !pad || vert_count != g_panm_nverts) return;

    unsigned int btns = pad->Buttons;
    unsigned int pressed = btns & ~g_prev_anim_btns;
    unsigned int released = ~btns & g_prev_anim_btns;
    g_prev_anim_btns = btns;

    /* Circle: hold >= 14 frames = sprint cycle; quick tap release = dodge roll */
    if (btns & PSP_CTRL_CIRCLE) {
        g_circle_hold++;
    } else {
        if ((released & PSP_CTRL_CIRCLE) && g_circle_hold > 0u && g_circle_hold < 14u && g_roll_timer <= 0) {
            g_roll_timer = 20;
        }
        g_circle_hold = 0u;
    }

    /* Square: use item gesture */
    if ((pressed & PSP_CTRL_SQUARE) && g_item_timer <= 0 && g_roll_timer <= 0) {
        g_item_timer = 24;
    }

    /* R trigger: right-hand attack swing */
    if ((pressed & PSP_CTRL_RTRIGGER) && g_atk_timer <= 0 && g_roll_timer <= 0) {
        g_atk_timer = 16;
    }

    int moving = (abs((int)pad->Lx - 128) > 22) || (abs((int)pad->Ly - 128) > 22);
    int sprinting = moving && (g_circle_hold >= 14u);

    uint32_t fidx = 0u;
    if (g_roll_timer > 0) {
        uint32_t step = (uint32_t)((20 - g_roll_timer) / 5);
        if (step > 3u) step = 3u;
        fidx = 8u + step;
        g_roll_timer--;
    } else if (g_atk_timer > 0) {
        fidx = (g_atk_timer > 8) ? 14u : 15u;
        g_atk_timer--;
    } else if (g_item_timer > 0) {
        fidx = (g_item_timer > 12) ? 12u : 13u;
        g_item_timer--;
    } else if (moving) {
        uint32_t div = sprinting ? 3u : 6u;
        fidx = 4u + ((g_panm_tick / div) % 4u);
    } else {
        fidx = (g_panm_tick / 14u) % 4u;
    }
    g_panm_tick++;

    if (fidx >= g_panm_nframes) fidx = 0u;
    const float *src = g_panm_frames + (size_t)fidx * (size_t)g_panm_nverts * 3u;

    /* Copy XYZ into the trailing 3 floats of each 24-byte (u, v, color, x, y, z) vertex */
    uint8_t *dst = (uint8_t *)player_verts;
    for (uint32_t i = 0; i < vert_count; ++i) {
        float *xyz = (float *)(dst + (size_t)i * 24u + 12u);
        xyz[0] = src[i * 3u + 0u];
        xyz[1] = src[i * 3u + 1u];
        xyz[2] = src[i * 3u + 2u];
    }
    sceKernelDcacheWritebackRange(player_verts, (unsigned int)(vert_count * 24u));
}
