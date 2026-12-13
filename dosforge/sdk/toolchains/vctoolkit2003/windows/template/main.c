/* MODEL: WINDOWS
 * VC++ Toolkit 2003 (cl 13.10, x86 32-bit) Win32 GUI skeleton.
 *
 * Toolkit 2003 ships the CRT but NOT the Windows SDK: no windows.h, no
 * user32.lib. So this template declares the Win32 types it needs and
 * resolves every user32 function at run time through GetProcAddress,
 * linking against kernel32.lib only.
 *
 * Consequences worth knowing:
 *   - the entry point is WinMain (/SUBSYSTEM:WINDOWS makes the CRT want
 *     it instead of main)
 *   - cl 13.10 is C89: all declarations go at the top of a block
 *   - structure layouts (WNDCLASSA, MSG) are written out by hand and must
 *     match the real Win32 layout; they are stable ABI, but do not
 *     reorder the fields
 *
 * If a real Windows SDK becomes available, replace the run-time lookups
 * with #include <windows.h> and link user32.lib.
 */
typedef unsigned uint_t;

__declspec(dllimport) void *__stdcall LoadLibraryA(const char *);
__declspec(dllimport) void *__stdcall GetProcAddress(void *, const char *);

typedef void *(__stdcall *PFN_RegisterClassA)(const void *);
typedef void *(__stdcall *PFN_CreateWindowExA)(unsigned, const char *, const char *,
                                               unsigned, int, int, int, int,
                                               void *, void *, void *, void *);
typedef int (__stdcall *PFN_ShowWindow)(void *, int);
typedef int (__stdcall *PFN_GetMessageA)(void *, void *, unsigned, unsigned);
typedef int (__stdcall *PFN_TranslateMessage)(const void *);
typedef long (__stdcall *PFN_DispatchMessageA)(const void *);
typedef long (__stdcall *PFN_DefWindowProcA)(void *, unsigned, unsigned, long);
typedef void (__stdcall *PFN_PostQuitMessage)(int);
typedef int (__stdcall *PFN_MessageBoxA)(void *, const char *, const char *, unsigned);

static PFN_DefWindowProcA g_DefWindowProc;
static PFN_PostQuitMessage g_PostQuitMessage;

/* WNDCLASSA, field order fixed by the Win32 ABI.
 * NOTE: WNDCLASSA has NO leading cbSize — that field belongs to
 * WNDCLASSEX. Adding it shifts every field by 4 bytes, RegisterClassA
 * then reads a garbage lpfnWndProc and fails, and the program exits
 * silently with no window. 40 bytes, verified against user32. */
typedef struct {
    unsigned style;
    void *proc;
    int cls, wnd;
    void *inst, *icon, *cursor, *brush;
    const char *menu, *name;
} WNDCLASS_T;

/* MSG, field order fixed by the Win32 ABI */
typedef struct {
    void *hwnd;
    unsigned msg;
    unsigned wp;
    long lp;
    unsigned t;
    int x, y;
} MSG_T;

static long __stdcall WndProc(void *hwnd, unsigned msg, unsigned wp, long lp) {
    if (msg == 0x0002) {          /* WM_DESTROY */
        g_PostQuitMessage(0);
        return 0;
    }
    return g_DefWindowProc(hwnd, msg, wp, lp);
}

int __stdcall WinMain(void *inst, void *prev, char *cmd, int show) {
    void *u;
    PFN_RegisterClassA RegisterClassA;
    PFN_CreateWindowExA CreateWindowExA;
    PFN_ShowWindow ShowWindow;
    PFN_GetMessageA GetMessageA;
    PFN_TranslateMessage TranslateMessage;
    PFN_DispatchMessageA DispatchMessageA;
    PFN_MessageBoxA MessageBoxA;
    WNDCLASS_T wc;
    MSG_T m;
    void *hwnd;
    unsigned char *raw;
    unsigned i;

    (void)prev;
    (void)cmd;

    u = LoadLibraryA("user32.dll");
    RegisterClassA = (PFN_RegisterClassA)GetProcAddress(u, "RegisterClassA");
    CreateWindowExA = (PFN_CreateWindowExA)GetProcAddress(u, "CreateWindowExA");
    ShowWindow = (PFN_ShowWindow)GetProcAddress(u, "ShowWindow");
    GetMessageA = (PFN_GetMessageA)GetProcAddress(u, "GetMessageA");
    TranslateMessage = (PFN_TranslateMessage)GetProcAddress(u, "TranslateMessage");
    DispatchMessageA = (PFN_DispatchMessageA)GetProcAddress(u, "DispatchMessageA");
    g_DefWindowProc = (PFN_DefWindowProcA)GetProcAddress(u, "DefWindowProcA");
    g_PostQuitMessage = (PFN_PostQuitMessage)GetProcAddress(u, "PostQuitMessage");
    MessageBoxA = (PFN_MessageBoxA)GetProcAddress(u, "MessageBoxA");

    raw = (unsigned char *)&wc;
    for (i = 0; i < sizeof(wc); i++) {
        raw[i] = 0;
    }
    wc.style = 0x0020 | 0x0002;   /* CS_HREDRAW | CS_VREDRAW */
    wc.proc = (void *)WndProc;
    wc.inst = inst;
    wc.brush = (void *)16;        /* COLOR_WINDOW + 1 */
    wc.name = "DosforgeWindow";

    RegisterClassA(&wc);

    hwnd = CreateWindowExA(0, "DosforgeWindow", "Hello, World!",
                           0x00CF0000,          /* WS_OVERLAPPEDWINDOW */
                           100, 100, 640, 400,
                           0, 0, inst, 0);
    if (!hwnd) {
        return 1;
    }

    ShowWindow(hwnd, show);
    MessageBoxA(hwnd, "Hello, World!", "dosforge", 0);

    while (GetMessageA(&m, 0, 0, 0) > 0) {
        TranslateMessage(&m);
        DispatchMessageA(&m);
    }
    return 0;
}
