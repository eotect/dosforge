; MODEL: SMALL
; crodev Open Watcom small-model skeleton (DOS).
; Watcom register calling convention: first args in ax/dx/bx/cx (see abi.notes).
; DS is set by the c0s startup stub; do not touch DS/SS.
bits 16

global _asm_main               ; wlink keeps symbol names as written (no underscore)

section _TEXT class=CODE
_asm_main:
    ret                        ; near return

section _DATA class=DATA
msg db 0
