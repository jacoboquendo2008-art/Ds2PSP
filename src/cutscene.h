#pragma once
#include <pspkernel.h>
#include <pspctrl.h>
#include <pspdisplay.h>
#include <pspgu.h>
#include <pspaudio.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) CutsceneVert;

static unsigned int __attribute__((aligned(16))) g_cs_dlist[1024];

static void play_prologue_cutscene(void **fbp0, void **fbp1) {
    FILE *vf = fopen("assets/prologue.pmv", "rb");
    if (!vf) return;
    uint32_t hdr[6];
    if (fread(hdr, 4, 6, vf) != 6 || hdr[0] != 0x564D5044u || hdr[1] != 1u || hdr[5] == 0u) {
        fclose(vf);
        return;
    }
    uint32_t fw = hdr[2], fh = hdr[3], fps = hdr[4] ? hdr[4] : 12u, fcnt = hdr[5];
    if (fw > 256u || fh > 256u) {
        fclose(vf);
        return;
    }

    uint8_t *tex = (uint8_t *)memalign(16, 256u * 256u * 4u);
    uint8_t *rowbuf = (uint8_t *)malloc((size_t)fw * (size_t)fh * 4u);
    if (!tex || !rowbuf) {
        if (tex) free(tex);
        if (rowbuf) free(rowbuf);
        fclose(vf);
        return;
    }
    memset(tex, 0, 256u * 256u * 4u);

    FILE *af = fopen("assets/prologue_audio.pcm", "rb");
    int aud_ch = af ? sceAudioChReserve(PSP_AUDIO_NEXT_CHANNEL, 2048, PSP_AUDIO_FORMAT_STEREO) : -1;
    short in_pcm[1024 * 2];
    short __attribute__((aligned(64))) out_pcm[2048 * 2];

    SceCtrlData pad;
    sceCtrlPeekBufferPositive(&pad, 1);
    unsigned int prev = pad.Buttons;
    int vblanks_per_frame = (int)(60u / fps);
    if (vblanks_per_frame < 1) vblanks_per_frame = 1;

    for (uint32_t i = 0; i < fcnt; i++) {
        if (fread(rowbuf, 1, (size_t)fw * (size_t)fh * 4u, vf) != (size_t)fw * (size_t)fh * 4u) break;
        for (uint32_t y = 0; y < fh; y++) {
            memcpy(tex + (size_t)y * 256u * 4u, rowbuf + (size_t)y * (size_t)fw * 4u, (size_t)fw * 4u);
        }
        sceKernelDcacheWritebackInvalidateAll();

        sceGuStart(GU_DIRECT, g_cs_dlist);
        sceGuClearColor(0xFF000000u);
        sceGuClear(GU_COLOR_BUFFER_BIT);
        sceGuDisable(GU_DEPTH_TEST);
        sceGuDisable(GU_FOG);
        sceGuDisable(GU_BLEND);
        sceGuEnable(GU_TEXTURE_2D);
        sceGuTexMode(GU_PSM_8888, 0, 0, 0);
        sceGuTexFunc(GU_TFX_REPLACE, GU_TCC_RGB);
        sceGuTexFilter(GU_LINEAR, GU_LINEAR);
        sceGuTexWrap(GU_CLAMP, GU_CLAMP);
        sceGuTexFlush();
        sceGuTexImage(0, 256, 256, 256, tex);
        CutsceneVert *q = (CutsceneVert *)sceGuGetMemory(2 * sizeof(CutsceneVert));
        q[0].u = 0.0f;      q[0].v = 0.0f;      q[0].color = 0xFFFFFFFFu; q[0].x = 0.0f;   q[0].y = 0.0f;   q[0].z = 0.0f;
        q[1].u = (float)fw; q[1].v = (float)fh; q[1].color = 0xFFFFFFFFu; q[1].x = 480.0f; q[1].y = 272.0f; q[1].z = 0.0f;
        sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, q);
        sceGuEnable(GU_DEPTH_TEST);
        sceGuFinish();
        sceGuSync(0, 0);

        int skip = 0;
        for (int v = 0; v < vblanks_per_frame; v++) {
            sceCtrlPeekBufferPositive(&pad, 1);
            unsigned int pr = pad.Buttons & ~prev;
            prev = pad.Buttons;
            if (pr & (PSP_CTRL_START | PSP_CTRL_CROSS)) { skip = 1; break; }
            if (af && aud_ch >= 0 && (v == 0 || v == 3)) {
                size_t want = sizeof(in_pcm);
                size_t got = fread(in_pcm, 1, want, af);
                if (got < want) memset(((char *)in_pcm) + got, 0, want - got);
                for (int s = 0; s < 1024; s++) {
                    out_pcm[s * 4 + 0] = in_pcm[s * 2];
                    out_pcm[s * 4 + 1] = in_pcm[s * 2 + 1];
                    out_pcm[s * 4 + 2] = in_pcm[s * 2];
                    out_pcm[s * 4 + 3] = in_pcm[s * 2 + 1];
                }
                sceAudioOutputPannedBlocking(aud_ch, PSP_AUDIO_VOLUME_MAX, PSP_AUDIO_VOLUME_MAX, out_pcm);
            } else {
                sceDisplayWaitVblankStart();
            }
        }
        void *tmp = *fbp0;
        *fbp0 = *fbp1;
        *fbp1 = tmp;
        sceGuSwapBuffers();
        if (skip) break;
    }

    if (aud_ch >= 0) sceAudioChRelease(aud_ch);
    if (af) fclose(af);
    free(rowbuf);
    free(tex);
    fclose(vf);
}
