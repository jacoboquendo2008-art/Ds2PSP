#pragma once
#include <pspkernel.h>
#include <pspgu.h>
#include <pspctrl.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) HudTexVert;

static int g_rh_slot = 0;
static int g_equip_open = 0;
static unsigned int g_hud_prev_buttons = 0;
static int g_hud_tried = 0;
static int g_smenu_tried = 0;
static uint8_t *g_hud_tex = NULL;
static uint8_t *g_smenu_tex = NULL;

static uint8_t *hud_load_bin(const char *path, uint32_t magic) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return NULL;
    uint32_t hdr[4];
    uint8_t *buf = NULL;
    if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == magic && hdr[1] == 1u && hdr[2] == 512u && hdr[3] == 256u) {
        size_t bytes = 512u * 256u * 4u;
        buf = (uint8_t *)memalign(16, bytes);
        if (buf && fread(buf, 1, bytes, fp) == bytes) {
            sceKernelDcacheWritebackInvalidateAll();
        } else if (buf) {
            free(buf);
            buf = NULL;
        }
    }
    fclose(fp);
    return buf;
}

static void hud_blit_quad(float u0, float v0, float u1, float v1, float x, float y, float w, float h, uint32_t col) {
    HudTexVert *v = (HudTexVert *)sceGuGetMemory(2 * sizeof(HudTexVert));
    v[0].u = u0; v[0].v = v0; v[0].color = col; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].u = u1; v[1].v = v1; v[1].color = col; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void draw_ds2_hud(unsigned int buttons) {
    if (!g_hud_tried) {
        g_hud_tried = 1;
        g_hud_tex = hud_load_bin("assets/hud_ui.bin", 0x44554850u);
    }
    if (!g_smenu_tried) {
        g_smenu_tried = 1;
        g_smenu_tex = hud_load_bin("assets/start_menu.bin", 0x4D535444u);
    }

    unsigned int pressed = buttons & ~g_hud_prev_buttons;
    g_hud_prev_buttons = buttons;

    if (pressed & PSP_CTRL_UP) {
        g_equip_open = !g_equip_open;
    }
    if (g_equip_open && (pressed & PSP_CTRL_RIGHT)) {
        g_rh_slot = (g_rh_slot + 1) % 6;
    }
    if (g_equip_open && (pressed & PSP_CTRL_LEFT)) {
        g_rh_slot = (g_rh_slot + 5) % 6;
    }

    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_FOG);
    sceGuEnable(GU_BLEND);
    sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuTexMode(GU_PSM_8888, 0, 0, 0);
    sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
    sceGuTexFilter(GU_LINEAR, GU_LINEAR);
    sceGuTexWrap(GU_CLAMP, GU_CLAMP);

    if (g_hud_tex) {
        sceGuTexFlush();
        sceGuTexImage(0, 512, 256, 512, g_hud_tex);
        hud_blit_quad(0.0f, 0.0f, 256.0f, 128.0f, 10.0f, 8.0f, 142.0f, 24.0f, 0xEEFFFFFFu);
        hud_blit_quad(0.0f, 128.0f, 256.0f, 256.0f, 34.0f, 194.0f, 22.0f, 24.0f, 0xEEFFFFFFu);
        hud_blit_quad(0.0f, 128.0f, 256.0f, 256.0f, 10.0f, 218.0f, 22.0f, 24.0f, 0xEEFFFFFFu);
        hud_blit_quad(0.0f, 128.0f, 256.0f, 256.0f, 58.0f, 218.0f, 22.0f, 24.0f, g_rh_slot ? 0xFFFFE0A0u : 0xEEFFFFFFu);
        hud_blit_quad(0.0f, 128.0f, 256.0f, 256.0f, 34.0f, 242.0f, 22.0f, 24.0f, 0xEEFFFFFFu);
        hud_blit_quad(256.0f, 0.0f, 512.0f, 128.0f, 404.0f, 236.0f, 64.0f, 26.0f, 0xEEFFFFFFu);
    }

    if (g_equip_open && g_smenu_tex) {
        sceGuTexFlush();
        sceGuTexImage(0, 512, 256, 512, g_smenu_tex);
        /* Original DS2 Start/Esc menu window (dialog_BG) + icon strip (In-game_01 & In-game_02) + cursor */
        hud_blit_quad(0.0f, 128.0f, 256.0f, 256.0f, 86.0f, 48.0f, 308.0f, 76.0f, 0xE8FFFFFFu);
        hud_blit_quad(0.0f, 0.0f, 256.0f, 128.0f, 96.0f, 56.0f, 288.0f, 32.0f, 0xFFFFFFFFu);
        hud_blit_quad(256.0f, 0.0f, 512.0f, 128.0f, 96.0f, 88.0f, 288.0f, 28.0f, 0xF0FFFFFFu);
        float cx = 96.0f + (float)g_rh_slot * 48.0f;
        hud_blit_quad(256.0f, 128.0f, 512.0f, 256.0f, cx, 56.0f, 48.0f, 60.0f, 0xDDFFE4A8u);
    }

    sceGuDisable(GU_BLEND);
    sceGuEnable(GU_DEPTH_TEST);
}
