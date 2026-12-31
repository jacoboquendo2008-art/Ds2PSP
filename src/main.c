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
#include "map_swap.h"
#include "equip_hud.h"
#include "player_anim.h"
#include "char_create.h"
#include "opening_feel.h"
#include "title_audio.h"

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

static ColorVert __attribute__((aligned(16))) player_box[36] = {
    { 0xFFCC5533u, -0.22f, 0.00f,  0.16f }, { 0xFFCC5533u,  0.22f, 0.00f,  0.16f }, { 0xFFEE8855u,  0.22f, 1.10f,  0.16f },
    { 0xFFCC5533u, -0.22f, 0.00f,  0.16f }, { 0xFFEE8855u,  0.22f, 1.10f,  0.16f }, { 0xFFEE8855u, -0.22f, 1.10f,  0.16f },
    { 0xFF883322u,  0.22f, 0.00f, -0.16f }, { 0xFF883322u, -0.22f, 0.00f, -0.16f }, { 0xFFCC6644u, -0.22f, 1.10f, -0.16f },
    { 0xFF883322u,  0.22f, 0.00f, -0.16f }, { 0xFFCC6644u, -0.22f, 1.10f, -0.16f }, { 0xFFCC6644u,  0.22f, 1.10f, -0.16f },
    { 0xFFAA4028u, -0.22f, 0.00f, -0.16f }, { 0xFFAA4028u, -0.22f, 0.00f,  0.16f }, { 0xFFDD7044u, -0.22f, 1.10f,  0.16f },
    { 0xFFAA4028u, -0.22f, 0.00f, -0.16f }, { 0xFFDD7044u, -0.22f, 1.10f,  0.16f }, { 0xFFDD7044u, -0.22f, 1.10f, -0.16f },
    { 0xFFAA4028u,  0.22f, 0.00f,  0.16f }, { 0xFFAA4028u,  0.22f, 0.00f, -0.16f }, { 0xFFDD7044u,  0.22f, 1.10f, -0.16f },
    { 0xFFAA4028u,  0.22f, 0.00f,  0.16f }, { 0xFFDD7044u,  0.22f, 1.10f, -0.16f }, { 0xFFDD7044u,  0.22f, 1.10f,  0.16f },
    { 0xFFDDDDDDu, -0.22f, 1.10f,  0.16f }, { 0xFFDDDDDDu,  0.22f, 1.10f,  0.16f }, { 0xFFFFFFFFu,  0.22f, 1.10f, -0.16f },
    { 0xFFDDDDDDu, -0.22f, 1.10f,  0.16f }, { 0xFFFFFFFFu,  0.22f, 1.10f, -0.16f }, { 0xFFFFFFFFu, -0.22f, 1.10f, -0.16f },
    { 0xFF221111u, -0.22f, 0.00f, -0.16f }, { 0xFF221111u,  0.22f, 0.00f, -0.16f }, { 0xFF221111u,  0.22f, 0.00f,  0.16f },
    { 0xFF221111u, -0.22f, 0.00f, -0.16f }, { 0xFF221111u,  0.22f, 0.00f,  0.16f }, { 0xFF221111u, -0.22f, 0.00f,  0.16f }
};

static PmapVertex *player_tex_verts = NULL;
static uint8_t *player_tex = NULL;
static uint32_t player_tex_size = 0;
static uint32_t player_vert_count = 36;

static void load_player_mesh(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return;
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x48534D50u && hdr[1] == 2u && hdr[2] > 0u && hdr[3] > 0u) {
        size_t vbytes = (size_t)hdr[2] * sizeof(PmapVertex);
        size_t tbytes = (size_t)hdr[3] * (size_t)hdr[3] * 4u;
        PmapVertex *vb = (PmapVertex *)memalign(16, vbytes);
        uint8_t *tb = (uint8_t *)memalign(16, tbytes);
        if (vb && tb && fread(vb, 1, vbytes, fp) == vbytes && fread(tb, 1, tbytes, fp) == tbytes) {
            player_tex_verts = vb;
            player_tex = tb;
            player_tex_size = hdr[3];
            player_vert_count = hdr[2];
            sceKernelDcacheWritebackInvalidateAll();
        } else {
            if (vb) free(vb);
            if (tb) free(tb);
        }
    }
    fclose(fp);
}

