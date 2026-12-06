; dummy.asm - minimal asm for cmder demo
; Turbo C small model (NASM syntax)

        BITS 16
        GLOBAL _main

        SECTION .text

_main:
        xor     ax, ax
        ret