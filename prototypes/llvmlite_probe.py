import time, llvmlite.binding as llvm
llvm.initialize_all_targets(); llvm.initialize_all_asmprinters(); llvm.initialize_all_asmparsers() if hasattr(llvm,'initialize_all_asmparsers') else None
print([n for n in dir(llvm) if 'init' in n])
SRC = '''.data
msg: .asciz "hi\\n"
nums: .word 10, -10, 100
.text
mov r0, #10
ldr r1, =nums
ldr r2, [r1, #4]
bl helper
b done
helper: add r3, r0, r2
bx lr
done:
'''
def asm(src):
    esc = src.replace('\\','\\\\').replace('"','\\22').replace('\n','\\0A')
    ir = f'target triple = "armv7-unknown-linux-gnueabihf"\nmodule asm "{esc}"\n'
    m = llvm.parse_assembly(ir)
    t = llvm.Target.from_triple("armv7-unknown-linux-gnueabihf")
    tm = t.create_target_machine()
    return tm.emit_object(m)
t=time.perf_counter(); o=asm(SRC); print(len(o), (time.perf_counter()-t)*1e3,'ms')
t=time.perf_counter(); o=asm(SRC); print(len(o), (time.perf_counter()-t)*1e3,'ms')
open('/tmp/x.o','wb').write(o) if False else open('ok.o','wb').write(o)
try:
    asm(SRC.replace("ldr r2, [r1, #4]","ldr r2, [r1, #4")+"\nfoo r1\nmov r0, #0x12345\n")
except Exception as e: print("EXC", type(e).__name__, e)
print("still alive")
