"""Bonus: run the recommended stack on Windows x86-64 (tested under Wine: run with Windows python.exe from this folder, with capstone, icicle-emu, unicorn, ziglang and pyelftools installed)."""
import os, subprocess, tempfile, time, sys, platform, struct
import ziglang, icicle as I, capstone, unicorn as U
from elftools.elf.elffile import ELFFile
ZIG = os.path.join(os.path.dirname(ziglang.__file__), "zig.exe")
print(platform.system(), platform.machine(), sys.version.split()[0])
def asm(src):
    with tempfile.TemporaryDirectory() as d:
        s, o, e = (os.path.join(d, n) for n in ("cell.s", "cell.o", "cell.elf"))
        open(s, "w").write(src + "\n__cell_end:\n")
        r = subprocess.run([ZIG, "clang", "--target=armv7-linux-gnueabihf", "-mcpu=cortex-a76", "-c", s, "-o", o], capture_output=True, text=True)
        if r.returncode: return None, r.stderr.replace(s, "cell")
        r = subprocess.run([ZIG, "ld.lld", "-m", "armelf_linux_eabi", "-Ttext=0x10000", "-Tdata=0x20000", "-e", "0x10000", o, "-o", e], capture_output=True, text=True)
        if r.returncode: return None, r.stderr
        import io; f = ELFFile(io.BytesIO(open(e, "rb").read()))
        secs = {n: (f.get_section_by_name(n)["sh_addr"], f.get_section_by_name(n).data()) for n in (".text", ".data")}
        end = [x["st_value"] for x in f.get_section_by_name(".symtab").iter_symbols() if x.name == "__cell_end"][0]
        return (secs, end), None
for i in range(3):
    t = time.perf_counter(); p, err = asm(open("prog.s").read()); print(f"zig asm+link #{i}: {(time.perf_counter()-t)*1e3:.0f} ms")
_, err = asm(open("bad.s").read()); print("bad.s first lines:", err.splitlines()[:2])
secs, end = p
for jit in (True, False):
    e = I.Icicle("armv7a", jit=jit)
    for a, d in secs.values(): e.mem_map(a, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_write(a, d)
    e.pc = 0x10000; e.icount_limit = 10**6; st = e.run_until(end)
    print(f"icicle jit={jit}: {st} pc={e.pc:#x} r0-r3={[e.reg_read(f'r{j}') for j in range(4)]}")
u = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_ARM)
for a, d in secs.values(): u.mem_map(a, 0x10000); u.mem_write(a, d)
u.emu_start(0x10000, end); import unicorn.arm_const as A
print("unicorn r0-r3:", [u.reg_read(getattr(A, f"UC_ARM_REG_R{j}")) for j in range(4)])
md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
print("capstone:", [f"{x.mnemonic} {x.op_str}" for x in md.disasm(secs[".text"][1][:8], 0x10000)])
(s2, end2), _ = asm(open("svc.s").read()); e = I.Icicle("armv7a", jit=False)
for a, d in s2.values(): e.mem_map(a, 0x10000, I.MemoryProtection.ExecuteReadWrite); e.mem_write(a, d)
e.pc = 0x10000; e.icount_limit = 10**6; out = b""
while e.pc != end2:
    e.run_until(end2)
    if e.exception_code == I.ExceptionCode.Syscall: out += e.mem_read(e.reg_read("r1"), e.reg_read("r2")); e.pc += 4
    elif e.pc != end2: print("stop", e.exception_code); break
print("svc output:", out)
