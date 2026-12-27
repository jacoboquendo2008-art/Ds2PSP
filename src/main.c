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
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) ColorVert;

static ColorVert __attribute__((aligned(16))) ref_tri[3] = {
    { 0xFF0000FFu, -1.5f, 0.5f, 2.0f },
    { 0xFF00FF00u,  1.5f, 0.5f, 2.0f },
    { 0xFF00FFFFu,  0.0f, 3.0f, 2.0f }
};

typedef struct {
    uint8_t *raw;
    long file_size;
    PmapHeader hdr;
    PmapVertex *verts;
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

static int load_map(const char *path, LoadedMap *m) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return 0;

    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if ((long)sizeof(PmapHeader) >= sz) {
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

    m->raw = buf;
    m->file_size = sz;
    m->hdr = hdr;
    m->verts = (PmapVertex *)(buf + hdr.vertex_offset);
    sceKernelDcacheWritebackInvalidateAll();
    return 1;
}

int main(void) {
    setup_callbacks();
    pspDebugScreenInit();

    LoadedMap map;
    memset(&map, 0, sizeof(map));
    if (!load_map("assets/test_a.pmap", &map)) {
        pspDebugScreenPrintf("ERROR: Failed to load assets/test_a.pmap\n");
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
    sceGuDisable(GU_TEXTURE_2D);
    sceGuDisable(GU_FOG);
    sceGuDisplay(GU_TRUE);
    sceGuFinish();
    sceGuSync(0, 0);

    float px = 0.0f, py = 2.0f, pz = 8.0f, yaw = 0.0f;
    SceCtrlData pad;

    while (!exit_request) {
        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons & PSP_CTRL_START) break;

        if (pad.Buttons & (PSP_CTRL_LTRIGGER | PSP_CTRL_SQUARE)) yaw += 0.04f;
        if (pad.Buttons & (PSP_CTRL_RTRIGGER | PSP_CTRL_CIRCLE)) yaw -= 0.04f;
        if (pad.Buttons & PSP_CTRL_UP)   py += 0.30f;
        if (pad.Buttons & PSP_CTRL_DOWN) py -= 0.30f;

        float ax = ((int)pad.Lx - 128) / 128.0f;
        float ay = ((int)pad.Ly - 128) / 128.0f;
        if (0.15f > fabsf(ax)) ax = 0.0f;
        if (0.15f > fabsf(ay)) ay = 0.0f;

        float fx = -sinf(yaw), fz = -cosf(yaw);
        float rx =  cosf(yaw), rz = -sinf(yaw);
        float speed = 0.30f;
        px += (fx * (-ay) + rx * ax) * speed;
        pz += (fz * (-ay) + rz * ax) * speed;

        sceGuStart(GU_DIRECT, dlist);
        sceGuClearColor(0xFF8C623E);
        sceGuClearDepth(0);
        sceGuClear(GU_COLOR_BUFFER_BIT | GU_DEPTH_BUFFER_BIT);

        sceGumMatrixMode(GU_PROJECTION);
        sceGumLoadIdentity();
        sceGumPerspective(65.0f, 16.0f / 9.0f, 0.2f, 250.0f);

        sceGumMatrixMode(GU_VIEW);
        sceGumLoadIdentity();
        ScePspFVector3 eye = { px, py, pz };
        ScePspFVector3 at  = { px + fx, py, pz + fz };
        ScePspFVector3 up  = { 0.0f, 1.0f, 0.0f };
        sceGumLookAt(&eye, &at, &up);

        sceGumMatrixMode(GU_MODEL);
        sceGumLoadIdentity();

        /* 1) Known-good RGB reference triangle at (0, 0.5..3.0, 2.0) */
        sceGumDrawArray(GU_TRIANGLES,
                        GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D,
                        3, 0, ref_tri);

        /* 2) Untextured shaded PMAP mesh in 3000-vertex batches */
        uint32_t total = map.hdr.vertex_count;
        uint32_t offset = 0;
        while (total > offset) {
            uint32_t rem = total - offset;
            uint32_t batch = (rem > 3000u) ? 3000u : rem;
            sceGumDrawArray(GU_TRIANGLES,
                            GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D,
                            (int)batch, 0, map.verts + offset);
            offset += batch;
        }

        sceGuFinish();
        sceGuSync(0, 0);

        pspDebugScreenSetOffset((int)fbp0);
        pspDebugScreenSetXY(0, 0);
        pspDebugScreenPrintf("bytes=%ld verts=%u v0=(%.2f,%.2f,%.2f) cam=(%.1f,%.1f,%.1f)",
                             map.file_size,
                             (unsigned int)map.hdr.vertex_count,
                             map.verts[0].x, map.verts[0].y, map.verts[0].z,
                             px, py, pz);

        sceDisplayWaitVblankStart();
        void *tmp = fbp0;
        fbp0 = fbp1;
        fbp1 = tmp;
        sceGuSwapBuffers();
    }

    if (map.raw) free(map.raw);
    sceGuTerm();
    sceKernelExitGame();
    return 0;
}
