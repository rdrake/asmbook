.data
hello: .ascii "hi\n"
.text
mov x0, #1
ldr x1, =hello
mov x2, #3
mov x8, #64
svc #0
subs x3, x0, #3
