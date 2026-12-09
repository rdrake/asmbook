mov x0, #21
bl twice
ldr x1, =tbl
ldr x2, [x1, #16]
adrp x3, tbl
add x3, x3, :lo12:tbl
