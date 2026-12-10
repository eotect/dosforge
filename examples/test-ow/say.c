#include <stdio.h>

int __cdecl say(char** msg) {
  printf("%s\n",msg);
  return 0;
}
