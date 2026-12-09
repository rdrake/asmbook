"""Views of the machine state: registers, flags, memory and the stack.

Each view returns a `View` holding plain text and HTML.
"""

from __future__ import annotations

import fnmatch
import html
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from asmbook import arch
from asmbook.trace import DEFAULT_ROWS, MAX_ROWS

if TYPE_CHECKING:
    from asmbook.machine import Machine
    from asmbook.trace import Row, Trace, Write

FORMATS = ("dec", "signed", "hex", "bin", "char")
UNITS = {"b": 1, "h": 2, "w": 4, "g": 8}
MAX_ITEMS = 1024  # %mem values and %stack slots shown at most
ALL_NAMES = (
    *arch.GPRS,
    *(f"w{i}" for i in range(31)),
    *arch.SPECIAL,
    *arch.ALIASES,
)


class ViewError(Exception):
    """A view's arguments are wrong."""


@dataclass
class View:
    """A rendered view."""

    text: str
    html: str


def format_value(value: int, size: int, fmt: str) -> str:
    """Format an unsigned `size`-byte value."""
    bits = size * 8
    value &= (1 << bits) - 1
    if fmt == "hex":
        return f"0x{value:0{size * 2}x}"
    if fmt == "bin":
        return f"0b{value:0{bits}b}"
    if fmt == "signed":
        return str(value - (1 << bits) if value >> (bits - 1) else value)
    if fmt == "char":
        raw = value.to_bytes(size, "little")
        return "'" + "".join(chr(b) if 32 <= b < 127 else "." for b in raw) + "'"
    return str(value)


def _split_format(args: list[str], default: str = "dec") -> tuple[list[str], str]:
    fmts = [a for a in args if a in FORMATS]
    if len(fmts) > 1:
        msg = f"choose one format, not {' and '.join(fmts)}"
        raise ViewError(msg)
    return [a for a in args if a not in FORMATS], (fmts[0] if fmts else default)


def _expand(spec: str) -> list[str]:
    spec = spec.lower()
    match = re.fullmatch(r"([xw])(\d+)-(?:[xw])?(\d+)", spec)
    if match:
        prefix, low, high = match[1], int(match[2]), int(match[3])
        if not (0 <= low <= high <= 30):
            msg = f"bad register range '{spec}'"
            raise ViewError(msg)
        return [f"{prefix}{i}" for i in range(low, high + 1)]
    if any(ch in spec for ch in "*?["):
        names = [n for n in ALL_NAMES if fnmatch.fnmatchcase(n, spec)]
        if not names:
            msg = f"no register matches '{spec}'"
            raise ViewError(msg)
        return names
    if spec in ALL_NAMES:
        return [spec]
    msg = f"unknown register '{spec}' (use x0-x30, w0-w30, sp, pc, lr or fp)"
    raise ViewError(msg)


def _register(values: dict[str, int], name: str) -> tuple[int, int, str]:
    """Return (value, size, underlying x-register or name) for a register name."""
    name = arch.ALIASES.get(name, name)
    if name.startswith("w"):
        x = "x" + name[1:]
        return values[x] & 0xFFFFFFFF, 4, x
    return values[name], 8, name


def _table(rows: list[list[tuple[str, bool]]], columns: int) -> View:
    """Lay out (text, highlighted) cells; highlighted cells get a '*' and bold."""
    flat = [cell for row in rows for cell in row]
    lines = []
    width = max((len(text) for text, _ in flat), default=0) + 2
    for start in range(0, len(flat), columns):
        chunk = flat[start : start + columns]
        lines.append("".join((("*" if hot else " ") + text).ljust(width) for text, hot in chunk))
    cells = [
        f'<td style="font-family:monospace;padding:0 1em 0 0;'
        f'{"font-weight:bold;background:#fff3b0" if hot else ""}">{html.escape(text)}</td>'
        for text, hot in flat
    ]
    body = "".join(
        "<tr>" + "".join(cells[i : i + columns]) + "</tr>" for i in range(0, len(cells), columns)
    )
    return View("\n".join(line.rstrip() for line in lines), f"<table>{body}</table>")


def registers(machine: Machine, args: list[str], changed: set[str]) -> View:
    """`%regs [names…] [format]`: registers, the ones the cell changed marked."""
    specs, fmt = _split_format(args)
    names: list[str] = []
    for spec in specs or [*arch.GPRS, *arch.SPECIAL]:
        for part in spec.split(","):
            if part:
                names.extend(_expand(part))
    values = machine.registers()
    cells = []
    for name in dict.fromkeys(names):
        value, size, base = _register(values, name)
        cells.append((f"{name} = {format_value(value, size, fmt)}", base in changed))
    columns = 1 if fmt == "bin" else (2 if fmt == "hex" else 4)
    return _table([cells], columns)


def flags(machine: Machine, changed: set[str]) -> View:
    """Show the flags N, Z, C and V (`%flags`)."""
    values = machine.registers()
    return _table([[(f"{f.upper()}={values[f]}", f in changed) for f in arch.FLAGS]], 4)


def _address(machine: Machine, where: str) -> int:
    if where in machine.symbols:
        return machine.symbols[where]
    try:
        return int(where, 0)
    except ValueError:
        msg = f"'{where}' is not a label or an address"
        raise ViewError(msg) from None


