ldr x0, lit
ldr x1, =0x123456789
adr x9, lit
ldr x2, [x9]
b 1f
.balign 8
lit: .quad 0x123456789
1:
