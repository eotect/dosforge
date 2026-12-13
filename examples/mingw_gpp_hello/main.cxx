// MODEL: CONSOLE
// g++ console skeleton (x86_64 Windows PE).
//
// g++ compiles, assembles and links in one step. Keep the MODEL line:
// the frozen model marker check looks for it in the template header.
#include <iostream>
#include <string>
#include <vector>

int main() {
    std::vector<std::string> words{"Hello,", "World!"};
    for (const auto &w : words) {
        std::cout << w << ' ';
    }
    std::cout << std::endl;
    return 0;
}
