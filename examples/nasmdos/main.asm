; NASM DOS .COM skeleton — flat binary loaded at PSP+0x100.
; No linker, no C runtime: INT 0x21 AH=0x09 prints a '$'-terminated
; string, AH=0x4C exits. Build with `nasm -f bin`.
org 0x100

start:
    mov ah, 0x09
    mov dx, msg
    int 0x21

    mov ax, 0x4c00
    int 0x21

msg db "Hello, World!", 0x0D, 0x0A, '$'
