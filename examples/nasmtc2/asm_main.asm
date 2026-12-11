; MODEL: SMALL
; crodev small-model skeleton (Turbo C).
; DS already points at DGROUP when _asm_main runs (c0s startup code).
; cdecl: caller cleans the stack. extern C symbols with _ prefix.
bits 16

extern _printf                 ; C symbol: underscore prefix
global _asm_main

section _TEXT class=CODE
_asm_main:
    push msg
    call _printf
    add sp,2
    ret                        ; skeleton: link+run path first, fill in later

section _DATA class=DATA
msg db "Hello, World!",0Dh,0Ah,0                       ; NUL-terminated strings for printf go here
