; MODEL: SMALL
; crodev small-model skeleton (Turbo C) — calls clib printf.
; DS already points at DGROUP when _asm_main runs (c0s startup code).
; cdecl: caller cleans the stack. extern C symbols with _ prefix.
bits 16
org 0x100

start:
    mov ah, 0x09
    mov dx, msg
    int 0x21
    
    mov ax,0x4c00
    int 0x21
    
msg db "Hello, World!",0x0D,0x0A,'!'

