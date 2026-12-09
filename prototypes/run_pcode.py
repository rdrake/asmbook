"""Minimal p-code interpreter over pypcode (prototype; A32 only)."""
import sys, time, pypcode
from pypcode import OpCode as O
from asmzig import assemble
class Fault(Exception): pass
class CPU:
    def __init__(s):
        s.ctx = pypcode.Context("ARM:LE:32:v8"); s.regs = bytearray(0x10000); s.uniq = bytearray(0x400000)
        s.mem = {}; s.cache = {}
        R = s.ctx.registers; s.R = {n: (R[n].offset, R[n].size) for n in R}
    def map(s, a, n):
        for p in range(a >> 12, (a + n + 0xfff) >> 12): s.mem.setdefault(p, bytearray(0x1000))
    def rd(s, a, n):
        out = bytearray()
        for i in range(n):
            pg = s.mem.get((a + i) >> 12)
            if pg is None: raise Fault(f"read from unmapped {a+i:#x}")
            out.append(pg[(a + i) & 0xfff])
        return bytes(out)
    def wr(s, a, b):
        for i, x in enumerate(b):
            pg = s.mem.get((a + i) >> 12)
            if pg is None: raise Fault(f"write to unmapped {a+i:#x}")
            pg[(a + i) & 0xfff] = x
    def reg(s, n, v=None):
        o, z = s.R[n]
        if v is None: return int.from_bytes(s.regs[o:o+z], "little")
        s.regs[o:o+z] = (v & ((1 << 8*z) - 1)).to_bytes(z, "little")
    def get(s, vn):
        sp = vn.space.name
        if sp == "const": return vn.offset
        if sp == "register": b = s.regs[vn.offset:vn.offset+vn.size]
        elif sp == "unique": b = s.uniq[vn.offset:vn.offset+vn.size]
        else: b = s.rd(vn.offset, vn.size)
        return int.from_bytes(b, "little")
    def put(s, vn, v):
        b = (v & ((1 << 8*vn.size) - 1)).to_bytes(vn.size, "little"); sp = vn.space.name
        if sp == "register": s.regs[vn.offset:vn.offset+vn.size] = b
        elif sp == "unique": s.uniq[vn.offset:vn.offset+vn.size] = b
        else: s.wr(vn.offset, b)
    def step(s, svc):
        pc = s.reg("pc"); t = s.cache.get(pc)
        if t is None:
            t = s.ctx.translate(s.rd(pc, 4), pc, max_instructions=1).ops; s.cache[pc] = t
        nxt = pc + 4; i = 0; n = len(t)
        while i < n:
            op = t[i]; c = op.opcode; ins = op.inputs; i += 1
            g = s.get
            if c == O.IMARK: continue
            if c in (O.BRANCH, O.CALL):
                d = ins[0]
                if d.space.name == "const": i += d.offset - 1; continue  # relative p-code branch
                nxt = d.offset; break
            if c in (O.BRANCHIND, O.CALLIND, O.RETURN): nxt = g(ins[0]); break
            if c == O.CBRANCH:
                if g(ins[1]):
                    d = ins[0]
                    if d.space.name == "const": i += d.offset - 1; continue
                    nxt = d.offset; break
                continue
            if c == O.STORE: s.wr(g(ins[1]), (g(ins[2]) & ((1 << 8*ins[2].size)-1)).to_bytes(ins[2].size, "little")); continue
            if c == O.CALLOTHER:
                if str(op).startswith("software_interrupt"): svc(s)
                elif not str(op).startswith("setISAMode"): raise Fault(f"unsupported: {op}")
                continue
            out = op.output; z = out.size; m = (1 << 8*z) - 1
            a = g(ins[0]); b = g(ins[1]) if len(ins) > 1 else 0
            sz = ins[0].size; sb = 1 << (8*sz - 1); sm = (1 << 8*sz) - 1
            sa = a - (1 << 8*sz) if a & sb else a
            if c == O.LOAD: v = int.from_bytes(s.rd(b, z), "little")
            elif c == O.COPY: v = a
            elif c == O.INT_ADD: v = a + b
            elif c == O.INT_SUB: v = a - b
            elif c == O.INT_MULT: v = a * b
            elif c == O.INT_AND or c == O.BOOL_AND: v = a & b
            elif c == O.INT_OR or c == O.BOOL_OR: v = a | b
            elif c == O.INT_XOR or c == O.BOOL_XOR: v = a ^ b
            elif c == O.BOOL_NEGATE: v = a ^ 1
            elif c == O.INT_NEGATE: v = ~a
            elif c == O.INT_2COMP: v = -a
            elif c == O.INT_EQUAL: v = int(a == b)
            elif c == O.INT_NOTEQUAL: v = int(a != b)
            elif c == O.INT_LESS: v = int(a < b)
            elif c == O.INT_LESSEQUAL: v = int(a <= b)
            elif c in (O.INT_SLESS, O.INT_SLESSEQUAL):
                sb2 = b - (1 << 8*sz) if b & sb else b; v = int(sa < sb2) if c == O.INT_SLESS else int(sa <= sb2)
            elif c == O.INT_ZEXT: v = a
            elif c == O.INT_SEXT: v = sa
            elif c == O.INT_LEFT: v = a << b if b < 64 else 0
            elif c == O.INT_RIGHT: v = a >> b
            elif c == O.INT_SRIGHT: v = sa >> min(b, 64)
            elif c == O.INT_CARRY: v = int(a + b > sm)
            elif c == O.INT_SCARRY: r = (a + b) & sm; v = int(bool(~(a ^ b) & (a ^ r) & sb))
            elif c == O.INT_SBORROW: r = (a - b) & sm; v = int(bool((a ^ b) & (a ^ r) & sb))
            elif c == O.SUBPIECE: v = a >> (8*b)
            elif c == O.POPCOUNT: v = bin(a).count("1")
            elif c == O.LZCOUNT: v = 8*sz - a.bit_length()
            elif c == O.INT_DIV: v = a // b if b else 0
            elif c == O.INT_SDIV:
                sb2 = b - (1 << 8*sz) if b & sb else b; v = int(sa / sb2) if sb2 else 0
            else: raise Fault(f"unimplemented p-code {c}")
            s.put(out, v & m)
        s.reg("pc", nxt)
