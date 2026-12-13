org 0x100

start:
    mov ah, 0x09
    mov dx, msg
    int 0x21
    
    mov ax,0x4c00
    int 0x21
    
msg db "Hello, World!",0x0D,0x0A,'$'

