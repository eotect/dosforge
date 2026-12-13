# MODEL: CONSOLE
# gas (AT&T syntax) Win64 console skeleton — no C runtime.
# gas assembles; ld links against kernel32 only.
#
# AT&T notes: operands are src, dst; registers carry %; immediates carry $.
# Keep the MODEL line: the frozen model marker check looks for it.
#
# WriteFile rather than WriteConsoleA so output survives when stdout is a
# pipe (CI, shell redirection).

    .section .data
msg:
    .ascii "Hello, World!\r\n"
msg_len = . - msg

    .section .bss
    .align 8
written:
    .zero 8

    .section .text
    .globl _start
_start:
    subq $40, %rsp              # shadow space + alignment

    movl $-11, %ecx             # STD_OUTPUT_HANDLE
    call GetStdHandle
    movq %rax, %rbx

    movq %rbx, %rcx             # hFile
    leaq msg(%rip), %rdx        # lpBuffer
    movl $msg_len, %r8d         # nNumberOfBytesToWrite
    leaq written(%rip), %r9     # lpNumberOfBytesWritten
    movq $0, 32(%rsp)           # lpOverlapped = NULL
    call WriteFile

    xorl %ecx, %ecx             # uExitCode = 0
    call ExitProcess
