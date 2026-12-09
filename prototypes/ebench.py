"""Emulator speed: fresh CPU, hot loop, 500-step trace."""
import os, time, platform, sys
from session import Session
import icicle as I, run_pcode as P
LOOP = "ldr r1, =%d\nmov r0, #0\nl: add r0, r0, #1\ncmp r0, r1\nbne l\n"   # 3 insns/iter
S = Session()
def prep(n): (secs, start, end), err, _ = Session().assemble(LOOP % n); return secs, start, end
print(f"== host {platform.machine()} {platform.system()}")
t = time.perf_counter(); e = I.Icicle("armv7a", jit=os.environ.get("JIT", "1") == "1"); print(f"icicle fresh CPU: {(time.perf_counter()-t)*1e3:.1f} ms")
t = time.perf_counter(); e.reset(); print(f"icicle reset(): {(time.perf_counter()-t)*1e3:.2f} ms")
for n in (1000, 1_000_000, 10_000_000):
    secs, start, end = prep(n)
    e = I.Icicle("armv7a", jit=os.environ.get("JIT", "1") == "1")
    for a, d in secs.values(): e.mem_map(a, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_write(a, d)
    e.pc = start; t = time.perf_counter(); e.icount_limit = 10**10; e.run_until(end); dt = time.perf_counter() - t
    print(f"icicle loop n={n}: {dt*1e3:.1f} ms, {e.icount/dt/1e6:.1f} M insn/s, r0={e.reg_read('r0')}")
# icicle 500-step trace via step(1) + register reads
secs, start, end = prep(1000); e = I.Icicle("armv7a", jit=os.environ.get("JIT", "1") == "1")
for a, d in secs.values(): e.mem_map(a, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_write(a, d)
e.pc = start; R = [f"r{i}" for i in range(13)] + ["sp", "lr", "NG", "ZR", "CY", "OV"]; tr = []
t = time.perf_counter()
for _ in range(500):
    b = [e.reg_read(r) for r in R]; e.step(1); a = [e.reg_read(r) for r in R]; tr.append((e.pc, [r for r, x, y in zip(R, b, a) if x != y]))
print(f"icicle 500-step trace: {(time.perf_counter()-t)*1e3:.1f} ms")
t = time.perf_counter(); c = P.CPU(); print(f"pcode fresh CPU: {(time.perf_counter()-t)*1e3:.1f} ms")
for n in (1000, 100_000):
    secs, start, end = prep(n); c = P.CPU()
    for a, d in secs.values(): c.map(a, 0x10000); c.wr(a, d)
    c.reg("pc", start); k = 0; t = time.perf_counter()
    while c.reg("pc") != end: c.step(None); k += 1
    dt = time.perf_counter() - t; print(f"pcode loop n={n}: {dt*1e3:.0f} ms, {k/dt/1e3:.0f} k insn/s")
try:
    import unicorn as U, unicorn.arm_const as A
    secs, start, end = prep(10_000_000); t = time.perf_counter(); u = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_ARM); tn = time.perf_counter() - t
    for a, d in secs.values(): u.mem_map(a, 0x10000); u.mem_write(a, d)
    t = time.perf_counter(); u.emu_start(start, end); dt = time.perf_counter() - t
    print(f"unicorn (reference) fresh CPU {tn*1e3:.1f} ms; loop n=10M: {dt*1e3:.0f} ms, {30/dt:.0f} M insn/s")
    secs, start, end = prep(1000); u = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_ARM)
    for a, d in secs.values(): u.mem_map(a, 0x10000); u.mem_write(a, d)
    cnt = [0]; u.hook_add(U.UC_HOOK_CODE, lambda *a: cnt.__setitem__(0, cnt[0] + 1))
    t = time.perf_counter(); u.emu_start(start, end); dt = time.perf_counter() - t
    print(f"unicorn with per-insn hook: {cnt[0]/dt/1e3:.0f} k insn/s")
except ImportError: pass
