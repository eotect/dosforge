/* MODEL: DLL
 * VC++ Toolkit 2003 (x86 32-bit) DLL skeleton.
 *
 * No Windows SDK headers are needed: symbols are exported with
 * __declspec(dllexport) and the module is linked with /DLL. DllMain is
 * omitted — the CRT supplies its own. Linking also produces an import
 * library (.lib) for consumers.
 */
#include <string.h>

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
