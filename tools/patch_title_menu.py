p = r"C:\dev\ds2psp\src\main.c"
s = open(p, "r").read().replace("\r\n", "\n")

new_block = """typedef struct {
    int cam_dist_idx;
    int invert_cam_x;
    int enable_fog;
    int start_fly;
} GameSettings;

static GameSettings g_settings = { 0, 0, 1, 0 };

static void load_settings(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (!fp) return;
    int v[4];
    if (fread(v, sizeof(int), 4, fp) == 4) {
        g_settings.cam_dist_idx = (v[0] >= 0 && v[0] <= 2) ? v[0] : 0;
        g_settings.invert_cam_x = v[1] ? 1 : 0;
        g_settings.enable_fog   = v[2] ? 1 : 0;
        g_settings.start_fly    = v[3] ? 1 : 0;
    }
    fclose(fp);
}

static void save_settings(const char *path) {
    FILE *fp = fopen(path, "wb");
    if (!fp) return;
    int v[4] = {
        g_settings.cam_dist_idx,
        g_settings.invert_cam_x,
        g_settings.enable_fog,
        g_settings.start_fly
    };
    fwrite(v, sizeof(int), 4, fp);
    fclose(fp);
}

static int run_title_screen(void **fbp0, void **fbp1, int has_save) {
    int stage = 0;
    int sel = has_save ? 0 : 1;
    int opt_sel = 0;
    int cooldown = 15;
    unsigned int tick = 0;
    const char *cam_labels[3] = { "CLOSE (1.6m)", "MEDIUM (2.4m)", "FAR (3.2m)" };
    SceCtrlData pad;
    sceCtrlPeekBufferPositive(&pad, 1);
    unsigned int prev = pad.Buttons;

    while (!exit_request) {
        sceCtrlPeekBufferPositive(&pad, 1);
        unsigned int pressed = pad.Buttons & ~prev;
        prev = pad.Buttons;
        if (cooldown > 0) {
            cooldown--;
            pressed = 0;
        }

        if (stage == 0) {
            if (pressed & (PSP_CTRL_START | PSP_CTRL_CROSS)) {
                stage = 1;
                cooldown = 12;
            }
        } else if (stage == 1) {
            if (pressed & PSP_CTRL_UP) {
                sel = (sel + 3) % 4;
                if (sel == 0 && !has_save) sel = 3;
            }
            if (pressed & PSP_CTRL_DOWN) {
                sel = (sel + 1) % 4;
                if (sel == 0 && !has_save) sel = 1;
            }
            if (pressed & PSP_CTRL_CIRCLE) {
                stage = 0;
                cooldown = 10;
            }
            if (pressed & (PSP_CTRL_CROSS | PSP_CTRL_START)) {
                if (sel == 0 && has_save) return 0;
                if (sel == 1) return 1;
                if (sel == 2) { stage = 2; opt_sel = 0; cooldown = 10; }
                if (sel == 3) { stage = 3; cooldown = 10; }
            }
        } else if (stage == 2) {
            if (pressed & PSP_CTRL_UP)   opt_sel = (opt_sel + 4) % 5;
            if (pressed & PSP_CTRL_DOWN) opt_sel = (opt_sel + 1) % 5;
            int delta = 0;
            if (pressed & PSP_CTRL_LEFT)  delta = -1;
            if (pressed & (PSP_CTRL_RIGHT | PSP_CTRL_CROSS)) delta = 1;
            if (delta != 0) {
                if (opt_sel == 0) g_settings.cam_dist_idx = (g_settings.cam_dist_idx + delta + 3) % 3;
                if (opt_sel == 1) g_settings.invert_cam_x = !g_settings.invert_cam_x;
                if (opt_sel == 2) g_settings.enable_fog   = !g_settings.enable_fog;
                if (opt_sel == 3) g_settings.start_fly    = !g_settings.start_fly;
                if (opt_sel == 4 && (pressed & PSP_CTRL_CROSS)) {
                    save_settings("assets/settings.cfg");
                    stage = 1;
                    cooldown = 10;
                }
            }
            if (pressed & (PSP_CTRL_CIRCLE | PSP_CTRL_START)) {
                save_settings("assets/settings.cfg");
                stage = 1;
                cooldown = 10;
            }
        } else if (stage == 3) {
            if (pressed & (PSP_CTRL_CIRCLE | PSP_CTRL_CROSS | PSP_CTRL_START)) {
                stage = 1;
                cooldown = 10;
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
            unsigned int pulse = (unsigned int)(220.0f + 35.0f * sinf((float)tick * 0.05f));
            uint32_t lcol = (pulse << 24) | 0x00FFFFFFu;
            float lx = (480.0f - (float)title_logo_w) * 0.5f;
            float ly = (stage == 0) ? 74.0f : 34.0f;
            sceGuTexFlush();
            sceGuTexImage(0, 512, 64, 512, title_logo);
            draw_ui_quad(lx, ly, (float)title_logo_w, (float)title_logo_h, (float)title_logo_w, (float)title_logo_h, lcol);
        }

        sceGuDisable(GU_BLEND);
        sceGuEnable(GU_DEPTH_TEST);
        if (g_settings.enable_fog) sceGuEnable(GU_FOG);
        sceGuFinish();
        sceGuSync(0, 0);

        pspDebugScreenSetOffset((int)(*fbp0));
        pspDebugScreenEnableBackColor(0);
        if (stage == 0) {
            if ((tick / 28u) % 2u == 0u) {
                pspDebugScreenSetTextColor(0xFFE8D8C0u);
                pspDebugScreenSetXY(24, 23);
                pspDebugScreenPrintf("PRESS START BUTTON");
            }
        } else if (stage == 1) {
            const char *items[4] = { "CONTINUE", "NEW GAME", "SETTINGS", "INFORMATION" };
            for (int i = 0; i < 4; i++) {
                int disabled = (i == 0 && !has_save);
                if (disabled)      pspDebugScreenSetTextColor(0xFF666666u);
                else if (i == sel) pspDebugScreenSetTextColor(0xFF88D4FFu);
                else               pspDebugScreenSetTextColor(0xFFD8D0C4u);
                pspDebugScreenSetXY(26, 16 + i * 2);
                pspDebugScreenPrintf("%s %s", (i == sel) ? ">" : " ", items[i]);
            }
            pspDebugScreenSetTextColor(0xFF999999u);
            pspDebugScreenSetXY(18, 26);
            pspDebugScreenPrintf("UP/DOWN: Select   X: Confirm   O: Back");
        } else if (stage == 2) {
            pspDebugScreenSetTextColor(0xFF88D4FFu);
            pspDebugScreenSetXY(29, 14);
            pspDebugScreenPrintf("SETTINGS");

            const char *rows[5] = {
                "CAMERA DISTANCE",
                "INVERT CAMERA X",
                "DUSK HORIZON FOG",
                "START MOVE MODE",
                "SAVE & BACK"
            };
            for (int i = 0; i < 5; i++) {
                pspDebugScreenSetTextColor((i == opt_sel) ? 0xFF88D4FFu : 0xFFD8D0C4u);
                pspDebugScreenSetXY(14, 17 + i * 2);
                if (i == 0)      pspDebugScreenPrintf("%s %-18s : %s", (i == opt_sel) ? ">" : " ", rows[i], cam_labels[g_settings.cam_dist_idx]);
                else if (i == 1) pspDebugScreenPrintf("%s %-18s : %s", (i == opt_sel) ? ">" : " ", rows[i], g_settings.invert_cam_x ? "ON" : "OFF");
                else if (i == 2) pspDebugScreenPrintf("%s %-18s : %s", (i == opt_sel) ? ">" : " ", rows[i], g_settings.enable_fog ? "ON" : "OFF");
                else if (i == 3) pspDebugScreenPrintf("%s %-18s : %s", (i == opt_sel) ? ">" : " ", rows[i], g_settings.start_fly ? "FLY" : "WALK");
                else             pspDebugScreenPrintf("%s %s", (i == opt_sel) ? ">" : " ", rows[i]);
            }
        } else if (stage == 3) {
            pspDebugScreenSetTextColor(0xFF88D4FFu);
            pspDebugScreenSetXY(28, 15);
            pspDebugScreenPrintf("INFORMATION");
            pspDebugScreenSetTextColor(0xFFD8D0C4u);
            pspDebugScreenSetXY(16, 18);
            pspDebugScreenPrintf("DARK SOULS II: SOTFS (PSP Port)");
            pspDebugScreenSetXY(16, 20);
            pspDebugScreenPrintf("Offline Mode  |  Ver. 1.00");
            pspDebugScreenSetXY(16, 22);
            pspDebugScreenPrintf("Calibrations 1.00  |  480x272");
            pspDebugScreenSetTextColor(0xFF999999u);
            pspDebugScreenSetXY(24, 26);
            pspDebugScreenPrintf("X / O: Return");
        }

        pspDebugScreenSetTextColor(0xFFAAAAAAu);
        pspDebugScreenSetXY(1, 1);
        pspDebugScreenPrintf("Offline Mode");
        pspDebugScreenSetXY(56, 1);
        pspDebugScreenPrintf("Ver. 1.00");

        sceDisplayWaitVblankStart();
        void *tmp = *fbp0;
        *fbp0 = *fbp1;
        *fbp1 = tmp;
        sceGuSwapBuffers();
        tick++;
    }
    return 1;
}"""

a = s.find("static int run_title_screen(")
b = s.find("int main(void) {")
assert a != -1 and b != -1, "run_title_screen block not found"
s = s[:a] + new_block + "\n\n" + s[b:]

if 'load_settings("assets/settings.cfg");' not in s:
    s = s.replace(
        'load_title_pack("assets/title.pttl");',
        'load_settings("assets/settings.cfg");\n    load_title_pack("assets/title.pttl");',
        1,
    )
s = s.replace("int walk_mode = 1;", "int walk_mode = g_settings.start_fly ? 0 : 1;", 1)
s = s.replace(
    "if (pad.Buttons & (PSP_CTRL_LTRIGGER | PSP_CTRL_SQUARE)) cam_yaw += 0.045f;",
    "if (pad.Buttons & (PSP_CTRL_LTRIGGER | PSP_CTRL_SQUARE)) cam_yaw += g_settings.invert_cam_x ? -0.045f : 0.045f;",
    1,
)
s = s.replace(
    "if (pad.Buttons & (PSP_CTRL_RTRIGGER | PSP_CTRL_CIRCLE)) cam_yaw -= 0.045f;",
    "if (pad.Buttons & (PSP_CTRL_RTRIGGER | PSP_CTRL_CIRCLE)) cam_yaw -= g_settings.invert_cam_x ? -0.045f : 0.045f;",
    1,
)
s = s.replace(
    "float cam_x = px - fx * 1.6f, cam_y = py + 1.0f, cam_z = pz - fz * 1.6f;",
    "float cdist = (g_settings.cam_dist_idx == 0) ? 1.6f : ((g_settings.cam_dist_idx == 1) ? 2.4f : 3.2f);\n"
    "        float cheight = cdist * 0.625f;\n"
    "        float cam_x = px - fx * cdist, cam_y = py + cheight, cam_z = pz - fz * cdist;",
    1,
)

