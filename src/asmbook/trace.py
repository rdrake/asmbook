"""`%%trace`: a record of what each instruction of a cell did."""

from __future__ import annotations

from dataclasses import dataclass, field

from asmbook import arch

REGISTERS = (*arch.GPRS, "sp")
STATE = (*REGISTERS, *arch.FLAGS)  # what a row compares, in this order
DEFAULT_ROWS = 100
MAX_ROWS = 10_000


@dataclass(frozen=True)
class Write:
    """Memory one instruction wrote."""

    address: int
    old: bytes
    new: bytes


@dataclass(frozen=True)
class Row:
    """One executed instruction."""

    pc: int
    registers: list[tuple[str, int, int]]  # (name, old, new) for x0-x30 and sp that changed
    flags: tuple[str, str] | None  # ("nzcv" before, after) as 0/1 digits, if any changed
    write: Write | None


@dataclass
class Trace:
    """Rows for the first `limit` instructions, and a count of all of them."""

    limit: int = DEFAULT_ROWS
    rows: list[Row] = field(default_factory=list)
    executed: int = 0  # every instruction the cell ran, recorded or not

    @property
    def full(self) -> bool:
        """Tell whether no more rows will be recorded."""
        return len(self.rows) >= self.limit

    def record(
        self, pc: int, before: tuple[int, ...], after: tuple[int, ...], write: Write | None
    ) -> None:
        """Add a row from the STATE values before and after one instruction."""
        count = len(REGISTERS)
        registers = [
            (name, old, new)
            for name, old, new in zip(REGISTERS, before[:count], after[:count], strict=True)
            if old != new
        ]
        old_flags, new_flags = before[count:], after[count:]
        flags = None
        if old_flags != new_flags:
            flags = ("".join(map(str, old_flags)), "".join(map(str, new_flags)))
        self.rows.append(Row(pc, registers, flags, write))
