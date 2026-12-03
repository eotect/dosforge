; MODEL: FLAT
; crodev Open Watcom flat-model skeleton (32-bit DOS extender).
; Single 4G segment; 32-bit offsets; Watcom register calling convention.
bits 32

global asm_main

section .text use32 class=CODE
asm_main:
    ret                        ; near return within flat space

section .data use32 class=DATA
msg db 0
