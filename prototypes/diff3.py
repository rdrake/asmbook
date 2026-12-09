"""Differential test: icicle and p-code interpreter vs unicorn (oracle only)."""
import unicorn as U, unicorn.arm_const as A, icicle as I
from asmzig import assemble
import run_pcode as P
SN = [
 "mov r0, #10\nmov r1, #-10\nmvn r2, #0\nmov r3, #0xff000000",
 "mov r0, #5\nsubs r1, r0, #5\nmoveq r2, #1\nmovne r3, #1",
 "mov r0, #0x80000000\nadds r1, r0, r0\nadc r2, r0, #0\nmov r3, #0\nsbc r4, r3, #0",
 "mov r0, #1\nmovs r1, r0, lsr #1\nmov r2, #0\nadc r2, r2, #0\nmov r3, r0, ror #1",
 "mvn r0, #0\nmov r1, #3\nmovs r2, r0, asr r1\nmov r3, r1, lsl #31\nmovs r4, r3, lsl #1",
 "ldr r0, =123456\nldr r1, =-77\nmul r2, r0, r1\nmla r3, r0, r1, r2\numull r4, r5, r0, r1\nsmull r6, r7, r0, r1",
 "mov r0, #1\nmov r1, #2\nmov r2, #3\npush {r0-r2}\npop {r4-r6}\nsub r7, sp, #0",
 "ldr r0, =buf\nmov r1, #0x1ff\nstrb r1, [r0]\nstrh r1, [r0, #2]\nldrb r2, [r0]\nldrh r3, [r0, #2]\nldrsb r4, [r0]\nldrsh r5, [r0, #2]\n.data\nbuf: .space 16\n.text",
 "mov r0, #0\nmov r1, #0\nloop: add r0, r0, r1\nadd r1, r1, #1\ncmp r1, #100\nblt loop",
 "mov r0, #7\ncmp r0, #3\nmovgt r1, #1\nmovle r1, #2\nmovhi r2, #1\nmovls r2, #2\nmovge r3, #1\nmovlt r3, #2\nmovmi r4, #1\nmovpl r4, #2",
 "ldr r0, =0x7fffffff\nadds r1, r0, #1\nmrs r2, apsr\nsubs r3, r1, #1\nmrs r4, apsr",
 "ldr r0, =0x00f0\nclz r1, r0\nrev r2, r0\nuxtb r3, r0\nsxth r4, r0\nbic r5, r0, #0x30\neor r6, r0, #0xff\norr r7, r0, #1",
 "mov r0, #100\nmov r1, #7\nudiv r2, r0, r1\nmov r3, #-100\nsdiv r4, r3, r1\nmls r5, r2, r1, r0",
 "ldr r0, =arr\nldm r0!, {r1-r3}\nstmdb sp!, {r1-r3}\nldmia sp!, {r4-r6}\nldr r7, [r0, #-4]!\n.data\narr: .word 1,2,3\n.text",
 "mov r0, #3\nrsb r1, r0, #0\nrsbs r2, r0, #3\ntst r0, #1\nmoveq r3, #9\nteq r0, #3\nmoveq r4, #9\ncmn r0, #3\nmovne r5, #9",
 "ldr r0, =tbl\nmov r1, #2\nldr r2, [r0, r1, lsl #2]\nadd r3, r0, r1, lsl #2\nldr r4, [r3], #4\n.data\ntbl: .word 5,6,7,8\n.text",
 "mov r1, #1\nbl f\nb e\nf: push {lr}\nadd r1, r1, #1\npop {pc}\ne: mov r2, r1",
]
REGS = [f"r{i}" for i in range(13)] + ["sp"]
def uni(secs, start, end):
    u = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_ARM)
    for a, d in secs.values(): u.mem_map(a, 0x10000); u.mem_write(a, d)
    u.mem_map(0x7fff0000, 0x10000); u.reg_write(A.UC_ARM_REG_CPSR, 0x10); u.reg_write(A.UC_ARM_REG_SP, 0x80000000)
    u.emu_start(start, end, count=100000)
    r = [u.reg_read(getattr(A, f"UC_ARM_REG_{x.upper()}")) for x in REGS]
    c = u.reg_read(A.UC_ARM_REG_CPSR); return r + [c >> 28]
def ici(secs, start, end):
    e = I.Icicle("armv7a", jit=False)  # JIT fails on Linux aarch64
    for a, d in secs.values(): e.mem_map(a, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_write(a, d)
    e.mem_map(0x7fff0000, 0x10000, I.MemoryProtection.ReadWrite); e.sp = 0x80000000; e.pc = start
    e.icount_limit = 100000; st = e.run_until(end)
    if e.pc != end: return f"stopped {st} {e.exception_code} pc={e.pc:#x}"
    f = [e.reg_read(x) for x in ("NG", "ZR", "CY", "OV")]
    return [e.reg_read(x) for x in REGS] + [f[0] << 3 | f[1] << 2 | f[2] << 1 | f[3]]
def pco(secs, start, end, cpu=P.CPU()):
    c = P.CPU()
    for a, d in secs.values(): c.map(a, 0x10000); c.wr(a, d)
    c.map(0x7fff0000, 0x10000); c.reg("sp", 0x80000000); c.reg("pc", start); n = 0
    try:
        while c.reg("pc") != end and n < 100000: c.step(lambda c: None); n += 1
    except Exception as x: return f"fault {x}"
    f = [c.reg(x) for x in ("NG", "ZR", "CY", "OV")]
    return [c.reg(x) for x in REGS] + [f[0] << 3 | f[1] << 2 | f[2] << 1 | f[3]]
ok = {"icicle": 0, "pcode": 0}
for s in SN:
    prog, err, _ = assemble(s)
    if err: print("ASM ERR", s.splitlines()[0], err); continue
    secs, syms = prog; start, end = secs[".text"][0], syms["__cell_end"]
    ref = uni(secs, start, end)
    for name, fn in (("icicle", ici), ("pcode", pco)):
        got = fn(secs, start, end)
        if got == ref: ok[name] += 1
        else:
            d = got if isinstance(got, str) else {(REGS + ["nzcv"])[i]: (hex(ref[i]), hex(g)) for i, g in enumerate(got) if g != ref[i]}
            print(f"MISMATCH {name}: {s.splitlines()[0]!r}... {d}")
print(len(SN), "snippets; agree with unicorn:", ok)
