"""Per-cell timing and correctness on this host. Usage: ASM=zig|gnu|llvm python bench.py"""
import os, statistics, time, sys, platform
from session import Session, AS
def med(f, n=7):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); r = f(); ts.append(time.perf_counter() - t)
    return statistics.median(ts) * 1e3, r
print(f"== host {platform.machine()} {platform.system()} assembler={AS}")
t = time.perf_counter(); Session().assemble("nop"); print(f"cold first cell: {(time.perf_counter()-t)*1e3:.0f} ms")
src = open("prog.s").read()
ms, (prog, err, _) = med(lambda: Session().assemble(src)); print(f"warm asm+link prog.s: {ms:.0f} ms (median of 7)")
secs, start, end = prog
import struct
d = secs[".data"][1]; print("data words:", struct.unpack_from("<3i", d, 4), "text bytes:", len(secs[".text"][1]))
# decimal / negative immediates
prog, err, _ = Session().assemble("mov r0, #10\nmov r1, #-10\nadd r2, r2, #0x10\nldr r3, =-100\n.word 10, -10\n.byte 255\n.hword -2\n")
if err: print("imm ERR", err)
else:
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    tx = prog[0][".text"]; print("imm:", [f"{i.mnemonic} {i.op_str}" for i in md.disasm(tx[1], tx[0])][:4], tx[1][16:].hex())
ms, (prog, err, _) = med(lambda: Session().assemble(open("bad.s").read()), 3); print(f"bad.s ({ms:.0f} ms):\n{err}")
for extra in ("ldr r0, =nosuch\n", "mov r0, #0x12345\n", "push {r3, r1}\n", "ldm r0, {r2, r1}\n"):
    prog, err, _ = Session().assemble(extra); print(f"{extra.strip()!r}: {'ok' if not err else err.strip().splitlines()[0]}")
