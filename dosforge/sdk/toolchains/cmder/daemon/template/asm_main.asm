; cmder daemon model template - minimal asm stub
; This model doesn't really compile/link, just provides a placeholder
; MODEL: CMDER

        BITS 16
        GLOBAL _main

        SECTION .text

_main:
        xor     ax, ax
        ret