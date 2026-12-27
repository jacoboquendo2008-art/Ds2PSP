#include <pspkernel.h>
#include <pspdebug.h>
#include <pspctrl.h>
#include <pspdisplay.h>
#include <pspgu.h>
#include <pspgum.h>
#include <malloc.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "pmap_format.h"

PSP_MODULE_INFO("DS2PSP_POC", 0, 1, 0);
PSP_MAIN_THREAD_ATTR(THREAD_ATTR_USER | THREAD_ATTR_VFPU);
PSP_HEAP_SIZE_KB(-2048);

#define BUF_WIDTH  512
#define SCR_WIDTH  480
#define SCR_HEIGHT 272

static unsigned int __attribute__((aligned(16))) dlist[262144];
static int exit_request = 0;

typedef struct {
    uint8_t *raw;
    PmapHeader hdr;
    PmapVertex *verts;
    PmapTrigger *triggers;
    uint32_t *tex;
} LoadedMap;

static int exit_callback(int arg1, int arg2, void *common) {
    (void)arg1; (void)arg2; (void)common;
    exit_request = 1;
    return 0;
}

static int callback_thread(SceSize args, void *argp) {
    (void)args; (void)argp;
    int cbid = sceKernelCreateCallback("Exit Callback", exit_callback, NULL);
    sceKernelRegisterExitCallback(cbid);
    sceKernelSleepThreadCB();
    return 0;
}

static void setup_callbacks(void) {
    int thid = sceKernelCreateThread("update_thread", callback_thread, 0x11, 0xFA0, 0, 0);
    if (thid >= 0) sceKernelStartThread(thid, 0, 0);
}

static void free_map(LoadedMap *m) {
    if (m->raw) {
        free(m->raw);
    }
    memset(m, 0, sizeof(*m));
}

static int load_map(const char *path, LoadedMap *m) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return 0;

    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if (sz < (long)sizeof(PmapHeader)) {
        fclose(fp);
        return 0;
    }

    uint8_t *buf = (uint8_t *)memalign(16, (size_t)sz);
    if (!buf) {
        fclose(fp);
        return 0;
    }

    size_t got = fread(buf, 1, (size_t)sz, fp);
    fclose(fp);
    if (got != (size_t)sz) {
        free(buf);
        return 0;
    }

    PmapHeader hdr;
    memcpy(&hdr, buf, sizeof(hdr));
    if (hdr.magic != PMAP_MAGIC || hdr.version != PMAP_VERSION) {
        free(buf);
        return 0;
    }

    free_map(m);
    m->raw = buf;
    m->hdr = hdr;
    m->verts = (PmapVertex *)(buf + hdr.vertex_offset);
    m->triggers = (PmapTrigger *)(buf + hdr.trigger_offset);
    m->tex = (uint32_t *)(buf + hdr.tex_offset);
    sceKernelDcacheWritebackInvalidateAll();
    return 1;
}

