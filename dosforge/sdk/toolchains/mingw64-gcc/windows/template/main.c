/* MODEL: WINDOWS
 * Win32 GUI skeleton (x86_64). Linked with -mwindows, so there is no
 * console window: the program talks to the user through windows and
 * message boxes only.
 *
 * WinMain replaces main; the message loop keeps the window alive until
 * it is closed.
 */
#include <windows.h>

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProc(hwnd, msg, wp, lp);
}

int WINAPI WinMain(HINSTANCE inst, HINSTANCE prev, LPSTR cmd, int show) {
    (void)prev;
    (void)cmd;

    const char cls[] = "DosforgeWindow";
    WNDCLASSA wc = {0};
    wc.lpfnWndProc = WndProc;
    wc.hInstance = inst;
    wc.lpszClassName = cls;
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    RegisterClassA(&wc);

    HWND hwnd = CreateWindowA(cls, "Hello, World!",
                              WS_OVERLAPPEDWINDOW, CW_USEDEFAULT,
                              CW_USEDEFAULT, 640, 400,
                              NULL, NULL, inst, NULL);
    if (!hwnd) {
        return 1;
    }

    ShowWindow(hwnd, show);
    MessageBoxA(hwnd, "Hello, World!", "dosforge", MB_OK);

    MSG m;
    while (GetMessage(&m, NULL, 0, 0) > 0) {
        TranslateMessage(&m);
        DispatchMessage(&m);
    }
    return 0;
}
