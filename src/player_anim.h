#pragma once
#include <pspkernel.h>
#include <pspctrl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static float *g_panm_frames = NULL;
static uint32_t g_panm_nframes = 0u;
static uint32_t g_panm_nverts = 0u;
static int g_panm_tried = 0;

static float g_panm_phase = 0.0f;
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
    if (!g_panm_frames || !player_verts || !pad || vert_count != g_panm_nverts || g_panm_nframes < 28u) return;

    unsigned int btns = pad->Buttons;
    unsigned int pressed = btns & ~g_prev_anim_btns;
    unsigned int released = ~btns & g_prev_anim_btns;
    g_prev_anim_btns = btns;

    /* Circle: hold >= 12 frames = sprint; quick tap release = 24-frame smooth 8-stage dodge roll */
    if (btns & PSP_CTRL_CIRCLE) {
        g_circle_hold++;
    } else {
        if ((released & PSP_CTRL_CIRCLE) && g_circle_hold > 0u && g_circle_hold < 12u && g_roll_timer <= 0) {
            g_roll_timer = 24;
        }
        g_circle_hold = 0u;
    }

    if ((pressed & PSP_CTRL_SQUARE) && g_item_timer <= 0 && g_roll_timer <= 0) {
        g_item_timer = 28;
    }

    if ((pressed & PSP_CTRL_RTRIGGER) && g_atk_timer <= 0 && g_roll_timer <= 0) {
        g_atk_timer = 20;
    }

    int moving = (abs((int)pad->Lx - 128) > 22) || (abs((int)pad->Ly - 128) > 22);
    int sprinting = moving && (g_circle_hold >= 12u);

    uint32_t f0 = 0u, f1 = 0u;
    float alpha = 0.0f;

    if (g_roll_timer > 0) {
        float u = ((float)(24 - g_roll_timer) / 24.0f) * 7.0f;
        uint32_t s = (uint32_t)u;
        if (s > 6u) { s = 6u; alpha = 1.0f; } else { alpha = u - (float)s; }
        f0 = 12u + s;
        f1 = f0 + 1u;
        g_roll_timer--;
    } else if (g_atk_timer > 0) {
        float u = ((float)(20 - g_atk_timer) / 20.0f) * 3.0f;
        uint32_t s = (uint32_t)u;
        if (s > 2u) { s = 2u; alpha = 1.0f; } else { alpha = u - (float)s; }
        f0 = 24u + s;
        f1 = f0 + 1u;
        g_atk_timer--;
    } else if (g_item_timer > 0) {
        float u = ((float)(28 - g_item_timer) / 28.0f) * 3.0f;
        uint32_t s = (uint32_t)u;
        if (s > 2u) { s = 2u; alpha = 1.0f; } else { alpha = u - (float)s; }
        f0 = 20u + s;
        f1 = f0 + 1u;
        g_item_timer--;
    } else if (moving) {
        g_panm_phase += sprinting ? 0.34f : 0.20f;
        if (g_panm_phase >= 8.0f) g_panm_phase -= 8.0f;
        uint32_t s = (uint32_t)g_panm_phase;
        alpha = g_panm_phase - (float)s;
        f0 = 4u + (s % 8u);
        f1 = 4u + ((s + 1u) % 8u);
    } else {
        g_panm_phase += 0.06f;
        if (g_panm_phase >= 4.0f) g_panm_phase -= 4.0f;
        uint32_t s = (uint32_t)g_panm_phase;
        alpha = g_panm_phase - (float)s;
        f0 = s % 4u;
        f1 = (s + 1u) % 4u;
    }

    const float inv = 1.0f - alpha;
    const float *a = g_panm_frames + (size_t)f0 * (size_t)g_panm_nverts * 3u;
    const float *b = g_panm_frames + (size_t)f1 * (size_t)g_panm_nverts * 3u;

    uint8_t *dst = (uint8_t *)player_verts;
    for (uint32_t i = 0; i < vert_count; ++i) {
        float *xyz = (float *)(dst + (size_t)i * 24u + 12u);
        xyz[0] = a[i * 3u + 0u] * inv + b[i * 3u + 0u] * alpha;
        xyz[1] = a[i * 3u + 1u] * inv + b[i * 3u + 1u] * alpha;
        xyz[2] = a[i * 3u + 2u] * inv + b[i * 3u + 2u] * alpha;
    }
    sceKernelDcacheWritebackRange(player_verts, (unsigned int)(vert_count * 24u));
}
