"""Every installed assembler back end gives the same machine behaviour."""

from __future__ import annotations

import shutil

import pytest

from asmbook.assemblers import CANDIDATES, AssemblerError, find_assembler
from asmbook.machine import CellError, Machine

LITERALS = """\
ldr x0, =-77
ldr x1, =0x123456789
ldr w2, =0xfedcba98
ldrsw x3, lit
b 1f
.balign 4
lit: .word -2
1:
"""
NAMES = sorted({kind.name for kind, command in CANDIDATES if shutil.which(command[0])})


def _machine(name: str) -> Machine:
    try:
        return Machine(find_assembler(name))
    except AssemblerError:
        pytest.skip(f"no working '{name}' assembler here")


@pytest.fixture(params=NAMES or ["none"])
def machine(request: pytest.FixtureRequest) -> Machine:
    if request.param == "none":
        pytest.fail("no assembler installed")
    return _machine(request.param)


def test_brief_program(machine: Machine) -> None:
    machine.execute(
        ".data\nnums: .word 10, -10, 100\n.text\nmov w0, #10\nldr x1, =nums\n"
        "ldr w2, [x1, #4]\nbl helper\nb done\nhelper: add w3, w0, w2\nret\ndone:\n"
    )
    regs = machine.registers()
    assert regs["x0"] == 10
    assert regs["x1"] == machine.symbols["nums"]
    assert regs["x2"] & 0xFFFFFFFF == (-10) & 0xFFFFFFFF
    assert regs["x3"] == 0


def test_literal_loads_are_64_bit(machine: Machine) -> None:
    machine.execute(LITERALS)
    regs = machine.registers()
    assert regs["x0"] == (-77) % (1 << 64)
    assert regs["x1"] == 0x123456789
    assert regs["x2"] == 0xFEDCBA98
    assert regs["x3"] == (-2) % (1 << 64)


def test_every_error_has_its_line(machine: Machine) -> None:
    with pytest.raises(CellError) as caught:
        machine.execute("mov w0, #1\nfoo x1\nnop\nadd w0, w1, x2\n")
    text = "\n".join(caught.value.lines)
    assert "line 2:" in text
    assert "line 4:" in text


def test_undefined_label_in_literal_pool(machine: Machine) -> None:
    with pytest.raises(CellError) as caught:
        machine.execute("nop\nnop\nldr x0, =nosuch\n")
    assert caught.value.lines[0].startswith("line 3:")


def test_fault_maps_to_line(machine: Machine) -> None:
    with pytest.raises(CellError) as caught:
        machine.execute("nop\nmov x9, #8\nstr x0, [x9]\n")
    assert "line 3" in caught.value.message


def test_store_into_code_is_a_fault(machine: Machine) -> None:
    with pytest.raises(CellError) as caught:
        machine.execute("adr x1, here\nldr w2, =0xd2800040\nstr w2, [x1]\nhere: mov x0, #1\n")
    assert caught.value.name == "Fault"


def test_adr_reaches_the_cells_data(machine: Machine) -> None:
    machine.execute('.data\nmsg: .ascii "hi\\n"\n.text\nadr x1, msg\n')
    assert machine.registers()["x1"] == machine.symbols["msg"]


def test_rodata_is_read_only(machine: Machine) -> None:
    with pytest.raises(CellError) as caught:
        machine.execute(".section .rodata\nk: .quad 1\n.text\nldr x1, =k\nstr xzr, [x1]\n")
    assert caught.value.name == "Fault"
    assert "line 5" in caught.value.message


def test_far_adr_names_its_line_and_a_fix(machine: Machine) -> None:
    machine.execute(".data\nfar: .quad 1\n.space 0x180000\n")  # 1.5 MiB: next code is out of reach
    with pytest.raises(CellError) as caught:
        machine.execute("nop\nadr x1, far\n")
    assert caught.value.lines[0].startswith("line 2:")
    assert "ldr x1, =label" in caught.value.message


def test_spec_copy_is_private() -> None:
    from asmbook import emulators  # noqa: PLC0415

    root = emulators._patched_spec()  # noqa: SLF001
    assert emulators._private(root)  # noqa: SLF001
