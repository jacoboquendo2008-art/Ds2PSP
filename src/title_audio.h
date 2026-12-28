#pragma once
#include <pspkernel.h>
#include <pspaudio.h>
#include <stdio.h>
#include <string.h>

#define TITLE_AUDIO_OUT_SAMPLES 2048
#define TITLE_AUDIO_IN_SAMPLES  1024

static volatile int g_bgm_running = 0;
static SceUID g_bgm_thread = -1;
static int g_bgm_channel = -1;
static short g_bgm_in[TITLE_AUDIO_IN_SAMPLES * 2];
static short __attribute__((aligned(64))) g_bgm_out[2][TITLE_AUDIO_OUT_SAMPLES * 2];

static int title_bgm_worker(SceSize args, void *argp) {
    (void)args; (void)argp;
    FILE *fp = fopen("assets/title_bgm.pcm", "rb");
    if (!fp) {
        g_bgm_running = 0;
        return 0;
    }
    int slot = 0;
    size_t in_bytes = (size_t)TITLE_AUDIO_IN_SAMPLES * 2u * sizeof(short);
    while (g_bgm_running) {
        size_t got = fread(g_bgm_in, 1, in_bytes, fp);
        if (got < in_bytes) {
            if (got > 0) memset(((char *)g_bgm_in) + got, 0, in_bytes - got);
            fseek(fp, 0, SEEK_SET);
        }
        short *dst = g_bgm_out[slot];
        for (int i = 0; i < TITLE_AUDIO_IN_SAMPLES; i++) {
            short l = g_bgm_in[i * 2];
            short r = g_bgm_in[i * 2 + 1];
            dst[i * 4 + 0] = l;
            dst[i * 4 + 1] = r;
            dst[i * 4 + 2] = l;
            dst[i * 4 + 3] = r;
        }
        if (g_bgm_channel >= 0 && g_bgm_running) {
            sceAudioOutputPannedBlocking(g_bgm_channel, PSP_AUDIO_VOLUME_MAX, PSP_AUDIO_VOLUME_MAX, dst);
        }
        slot ^= 1;
    }
    fclose(fp);
    return 0;
}

static void title_bgm_start(void) {
    if (g_bgm_running) return;
    FILE *probe = fopen("assets/title_bgm.pcm", "rb");
    if (!probe) return;
    fclose(probe);
    g_bgm_channel = sceAudioChReserve(PSP_AUDIO_NEXT_CHANNEL, TITLE_AUDIO_OUT_SAMPLES, PSP_AUDIO_FORMAT_STEREO);
    if (g_bgm_channel < 0) return;
    g_bgm_running = 1;
    g_bgm_thread = sceKernelCreateThread("title_bgm", title_bgm_worker, 0x12, 0x4000, 0, 0);
    if (g_bgm_thread >= 0) {
        sceKernelStartThread(g_bgm_thread, 0, 0);
    } else {
        g_bgm_running = 0;
        sceAudioChRelease(g_bgm_channel);
        g_bgm_channel = -1;
    }
}

static void title_bgm_stop(void) {
    if (!g_bgm_running) return;
    g_bgm_running = 0;
    if (g_bgm_thread >= 0) {
        sceKernelWaitThreadEnd(g_bgm_thread, NULL);
        sceKernelDeleteThread(g_bgm_thread);
        g_bgm_thread = -1;
    }
    if (g_bgm_channel >= 0) {
        sceAudioChRelease(g_bgm_channel);
        g_bgm_channel = -1;
    }
}
