mov x0, #1
adr x1, here
ldr w2, =0xd2800040
str w2, [x1]
here: mov x0, #1
svc #1
