# MODEL: WINDOWS
# gas (AT&T syntax) Win32 GUI skeleton — no C runtime, no CRT startup.
# Linked with --subsystem=windows so no console window appears.
#
# MessageBoxA is the smallest possible user interaction; replace it with a
# real window class + message loop when the program needs one.

    .section .text
    .globl _start
_start:
    subq $40, %rsp              # shadow space + alignment
    xorl %ecx, %ecx             # hWnd = NULL
    leaq text(%rip), %rdx       # lpText
    leaq caption(%rip), %r8     # lpCaption
    movl $0, %r9d               # uType = MB_OK
    call MessageBoxA

    xorl %ecx, %ecx             # uExitCode = 0
    call ExitProcess

    .section .data
text:
    .asciz "Hello, World!"
caption:
    .asciz "dosforge"
