; MODEL: FLAT
; crodev Open Watcom flat-model skeleton (32-bit DOS extender).
; Single 4G segment; 32-bit offsets; Watcom register calling convention.
; C interop: asm declares `extrn _say:near cdecl`, C declares
; `int __cdecl say(...)`.
.386
.model flat

extrn _say:near cdecl

_TEXT segment dword public use32 'CODE'
assume cs:_TEXT

public _asm_main
_asm_main proc near
    
    mov eax,offset msg
    push eax
    call _say
    
    add esp,4
    xor eax, eax      ; return 0
    
    ret
_asm_main endp

_TEXT ends

_DATA segment dword public use32 'DATA'
msg db "Hello, World!",13,10,0
_DATA ends

end
