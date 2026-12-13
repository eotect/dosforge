; MODEL: SMALL
; crodev small-model skeleton (Turbo C) — calls clib printf.
; DS already points at DGROUP when _asm_main runs (c0s startup code).
; cdecl: caller cleans the stack. extern C symbols with _ prefix.
bits 16

extern _printf                 ; C symbol: underscore prefix
global _asm_main

section _TEXT class=CODE
_asm_main:
    push word msg              ; cdecl arg: far pointer to the string
    call near _printf          ; small model: printf is a near call
    add sp, 2                  ; cdecl: CALLER cleans the stack
    ret

section _DATA class=DATA
msg db "Hello, World!", 13, 10, 0   ; NUL-terminated for printf