typedef struct {
    uint8_t *raw;
    PmapHeader hdr;
    PmapVertex *verts;
    float *col_tris;
    PmapBatch *batches;
    uint8_t *tex_base;
} LoadedMap;

static int exit_callback(int a, int b, void *c) {
    (void)a; (void)b; (void)c;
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
    if ((long)sizeof(PmapHeader) >= sz) { fclose(fp); return 0; }
    uint8_t *buf = (uint8_t *)memalign(16, (size_t)sz);
    if (!buf) { fclose(fp); return 0; }
    size_t got = fread(buf, 1, (size_t)sz, fp);
    fclose(fp);
    if (got != (size_t)sz) { free(buf); return 0; }
    PmapHeader hdr;
    memcpy(&hdr, buf, sizeof(hdr));
    if (hdr.magic != PMAP_MAGIC || hdr.version != PMAP_VERSION) { free(buf); return 0; }
    m->raw = buf;
    m->hdr = hdr;
    m->verts = (PmapVertex *)(buf + hdr.vertex_offset);
    m->col_tris = (float *)(buf + hdr.col_offset);
    m->batches = (PmapBatch *)(buf + hdr.batch_offset);
    m->tex_base = buf + hdr.tex_offset;
    sceKernelDcacheWritebackInvalidateAll();
    return 1;
}

static int load_spawn(const char *path, float *px, float *py, float *pz, float *yaw) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return 0;
    float v[4];
    int ok = (fread(v, sizeof(float), 4, fp) == 4);
    fclose(fp);
    if (ok) { *px = v[0]; *py = v[1]; *pz = v[2]; *yaw = v[3]; }
    return ok;
}

static void save_spawn(const char *path, float px, float py, float pz, float yaw) {
    FILE *fp = fopen(path, "wb");
    if (!fp) return;
    float v[4] = { px, py, pz, yaw };
    fwrite(v, sizeof(float), 4, fp);
    fclose(fp);
}

static int sample_floor_y(const LoadedMap *m, float x, float z, float ref_y, float step_up, float *out_y) {
    int found = 0;
    float best_y = -1e9f;
    float max_y = ref_y + step_up;
    const float *t = m->col_tris;
    for (uint32_t i = 0; i != m->hdr.col_tri_count; i++, t += 9) {
        float x0 = t[0], x1 = t[3], x2 = t[6];
        float minx = x0 < x1 ? (x0 < x2 ? x0 : x2) : (x1 < x2 ? x1 : x2);
        if (x < minx - 0.15f) continue;
        float maxx = x0 > x1 ? (x0 > x2 ? x0 : x2) : (x1 > x2 ? x1 : x2);
        if (x > maxx + 0.15f) continue;
        float z0 = t[2], z1 = t[5], z2 = t[8];
        float minz = z0 < z1 ? (z0 < z2 ? z0 : z2) : (z1 < z2 ? z1 : z2);
        if (z < minz - 0.15f) continue;
        float maxz = z0 > z1 ? (z0 > z2 ? z0 : z2) : (z1 > z2 ? z1 : z2);
        if (z > maxz + 0.15f) continue;
        float y0 = t[1], y1 = t[4], y2 = t[7];
        float denom = (z1 - z2) * (x0 - x2) + (x2 - x1) * (z0 - z2);
        if (0.00001f > fabsf(denom)) continue;
        float a = ((z1 - z2) * (x - x2) + (x2 - x1) * (z - z2)) / denom;
        float b = ((z2 - z0) * (x - x2) + (x0 - x2) * (z - z2)) / denom;
        float c = 1.0f - a - b;
        if (a >= -0.05f && b >= -0.05f && c >= -0.05f) {
            float hy = a * y0 + b * y1 + c * y2;
            if (max_y >= hy && hy > best_y) {
                best_y = hy;
                found = 1;
            }
        }
    }
    if (found) *out_y = best_y;
    return found;
}

