.data
d: .word 1
p: .quad helper
.text
ldr x0, =d
adr x1, d2
adrp x2, d
add x2, x2, :lo12:d
ldr w3, [x2, :lo12:d]
bl helper
b other
b.eq other
cbz w0, other
tbz w0, #1, other
ldr w4, lit
movz x5, #:abs_g1:d
movk x5, #:abs_g0_nc:d
d2: .word 2
