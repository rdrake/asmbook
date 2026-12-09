import sys, time, icicle
from asmzig import assemble
I = icicle
def run(prog, limit_s=5.0, trace=False):
    (secs, syms) = prog
    t0 = time.perf_counter()
    import os; e = I.Icicle("armv7a", jit=os.environ.get("JIT", "1") == "1")
    tnew = time.perf_counter() - t0
    for addr, data in secs.values():
        e.mem_map(addr, 0x10000, I.MemoryProtection.ExecuteReadWrite)
        e.mem_write(addr, data)
    e.mem_map(0x7fff0000, 0x10000, I.MemoryProtection.ReadWrite)
    e.sp = 0x80000000; e.pc = secs[".text"][0]
    end = syms["__cell_end"]; out = []
    t0 = time.perf_counter(); steps = []
    regs = [f"r{i}" for i in range(13)] + ["sp", "lr", "pc"]
    while True:
        if trace:
            before = {r: e.reg_read(r) for r in regs}
            st = e.step(1)
            after = {r: e.reg_read(r) for r in regs}
            steps.append({r: v for r, v in after.items() if before[r] != v and r != "pc"})
            if e.pc == end: break
        else:
            e.icount_limit = e.icount + 100_000
            st = e.run_until(end)
        if e.pc == end: break
        if e.exception_code == I.ExceptionCode.Syscall:
            n = e.reg_read("r7")
            if n == 4: out.append(e.mem_read(e.reg_read("r1"), e.reg_read("r2")).decode()); e.reg_write("r0", e.reg_read("r2"))
            elif n == 1: break
            else: return f"bad syscall {n}"
            e.pc += 4; continue
        if st == I.RunStatus.InstructionLimit or e.exception_code == I.ExceptionCode.InstructionLimit:
            if time.perf_counter() - t0 > limit_s: return f"timeout at pc={e.pc:#x} icount={e.icount}"
            continue
        return f"stopped {st} {e.exception_code} {e.exception_value:#x} pc={e.pc:#x}"
    tr = time.perf_counter() - t0
    return dict(regs={r: e.reg_read(r) for r in ("r0","r1","r2","r3")}, flags=[e.reg_read(f) for f in ("NG","ZR","CY","OV")], out="".join(out), tnew=tnew, trun=tr, icount=e.icount, steps=steps[:12])
if __name__ == "__main__":
    for f in sys.argv[1:]:
        prog, err, ts = assemble(open(f).read())
        print(f, "asm+link ms", [round(x*1e3,1) for x in ts])
        if err: print(err); continue
        r = run(prog, trace="trace" in f)
        print(r if isinstance(r, str) else {k: (hex(v) if isinstance(v,int) else v) for k,v in r.items()})
