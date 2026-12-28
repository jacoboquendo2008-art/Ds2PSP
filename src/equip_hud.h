#pragma once
#include <pspkernel.h>
#include <pspgu.h>
#include <pspctrl.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) HudColorVert;

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) HudTexVert;

static int g_rh_slot = 0;
static int g_equip_open = 0;
static unsigned int g_hud_prev_buttons = 0;
static int g_hud_tried = 0;
static uint8_t *g_hud_tex = NULL;

static void hud_ensure_loaded(void) {
    if (g_hud_tried) return;
    g_hud_tried = 1;
    FILE *fp = fopen("assets/hud_ui.bin", "rb");
    if (!fp) return;
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x44554850u && hdr[1] == 1u && hdr[2] == 512u && hdr[3] == 256u) {
        size_t bytes = 512u * 256u * 4u;
        uint8_t *buf = (uint8_t *)memalign(16, bytes);
        if (buf && fread(buf, 1, bytes, fp) == bytes) {
            g_hud_tex = buf;
            sceKernelDcacheWritebackInvalidateAll();
        } else if (buf) {
            free(buf);
        }
    }
    fclose(fp);
}

static void hud_fill_rect(float x, float y, float w, float h, uint32_t abgr) {
    HudColorVert *v = (HudColorVert *)sceGuGetMemory(2 * sizeof(HudColorVert));
    v[0].color = abgr; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].color = abgr; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void hud_blit_quad(float u0, float v0, float u1, float v1, float x, float y, float w, float h, uint32_t col) {
    HudTexVert *v = (HudTexVert *)sceGuGetMemory(2 * sizeof(HudTexVert));
    v[0].u = u0; v[0].v = v0; v[0].color = col; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].u = u1; v[1].v = v1; v[1].color = col; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void draw_ds2_hud(unsigned int buttons) {
    hud_ensure_loaded();
    unsigned int pressed = buttons & ~g_hud_prev_buttons;
    g_hud_prev_buttons = buttons;

    if (pressed & PSP_CTRL_UP) {
        g_equip_open = !g_equip_open;
    }
    if (g_equip_open && (pressed & PSP_CTRL_RIGHT)) {
        g_rh_slot = (g_rh_slot + 1) % 5;
    }
    if (g_equip_open && (pressed & PSP_CTRL_LEFT)) {
        g_rh_slot = (g_rh_slot + 4) % 5;
    }

    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_FOG);
    sceGuEnable(GU_BLEND);
    sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);

    if (g_hud_tex) {
        sceGuEnable(GU_TEXTURE_2D);
        sceGuTexMode(GU_PSM_8888, 0, 0, 0);
        sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
        sceGuTexFilter(GU_LINEAR, GU_LINEAR);
        sceGuTexWrap(GU_CLAMP, GU_CLAMP);
        sceGuTexFlush();
        sceGuTexImage(0, 512, 256, 512, g_hud_tex);

        /* Real cropped DS2 FE_HPgage_01, Soul_Gauge, and L_keyMenu */
        hud_blit_quad(0.0f,   0.0f,   256.0f, 128.0f, 8.0f,   6.0f,   146.0f, 44.0f, 0xF0FFFFFFu);
        hud_blit_quad(256.0f, 0.0f,   512.0f, 128.0f, 384.0f, 224.0f, 88.0f,  42.0f, 0xF0FFFFFFu);
        hud_blit_quad(0.0f,   128.0f, 256.0f, 256.0f, 8.0f,   196.0f, 76.0f,  70.0f, 0xF0FFFFFFu);

        if (g_equip_open) {
            /* Real DS2 Item_manu_BG window from 99-febnd-dcx */
            hud_blit_quad(256.0f, 128.0f, 512.0f, 256.0f, 108.0f, 56.0f, 264.0f, 148.0f, 0xECFFFFFFu);
        }
    }

    if (g_equip_open) {
        sceGuDisable(GU_TEXTURE_2D);
        for (int i = 0; i < 5; i++) {
            uint32_t rc = (i == g_rh_slot) ? 0xAA6A92B4u : 0x441E1814u;
            hud_fill_rect(128.0f, 78.0f + (float)i * 22.0f, 224.0f, 17.0f, rc);
        }
    }

    sceGuDisable(GU_BLEND);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuEnable(GU_DEPTH_TEST);
}
