/* MODEL: DLL
 * Shared library skeleton (x86_64). No main(); symbols are exported with
 * __declspec(dllexport) and the result links with -shared.
 *
 * To use it: copy the .dll next to the consuming .exe and link against an
 * import library, or call LoadLibrary/GetProcAddress at run time.
 */
#include <string.h>
#include <windows.h>

__declspec(dllexport) int add(int a, int b) {
    return a + b;
}

__declspec(dllexport) const char *greeting(void) {
    return "Hello from a dosforge DLL!";
}

__declspec(dllexport) int greet(char *buf, int cap) {
    const char *s = "Hello, World!";
    int n = (int)strlen(s);
    if (n + 1 > cap) {
        return -1;
    }
    memcpy(buf, s, (size_t)n + 1);
    return n;
}

/* Windows DLLs are entered here when a process loads or unloads them. */
BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved) {
    (void)h;
    (void)reason;
    (void)reserved;
    return TRUE;
}