static void pick_best_spawn(const LoadedMap *m, float *sx, float *sy, float *sz) {
    float best_area = -1.0f;
    for (uint32_t i = 0; i != m->hdr.col_tri_count; i++) {
        const float *t = m->col_tris + i * 9;
        float area = fabsf((t[3] - t[0]) * (t[8] - t[2]) - (t[6] - t[0]) * (t[5] - t[2]));
        if (area > best_area) {
            best_area = area;
            *sx = (t[0] + t[3] + t[6]) / 3.0f;
            *sy = (t[1] + t[4] + t[7]) / 3.0f;
            *sz = (t[2] + t[5] + t[8]) / 3.0f;
        }
    }
}

typedef struct {
    float u, v;
    uint32_t color;
    float x, y, z;
} __attribute__((aligned(4))) UiVert;

static uint8_t *title_bg = NULL;
static uint8_t *title_logo = NULL;
static uint32_t title_logo_w = 400;
static uint32_t title_logo_h = 52;

static void load_title_pack(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return;
    uint32_t hdr[8];
    if (fread(hdr, 4, 8, fp) == 8 && hdr[0] == 0x4C545450u && hdr[1] == 1u) {
        size_t bg_bytes = (size_t)hdr[2] * (size_t)hdr[3] * 4u;
        size_t lg_bytes = (size_t)hdr[4] * (size_t)hdr[5] * 4u;
        uint8_t *bg = (uint8_t *)memalign(16, bg_bytes);
        uint8_t *lg = (uint8_t *)memalign(16, lg_bytes);
        if (bg && lg && fread(bg, 1, bg_bytes, fp) == bg_bytes && fread(lg, 1, lg_bytes, fp) == lg_bytes) {
            title_bg = bg;
            title_logo = lg;
            title_logo_w = hdr[6];
            title_logo_h = hdr[7];
            sceKernelDcacheWritebackInvalidateAll();
        } else {
            if (bg) free(bg);
            if (lg) free(lg);
        }
    }
    fclose(fp);
}

static void free_title_pack(void) {
    if (title_bg) { free(title_bg); title_bg = NULL; }
    if (title_logo) { free(title_logo); title_logo = NULL; }
}

static void draw_ui_quad(float x, float y, float w, float h, float u1, float v1, uint32_t col) {
    UiVert *q = (UiVert *)sceGuGetMemory(2 * sizeof(UiVert));
    q[0].u = 0.0f; q[0].v = 0.0f; q[0].color = col; q[0].x = x;     q[0].y = y;     q[0].z = 0.0f;
    q[1].u = u1;   q[1].v = v1;   q[1].color = col; q[1].x = x + w; q[1].y = y + h; q[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, q);
}

static int g_cam_idx = 0, g_inv_x = 1, g_fog = 1, g_fly = 0;
static uint8_t *title_ui = NULL;

static void load_title_ui(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return;
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, fp) == 4 && hdr[0] == 0x49555450u && hdr[1] == 1u) {
        size_t bytes = 512u * 512u * 4u;
        uint8_t *buf = (uint8_t *)memalign(16, bytes);
        if (buf && fread(buf, 1, bytes, fp) == bytes) {
            title_ui = buf;
            sceKernelDcacheWritebackInvalidateAll();
        } else if (buf) {
            free(buf);
        }
    }
    fclose(fp);
}

static void draw_ui_row(int row, float cx, float y, uint32_t col) {
    if (!title_ui) return;
    float v0 = (float)(row * 32);
    float v1 = v0 + 32.0f;
    float w = 320.0f;
    float x = cx - w * 0.5f;
    UiVert *q = (UiVert *)sceGuGetMemory(2 * sizeof(UiVert));
    q[0].u = 96.0f;  q[0].v = v0; q[0].color = col; q[0].x = x;     q[0].y = y;         q[0].z = 0.0f;
    q[1].u = 416.0f; q[1].v = v1; q[1].color = col; q[1].x = x + w; q[1].y = y + 24.0f; q[1].z = 0.0f;
    sceGuDrawArray(GU_SPRITES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_2D, 2, 0, q);
}

