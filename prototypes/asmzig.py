"""Assemble+link a cell with zig's clang/lld (subprocess)."""
import os, subprocess, tempfile, time, sysconfig
from elftools.elf.elffile import ELFFile
ZIG = os.path.join(sysconfig.get_paths()["purelib"], "ziglang", "zig")
TEXT, DATA = 0x10000, 0x20000
def assemble(src, text=TEXT, data=DATA):
    with tempfile.TemporaryDirectory() as d:
        s, o, e = (os.path.join(d, n) for n in ("cell.s", "cell.o", "cell.elf"))
        open(s, "w").write(src + "\n__cell_end:\n")
        t = time.perf_counter()
        r = subprocess.run([ZIG, "cc", "-target", "arm-linux-musleabihf", "-mcpu=cortex_a76", "-c", s, "-o", o], capture_output=True, text=True)
        ta = time.perf_counter() - t
        if r.returncode: return None, r.stderr.replace(s, "cell"), (ta, 0)
        t = time.perf_counter()
        r = subprocess.run([ZIG, "ld.lld", "-m", "armelf_linux_eabi", f"-Ttext={text:#x}", f"-Tdata={data:#x}", "-e", f"{text:#x}", o, "-o", e], capture_output=True, text=True)
        tl = time.perf_counter() - t
        if r.returncode: return None, r.stderr, (ta, tl)
        f = ELFFile(open(e, "rb"))
        secs = {n: (f.get_section_by_name(n)["sh_addr"], f.get_section_by_name(n).data()) for n in (".text", ".data") if f.get_section_by_name(n)}
        syms = {s.name: s["st_value"] for s in f.get_section_by_name(".symtab").iter_symbols() if s.name and s["st_info"]["type"] != "STT_FILE"}
        return (secs, syms), None, (ta, tl)
