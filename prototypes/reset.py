"""Does reset() drop translated code? Run code, reset, write new code at the same address."""
import os, icicle as I
from session import Session
JIT = os.environ.get("JIT", "1") == "1"
def load(e, src):
    (secs, start, end), err, _ = Session().assemble(src)   # fresh Session: same addresses each time
    for a, d in secs.values(): e.mem_write(a, d)
    return start, end
def mapall(e):
    e.mem_map(0x10000, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_map(0x80000, 0x10000, I.MemoryProtection.ReadWrite)
e = I.Icicle("armv7a", jit=JIT); mapall(e)
s, end = load(e, "mov r0, #1\n"); e.pc = s; e.run_until(end); print("before reset r0 =", e.reg_read("r0"))
e.reset()
try:
    mapall(e)
except Exception as x: print("map after reset:", x)
try:
    s, end = load(e, "mov r0, #2\n"); e.pc = s; e.icount_limit = e.icount + 1000; st = e.run_until(end); print("after reset (want 2) r0 =", e.reg_read("r0"), st, e.exception_code)
except Exception as x: print("after reset EXC:", x)
e = I.Icicle("armv7a", jit=JIT); mapall(e); s, end = load(e, "mov r0, #2\n"); e.pc = s; e.run_until(end); print("new Icicle r0 =", e.reg_read("r0"))
