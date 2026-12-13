; NASM Win64 console skeleton — PE32+, no C runtime.
; Calls kernel32 directly: GetStdHandle(STD_OUTPUT_HANDLE) then WriteFile.
; WriteFile rather than WriteConsoleA so the output also survives when
; stdout is a pipe (CI, shell redirection).
;
; Win64 calling convention: first four args in rcx/rdx/r8/r9, the fifth
; and beyond go on the stack. The caller reserves 32 bytes of shadow
; space and keeps rsp 16-byte aligned at the call.
default rel
bits 64

extern ExitProcess
extern GetStdHandle
extern WriteFile

section .data
msg     db "Hello, World!", 13, 10
msglen  equ $ - msg

section .bss
written resd 1

section .text
global _start
_start:
    sub rsp, 40                     ; shadow space + alignment

    mov ecx, -11                    ; STD_OUTPUT_HANDLE
    call GetStdHandle
    mov rbx, rax

    mov rcx, rbx                    ; hFile
    lea rdx, [msg]                  ; lpBuffer
    mov r8d, msglen                 ; nNumberOfBytesToWrite
    lea r9, [written]               ; lpNumberOfBytesWritten
    mov qword [rsp + 32], 0         ; lpOverlapped = NULL
    call WriteFile

    xor ecx, ecx                    ; uExitCode = 0
    call ExitProcess