def run(prog, limit_s=5.0, trace=False, cpu=None):
    secs, syms = prog
    t0 = time.perf_counter(); c = cpu or CPU(); tnew = time.perf_counter() - t0
    for a, d in secs.values(): c.map(a, 0x10000); c.wr(a, d)
    c.map(0x7fff0000, 0x10000); c.reg("sp", 0x80000000); c.reg("pc", secs[".text"][0])
    out = []; end = syms["__cell_end"]; n = 0; steps = []
    regs = [f"r{i}" for i in range(13)] + ["sp", "lr"]
    def svc(c):
        if c.reg("r7") == 4: out.append(c.rd(c.reg("r1"), c.reg("r2")).decode()); c.reg("r0", c.reg("r2"))
    t0 = time.perf_counter()
    try:
        while c.reg("pc") != end:
            if trace: b = {r: c.reg(r) for r in regs}
            c.step(svc); n += 1
            if trace: steps.append({r: c.reg(r) for r in regs if c.reg(r) != b[r]})
            if n & 0xfff == 0 and time.perf_counter() - t0 > limit_s: return f"timeout pc={c.reg('pc'):#x} n={n}"
    except Fault as e: return f"fault at pc={c.reg('pc'):#x}: {e}"
    return dict(regs={r: c.reg(r) for r in ("r0","r1","r2","r3")}, flags=[c.reg(f) for f in ("NG","ZR","CY","OV")], out="".join(out), tnew=tnew, trun=time.perf_counter()-t0, n=n, steps=steps)
if __name__ == "__main__":
    for f in sys.argv[1:]:
        prog, err, ts = assemble(open(f).read())
        if err: print(err); continue
        r = run(prog, trace="trace" in f, limit_s=2)
        print(f, r if isinstance(r, str) else {k: (hex(v) if isinstance(v,int) else v) for k,v in r.items()})
