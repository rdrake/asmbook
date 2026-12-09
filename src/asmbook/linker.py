"""Place one cell's ELF relocatable object in the session's memory and resolve it.

We link in Python, rather than run `ld`, so that any assembler that writes an
ELF object can be used, and so that labels from earlier cells resolve without
a linker script.
"""

from __future__ import annotations

import bisect
import io
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from elftools.elf.elffile import ELFFile
from elftools.elf.enums import ENUM_RELOC_TYPE_AARCH64
from elftools.elf.sections import SymbolTableSection

from asmbook import arch

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

END_LABEL = "__asmbook_end"
SHF_WRITE, SHF_ALLOC, SHF_EXECINSTR = 0x1, 0x2, 0x4
_RELOC_NAMES = {
    value: name.removeprefix("R_AARCH64_") for name, value in ENUM_RELOC_TYPE_AARCH64.items()
}


class LinkError(Exception):
    """The cell cannot be linked; `line` is the cell line to blame, if known."""

    def __init__(self, message: str, line: int | None = None) -> None:
        """Record the message and the line it concerns."""
        super().__init__(message)
        self.line = line


@dataclass
class Section:
    """One allocated section, placed at `address`."""

    name: str
    address: int
    data: bytearray
    executable: bool
    writable: bool


@dataclass
class LinkedCell:
    """The result of linking one cell."""

    sections: list[Section]
    symbols: dict[str, int]
    end: int  # address of the end label: the cell stops here
    start: int  # address of the cell's first instruction
    lines: list[tuple[int, int]] = field(default_factory=list)  # (address, line), sorted

    def line_at(self, address: int) -> int | None:
        """Return the cell line that produced the instruction at `address`."""
        index = bisect.bisect_right(self.lines, (address, 1 << 30)) - 1
        if index < 0 or address >= self.end:
            return None
        return self.lines[index][1]

    @property
    def has_code(self) -> bool:
        """Tell whether the cell has any instruction before its end."""
        return self.end > self.start


def link(
    obj: bytes,
    source: str,
    allocate: Callable[[str, int, int, bool, bool], int],
    known: Mapping[str, int],
) -> LinkedCell:
    """Place and relocate `obj`.

    `allocate(name, size, alignment, executable, writable)` returns an address for a
    section. `known` maps labels from earlier cells to addresses. `source` is
    the cell text, used to blame a line for an undefined label.
    """
    elf = ELFFile(io.BytesIO(obj))
    symtab = elf.get_section_by_name(".symtab")
    if not isinstance(symtab, SymbolTableSection):
        msg = "the assembler wrote an object without a symbol table"
        raise LinkError(msg)
    placed: dict[int, Section] = {}
    for index, section in enumerate(elf.iter_sections()):
        flags = section["sh_flags"]
        if not flags & SHF_ALLOC:
            continue
        nobits = section["sh_type"] == "SHT_NOBITS"
        data = bytearray(section["sh_size"]) if nobits else bytearray(section.data())
        executable, writable = bool(flags & SHF_EXECINSTR), bool(flags & SHF_WRITE)
        alignment = max(section["sh_addralign"], 1)
        address = allocate(section.name, len(data), alignment, executable, writable)
        placed[index] = Section(section.name, address, data, executable, writable)

    symbols: dict[str, int] = {}
    for symbol in symtab.iter_symbols():
        index = symbol["st_shndx"]
        kind = symbol["st_info"]["type"]
        if not symbol.name or not isinstance(index, int) or index not in placed:
            continue
        if kind in {"STT_NOTYPE", "STT_FUNC", "STT_OBJECT"} and not symbol.name.startswith("$"):
            symbols[symbol.name] = placed[index].address + symbol["st_value"]

    lines = _line_table(elf, placed)
    end = symbols.pop(END_LABEL)
    text = [s for s in placed.values() if s.executable]
    start = min((s.address for s in text), default=end)
    cell = LinkedCell(list(placed.values()), symbols, end, start, lines)
    _relocate(elf, symtab, placed, symbols, known, source, cell)
    return cell


def _relocate(elf, symtab, placed, symbols, known, source, cell) -> None:  # noqa: ANN001, PLR0913, PLR0917
    for rela in elf.iter_sections():
        if rela["sh_type"] != "SHT_RELA" or rela["sh_info"] not in placed:
            continue
        target = placed[rela["sh_info"]]
        for entry in rela.iter_relocations():
            symbol = symtab.get_symbol(entry["r_info_sym"])
            if symbol["st_info"]["type"] == "STT_SECTION":
                value = placed[symbol["st_shndx"]].address
            elif symbol.name in symbols:
                value = symbols[symbol.name]
            elif symbol.name in known:
                value = known[symbol.name]
            else:
                msg = f"undefined label '{symbol.name}'"
                raise LinkError(msg, find_line(source, symbol.name))
            kind = _RELOC_NAMES.get(entry["r_info_type"], str(entry["r_info_type"]))
            offset = entry["r_offset"]
            try:
                arch.apply_relocation(
                    target.data, offset, kind, value + entry["r_addend"], target.address + offset
                )
            except arch.RelocationError as error:
                line = cell.line_at(target.address + offset) if target.executable else None
                if line is None and symbol.name:
                    line = find_line(source, symbol.name)
                raise LinkError(str(error), line) from error


def _line_table(elf: ELFFile, placed: dict[int, Section]) -> list[tuple[int, int]]:
    """Return sorted (address, line) rows for the executable sections."""
    if not elf.has_dwarf_info():
        return []
    text = [s for s in placed.values() if s.executable]
    if len(text) != 1:  # rows carry section offsets; only unambiguous with one text section
        return []
    base = text[0].address
    dwarf = elf.get_dwarf_info()
    programs = [dwarf.line_program_for_CU(unit) for unit in dwarf.iter_CUs()]
    rows = {
        (base + entry.state.address, entry.state.line)
        for program in programs
        if program is not None
        for entry in program.get_entries()
        if entry.state is not None and not entry.state.end_sequence
    }
    return sorted(rows)


def find_line(source: str, name: str) -> int | None:
    """Return the first cell line that mentions `name` as a whole word, outside comments."""
    for number, text in enumerate(source.splitlines(), start=1):
        code = text.split("//", 1)[0]
        start = code.find(name)
        while start >= 0:
            before = code[start - 1] if start else " "
            after = code[start + len(name)] if start + len(name) < len(code) else " "
            if not (before.isalnum() or before in "_.$") and not (after.isalnum() or after in "_$"):
                return number
            start = code.find(name, start + 1)
    return None
