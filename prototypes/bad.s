.data
msg: .asciz "hi\n"
nums: .word 10, -10, 100
.text
mov r0, #10
ldr r1, =nums
ldr r2, [r1, #4
bl helper
b done
helper: add r3, r0, r2
bx lr
foo r1
mov r0, #0x12345
done:
