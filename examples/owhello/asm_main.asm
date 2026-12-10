; MODEL: SMALL
; crodev Open Watcom small-model skeleton (DOS).
; Watcom register calling convention: first args in ax/dx/bx/cx (see abi.notes).
; DS is set by the c0s startup stub; do not touch DS/SS.
.386
.model small

extrn _say:near cdecl

_TEXT segment word public 'CODE'
assume cs:_TEXT

public _asm_main
_asm_main proc near
    
    mov ax,offset msg
    push ax
    call _say
    
    add sp,2
    xor ax, ax        ; return 0
    
    ret
_asm_main endp

_TEXT ends

_DATA segment word public 'DATA'
msg db "Hello, World!",13,10,0
_DATA ends

end
