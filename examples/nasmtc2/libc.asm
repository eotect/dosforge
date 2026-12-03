; MODEL: SMALL
bits 16
global _libc_fn

section _TEXT class=CODE
_libc_fn:
    mov ax, 1
    ret
