; MODEL: SMALL
; crodev MASM small-model skeleton (DOS).
; .MODEL SMALL + .CODE/.DATA auto-assume segments; DS set by c0s startup.
; PROTO/INVOKE handle the cdecl protocol (push args, caller cleans stack).
.MODEL SMALL

EXTERN printf NEAR:C          ; C symbol without underscore: INVOKE adds it

.CODE
_asm_main PROC
    ret                       ; skeleton: link+run path first
_asm_main ENDP

.DATA
msg DB 0                       ; NUL-terminated for printf

END