static void load_settings(const char *path) {
    FILE *fp = fopen(path, "rb");
    int v[4];
    if (fp) {
        if (fread(v, 4, 4, fp) == 4) {
            g_cam_idx = (v[0] >= 0 && v[0] <= 2) ? v[0] : 0;
            g_inv_x   = v[1] ? 1 : 0;
            g_fog     = v[2] ? 1 : 0;
            g_fly     = v[3] ? 1 : 0;
        }
        fclose(fp);
    }
}

static void save_settings(const char *path) {
    FILE *fp = fopen(path, "wb");
    int v[4] = { g_cam_idx, g_inv_x, g_fog, g_fly };
    if (fp) {
        fwrite(v, 4, 4, fp);
        fclose(fp);
    }
}

static int run_title_screen(void **fbp0, void **fbp1, int has_save) {
    load_title_ui("assets/title_ui.bin");
    int st = 0, sel = has_save ? 0 : 1, osel = 0, cd = 15;
    unsigned int tick = 0;
    SceCtrlData pad;
    sceCtrlPeekBufferPositive(&pad, 1);
    unsigned int prev = pad.Buttons;

    while (!exit_request) {
        sceCtrlPeekBufferPositive(&pad, 1);
        unsigned int pr = pad.Buttons & ~prev;
        prev = pad.Buttons;
        if (cd > 0) { cd--; pr = 0; }

        if (st == 0) {
            if (pr & (PSP_CTRL_START | PSP_CTRL_CROSS)) { st = 1; cd = 12; }
        } else if (st == 1) {
            if (pr & PSP_CTRL_UP) {
                sel = (sel + 3) % 4;
                if (sel == 0 && !has_save) sel = 3;
            }
            if (pr & PSP_CTRL_DOWN) {
                sel = (sel + 1) % 4;
                if (sel == 0 && !has_save) sel = 1;
            }
            if (pr & PSP_CTRL_CIRCLE) { st = 0; cd = 10; }
            if (pr & (PSP_CTRL_CROSS | PSP_CTRL_START)) {
                if (sel == 0 && has_save) { if (title_ui) { free(title_ui); title_ui = NULL; } return 0; }
                if (sel == 1)             { if (title_ui) { free(title_ui); title_ui = NULL; } return 1; }
                if (sel == 2)             { st = 2; osel = 0; cd = 10; }
                if (sel == 3)             { st = 3; cd = 10; }
            }
        } else if (st == 2) {
            if (pr & PSP_CTRL_UP)   osel = (osel + 4) % 5;
            if (pr & PSP_CTRL_DOWN) osel = (osel + 1) % 5;
            int d = (pr & PSP_CTRL_LEFT) ? -1 : ((pr & (PSP_CTRL_RIGHT | PSP_CTRL_CROSS)) ? 1 : 0);
            if (d != 0) {
                if (osel == 0) g_cam_idx = (g_cam_idx + d + 3) % 3;
                if (osel == 1) g_inv_x   = !g_inv_x;
                if (osel == 2) g_fog     = !g_fog;
                if (osel == 3) g_fly     = !g_fly;
                if (osel == 4 && (pr & PSP_CTRL_CROSS)) {
                    save_settings("assets/settings.cfg");
                    st = 1; cd = 10;
                }
            }
            if (pr & (PSP_CTRL_CIRCLE | PSP_CTRL_START)) {
                save_settings("assets/settings.cfg");
                st = 1; cd = 10;
            }
        } else if (st == 3) {
            if (pr & (PSP_CTRL_CIRCLE | PSP_CTRL_CROSS | PSP_CTRL_START)) {
                st = 1; cd = 10;
            }
        }

        sceGuStart(GU_DIRECT, dlist);
        sceGuClearColor(0xFF000000u);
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

        if (title_bg) {
            sceGuTexFlush();
            sceGuTexImage(0, 512, 512, 512, title_bg);
            draw_ui_quad(0.0f, 0.0f, 480.0f, 272.0f, 480.0f, 272.0f, 0xFFFFFFFFu);
        }
        if (title_logo) {
            unsigned int pu = (unsigned int)(225.0f + 30.0f * sinf((float)tick * 0.05f));
            float lx = (480.0f - (float)title_logo_w) * 0.5f;
            float ly = (st == 0) ? 74.0f : 26.0f;
            sceGuTexFlush();
            sceGuTexImage(0, 512, 64, 512, title_logo);
            draw_ui_quad(lx, ly, (float)title_logo_w, (float)title_logo_h, (float)title_logo_w, (float)title_logo_h, (pu << 24) | 0x00FFFFFFu);
        }
        if (title_ui) {
            sceGuTexFlush();
            sceGuTexImage(0, 512, 512, 512, title_ui);
            uint32_t hi = 0xFFFFD888u;
            uint32_t nm = 0xB8E0D6C8u;
            uint32_t dm = 0x55888888u;
            if (st == 0) {
                if ((tick / 28u) % 2u == 0u) draw_ui_row(0, 240.0f, 178.0f, hi);
            } else if (st == 1) {
                for (int i = 0; i < 4; i++) {
                    uint32_t c = (i == 0 && !has_save) ? dm : ((i == sel) ? hi : nm);
                    draw_ui_row(1 + i, 240.0f, 108.0f + (float)i * 25.0f, c);
                }
            } else if (st == 2) {
                draw_ui_row(5 + g_cam_idx,         240.0f,  98.0f, (osel == 0) ? hi : nm);
                draw_ui_row(g_inv_x ? 9 : 8,       240.0f, 122.0f, (osel == 1) ? hi : nm);
                draw_ui_row(g_fog ? 10 : 11,       240.0f, 146.0f, (osel == 2) ? hi : nm);
                draw_ui_row(g_fly ? 13 : 12,       240.0f, 170.0f, (osel == 3) ? hi : nm);
                draw_ui_row(14,                    240.0f, 194.0f, (osel == 4) ? hi : nm);
            } else if (st == 3) {
                draw_ui_row(4,  240.0f, 118.0f, hi);
                draw_ui_row(15, 240.0f, 152.0f, nm);
            }
        }

        sceGuDisable(GU_BLEND);
        sceGuEnable(GU_DEPTH_TEST);
        if (g_fog) sceGuEnable(GU_FOG);
        sceGuFinish();
        sceGuSync(0, 0);

        sceDisplayWaitVblankStart();
        void *tmp = *fbp0;
        *fbp0 = *fbp1;
        *fbp1 = tmp;
        sceGuSwapBuffers();
        tick++;
    }
    if (title_ui) { free(title_ui); title_ui = NULL; }
    return 1;
}

