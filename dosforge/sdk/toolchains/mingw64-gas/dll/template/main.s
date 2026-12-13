# MODEL: DLL
# gas (AT&T syntax) DLL skeleton. ld -shared emits the PE DLL and
# --export-all-symbols exposes every global label.
#
# Calling convention: Win64 (rcx/rdx/r8/r9), so consumers use the standard
# C ABI and no name decoration is needed.

    .section .text

    .globl add
add:
    movl %ecx, %eax             # a
    addl %edx, %eax             # + b
    ret

    .globl greeting
greeting:
    leaq text(%rip), %rax       # return the string pointer
    ret

    .section .data
text:
    .asciz "Hello from a dosforge DLL!"