int main(void) {
    setup_callbacks();

    void *ram_probe = malloc(36u * 1024u * 1024u);
    if (!ram_probe) {
        pspDebugScreenInit();
        pspDebugScreenPrintf("ERROR: Requires PSP-2000/3000 (64 MiB RAM).\n");
        sceKernelDelayThread(4000000);
        sceKernelExitGame();
        return 0;
    }
    free(ram_probe);

    LoadedMap map;
    memset(&map, 0, sizeof(map));
    if (!load_map("assets/test_a.pmap", &map)) {
        pspDebugScreenInit();
        pspDebugScreenPrintf("ERROR: Put assets/test_a.pmap next to EBOOT.PBP.\n");
        sceKernelDelayThread(5000000);
        sceKernelExitGame();
        return 0;
    }

    sceCtrlSetSamplingCycle(0);
    sceCtrlSetSamplingMode(PSP_CTRL_MODE_ANALOG);

    void *fbp0 = guGetStaticVramBuffer(BUF_WIDTH, SCR_HEIGHT, GU_PSM_8888);
    void *fbp1 = guGetStaticVramBuffer(BUF_WIDTH, SCR_HEIGHT, GU_PSM_8888);
    void *zbp  = guGetStaticVramBuffer(BUF_WIDTH, SCR_HEIGHT, GU_PSM_4444);

    sceGuInit();
    sceGuStart(GU_DIRECT, dlist);
    sceGuDrawBuffer(GU_PSM_8888, fbp0, BUF_WIDTH);
    sceGuDispBuffer(SCR_WIDTH, SCR_HEIGHT, fbp1, BUF_WIDTH);
    sceGuDepthBuffer(zbp, BUF_WIDTH);
    sceGuOffset(2048 - (SCR_WIDTH / 2), 2048 - (SCR_HEIGHT / 2));
    sceGuViewport(2048, 2048, SCR_WIDTH, SCR_HEIGHT);
    sceGuDepthRange(65535, 0);
    sceGuScissor(0, 0, SCR_WIDTH, SCR_HEIGHT);
    sceGuEnable(GU_SCISSOR_TEST);
    sceGuDepthFunc(GU_GEQUAL);
    sceGuEnable(GU_DEPTH_TEST);
    sceGuEnable(GU_CLIP_PLANES);
    sceGuShadeModel(GU_SMOOTH);
    sceGuDisable(GU_CULL_FACE);
    sceGuEnable(GU_TEXTURE_2D);
    sceGuEnable(GU_FOG);
    sceGuDisplay(GU_TRUE);
    sceGuFinish();
    sceGuSync(0, 0);

    float px = 0.0f, py = 1.6f, pz = 5.0f, yaw = 0.0f;
    SceCtrlData pad;

    while (!exit_request) {
        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons & PSP_CTRL_START) break;

        if (pad.Buttons & (PSP_CTRL_LTRIGGER | PSP_CTRL_SQUARE)) yaw += 0.04f;
        if (pad.Buttons & (PSP_CTRL_RTRIGGER | PSP_CTRL_CIRCLE)) yaw -= 0.04f;

        float ax = ((int)pad.Lx - 128) / 128.0f;
        float ay = ((int)pad.Ly - 128) / 128.0f;
        if (fabsf(ax) < 0.15f) ax = 0.0f;
        if (fabsf(ay) < 0.15f) ay = 0.0f;

        float fx = -sinf(yaw), fz = -cosf(yaw);
        float rx =  cosf(yaw), rz = -sinf(yaw);
        float speed = 0.14f;
        px += (fx * (-ay) + rx * ax) * speed;
        pz += (fz * (-ay) + rz * ax) * speed;

        for (uint32_t i = 0; i < map.hdr.trigger_count; i++) {
            PmapTrigger *tr = &map.triggers[i];
            if (px >= tr->min[0] && px <= tr->max[0] &&
                py >= tr->min[1] && py <= tr->max[1] &&
                pz >= tr->min[2] && pz <= tr->max[2]) {
                char next_path[32];
                float sx = tr->spawn_pos[0];
                float sy = tr->spawn_pos[1];
                float sz = tr->spawn_pos[2];
                float syaw = tr->spawn_yaw;
                memcpy(next_path, tr->target_map, sizeof(next_path));
                next_path[sizeof(next_path) - 1] = '\0';
                if (load_map(next_path, &map)) {
                    px = sx; py = sy; pz = sz; yaw = syaw;
                }
                break;
            }
        }

        sceGuStart(GU_DIRECT, dlist);
        sceGuClearColor(map.hdr.fog_color);
        sceGuClearDepth(0);
        sceGuClear(GU_COLOR_BUFFER_BIT | GU_DEPTH_BUFFER_BIT);
        sceGuFog(map.hdr.fog_near, map.hdr.fog_far, map.hdr.fog_color);

        sceGumMatrixMode(GU_PROJECTION);
        sceGumLoadIdentity();
        sceGumPerspective(65.0f, 16.0f / 9.0f, 0.2f, 60.0f);

        sceGumMatrixMode(GU_VIEW);
        sceGumLoadIdentity();
        ScePspFVector3 eye = { px, py, pz };
        ScePspFVector3 at  = { px + fx, py, pz + fz };
        ScePspFVector3 up  = { 0.0f, 1.0f, 0.0f };
        sceGumLookAt(&eye, &at, &up);

        sceGumMatrixMode(GU_MODEL);
        sceGumLoadIdentity();

        sceGuTexMode(GU_PSM_8888, 0, 0, 0);
        sceGuTexFlush();
        sceGuTexImage(0, map.hdr.tex_width, map.hdr.tex_height,
                      map.hdr.tex_width, map.tex);
        sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
        sceGuTexFilter(GU_NEAREST, GU_NEAREST);
        sceGuTexWrap(GU_REPEAT, GU_REPEAT);

        sceGumDrawArray(GU_TRIANGLES,
                        GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D,
                        (int)map.hdr.vertex_count, 0, map.verts);

        sceGuFinish();
        sceGuSync(0, 0);
        sceDisplayWaitVblankStart();
        sceGuSwapBuffers();
    }

    free_map(&map);
    sceGuTerm();
    sceKernelExitGame();
    return 0;
}

