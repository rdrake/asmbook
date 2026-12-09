"""armulator (MIT, pure-Python ARMv6) through the same harness."""
import sys, time
from armulator.armv6.arm_v6 import ArmV6
from armulator.armv6.memory_types import RAM
from armulator.armv6.memory_controller_hub import MemoryController
from asmzig import assemble
class SVC(Exception): pass
def cpu(secs):
    a = ArmV6()
    a.registers.sctlr.m = 0; a.registers.sctlr.te = 0; a.take_reset()
    for base, size in ((0x10000, 0x10000), (0x20000, 0x10000), (0x7fff0000, 0x10000)):
        ram = RAM(size); a.mem.memories.append(MemoryController(ram, base, base + size))
    for addr, d in secs.values():
        for i, b in enumerate(d): a.mem_u_set(addr + i, 1, b)
    return a
def run(prog, limit=100000, on_svc=None):
    secs, syms = prog; a = cpu(secs); end = syms["__cell_end"]
    a.registers.set_sp(0x80000000); a.registers.branch_to(secs[".text"][0])
    out = []
    def svc(*args):
        if a.registers.get(7) == 4:
            out.append(bytes(a.mem_u_get(a.registers.get(1) + i, 1) for i in range(a.registers.get(2))).decode())
            a.registers.set(0, a.registers.get(2))
    a.call_supervisor = svc
    n = 0; t = time.perf_counter()
    while a.registers.get_pc() - 8 != end and n < limit:   # get_pc reads PC+8 in ARM state
        a.emulate_cycle(); n += 1
    return a, n, time.perf_counter() - t, "".join(out)
if __name__ == "__main__":
    for f in sys.argv[1:]:
        prog, err, _ = assemble(open(f).read())
        a, n, dt, out = run(prog)
        c = a.registers.cpsr
        print(f, "r0-r3", [a.registers.get(i) for i in range(4)], "n", n, f"{n/dt/1e3:.1f} k insn/s", repr(out))
