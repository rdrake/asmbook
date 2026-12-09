"""Split a cell into assembly source and magics.

Magic lines are blanked, not removed, so assembler line numbers equal cell
line numbers.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field

CELL_MAGICS = {"define", "trace"}
BEFORE = {"reset", "timeout", "check"}  # applied before the code runs
AFTER = {"regs", "flags", "mem", "stack", "assert"}  # applied after it, in order
LINE_MAGICS = BEFORE | AFTER


class MagicError(Exception):
    """A magic is unknown or malformed."""


@dataclass(frozen=True)
class Magic:
    """One `%name args` line."""

    name: str
    args: list[str]
    text: str  # everything after the name, unsplit (for %assert)
    line: int


@dataclass
class Cell:
    """A parsed cell."""

    source: str
    cell_magic: str | None = None
    cell_args: list[str] = field(default_factory=list)  # after the cell magic's name
    magics: list[Magic] = field(default_factory=list)

    @property
    def has_source(self) -> bool:
        """Tell whether anything is left to assemble."""
        return any(line.strip() for line in self.source.splitlines())

    def before(self) -> list[Magic]:
        """Return the magics applied before the code runs."""
        return [m for m in self.magics if m.name in BEFORE]

    def after(self) -> list[Magic]:
        """Return the magics applied after the code runs."""
        return [m for m in self.magics if m.name in AFTER]


def parse(text: str) -> Cell:
    """Parse a cell's text."""
    lines = text.splitlines()
    cell_magic = None
    cell_args: list[str] = []
    magics: list[Magic] = []
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if number == 1 and stripped.startswith("%%"):
            name, *cell_args = stripped[2:].split() or [""]
            if name not in CELL_MAGICS:
                known = ", ".join(f"%%{m}" for m in sorted(CELL_MAGICS))
                msg = f"line 1: unknown cell magic '%%{name}' (known: {known})"
                raise MagicError(msg)
            cell_magic = name
            lines[0] = ""
        elif stripped.startswith("%"):
            name, _, rest = stripped[1:].partition(" ")
            if name not in LINE_MAGICS:
                known = ", ".join(f"%{m}" for m in sorted(LINE_MAGICS))
                msg = f"line {number}: unknown magic '%{name}' (known: {known})"
                raise MagicError(msg)
            try:
                args = shlex.split(rest) if name != "assert" else []
            except ValueError as error:
                msg = f"line {number}: {error}"
                raise MagicError(msg) from None
            magics.append(Magic(name, args, rest.strip(), number))
            lines[number - 1] = ""
    return Cell("\n".join(lines), cell_magic, cell_args, magics)