def memory(machine: Machine, args: list[str]) -> View:
    """`%mem <label|address> [count] [b|h|w|g] [format]`."""
    rest, fmt = _split_format(args)
    if not rest:
        msg = "usage: %mem <label|address> [count] [b|h|w|g] [dec|signed|hex|bin|char]"
        raise ViewError(msg)
    start = _address(machine, rest[0])
    count, unit = 8, "w"
    for arg in rest[1:]:
        if arg in UNITS:
            unit = arg
        elif arg.isdigit():
            count = int(arg)
        else:
            msg = f"unexpected '{arg}' (count, b|h|w|g, or a format)"
            raise ViewError(msg)
    if not 0 < count <= MAX_ITEMS:
        msg = f"count must be 1 to {MAX_ITEMS}"
        raise ViewError(msg)
    size = UNITS[unit]
    data = machine.read(start, count * size)
    per_row = max(1, 16 // size) if fmt != "bin" else 1
    lines, rows = [], []
    for offset in range(0, count * size, per_row * size):
        values = [
            format_value(int.from_bytes(data[i : i + size], "little"), size, fmt)
            for i in range(offset, min(offset + per_row * size, count * size), size)
        ]
        label = f"{start + offset:#010x}"
        lines.append(f"{label}:  " + "  ".join(values))
        rows.append((label, values))
    body = "".join(
        f'<tr><td style="font-family:monospace;color:#666;padding-right:1em">{a}</td>'
        + "".join(
            f'<td style="font-family:monospace;padding-right:1em">{html.escape(v)}</td>' for v in vs
        )
        + "</tr>"
        for a, vs in rows
    )
    return View("\n".join(lines), f"<table>{body}</table>")


def stack(machine: Machine, args: list[str]) -> View:
    """`%stack [format]`: 8-byte slots from the stack base down to sp."""
    rest, fmt = _split_format(args, default="hex")
    if rest:
        msg = "usage: %stack [dec|signed|hex|bin|char]"
        raise ViewError(msg)
    sp = machine.registers()["sp"]
    top = machine.stack_top
    if sp >= top:
        return View("(stack is empty)", "<i>(stack is empty)</i>")
    lines = []
    slots = range(top - 8, sp - 1, -8)
    if len(slots) > MAX_ITEMS:
        lines.append(f"({len(slots) - MAX_ITEMS} older slots not shown)")
        slots = slots[-MAX_ITEMS:]
    for address in slots:
        value = int.from_bytes(machine.read(address, 8), "little")
        marker = "  <- sp" if address == sp else ""
        lines.append(f"{address:#010x}:  {format_value(value, 8, fmt)}{marker}")
    text = "\n".join(lines)
    return View(text, f"<pre>{html.escape(text)}</pre>")


TRACE_FORMATS = ("auto", "dec", "signed", "hex")


def _traced(value: int, size: int, fmt: str) -> str:
    if fmt == "auto":  # small numbers in decimal, addresses and big values in hex
        return str(value) if value < 0x10000 else f"{value:#x}"
    if fmt == "hex":
        return f"{value:#x}"
    return format_value(value, size, fmt)


def _memory(write: Write, fmt: str) -> str:
    unit = min(len(write.new), 8)
    old, new = (
        ", ".join(
            _traced(int.from_bytes(data[i : i + unit], "little"), unit, fmt)
            for i in range(0, len(data), unit)
        )
        for data in (write.old, write.new)
    )
    return f"[{write.address:#x}] {len(write.new)} bytes: {old} → {new}"


def _changes(row: Row, fmt: str) -> list[str]:
    changes = [
        f"{name}: {_traced(old, 8, fmt)} → {_traced(new, 8, fmt)}"
        for name, old, new in row.registers
    ]
    if row.flags:
        changes.append(f"nzcv: {row.flags[0]} → {row.flags[1]}")
    if row.write:
        changes.append(_memory(row.write, fmt))
    return changes


def parse_trace_args(args: list[str]) -> tuple[int, str]:
    """`%%trace [rows] [auto|dec|signed|hex]` → (rows, format)."""
    rows, fmt = DEFAULT_ROWS, "auto"
    for arg in args:
        if arg in TRACE_FORMATS:
            fmt = arg
        elif arg.isdigit() and 0 < int(arg) <= MAX_ROWS:
            rows = int(arg)
        else:
            msg = f"usage: %%trace [rows, up to {MAX_ROWS}] [{'|'.join(TRACE_FORMATS)}]"
            raise ViewError(msg)
    return rows, fmt


def trace(machine: Machine, recorded: Trace, fmt: str) -> View:
    """Render the `%%trace` table: one row per instruction, with what it changed."""
    table = []
    for row in recorded.rows:
        line, source = machine.locate(row.pc)
        table.append((line, source, _changes(row, fmt)))
    more = recorded.executed - len(recorded.rows)
    note = f"… {more} more instructions ran (show more with %%trace <rows>)" if more > 0 else ""
    if not table:
        return View("(no instructions ran)", "<i>(no instructions ran)</i>")
    line_width = max(len("line"), *(len(line) for line, _, _ in table))
    source_width = max(len("instruction"), *(len(source) for _, source, _ in table))
    lines = [f"{'line':>{line_width}}  {'instruction':<{source_width}}  changes"]
    lines.extend(
        f"{line:>{line_width}}  {source:<{source_width}}  {'; '.join(changes)}".rstrip()
        for line, source, changes in table
    )
    if note:
        lines.append(note)
    style = "font-family:monospace;padding:0 1em 0 0;text-align:left;vertical-align:top"
    body = "".join(
        f'<tr><td style="{style};text-align:right">{html.escape(line)}</td>'
        f'<td style="{style}">{html.escape(source)}</td>'
        f'<td style="{style}">{"<br>".join(html.escape(c) for c in changes)}</td></tr>'
        for line, source, changes in table
    )
    head = "".join(f'<th style="{style}">{h}</th>' for h in ("line", "instruction", "changes"))
    tail = f"<p><i>{html.escape(note)}</i></p>" if note else ""
    return View("\n".join(lines), f"<table><tr>{head}</tr>{body}</table>{tail}")
