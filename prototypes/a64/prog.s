.data
msg: .asciz "hi\n"
nums: .word 10, -10, 100
.text
mov w0, #10
ldr x1, =nums
ldr w2, [x1, #4]
bl helper
b done
helper: add w3, w0, w2
ret
done:
