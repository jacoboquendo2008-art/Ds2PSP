#pragma once
#include <pspkernel.h>
#include <pspaudio.h>
#include <pspdebug.h>
#include <pspgu.h>
#include <malloc.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) FeelVert;

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) FeelTexVert;

static uint32_t g_zone_banner_frames = 210u;
static uint32_t g_hut_scene_frames = 0u;
static int g_amb_started = 0;
static int g_hut_voice_played = 0;
static int g_prompt_tried = 0;
static uint8_t *g_prompt_tex = NULL;

static int amb_audio_thread(SceSize args, void *argp) {
    (void)args;
    (void)argp;
    FILE *fp = fopen("assets/m10_02_amb.pcm", "rb");
    if (!fp) return 0;

    const int samples = 1024;
    static short __attribute__((aligned(64))) pcm_buf[1024 * 2];
    int ch = sceAudioChReserve(PSP_AUDIO_NEXT_CHANNEL, samples, PSP_AUDIO_FORMAT_STEREO);
    if (ch < 0) {
        fclose(fp);
        return 0;
    }

    for (;;) {
        size_t got = fread(pcm_buf, sizeof(short) * 2, (size_t)samples, fp);
        if (got < (size_t)samples) {
            fseek(fp, 0, SEEK_SET);
            if (got == 0) continue;
        }
        sceAudioOutputPannedBlocking(ch, 0x4800, 0x4800, pcm_buf);
    }
    return 0;
}

static int hut_voice_thread(SceSize args, void *argp) {
    (void)args;
    (void)argp;
    FILE *fp = fopen("assets/hut_voice.pcm", "rb");
    if (!fp) return 0;

    const int samples = 1024;
    static short __attribute__((aligned(64))) v_buf[1024 * 2];
    int ch = sceAudioChReserve(PSP_AUDIO_NEXT_CHANNEL, samples, PSP_AUDIO_FORMAT_STEREO);
    if (ch >= 0) {
        for (;;) {
            size_t got = fread(v_buf, sizeof(short) * 2, (size_t)samples, fp);
            if (got == 0) break;
            if (got < (size_t)samples) {
                for (size_t i = got * 2u; i < (size_t)samples * 2u; ++i) v_buf[i] = 0;
            }
            sceAudioOutputPannedBlocking(ch, 0x7000, 0x7000, v_buf);
        }
        sceAudioChRelease(ch);
    }
    fclose(fp);
    return 0;
}

static void start_m10_02_ambience(void) {
    if (g_amb_started) return;
    g_amb_started = 1;
    SceUID th = sceKernelCreateThread("m10_02_amb", amb_audio_thread, 0x18, 0x4000, 0, NULL);
    if (th >= 0) sceKernelStartThread(th, 0, NULL);
}

static void trigger_hut_voice(void) {
    if (g_hut_voice_played) return;
    g_hut_voice_played = 1;
    g_hut_scene_frames = 240u;
    SceUID th = sceKernelCreateThread("hut_voice", hut_voice_thread, 0x17, 0x4000, 0, NULL);
    if (th >= 0) sceKernelStartThread(th, 0, NULL);
}

static void load_prompt_icon(void) {
    if (g_prompt_tried) return;
    g_prompt_tried = 1;
    FILE *fp = fopen("assets/prompt_x.bin", "rb");
    if (!fp) return;
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x58505344u && hdr[2] == 64u && hdr[3] == 64u) {
        size_t bytes = 64u * 64u * 4u;
        g_prompt_tex = (uint8_t *)memalign(16, bytes);
        if (g_prompt_tex && fread(g_prompt_tex, 1, bytes, fp) == bytes) {
            sceKernelDcacheWritebackInvalidateAll();
        } else if (g_prompt_tex) {
            free(g_prompt_tex);
            g_prompt_tex = NULL;
        }
    }
    fclose(fp);
}

static void feel_rect(float x, float y, float w, float h, uint32_t abgr) {
    FeelVert *v = (FeelVert *)sceGuGetMemory(2 * sizeof(FeelVert));
    v[0].color = abgr; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].color = abgr; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void feel_icon(float x, float y, float w, float h) {
    if (!g_prompt_tex) return;
    sceGuEnable(GU_TEXTURE_2D);
    sceGuTexMode(GU_PSM_8888, 0, 0, 0);
    sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
    sceGuTexFilter(GU_LINEAR, GU_LINEAR);
    sceGuTexFlush();
    sceGuTexImage(0, 64, 64, 64, g_prompt_tex);
    FeelTexVert *v = (FeelTexVert *)sceGuGetMemory(2 * sizeof(FeelTexVert));
    v[0].u = 0.0f;  v[0].v = 0.0f;  v[0].color = 0xFFFFFFFFu; v[0].x = x;     v[0].y = y;     v[0].z = 0.0f;
    v[1].u = 64.0f; v[1].v = 64.0f; v[1].color = 0xFFFFFFFFu; v[1].x = x + w; v[1].y = y + h; v[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, v);
}

static void draw_opening_banner_and_prompt(int near_hut, int hut_done) {
    start_m10_02_ambience();
    load_prompt_icon();
    if (hut_done && !g_hut_voice_played) {
        trigger_hut_voice();
    }

    sceGuDisable(GU_TEXTURE_2D);
    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_FOG);
    sceGuEnable(GU_BLEND);
    sceGuBlendFunc(GU_ADD, GU_SRC_ALPHA, GU_ONE_MINUS_SRC_ALPHA, 0, 0);

    if (g_zone_banner_frames > 0u) {
        feel_rect(112.0f, 134.0f, 256.0f, 1.0f, 0xCC9EA8A6u);
        pspDebugScreenSetXY(26, 15);
        pspDebugScreenPrintf("Things Betwixt");
        g_zone_banner_frames--;
    } else if (g_hut_scene_frames > 0u) {
        feel_rect(0.0f, 0.0f, 480.0f, 28.0f, 0xFF000000u);
        feel_rect(0.0f, 224.0f, 480.0f, 48.0f, 0xFF000000u);
        pspDebugScreenSetXY(12, 29);
        pspDebugScreenPrintf("All people come here, for the same reason.");
        g_hut_scene_frames--;
    } else if (near_hut && !hut_done) {
        feel_rect(152.0f, 204.0f, 176.0f, 22.0f, 0xCC100C0Au);
        feel_rect(152.0f, 204.0f, 176.0f, 1.0f,  0xDD7A98B4u);
        feel_rect(152.0f, 225.0f, 176.0f, 1.0f,  0xDD7A98B4u);
        feel_icon(162.0f, 207.0f, 16.0f, 16.0f);
        pspDebugScreenSetXY(25, 26);
        pspDebugScreenPrintf("OPEN DOOR");
    }

    sceGuDisable(GU_BLEND);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuEnable(GU_DEPTH_TEST);
    sceGuEnable(GU_FOG);
}
