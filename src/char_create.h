#pragma once
#include <pspkernel.h>
#include <pspctrl.h>
#include <pspdisplay.h>
#include <pspgu.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) CcVert;

static unsigned int __attribute__((aligned(16))) g_cc_dlist[1024];

static void run_char_creation(void **fbp0, void **fbp1) {
    FILE *fp = fopen("assets/char_create.bin", "rb");
    uint8_t *panel = NULL, *bg = NULL;
    if (fp) {
        uint32_t hdr[6];
        if (fread(hdr, 4, 6, fp) == 6 && hdr[0] == 0x43435344u && hdr[1] == 1u) {
            panel = (uint8_t *)memalign(16, 512u * 256u * 4u);
            bg    = (uint8_t *)memalign(16, 256u * 128u * 4u);
            if (panel && bg) {
                if (fread(panel, 1, 512u * 256u * 4u, fp) != 512u * 256u * 4u ||
                    fread(bg,    1, 256u * 128u * 4u, fp) != 256u * 128u * 4u) {
                    free(panel); free(bg);
                    panel = bg = NULL;
                } else {
                    sceKernelDcacheWritebackInvalidateAll();
                }
            }
        }
        fclose(fp);
    }

    const char *classes[8] = {
        "WARRIOR", "KNIGHT", "SWORDSMAN", "BANDIT",
        "CLERIC", "SORCERER", "EXPLORER", "DEPRIVED"
    };
    const char *gifts[8] = {
        "NONE", "LIFE RING", "HUMAN EFFIGY", "HEALING WARES",
        "HOMEWARD BONE", "SEED OF A TREE", "BONFIRE ASCETIC", "PETRIFIED SOMETHING"
    };

    int row = 0, cls = 1, gift = 0, cd = 15;
    SceCtrlData pad;
    sceCtrlPeekBufferPositive(&pad, 1);
    unsigned int prev = pad.Buttons;

    for (;;) {
        sceCtrlPeekBufferPositive(&pad, 1);
        unsigned int pr = pad.Buttons & ~prev;
        prev = pad.Buttons;
        if (cd > 0) { cd--; pr = 0; }

        if (pr & PSP_CTRL_UP)   row = (row + 2) % 3;
        if (pr & PSP_CTRL_DOWN) row = (row + 1) % 3;
        int d = (pr & PSP_CTRL_LEFT) ? -1 : ((pr & PSP_CTRL_RIGHT) ? 1 : 0);
        if (d != 0) {
            if (row == 0) cls  = (cls  + d + 8) % 8;
            if (row == 1) gift = (gift + d + 8) % 8;
        }
        if ((pr & PSP_CTRL_START) || (row == 2 && (pr & PSP_CTRL_CROSS))) {
            FILE *out = fopen("assets/character.cfg", "wb");
            if (out) {
                int cfg[2] = { cls, gift };
                fwrite(cfg, sizeof(int), 2, out);
                fclose(out);
            }
            break;
        }

        sceGuStart(GU_DIRECT, g_cc_dlist);
        sceGuClearColor(0xFF100C0Au);
        sceGuClear(GU_COLOR_BUFFER_BIT);
        sceGuDisable(GU_DEPTH_TEST);
        sceGuDisable(GU_FOG);
        sceGuEnable(GU_BLEND);
        sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);
        sceGuEnable(GU_TEXTURE_2D);
        sceGuTexMode(GU_PSM_8888, 0, 0, 0);
        sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
        sceGuTexFilter(GU_LINEAR, GU_LINEAR);
        sceGuTexWrap(GU_CLAMP, GU_CLAMP);

        if (bg) {
            sceGuTexFlush();
            sceGuTexImage(0, 256, 128, 256, bg);
            CcVert *q = (CcVert *)sceGuGetMemory(2 * sizeof(CcVert));
            q[0].u = 0.0f;   q[0].v = 0.0f;   q[0].color = 0xD0FFFFFFu; q[0].x = 20.0f;  q[0].y = 20.0f;  q[0].z = 0.0f;
            q[1].u = 256.0f; q[1].v = 128.0f; q[1].color = 0xD0FFFFFFu; q[1].x = 460.0f; q[1].y = 252.0f; q[1].z = 0.0f;
            sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, q);
        }
        if (panel) {
            sceGuTexFlush();
            sceGuTexImage(0, 512, 256, 512, panel);
            CcVert *q = (CcVert *)sceGuGetMemory(2 * sizeof(CcVert));
            q[0].u = 0.0f;   q[0].v = 0.0f;   q[0].color = 0x88FFFFFFu; q[0].x = 24.0f;  q[0].y = 16.0f;  q[0].z = 0.0f;
            q[1].u = 512.0f; q[1].v = 256.0f; q[1].color = 0x88FFFFFFu; q[1].x = 456.0f; q[1].y = 256.0f; q[1].z = 0.0f;
            sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, q);
        }

        sceGuDisable(GU_BLEND);
        sceGuEnable(GU_DEPTH_TEST);
        sceGuFinish();
        sceGuSync(0, 0);

        pspDebugScreenSetOffset((int)(*fbp0));
        pspDebugScreenEnableBackColor(0);
        pspDebugScreenSetTextColor(0xFF88D4FFu);
        pspDebugScreenSetXY(20, 6);
        pspDebugScreenPrintf("CHARACTER CREATION");
        pspDebugScreenSetTextColor(row == 0 ? 0xFF88D4FFu : 0xFFD8D0C4u);
        pspDebugScreenSetXY(12, 12);
        pspDebugScreenPrintf("%s CLASS : < %s >", row == 0 ? ">" : " ", classes[cls]);
        pspDebugScreenSetTextColor(row == 1 ? 0xFF88D4FFu : 0xFFD8D0C4u);
        pspDebugScreenSetXY(12, 15);
        pspDebugScreenPrintf("%s GIFT  : < %s >", row == 1 ? ">" : " ", gifts[gift]);
        pspDebugScreenSetTextColor(row == 2 ? 0xFF88D4FFu : 0xFFD8D0C4u);
        pspDebugScreenSetXY(12, 19);
        pspDebugScreenPrintf("%s CONFIRM (X / START)", row == 2 ? ">" : " ");

        sceDisplayWaitVblankStart();
        void *tmp = *fbp0;
        *fbp0 = *fbp1;
        *fbp1 = tmp;
        sceGuSwapBuffers();
    }

    if (panel) free(panel);
    if (bg) free(bg);
}
