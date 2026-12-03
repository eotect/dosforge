; MODEL: LARGE
; crodev large-model skeleton (Turbo C).
; far code + far data: _asm_main is entered by a far call, returns with retf.
; DS points at DGROUP (c0l startup); far strings need segment:offset pairs.
; cdecl: caller cleans the stack. extern C symbols with _ prefix.
bits 16

extern _printf                 ; C symbol: underscore prefix
global _asm_main

section _TEXT class=CODE far
_asm_main:
    retf                       ; far return (large/huge models)

section _DATA class=DATA
msg db 0                       ; far strings: load segment:offset to pass to printf
