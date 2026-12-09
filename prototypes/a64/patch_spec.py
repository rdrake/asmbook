"""Copy icicle's AArch64 SLEIGH spec and fix 64-bit LDR (literal): Ghidra has `*:4`, the
architecture loads 8 bytes. Prints the directory to use as GHIDRA_SRC."""
import os, shutil, sys, icicle
src = os.path.join(os.path.dirname(icicle.__file__), "Ghidra", "Processors", "AARCH64")
dst_root = sys.argv[1]; dst = os.path.join(dst_root, "Ghidra", "Processors", "AARCH64")
shutil.rmtree(dst, ignore_errors=True); shutil.copytree(src, dst)
p = os.path.join(dst, "data", "languages", "AARCH64base.sinc"); s = open(p).read()
old = ":ldr Rt_GPR64, AddrLoc19\nis size.ldstr=1 & b_2729=3 & v=0 & b_2425=0 & AddrLoc19 & Rt_GPR64\n{\n\tRt_GPR64 = *:4 AddrLoc19;"
assert s.count(old) == 1, "spec changed upstream: re-check the fix"
open(p, "w").write(s.replace(old, old.replace("*:4", "*:8"))); print(dst_root)
