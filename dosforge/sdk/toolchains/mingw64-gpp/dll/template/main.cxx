// MODEL: DLL
// Shared library skeleton (x86_64 C++). No main(); symbols are exported
// with __declspec(dllexport) and the result links with -shared.
//
// extern "C" keeps the exported names unmangled, so a consumer can link
// against them from C or resolve them by name with GetProcAddress.
#include <cstring>
#include <windows.h>

extern "C" __declspec(dllexport) int add(int a, int b) {
    return a + b;
}

extern "C" __declspec(dllexport) const char *greeting() {
    return "Hello from a dosforge DLL!";
}

extern "C" __declspec(dllexport) int greet(char *buf, int cap) {
    const char *s = "Hello, World!";
    int n = static_cast<int>(std::strlen(s));
    if (n + 1 > cap) {
        return -1;
    }
    std::memcpy(buf, s, static_cast<size_t>(n) + 1);
    return n;
}

/* Windows DLLs are entered here when a process loads or unloads them. */
BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved) {
    (void)h;
    (void)reason;
    (void)reserved;
    return TRUE;
}
