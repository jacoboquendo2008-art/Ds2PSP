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
} __attribute__((aligned(4))) HudFlatVert;

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) HudTexVert;

static int g_rh_slot = 0;
static int g_equip_open = 0;
static unsigned int g_hud_prev_buttons = 0;
static int g_wicon_tried = 0;
static int g_cfg_synced = 0;
static uint8_t *g_wicon_tex = NULL;

static void hud_flat_rect(float x, float y, float w, float h, uint32_t abgr) {
    HudFlatVert *v = (HudFlatVert *)sceGuGetMemory(2 * sizeof(HudFlatVert));
    v[0].color = abgr; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].color = abgr; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void hud_slot_box(float x, float y, float w, float h, uint32_t border) {
    hud_flat_rect(x, y, w, h, 0xC80B0A09u);
    hud_flat_rect(x, y, w, 1.0f, border);
    hud_flat_rect(x, y + h - 1.0f, w, 1.0f, border);
    hud_flat_rect(x, y, 1.0f, h, border);
    hud_flat_rect(x + w - 1.0f, y, 1.0f, h, border);
}

static void draw_ds2_hud(unsigned int buttons) {
    if (!g_wicon_tried) {
        g_wicon_tried = 1;
        FILE *fp = fopen("assets/weapon_icons.bin", "rb");
        if (fp) {
            uint32_t hdr[4];
            if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x4E434957u && hdr[2] == 512u && hdr[3] == 64u) {
                size_t bytes = 512u * 64u * 4u;
                g_wicon_tex = (uint8_t *)memalign(16, bytes);
                if (g_wicon_tex && fread(g_wicon_tex, 1, bytes, fp) == bytes) {
                    sceKernelDcacheWritebackInvalidateAll();
                } else if (g_wicon_tex) {
                    free(g_wicon_tex);
                    g_wicon_tex = NULL;
                }
            }
            fclose(fp);
        }
    }
    if (!g_cfg_synced) {
        FILE *cf = fopen("assets/character.cfg", "rb");
        if (cf) {
            int cfg[2] = { 0, 0 };
            if (fread(cfg, sizeof(int), 2, cf) == 2 && cfg[0] >= 0) {
                g_rh_slot = cfg[0] % 6;
            }
            fclose(cf);
            g_cfg_synced = 1;
        }
    }

    unsigned int pressed = buttons & ~g_hud_prev_buttons;
    g_hud_prev_buttons = buttons;
    if (pressed & PSP_CTRL_UP) g_equip_open = !g_equip_open;
    if (g_equip_open && (pressed & PSP_CTRL_RIGHT)) g_rh_slot = (g_rh_slot + 1) % 6;
    if (g_equip_open && (pressed & PSP_CTRL_LEFT))  g_rh_slot = (g_rh_slot + 5) % 6;

    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_FOG);
    sceGuDisable(GU_TEXTURE_2D);
    sceGuEnable(GU_BLEND);
    sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);

    /* Top-left covenant crest + HP and Stamina bars */
    hud_slot_box(10.0f, 8.0f, 22.0f, 22.0f, 0xCC7C7466u);
    hud_slot_box(34.0f, 10.0f, 128.0f, 8.0f, 0xCC7C7466u);
    hud_flat_rect(35.0f, 11.0f, 126.0f, 6.0f, 0xF0242498u);
    hud_slot_box(34.0f, 20.0f, 104.0f, 7.0f, 0xCC7C7466u);
    hud_flat_rect(35.0f, 21.0f, 102.0f, 5.0f, 0xF0347A3Eu);

    /* Bottom-left DS2 D-pad equipment cross */
    hud_slot_box(36.0f, 182.0f, 24.0f, 26.0f, 0xCC787064u);
    hud_slot_box(10.0f, 210.0f, 24.0f, 26.0f, 0xCC787064u);
    hud_slot_box(62.0f, 210.0f, 24.0f, 26.0f, 0xE89C8E74u);
    hud_slot_box(36.0f, 238.0f, 24.0f, 26.0f, 0xCC787064u);

    /* Bottom-right soul counter pill */
    hud_slot_box(406.0f, 242.0f, 62.0f, 18.0f, 0xCC7C7466u);

    if (g_wicon_tex) {
        float u0 = (float)(g_rh_slot % 6) * 64.0f;
        sceGuEnable(GU_TEXTURE_2D);
        sceGuTexMode(GU_PSM_8888, 0, 0, 0);
        sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
        sceGuTexFilter(GU_LINEAR, GU_LINEAR);
        sceGuTexWrap(GU_CLAMP, GU_CLAMP);
        sceGuTexFlush();
        sceGuTexImage(0, 512, 64, 512, g_wicon_tex);
        HudTexVert *v = (HudTexVert *)sceGuGetMemory(2 * sizeof(HudTexVert));
        v[0].u = u0;         v[0].v = 0.0f;  v[0].color = 0xFFFFFFFFu; v[0].x = 64.0f; v[0].y = 213.0f; v[0].z = 0.0f;
        v[1].u = u0 + 64.0f; v[1].v = 64.0f; v[1].color = 0xFFFFFFFFu; v[1].x = 84.0f; v[1].y = 233.0f; v[1].z = 0.0f;
        sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
    }

    sceGuDisable(GU_BLEND);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuEnable(GU_DEPTH_TEST);
    sceGuFog(14.0f, 52.0f, 0xFF1A1810u);
    sceGuEnable(GU_FOG);
}
