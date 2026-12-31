#pragma once
#include <pspgu.h>
#include <pspdebug.h>
#include <pspctrl.h>
#include <stdint.h>

typedef struct {
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) FeelVert;

static uint32_t g_zone_banner_frames = 210u;

static void feel_rect(float x, float y, float w, float h, uint32_t abgr) {
    FeelVert *v = (FeelVert *)sceGuGetMemory(2 * sizeof(FeelVert));
    v[0].color = abgr; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].color = abgr; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void draw_opening_banner_and_prompt(int near_hut, int hut_done) {
    sceGuDisable(GU_TEXTURE_2D);
    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_FOG);
    sceGuEnable(GU_BLEND);
    sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);

    if (g_zone_banner_frames > 0u) {
        uint32_t alpha = 0xD0u;
        if (g_zone_banner_frames > 180u) {
            alpha = ((210u - g_zone_banner_frames) * 0xD0u) / 30u;
        } else if (g_zone_banner_frames < 45u) {
            alpha = (g_zone_banner_frames * 0xD0u) / 45u;
        }
        uint32_t bg   = (alpha << 24) | 0x000A0808u;
        uint32_t line = (alpha << 24) | 0x006A8EA8u;
        feel_rect(60.0f, 114.0f, 360.0f, 38.0f, bg);
        feel_rect(90.0f, 146.0f, 300.0f, 1.0f,  line);
        g_zone_banner_frames--;
    } else if (near_hut && !hut_done) {
        feel_rect(170.0f, 208.0f, 140.0f, 22.0f, 0xCC100C0Au);
        feel_rect(170.0f, 208.0f, 140.0f, 1.0f,  0xDD7A98B4u);
        feel_rect(170.0f, 229.0f, 140.0f, 1.0f,  0xDD7A98B4u);
    }

    sceGuDisable(GU_BLEND);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuEnable(GU_DEPTH_TEST);
}
