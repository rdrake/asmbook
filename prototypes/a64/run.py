"""AArch64 prototype: any assembler -> link.py -> icicle (or unicorn as oracle)."""
import os, subprocess, sys, tempfile, time
import icicle as I
if os.environ.get("GHIDRA_PATCH"): os.environ["GHIDRA_SRC"] = os.environ["GHIDRA_PATCH"]  # patched spec (patch_spec.py)
from link import link
ASM = os.environ.get("ASM", "clang")
def assemble(src):
    with tempfile.TemporaryDirectory() as d:
        s, o = os.path.join(d, "cell.s"), os.path.join(d, "cell.o")
        open(s, "w").write(src + "\n.text\n__cell_end:\n")
        cmd = {"clang": ["clang", "--target=aarch64-linux-gnu", "-c", "-g", s, "-o", o],
               "gnu": ["as", "-g", "-o", o, s],
               "llvm": ["llvm-mc", "-triple=aarch64-linux-gnu", "-filetype=obj", "-g", "-o", o, s]}[ASM]
        t = time.perf_counter(); r = subprocess.run(cmd, capture_output=True, text=True); dt = time.perf_counter() - t
        if r.returncode: return None, r.stderr.replace(s, "cell"), dt
        return open(o, "rb").read(), r.stderr.replace(s, "cell"), dt
class Session:
    def __init__(s, jit=True):
        s.e = I.Icicle("aarch64", jit=jit); s.syms = {}; s.text = 0x10000; s.data = 0x400000
        s.e.mem_map(0x10000, 0x100000, I.MemoryProtection.ExecuteReadWrite)
        s.e.mem_map(0x400000, 0x100000, I.MemoryProtection.ReadWrite)
        s.e.mem_map(0x7ff00000, 0x100000, I.MemoryProtection.ReadWrite); s.e.sp = 0x80000000
    def cell(s, src, limit_s=5.0):
        obj, err, dt = assemble(src)
        if obj is None: return f"ASM ERROR\n{err}"
        t = time.perf_counter()
        secs, defined, missing = link(obj, {".text": s.text, ".data": s.data, ".bss": s.data + 0x10000}, s.syms)
        if missing: return f"undefined: {missing}"
        tl = time.perf_counter() - t
        for name, (a, d) in secs.items():
            if d: s.e.mem_write(a, bytes(d))
        end = defined.pop("__cell_end"); start = s.text
        s.syms.update(defined)
        s.text = (start + len(secs[".text"][1]) + 0xfff) & ~0xfff
        if ".data" in secs: s.data = (s.data + len(secs[".data"][1]) + 15) & ~15
        e = s.e; e.pc = start; e.reg_write("x30", end); out = []; t0 = time.perf_counter()  # a top-level `ret` ends the cell
        while e.pc != end:
            e.icount_limit = e.icount + 1_000_000; st = e.run_until(end)
            if e.pc == end: break
            if e.exception_code == I.ExceptionCode.Syscall:
                n = e.reg_read("x8")
                if n == 64: out.append(e.mem_read(e.reg_read("x1"), e.reg_read("x2")).decode()); e.reg_write("x0", e.reg_read("x2"))
                elif n == 93: break
                else: return f"bad syscall {n}"
                e.pc += 4 if e.pc != end and e.mem_read(e.pc, 4) == b"\x01\x00\x00\xd4" else 0
                continue
            if st == I.RunStatus.InstructionLimit or e.exception_code in (I.ExceptionCode.InstructionLimit, I.ExceptionCode.NoException):
                if time.perf_counter() - t0 > limit_s: return f"timeout pc={e.pc:#x}"
                continue
            return f"stopped {e.exception_code} value={e.exception_value:#x} pc={e.pc:#x}"
        return dict(x0_3=[e.reg_read(f"x{i}") for i in range(4)], nzcv=[e.reg_read(f) for f in ("NG", "ZR", "CY", "OV")], out="".join(out), asm_ms=round(dt*1e3, 1), link_ms=round(tl*1e3, 2), run_ms=round((time.perf_counter()-t0)*1e3, 2), warn=err.strip())
if __name__ == "__main__":
    s = Session(jit=os.environ.get("JIT", "1") == "1")
    for f in sys.argv[1:]: print(f, s.cell(open(f).read()))
