/* MODEL: DOS
 * MSVC 1.5 (16-bit, 1993) DOS skeleton.
 *
 * cl and link are Phar Lap TNT extender programs and run directly on the
 * host — no DOSBox. The resulting .exe is a 16-bit MZ image, so running
 * it needs ntvdm32 on 64-bit Windows.
 *
 * The compiler is C89: declarations go at the top of a block.
 *
 * Keep the MODEL line: the frozen model marker check looks for it.
 */
#include <stdio.h>

int main(void) {
    printf("Hello, World!\n");
    return 0;
}
