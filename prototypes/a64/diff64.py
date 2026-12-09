"""AArch64 differential test: icicle vs unicorn (test oracle only)."""
import os, sys
import icicle as I, unicorn as U, unicorn.arm64_const as A
from run import assemble
from link import link
SN = [
 "mov x0, #10\nmov x1, #-10\nmov w2, #-1\nmovz x3, #0xffff, lsl #48",
 "mov x0, #5\nsubs x1, x0, #5\ncset x2, eq\ncsel x3, x0, x1, ne",
 "mov x0, #-1\nadds x1, x0, #1\nadc x2, xzr, xzr\nsbc x3, xzr, xzr\nadds w4, w0, #1",
 "ldr x0, =0x123456789\nlsr x1, x0, #4\nasr x2, x0, #63\nror x3, x0, #8\nlsl w4, w0, #3",
 "ldr x0, =123456\nldr x1, =-77\nmul x2, x0, x1\nmadd x3, x0, x1, x2\nsmulh x4, x0, x1\numulh x5, x0, x1\nsdiv x6, x1, x0\nudiv x7, x0, x1",
 "mov x0, #1\nmov x1, #2\nstp x0, x1, [sp, #-16]!\nldp x2, x3, [sp], #16\nmov x4, sp",
 "ldr x0, =buf\nmov w1, #0x1ff\nstrb w1, [x0]\nstrh w1, [x0, #2]\nldrb w2, [x0]\nldrh w3, [x0, #2]\nldrsb x4, [x0]\nldrsh w5, [x0, #2]\n.data\nbuf: .space 16\n.text",
 "mov x0, #0\nmov x1, #0\nl: add x0, x0, x1\nadd x1, x1, #1\ncmp x1, #100\nb.lt l",
 "mov x0, #7\ncmp x0, #3\ncset x1, gt\ncset x2, hi\ncset x3, ge\ncset x4, mi\ncinc x5, x0, le",
 "ldr x0, =0x00f0\nclz x1, x0\nrev x2, x0\nuxtb x3, w0\nsxth x4, w0\nbic x5, x0, #0x30\neor x6, x0, #0xff\nubfx x7, x0, #4, #4",
 "ldr x0, =tbl\nmov x1, #2\nldr x2, [x0, x1, lsl #3]\nadd x3, x0, x1, lsl #3\nldr x4, [x3], #8\n.data\ntbl: .quad 5,6,7,8\n.text",
 "mov x1, #1\nbl f\nb e\nf: stp x29, x30, [sp, #-16]!\nadd x1, x1, #1\nldp x29, x30, [sp], #16\nret\ne: mov x2, x1",
 "mov x0, #0\ncbz x0, 1f\nmov x1, #9\n1: tbnz x0, #0, 2f\nmov x2, #3\n2: neg x3, x2\nmvn x4, x2\nmsub x5, x2, x2, x3",
]
REGS = [f"x{i}" for i in range(29)] + ["sp"]
def load(src):
    obj, err, _ = assemble(src)
    if obj is None: raise SystemExit(err)
    secs, d, miss = link(obj, {".text": 0x10000, ".data": 0x400000, ".bss": 0x410000}, {})
    return secs, d["__cell_end"]
def uni(secs, end):
    u = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM)
    u.mem_map(0x10000, 0x100000); u.mem_map(0x400000, 0x100000); u.mem_map(0x7ff00000, 0x100000)
    for a, d in secs.values():
        if d: u.mem_write(a, bytes(d))
    u.reg_write(A.UC_ARM64_REG_NZCV, 0); u.reg_write(A.UC_ARM64_REG_SP, 0x80000000); u.emu_start(0x10000, end, count=100000)
    return [u.reg_read(getattr(A, f"UC_ARM64_REG_{r.upper()}")) for r in REGS] + [u.reg_read(A.UC_ARM64_REG_NZCV) >> 28]
def ici(secs, end, jit):
    e = I.Icicle("aarch64", jit=jit)
    e.mem_map(0x10000, 0x100000, I.MemoryProtection.ExecuteReadWrite); e.mem_map(0x400000, 0x100000, I.MemoryProtection.ReadWrite); e.mem_map(0x7ff00000, 0x100000, I.MemoryProtection.ReadWrite)
    for a, d in secs.values():
        if d: e.mem_write(a, bytes(d))
    e.sp = 0x80000000; e.pc = 0x10000; e.icount_limit = 100000; st = e.run_until(end)
    if e.pc != end: return f"stopped {st} {e.exception_code} pc={e.pc:#x}"
    f = [e.reg_read(x) for x in ("NG", "ZR", "CY", "OV")]
    return [e.reg_read(r) for r in REGS] + [f[0] << 3 | f[1] << 2 | f[2] << 1 | f[3]]
for jit in (True, False):
    ok = 0
    for s in SN:
        secs, end = load(s); ref = uni(secs, end); got = ici(secs, end, jit)
        if got == ref: ok += 1
        else: print(f"MISMATCH jit={jit} {s.splitlines()[0]!r}:", got if isinstance(got, str) else {(REGS + ['nzcv'])[i]: (hex(ref[i]), hex(g)) for i, g in enumerate(got) if g != ref[i]})
    print(f"jit={jit}: {ok}/{len(SN)} agree with unicorn")
