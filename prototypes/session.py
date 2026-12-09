"""Cross-cell prototype: append each cell, link against earlier symbols, persistent CPU."""
import io, os, subprocess, tempfile, time, sysconfig
from elftools.elf.elffile import ELFFile
import ziglang; ZIG = os.path.join(os.path.dirname(ziglang.__file__), "zig.exe" if os.name == "nt" else "zig")
AS = os.environ.get("ASM", "zig")  # zig | gnu | llvm
def tools(s, o, e, text, data, defs):
    if AS == "gnu":
        a = ["arm-linux-gnueabihf-as", "-o", o, s]; l = ["arm-linux-gnueabihf-ld"]
    elif AS == "llvm":
        a = ["llvm-mc", "-triple=armv7-linux-gnueabihf", "-filetype=obj", "-o", o, s]; l = ["ld.lld", "-m", "armelf_linux_eabi"]
    else:
        a = [ZIG, "clang", "--target=armv7-linux-gnueabihf", "-mcpu=cortex-a76", "-c", s, "-o", o]; l = [ZIG, "ld.lld", "-m", "armelf_linux_eabi"]
    l = l + [f"-Ttext={text:#x}", f"-Tdata={data:#x}", "-e", f"{text:#x}", "--no-warn-rwx-segments" if AS == "gnu" else "-z", *(["norelro"] if AS != "gnu" else []), *[f"--defsym={k}={v:#x}" for k, v in defs.items()], o, "-o", e]
    return a, l
class Session:
    def __init__(s): s.syms = {}; s.text = 0x10000; s.data = 0x80000
    def assemble(s, src):
        with tempfile.TemporaryDirectory() as d:
            p, o, e = (os.path.join(d, n) for n in ("cell.s", "cell.o", "cell.elf"))
            open(p, "w").write(src + "\n.text\n__cell_end:\n")
            t = time.perf_counter()
            a, _ = tools(p, o, e, 0, 0, {})
            r = subprocess.run(a, capture_output=True, text=True); ta = time.perf_counter() - t
            if r.returncode: return None, r.stderr.replace(p, "cell"), ta
            und = {x.name for x in ELFFile(open(o, "rb")).get_section_by_name(".symtab").iter_symbols() if x.name and x["st_shndx"] == "SHN_UNDEF"}
            missing = und - s.syms.keys()
            if missing: return None, f"undefined: {sorted(missing)}", ta
            _, l = tools(p, o, e, s.text, s.data, {k: s.syms[k] for k in und})
            r = subprocess.run(l, capture_output=True, text=True); tt = time.perf_counter() - t
            if r.returncode: return None, r.stderr, tt
            f = ELFFile(io.BytesIO(open(e, "rb").read()))  # no open handle: Windows cannot delete it
            secs = {n: (f.get_section_by_name(n)["sh_addr"], f.get_section_by_name(n).data()) for n in (".text", ".data") if f.get_section_by_name(n)}
            new = {x.name: x["st_value"] for x in f.get_section_by_name(".symtab").iter_symbols() if x.name and x["st_info"]["type"] in ("STT_NOTYPE", "STT_FUNC", "STT_OBJECT") and x["st_shndx"] != "SHN_ABS"}
            end = new.pop("__cell_end")
            s.syms.update({k: v for k, v in new.items() if not k.startswith("$")})
            start = secs[".text"][0]
            s.text = (start + len(secs[".text"][1]) + 0xfff) & ~0xfff
            if ".data" in secs: s.data = (secs[".data"][0] + len(secs[".data"][1]) + 15) & ~15
            return (secs, start, end), None, tt
