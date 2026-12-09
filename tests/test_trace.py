"""`%%trace`: recording each instruction, through the machine and the view."""

from __future__ import annotations

import pytest

from asmbook import views
from asmbook.machine import CellError, Machine
from asmbook.trace import Trace


def _trace(source: str, machine: Machine | None = None, limit: int = 100) -> Trace:
    recorded = Trace(limit=limit)
    (machine or Machine()).execute(source, trace=recorded)
    return recorded


def test_rows_hold_registers_flags_and_memory() -> None:
    recorded = _trace("mov x0, #5\ncmp x0, #5\nstr x0, [sp, #-16]!")
    move, compare, store = recorded.rows
    assert move.registers == [("x0", 0, 5)]
    assert move.flags is None
    assert compare.registers == []
    assert compare.flags == ("0000", "0110")
    assert store.registers == [("sp", 0x8000_0000, 0x7FFF_FFF0)]
    assert store.write is not None
    assert store.write.address == 0x7FFF_FFF0
    assert store.write.new == (5).to_bytes(8, "little")


def test_rows_stop_at_the_limit_but_the_cell_runs_on() -> None:
    machine = Machine()
    recorded = _trace("mov x0, #0\nloop: add x0, x0, #1\ncmp x0, #100\nb.ne loop", machine, 10)
    assert len(recorded.rows) == 10
    assert recorded.executed == 1 + 300
    assert machine.registers()["x0"] == 100


def test_system_calls_are_rows() -> None:
    recorded = _trace(
        '.data\nmsg: .ascii "hi"\n.text\nmov x0, #1\nadr x1, msg\nmov x2, #2\nmov x8, #64\nsvc #0'
    )
    assert recorded.rows[-1].registers == [("x0", 1, 2)]  # write returns the count
    assert len(recorded.rows) == recorded.executed == 5


def test_a_failed_cell_keeps_its_rows() -> None:
    recorded = Trace()
    with pytest.raises(CellError, match="not a multiple of 16"):
        Machine().execute("mov x0, #1\nsub sp, sp, #8\nstr x0, [sp]", trace=recorded)
    assert len(recorded.rows) == 2


def test_a_fault_keeps_the_rows_before_it() -> None:
    recorded = Trace()
    with pytest.raises(CellError) as caught:
        Machine().execute("mov x1, #8\nldr x0, [x1]", trace=recorded)
    assert caught.value.name == "Fault"
    assert len(recorded.rows) == 1


def test_checks_still_run_while_tracing() -> None:
    with pytest.raises(CellError) as caught:
        _trace("mov x19, #1\nbl f\nb done\nf: mov x19, #2\nret\ndone:")
    assert caught.value.name == "CallingConventionError"


def test_view_places_rows_in_other_cells() -> None:
    machine = Machine()
    machine.execute("twice: add x0, x0, x0\nret", run=False, label="cell [1]")
    recorded = Trace()
    machine.execute("mov x0, #4\nbl twice", trace=recorded, label="cell [2]")
    text = views.trace(machine, recorded, "auto").text
    assert "cell [1]:1  twice: add x0, x0, x0  x0: 4 → 8" in text
    assert "   1  mov x0, #4" in text.replace("line", "    ")


def test_view_formats_and_notes_what_was_cut() -> None:
    machine = Machine()
    recorded = _trace("mov x0, #-1\nmov x1, #2\nmov x2, #3", machine, limit=1)
    assert "x0: 0 → -1" in views.trace(machine, recorded, "signed").text
    text = views.trace(machine, recorded, "auto").text
    assert "x0: 0 → 0xffffffffffffffff" in text
    assert "… 2 more instructions ran" in text


def test_trace_arguments() -> None:
    assert views.parse_trace_args([]) == (100, "auto")
    assert views.parse_trace_args(["500", "hex"]) == (500, "hex")
    for bad in (["0"], ["100000"], ["bin"], ["many"]):
        with pytest.raises(views.ViewError):
            views.parse_trace_args(bad)