#include "cutscene.h"

int main(void) {
    setup_callbacks();
    pspDebugScreenInit();
    LoadedMap map;
    memset(&map, 0, sizeof(map));
    unload_pmap_raw((void **)&map.raw, &map, sizeof(map));
    const char *start_map = "assets/m10_02_corridor.pmap";
    if (!load_map(start_map, &map)) {
        pspDebugScreenPrintf("ERROR: Failed to load PMAP v2 %s\n", start_map);
        sceKernelDelayThread(5000000);
        sceKernelExitGame();
        return 0;
    }
    sceCtrlSetSamplingCycle(0);
    load_player_mesh("assets/player_f.pmsh");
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
    sceGuFog(map.hdr.fog_near, map.hdr.fog_far, map.hdr.fog_color);
    sceGuDisplay(GU_TRUE);
    sceGuFinish();
    sceGuSync(0, 0);

        int has_save = 0;
    { FILE *sf = fopen("assets/spawn.cfg", "rb"); if (sf) { has_save = 1; fclose(sf); } }
    load_settings("assets/settings.cfg"); load_title_pack("assets/title.pttl");
    title_bgm_start();
    int menu_choice = run_title_screen(&fbp0, &fbp1, has_save);
    title_bgm_stop();
    if (menu_choice == 1) play_prologue_cutscene(&fbp0, &fbp1);
    free_title_pack();
    float spawn_x = 0.0f, spawn_y = 2.0f, spawn_z = -20.0f;
    pick_best_spawn(&map, &spawn_x, &spawn_y, &spawn_z);
    spawn_x = 119.93f; spawn_y = -6.50f; spawn_z = -83.66f;
    float px = spawn_x, py = spawn_y, pz = spawn_z, vy = 0.0f, cam_yaw = 0.0f, player_yaw = cam_yaw;
    size_t tex_stride = (size_t)map.hdr.tex_size * (size_t)map.hdr.tex_size * 4u;

    int walk_mode = g_fly ? 0 : 1;
    unsigned int prev_buttons = 0;
    SceCtrlData pad;
    while (!exit_request) {
        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons & PSP_CTRL_START) break;
        if ((pad.Buttons & PSP_CTRL_SELECT) && !(prev_buttons & PSP_CTRL_SELECT)) {
            walk_mode = !walk_mode;
            vy = 0.0f;
        }
        prev_buttons = pad.Buttons;
        if (pad.Buttons & (PSP_CTRL_LTRIGGER | PSP_CTRL_SQUARE)) cam_yaw += g_inv_x ? -0.045f : 0.045f;
        if (pad.Buttons & (PSP_CTRL_RTRIGGER | PSP_CTRL_CIRCLE)) cam_yaw -= g_inv_x ? -0.045f : 0.045f;

        float ax = ((int)pad.Lx - 128) / 128.0f;
        float ay = ((int)pad.Ly - 128) / 128.0f;
        if (0.15f > fabsf(ax)) ax = 0.0f;
        if (0.15f > fabsf(ay)) ay = 0.0f;

        float fx = -sinf(cam_yaw), fz = -cosf(cam_yaw), rx = cosf(cam_yaw), rz = -sinf(cam_yaw);
        float move_speed = walk_mode ? 0.16f : 0.30f;
        float mx = fx * (-ay) + rx * ax;
        float mz = fz * (-ay) + rz * ax;
        px += mx * move_speed;
        pz += mz * move_speed;
        if (mx * mx + mz * mz > 0.0004f) player_yaw = atan2f(-mx, -mz);

        if (walk_mode) {
            float floor_y = py;
            if (sample_floor_y(&map, px, pz, py, 1.25f, &floor_y)) {
                if (py - floor_y > 0.15f) {
                    vy -= 0.02f;
                    py += vy;
                    if (floor_y > py) { py = floor_y; vy = 0.0f; }
                } else {
                    py = floor_y;
                    vy = 0.0f;
                }
            } else {
                vy -= 0.02f;
                py += vy;
                if (spawn_y - 18.0f > py) {
                    px = spawn_x;
                    py = spawn_y;
                    pz = spawn_z;
                    vy = 0.0f;
                }
            }
        } else {
            if (pad.Buttons & PSP_CTRL_UP) py += 0.25f;
            if (pad.Buttons & PSP_CTRL_DOWN) py -= 0.25f;
        }

        float cd=(g_cam_idx==0)?1.6f:((g_cam_idx==1)?2.4f:3.2f); float cam_x=px-fx*cd, cam_y=py+cd*0.625f, cam_z=pz-fz*cd;
        sceGuStart(GU_DIRECT, dlist);
        sceGuClearColor(map.hdr.fog_color);
        sceGuClearDepth(0);
        sceGuClear(GU_COLOR_BUFFER_BIT | GU_DEPTH_BUFFER_BIT);
        sceGumMatrixMode(GU_PROJECTION);
        sceGumLoadIdentity();
        sceGumPerspective(65.0f, 16.0f / 9.0f, 0.2f, 250.0f);
        sceGumMatrixMode(GU_VIEW);
        sceGumLoadIdentity();
        ScePspFVector3 eye = { cam_x, cam_y, cam_z };
        ScePspFVector3 at  = { px, py + 0.9f, pz };
        ScePspFVector3 up  = { 0.0f, 1.0f, 0.0f };
        sceGumLookAt(&eye, &at, &up);
        sceGumMatrixMode(GU_MODEL);
        sceGumLoadIdentity();

        sceGuEnable(GU_TEXTURE_2D);
        sceGuTexMode(GU_PSM_8888, 0, 0, 0);
        sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
        sceGuTexFilter(GU_LINEAR, GU_LINEAR);
        sceGuTexWrap(GU_REPEAT, GU_REPEAT);

        for (uint32_t b = 0; b != map.hdr.batch_count; b++) {
            PmapBatch batch = map.batches[b];

            uint32_t tidx = (map.hdr.tex_count > batch.tex_index) ? batch.tex_index : 0u;
            sceGuTexFlush();
            sceGuTexImage(0, (int)map.hdr.tex_size, (int)map.hdr.tex_size, (int)map.hdr.tex_size, map.tex_base + (size_t)tidx * tex_stride);
            uint32_t offset = 0;
            while (batch.vertex_count > offset) {
                uint32_t rem = batch.vertex_count - offset;
                uint32_t chunk = (rem > 3000u) ? 3000u : rem;
                sceGumDrawArray(GU_TRIANGLES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D, (int)chunk, 0, map.verts + batch.start_vertex + offset);
                offset += chunk;
            }
        }

        sceGuDisable(GU_TEXTURE_2D);
        ScePspFVector3 ppos = { px, py, pz };
        sceGumTranslate(&ppos);
        sceGumRotateY(player_yaw);
        static int g_in_majula = 0;
        if (!g_in_majula) {
            float mdx = px - (-367.00f);
            float mdz = pz - (166.78f);
            if (mdx * mdx + mdz * mdz <= 144.0f) {
                unload_pmap_raw((void **)&map.raw, &map, sizeof(map));
                if (load_map("assets/m10_04.pmap", &map)) {
                    g_in_majula = 1;
                    px = -16.61f;
                    py = -9.20f;
                    pz = -91.80f;
                    vy = 0.0f;
                }
            }
        }
        static int g_hut_cc_done = 0;
        float hdx = px - (-55.22f);
        float hdz = pz - (-4.61f);
        int g_near_hut = (hdx * hdx + hdz * hdz <= 36.0f);
        if (!g_hut_cc_done && g_near_hut && (pad.Buttons & PSP_CTRL_CROSS)) {
            g_hut_cc_done = 1;
            run_char_creation(&fbp0, &fbp1);
        }
        update_player_anim(player_tex_verts, 5394u, &pad);
        if (player_tex_verts && player_tex) {
            sceGuEnable(GU_TEXTURE_2D);
            sceGuTexMode(GU_PSM_8888, 0, 0, 0);
            sceGuTexFunc(GU_TFX_MODULATE, GU_TCC_RGBA);
            sceGuTexFilter(GU_LINEAR, GU_LINEAR);
            sceGuTexWrap(GU_CLAMP, GU_CLAMP);
            sceGuTexFlush();
            sceGuTexImage(0, (int)player_tex_size, (int)player_tex_size, (int)player_tex_size, player_tex);
            for (uint32_t po = 0; player_vert_count > po; po += 3000u) {
                uint32_t pr = player_vert_count - po;
                uint32_t pc = (pr > 3000u) ? 3000u : pr;
                sceGumDrawArray(GU_TRIANGLES, GU_TEXTURE_32BITF | GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D, (int)pc, 0, player_tex_verts + po);
            }
        } else {
            sceGumDrawArray(GU_TRIANGLES, GU_COLOR_8888 | GU_VERTEX_32BITF | GU_TRANSFORM_3D, 36, 0, player_box);
        }
        draw_opening_banner_and_prompt(g_near_hut, g_hut_cc_done);
        draw_ds2_hud(pad.Buttons);
        sceGuFinish();
        sceGuSync(0, 0);

        pspDebugScreenSetOffset((int)fbp0);
        pspDebugScreenSetXY(0, 0);
        pspDebugScreenPrintf("%s | batches=%u | tex=%ux%u | SELECT=fly", walk_mode ? "WALK" : "FLY ", (unsigned int)map.hdr.batch_count, (unsigned int)map.hdr.tex_size, (unsigned int)map.hdr.tex_size);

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
