"""armulator vs unicorn on diff3's snippets, plus loop speed."""
import time
from diff3 import SN, REGS, uni
from asmzig import assemble
import run_armulator as R
ok = 0
for s in SN:
    prog, err, _ = assemble(s)
    if err: print("ASM ERR", err); continue
    secs, syms = prog; start, end = secs[".text"][0], syms["__cell_end"]
    ref = uni(secs, start, end)
    try:
        a, n, dt, _ = R.run(prog)
        c = a.registers.cpsr
        got = [a.registers.get(i) for i in range(13)] + [a.registers.get_sp()] + [c.n << 3 | c.z << 2 | c.c << 1 | c.v]
    except Exception as x: got = f"{type(x).__name__}: {x}"
    if got == ref: ok += 1
    else: print("MISMATCH", repr(s.splitlines()[0]), got if isinstance(got, str) else {(REGS + ['nzcv'])[i]: (hex(ref[i]), hex(g)) for i, g in enumerate(got) if g != ref[i]})
print(len(SN), "snippets; armulator agrees with unicorn:", ok)
prog, _, _ = assemble("ldr r1, =2000\nmov r0, #0\nl: add r0, r0, #1\ncmp r0, r1\nbne l\n")
a, n, dt, _ = R.run(prog, limit=10**7); print(f"loop: {n} insns in {dt:.2f} s = {n/dt/1e3:.1f} k insn/s; fresh CPU:", end=" ")
t = time.perf_counter(); R.cpu(prog[0]); print(f"{(time.perf_counter()-t)*1e3:.0f} ms")
