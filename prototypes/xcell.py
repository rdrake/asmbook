import os, sys, time, icicle as I
from session import Session
cells = [
 ".data\nnums: .word 10, -10, 100\n.text\nhelper: add r3, r0, r2\nbx lr\n",
 "mov r0, #10\nldr r1, =nums\nldr r2, [r1, #4]\nbl helper\n",
 ".text\nhelper: sub r3, r0, r2\nbx lr\n",   # redefine helper (edited cell 1)
 "mov r0, #10\nldr r1, =nums\nldr r2, [r1, #4]\nbl helper\n",
 "bl nosuch\n",
]
s = Session(); e = I.Icicle("armv7a", jit=os.environ.get("JIT", "1") == "1")
e.mem_map(0x10000, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_map(0x80000, 0x10000, I.MemoryProtection.ReadWrite)
e.mem_map(0x7fff0000, 0x10000, I.MemoryProtection.ReadWrite); e.sp = 0x80000000
for i, c in enumerate(cells):
    prog, err, t = s.assemble(c)
    if err: print(i, "ERR", err.strip(), f"{t*1e3:.0f}ms"); continue
    secs, start, end = prog
    for a, d in secs.values(): e.mem_write(a, d)
    # cells that only define subroutines: run from start to end (helper falls through? no: definitions-only cell ends with bx lr)
    if i in (0, 2): print(i, "defined", {k: hex(v) for k, v in s.syms.items()}, f"{t*1e3:.0f}ms"); continue
    e.pc = start; e.icount_limit = e.icount + 10**6; st = e.run_until(end)
    print(i, st, hex(e.pc), "r0-r3", [e.reg_read(f"r{j}") for j in range(4)], f"{t*1e3:.0f}ms")
# self-modifying: overwrite already-executed code in place
prog, err, t = s.assemble("mov r0, #1\n"); (secs, start, end) = prog
e.mem_write(*secs[".text"]); e.pc = start; e.run_until(end); print("smc before", e.reg_read("r0"))
print("skip host smc"); e.pc = start; st = e.run_until(end); print("smc after (want 2)", e.reg_read("r0"), st, e.exception_code)
# fault with non-zero address
prog, err, t = s.assemble("ldr r0, =0x12345678\nldr r1, [r0]\n"); secs, start, end = prog
e.mem_write(*secs[".text"]); e.pc = start; st = e.run_until(end); print("fault", st, e.exception_code, hex(e.exception_value), hex(e.pc))
try: I.Icicle("bogus-arch"); print("bogus accepted!")
except Exception as x: print("bogus rejected:", x)
