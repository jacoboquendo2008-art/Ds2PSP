#pragma once
#include <pspgu.h>
#include <pspctrl.h>
#include <stdint.h>

typedef struct {
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) HudColorVert;

static int g_rh_slot = 0;
static int g_equip_open = 0;

static void hud_fill_rect(float x, float y, float w, float h, uint32_t abgr) {
    HudColorVert *v = (HudColorVert *)sceGuGetMemory(2 * sizeof(HudColorVert));
    v[0].color = abgr; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].color = abgr; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void hud_framed_box(float x, float y, float w, float h, uint32_t fill, uint32_t border) {
    hud_fill_rect(x, y, w, h, border);
    hud_fill_rect(x + 1.0f, y + 1.0f, w - 2.0f, h - 2.0f, fill);
}

static void draw_ds2_hud(unsigned int pressed_buttons) {
    if (pressed_buttons & PSP_CTRL_UP)    g_equip_open = !g_equip_open;
    if (g_equip_open && (pressed_buttons & PSP_CTRL_RIGHT)) g_rh_slot = (g_rh_slot + 1) % 5;
    if (g_equip_open && (pressed_buttons & PSP_CTRL_LEFT))  g_rh_slot = (g_rh_slot + 4) % 5;

    sceGuDisable(GU_TEXTURE_2D);
    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_FOG);
    sceGuEnable(GU_BLEND);
    sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);

    /* Crisp 480x272 DS2 HP & Stamina bars (top-left) */
    hud_framed_box(12.0f, 12.0f, 134.0f, 7.0f, 0xCC120E0Cu, 0xEE7A6852u);
    hud_fill_rect(14.0f, 14.0f, 130.0f, 3.0f, 0xF02422A8u);
    hud_framed_box(12.0f, 22.0f, 112.0f, 6.0f, 0xCC120E0Cu, 0xEE7A6852u);
    hud_fill_rect(14.0f, 24.0f, 108.0f, 2.0f, 0xF02E8238u);

    /* Bottom-left 4-slot equipment cross (Spell / Shield / Weapon / Item) */
    uint32_t slot_bg = 0xC414100Eu;
    uint32_t slot_br = 0xDD7E6B52u;
    uint32_t active  = 0xF0C89E5Eu;
    hud_framed_box(34.0f, 198.0f, 20.0f, 20.0f, slot_bg, slot_br);
    hud_framed_box(11.0f, 221.0f, 20.0f, 20.0f, slot_bg, slot_br);
    hud_framed_box(57.0f, 221.0f, 20.0f, 20.0f, slot_bg, g_rh_slot ? active : slot_br);
    hud_framed_box(34.0f, 244.0f, 20.0f, 20.0f, slot_bg, slot_br);

    /* Bottom-right Soul counter pill */
    hud_framed_box(406.0f, 242.0f, 62.0f, 18.0f, slot_bg, slot_br);

    if (g_equip_open) {
        hud_framed_box(120.0f, 60.0f, 240.0f, 136.0f, 0xDE14100Eu, 0xEE9C8260u);
        for (int i = 0; i < 5; i++) {
            uint32_t rc = (i == g_rh_slot) ? 0xCC4A6A88u : 0x66221C18u;
            hud_fill_rect(134.0f, 76.0f + (float)i * 22.0f, 212.0f, 17.0f, rc);
        }
    }

    sceGuDisable(GU_BLEND);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuEnable(GU_DEPTH_TEST);
}
