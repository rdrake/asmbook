.data
msg: .asciz "hi\n"
.text
mov r0, #1
ldr r1, =msg
mov r2, #3
mov r7, #4
svc #0
mov r3, #-1
adds r3, r3, #1
