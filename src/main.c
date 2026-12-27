#include <pspkernel.h>
#include <pspdebug.h>
#include <pspctrl.h>
#include <pspdisplay.h>

PSP_MODULE_INFO("DS2PSP_POC", 0, 1, 0);
PSP_MAIN_THREAD_ATTR(THREAD_ATTR_USER | THREAD_ATTR_VFPU);

static int exit_request = 0;

static int exit_callback(int arg1, int arg2, void *common) {
    (void)arg1;
    (void)arg2;
    (void)common;
    exit_request = 1;
    return 0;
}

static int callback_thread(SceSize args, void *argp) {
    (void)args;
    (void)argp;
    int cbid = sceKernelCreateCallback("Exit Callback", exit_callback, NULL);
    sceKernelRegisterExitCallback(cbid);
    sceKernelSleepThreadCB();
    return 0;
}

static void setup_callbacks(void) {
    int thid = sceKernelCreateThread("update_thread", callback_thread, 0x11, 0xFA0, 0, 0);
    if (thid >= 0) {
        sceKernelStartThread(thid, 0, 0);
    }
}

int main(void) {
    setup_callbacks();
    pspDebugScreenInit();

    SceSize max_free = sceKernelMaxFreeMemSize();
    pspDebugScreenPrintf("DS2 PSP POC - Boot OK\n");
    pspDebugScreenPrintf("Max free RAM: %u bytes (%.2f MiB)\n\n",
                         (unsigned int)max_free,
                         (double)max_free / (1024.0 * 1024.0));

    if (max_free < (32u * 1024u * 1024u)) {
        pspDebugScreenPrintf("ERROR: Requires PSP-2000/3000 (64 MiB RAM).\n");
    } else {
        pspDebugScreenPrintf("PSP-2000/3000 memory mode active.\n");
    }

    pspDebugScreenPrintf("\nPress HOME/START to exit.\n");

    SceCtrlData pad;
    while (!exit_request) {
        sceCtrlPeekBufferPositive(&pad, 1);
        if (pad.Buttons & PSP_CTRL_START) {
            break;
        }
        sceDisplayWaitVblankStart();
    }

    sceKernelExitGame();
    return 0;
}
