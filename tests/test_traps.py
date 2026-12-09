"""Run-time checks: the decoder, and each check through the machine."""

from __future__ import annotations

import pytest

from asmbook.machine import CellError, Machine
from asmbook.traps import Kind, Watched, decode

# (word, what it is, expected kind or None). Words checked against clang.
WORDS = [
    (0xF90003E0, "str x0, [sp]", Kind.SP_ACCESS),
    (0xA9BF7BFD, "stp x29, x30, [sp, #-16]!", Kind.SP_ACCESS),
    (0xA8C17BFD, "ldp x29, x30, [sp], #16", Kind.SP_ACCESS),
    (0xB8616BE0, "ldr w0, [sp, x1]", Kind.SP_ACCESS),
    (0x3D8003E0, "str q0, [sp]", Kind.SP_ACCESS),
    (0x385FF3E0, "ldurb w0, [sp, #-1]", Kind.SP_ACCESS),
    (0xF9400020, "ldr x0, [x1]", None),
    (0x580003E0, "ldr x0, .+0x7c (literal: bits 9:5 are imm19, not a base)", None),
    (0x910043FF, "add sp, sp, #16", None),
    (0xD10023FF, "sub sp, sp, #8", None),
    (0x94000002, "bl .+8", Kind.CALL),
    (0xD63F0100, "blr x8", Kind.CALL),
    (0xD65F03C0, "ret", Kind.RET),
    (0xD65F0020, "ret x1", Kind.RET),
    (0xD61F03C0, "br x30", None),
    (0x14000002, "b .+8", None),
]


@pytest.mark.parametrize(
    ("word", "kind"), [(w, k) for w, _, k in WORDS], ids=[t for _, t, _ in WORDS]
)
def test_decode(word: int, kind: Kind | None) -> None:
    watched = decode(word, 0x1000)
    assert (watched.kind if watched else None) is kind


def _decoded(word: int) -> Watched:
    watched = decode(word, 0x1000)
    assert watched is not None
    return watched


def test_decode_call_targets_and_registers() -> None:
    assert _decoded(0x94000002).target == 0x1008  # bl forward
    assert _decoded(0x97FFFFFF).target == 0x0FFC  # bl backward
    assert _decoded(0xD63F0100).register == 8  # blr x8
    assert _decoded(0xD65F03C0).register == 30  # ret means ret x30


def _fails(machine: Machine, source: str) -> CellError:
    with pytest.raises(CellError) as caught:
        machine.execute(source)
    return caught.value


def test_good_calls_pass() -> None:
    machine = Machine()
    result = machine.execute(
        "mov x0, #5\nmov x19, #7\nbl twice\nb done\n"
        "twice: stp x29, x30, [sp, #-16]!\nstp x19, x20, [sp, #-16]!\n"
        "mov x19, x0\nbl add1\nadd x0, x0, x19\n"
        "ldp x19, x20, [sp], #16\nldp x29, x30, [sp], #16\nret\n"
        "add1: add x0, x0, #1\nret\ndone:"
    )
    assert result.after["x0"] == 11
    assert result.after["x19"] == 7


def test_misaligned_sp_is_a_bus_error_at_the_access() -> None:
    error = _fails(Machine(), "sub sp, sp, #8\nstr x0, [sp]\nadd sp, sp, #8")
    assert error.name == "BusError"
    assert "line 2" in error.message
    assert "0x7ffffff8" in error.message


def test_misaligned_sp_without_an_access_is_fine() -> None:
    result = Machine().execute("sub sp, sp, #8\nadd sp, sp, #8")
    assert result.after["sp"] == 0x8000_0000


def test_first_instruction_of_a_cell_is_checked() -> None:
    machine = Machine()
    machine.execute("sub sp, sp, #8")
    error = _fails(machine, "str x0, [sp]")
    assert error.name == "BusError"
    assert "line 1" in error.message


def test_callee_saved_register_changed() -> None:
    error = _fails(Machine(), "mov x19, #1\nbl f\nb done\nf: mov x19, #2\nret\ndone:")
    assert error.name == "CallingConventionError"
    assert "f (line 4) returns with x19 changed at line 5" in error.message
    assert any("x19 0x1 -> 0x2 (called from line 2)" in line for line in error.lines)


def test_sp_not_restored() -> None:
    error = _fails(Machine(), "bl f\nb done\nf: sub sp, sp, #16\nret\ndone:")
    assert error.name == "CallingConventionError"
    assert "returns with sp changed" in error.message


def test_lr_overwritten_by_a_nested_call() -> None:
    error = _fails(Machine(), "bl f\nb done\nf: bl g\nret\ng: ret\ndone:")
    assert error.name == "ReturnAddressError"
    assert "ret in f (line 3) does not return to its caller (line 1)" in error.message
    assert any("The bl at f (line 3) overwrote lr." in line for line in error.lines)


def test_functions_from_earlier_cells_are_checked() -> None:
    machine = Machine()
    machine.execute("clobber: mov x20, #9\nret", run=False)
    error = _fails(machine, "bl clobber")
    assert error.name == "CallingConventionError"
    assert error.message.startswith("clobber (line 1) returns with x20 changed")


def test_blr_is_a_call() -> None:
    error = _fails(Machine(), "adr x8, f\nblr x8\nb done\nf: mov x21, #1\nret\ndone:")
    assert error.name == "CallingConventionError"


def test_checks_can_be_turned_off() -> None:
    machine = Machine()
    machine.checks.clear()
    result = machine.execute(
        "sub sp, sp, #8\nstr x0, [sp]\nadd sp, sp, #8\nmov x19, #1\nbl f\nb done\n"
        "f: mov x19, #2\nret\ndone:"
    )
    assert result.after["x19"] == 2


def test_a_fault_on_a_watched_instruction_is_still_a_fault() -> None:
    machine = Machine()
    error = _fails(machine, "mov x1, sp\nmov x2, #0x10\nmov sp, x2\nstr x0, [sp]")
    assert error.name == "Fault"
    assert "line 4" in error.message


def test_loop_through_sp_is_checked_every_time() -> None:
    machine = Machine()
    result = machine.execute(
        "sub sp, sp, #16\nmov x0, #0\nmov x1, #50000\n"
        "loop: str x0, [sp]\nldr x0, [sp]\nadd x0, x0, #1\ncmp x0, x1\nb.ne loop\n"
        "add sp, sp, #16"
    )
    assert result.after["x0"] == 50000


def test_cell_can_end_on_a_watched_instruction() -> None:
    machine = Machine()
    assert machine.execute("sub sp, sp, #16\nstr x0, [sp]").ran
    assert machine.execute("mov x0, #3\nret").after["x0"] == 3


def test_top_level_ret_after_a_bl_is_caught() -> None:
    error = _fails(Machine(), "bl g\nb done\ng: ret\ndone: ret")
    assert error.name == "ReturnAddressError"
    assert "this ret does not end the cell at line 4" in error.message
    assert any("The bl at line 1 overwrote lr." in line for line in error.lines)


def test_time_limit_suggests_turning_checks_off() -> None:
    machine = Machine()
    machine.timeout = 0.2
    error = _fails(machine, "loop: bl f\nb loop\nf: ret")
    assert error.name == "TimeLimit"
    assert any("%check off" in line for line in error.lines)
    machine.checks.clear()
    error = _fails(machine, "loop2: bl f\nb loop2")
    assert not any("%check off" in line for line in error.lines)
