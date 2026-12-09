.global main
main:
    mov w1, #0          /* total */
    mov w2, #1          /* i */
top:
    add w1, w1, w2
    add w2, w2, #1
    cmp w2, #10
    ble top
    mov w0, w1
