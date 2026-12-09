"""The store decoder against the memory each store really changed."""

from __future__ import annotations

import pytest

from asmbook.machine import Machine
from asmbook.trace import Trace

# x1 points at buf, inside 0xaa filler; x0 and v0 hold bytes that are never 0xaa.
SETUP = """\
.data
.balign 16
before: .fill 256, 1, 0xaa
buf: .fill 512, 1, 0xaa
.text
adr x1, buf
movz x0, #0x7788
movk x0, #0x5566, lsl #16
movk x0, #0x3344, lsl #32
movk x0, #0x1122, lsl #48
dup v0.16b, w0
mov x2, #24
mov x3, #3
movn x4, #1, lsl #0
"""
# x4 = -2; each case's last instruction is the store under test.
STORES = [
    "str x0, [x1]",
    "str w0, [x1, #4]",
    "strb w0, [x1, #3]",
    "strh w0, [x1, #6]",
    "str x0, [x1, #-8]!",
    "str x0, [x1], #16",
    "stur x0, [x1, #-3]",
    "sttr x0, [x1, #5]",
    "str x0, [x1, x2]",
    "str x0, [x1, x3, lsl #3]",
    "str w0, [x1, w4, sxtw #2]",
    "strb w0, [x1, w3, uxtw]",
    "stp x0, x0, [x1, #16]",
    "stp w0, w0, [x1, #-8]!",
    "stp x0, x0, [x1], #32",
    "stnp x0, x0, [x1, #8]",
    "str q0, [x1, #32]",
    "str d0, [x1, #8]",
    "str s0, [x1, #4]",
    "str h0, [x1, #2]",
    "str b0, [x1, #1]",
    "stur q0, [x1, #-16]",
    "stp q0, q0, [x1, #-32]",
    "stp d0, d0, [x1, #16]!",
    "str q0, [x1, x2]",
    "stlr x0, [x1]",
    "stlrb w0, [x1]",
    "stlrh w0, [x1]",
    "ldxr x5, [x1]\nstxr w6, x0, [x1]",
    "ldxp x5, x7, [x1]\nstxp w6, x0, x0, [x1]",
    ".arch armv8.1-a\nswp x0, x5, [x1]",
    ".arch armv8.1-a\nstaddh w0, [x1]",
]


def _changed(old: bytes, new: bytes, base: int) -> list[int]:
    return [base + i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b]


@pytest.mark.parametrize("store", STORES)
def test_decoded_write_is_exactly_what_changed(store: str) -> None:
    machine = Machine()
    machine.execute(SETUP)
    region = machine.symbols["before"]
    old = machine.read(region, 768)
    trace = Trace()
    machine.execute(store, trace=trace)
    write = trace.rows[-1].write
    assert write is not None, f"{store}: not decoded as a store"
    changed = _changed(old, machine.read(region, 768), region)
    assert changed == list(range(write.address, write.address + len(write.new)))
    assert write.new != write.old


def test_stack_store() -> None:
    machine = Machine()
    trace = Trace()
    machine.execute("mov x0, #-1\nstr x0, [sp, #-16]!", trace=trace)
    write = trace.rows[-1].write
    assert write is not None
    assert write.address == 0x8000_0000 - 16
    assert write.new == b"\xff" * 8


@pytest.mark.parametrize(
    "load",
    ["ldr x5, [x1]", "ldp x5, x6, [x1]", "ldrb w5, [x1, x2]", "ldr q1, [x1]", "ldar x5, [x1]"],
)
def test_loads_write_nothing(load: str) -> None:
    machine = Machine()
    machine.execute(SETUP)
    trace = Trace()
    machine.execute(load, trace=trace)
    assert trace.rows[-1].write is None
