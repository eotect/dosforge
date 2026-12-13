// MODEL: WINDOWS
// Win32 GUI skeleton (x86_64 C++). Linked with -mwindows, so there is no
// console window.
//
// WinMain and WndProc are extern "C": MinGW's startup looks for the
// undecorated symbol, and C++ name mangling would hide it.
#include <windows.h>

extern "C" LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProc(hwnd, msg, wp, lp);
}

extern "C" int WINAPI WinMain(HINSTANCE inst, HINSTANCE prev, LPSTR cmd, int show) {
    (void)prev;
    (void)cmd;

    const char cls[] = "DosforgeWindow";
    WNDCLASSA wc = {};
    wc.lpfnWndProc = WndProc;
    wc.hInstance = inst;
    wc.lpszClassName = cls;
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    RegisterClassA(&wc);

    HWND hwnd = CreateWindowA(cls, "Hello, World!",
                              WS_OVERLAPPEDWINDOW, CW_USEDEFAULT,
                              CW_USEDEFAULT, 640, 400,
                              nullptr, nullptr, inst, nullptr);
    if (!hwnd) {
        return 1;
    }

    ShowWindow(hwnd, show);
    MessageBoxA(hwnd, "Hello, World!", "dosforge", MB_OK);

    MSG m;
    while (GetMessage(&m, nullptr, 0, 0) > 0) {
        TranslateMessage(&m);
        DispatchMessage(&m);
    }
    return 0;
}
