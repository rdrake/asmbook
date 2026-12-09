"""icicle (with the spec fix) against unicorn, used here only as a test oracle (GPL-2.0)."""

from __future__ import annotations

import pytest

unicorn = pytest.importorskip("unicorn")
from unicorn import arm64_const as uc  # noqa: E402

from asmbook.assemblers import find_assembler  # noqa: E402
from asmbook.emulators import Icicle, StopKind  # noqa: E402
from asmbook.linker import END_LABEL, link  # noqa: E402

SNIPPETS = [
    "mov x0, #10\nmov x1, #-10\nmov w2, #-1\nmovz x3, #0xffff, lsl #48",
    "mov x0, #5\nsubs x1, x0, #5\ncset x2, eq\ncsel x3, x0, x1, ne",
    "mov x0, #-1\nadds x1, x0, #1\nadc x2, xzr, xzr\nsbc x3, xzr, xzr\nadds w4, w0, #1",
    "ldr x0, =0x123456789\nlsr x1, x0, #4\nasr x2, x0, #63\nror x3, x0, #8\nlsl w4, w0, #3",
    (
        "ldr x0, =123456\nldr x1, =-77\nmul x2, x0, x1\nmadd x3, x0, x1, x2\nsmulh x4, x0, x1\n"
        "umulh x5, x0, x1\nsdiv x6, x1, x0\nudiv x7, x0, x1"
    ),
    "mov x0, #1\nmov x1, #2\nstp x0, x1, [sp, #-16]!\nldp x2, x3, [sp], #16\nmov x4, sp",
    (
        "ldr x0, =buf\nmov w1, #0x1ff\nstrb w1, [x0]\nstrh w1, [x0, #2]\nldrb w2, [x0]\n"
        "ldrh w3, [x0, #2]\nldrsb x4, [x0]\nldrsh w5, [x0, #2]\n.data\nbuf: .space 16\n.text"
    ),
    "mov x0, #0\nmov x1, #0\nl: add x0, x0, x1\nadd x1, x1, #1\ncmp x1, #100\nb.lt l",
    "mov x0, #7\ncmp x0, #3\ncset x1, gt\ncset x2, hi\ncset x3, ge\ncset x4, mi\ncinc x5, x0, le",
    (
        "ldr x0, =0x00f0\nclz x1, x0\nrev x2, x0\nuxtb x3, w0\nsxth x4, w0\nbic x5, x0, #0x30\n"
        "eor x6, x0, #0xff\nubfx x7, x0, #4, #4"
    ),
    (
        "ldr x0, =tbl\nmov x1, #2\nldr x2, [x0, x1, lsl #3]\nadd x3, x0, x1, lsl #3\n"
        "ldr x4, [x3], #8\n.data\ntbl: .quad 5,6,7,8\n.text"
    ),
    (
        "mov x1, #1\nbl f\nb e\nf: stp x29, x30, [sp, #-16]!\nadd x1, x1, #1\n"
        "ldp x29, x30, [sp], #16\nret\ne: mov x2, x1"
    ),
    (
        "mov x0, #0\ncbz x0, 1f\nmov x1, #9\n1: tbnz x0, #0, 2f\nmov x2, #3\n2: neg x3, x2\n"
        "mvn x4, x2\nmsub x5, x2, x2, x3"
    ),
    # every literal-load form, with values that need all 64 bits or a sign
    (
        "ldr x0, =-1\nldr x1, =0x8000000000000000\nldr w2, =0x80000000\nldrsw x3, l1\n"
        "ldr x4, l2\nldr w5, l2\nb 1f\n.balign 8\nl1: .word -3\nl2: .quad 0x1122334455667788\n1:"
    ),
    (
        "adrp x0, d\nadd x0, x0, :lo12:d\nldr x1, [x0]\nldr w2, [x0, #8]\nldrsw x3, [x0, #8]\n"
        "movz x4, #:abs_g1:d\nmovk x4, #:abs_g0_nc:d\n.data\nd: .quad -2\n.word -4\n.text"
    ),
]
REGISTERS = [f"x{i}" for i in range(29)] + ["sp"]
TEXT, DATA, STACK_TOP = 0x400000, 0x10000000, 0x80000000


def _place(source: str):  # noqa: ANN202
    assembly = find_assembler().assemble(f"{source}\n.text\n{END_LABEL}:\n")
    assert assembly.obj, assembly.diagnostics
    cursor = {True: TEXT, False: DATA}

    def allocate(_name: str, size: int, alignment: int, executable: bool, _writable: bool) -> int:  # noqa: FBT001
        address = -(-cursor[executable] // alignment) * alignment
        cursor[executable] = address + size
        return address

    return link(assembly.obj, source, allocate, {})


def _icicle(cell) -> list[int]:  # noqa: ANN001
    cpu = Icicle()
    cpu.map(TEXT, 0x10000, writable=False, executable=True)
    cpu.map(DATA, 0x10000, writable=True, executable=False)
    cpu.map(STACK_TOP - 0x10000, 0x10000, writable=True, executable=False)
    for section in cell.sections:
        cpu.write(section.address, bytes(section.data))
    cpu.set("sp", STACK_TOP)
    cpu.set("pc", cell.start)
    assert cpu.run(cell.end, 100_000).kind is StopKind.END
    flags = [cpu.get(f) for f in "nzcv"]
    return [cpu.get(r) for r in REGISTERS] + [
        flags[0] << 3 | flags[1] << 2 | flags[2] << 1 | flags[3]
    ]


def _unicorn(cell) -> list[int]:  # noqa: ANN001
    cpu = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
    for base in (TEXT, DATA, STACK_TOP - 0x10000):
        cpu.mem_map(base, 0x10000)
    for section in cell.sections:
        cpu.mem_write(section.address, bytes(section.data))
    cpu.reg_write(uc.UC_ARM64_REG_NZCV, 0)
    cpu.reg_write(uc.UC_ARM64_REG_SP, STACK_TOP)
    cpu.emu_start(cell.start, cell.end, count=100_000)
    values = [cpu.reg_read(getattr(uc, f"UC_ARM64_REG_{r.upper()}")) for r in REGISTERS]
    return [*values, cpu.reg_read(uc.UC_ARM64_REG_NZCV) >> 28]


@pytest.mark.parametrize("source", SNIPPETS, ids=[s.split("\n")[0] for s in SNIPPETS])
def test_icicle_matches_unicorn(source: str) -> None:
    cell = _place(source)
    expected, got = _unicorn(cell), _icicle(cell)
    names = [*REGISTERS, "nzcv"]
    assert {n: hex(g) for n, g, e in zip(names, got, expected, strict=True) if g != e} == {}
