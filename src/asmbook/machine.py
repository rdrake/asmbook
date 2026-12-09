"""One persistent emulated process: assemble, link and run cells in it."""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from asmbook import arch, stores, traps
from asmbook.assemblers import Assembler, find_assembler
from asmbook.emulators import Emulator, Icicle, MemoryAccessError, Stop, StopKind
from asmbook.linker import END_LABEL, LinkedCell, LinkError, link
from asmbook.trace import STATE, Trace, Write

if TYPE_CHECKING:
    from collections.abc import Callable

PAGE = 0x1000
# Code and data share one area: each cell gets fresh pages for its code, then pages for its
# data, so `adr` (+-1 MiB) reaches the cell's own data and recent cells' data.
PROGRAM_BASE, PROGRAM_SIZE = 0x400000, 32 << 20
STACK_TOP, STACK_SIZE = 0x80000000, 1 << 20
BUDGET = 200_000  # instructions per emulator call, between time and interrupt checks
MAX_OUTPUT = 1 << 20  # bytes a cell may write before it is stopped
DEFAULT_TIMEOUT = 5.0

REGISTERS = (*arch.GPRS, *arch.SPECIAL)


class CellError(Exception):
    """A cell failed. `name` and `lines` become the Jupyter error reply."""

    def __init__(self, name: str, message: str, lines: list[str] | None = None) -> None:
        """Record the error name, a one-line message and detail lines."""
        super().__init__(message)
        self.name = name
        self.message = message
        self.lines = lines or []


@dataclass
class RunResult:
    """What a cell did: registers before and after, and whether it ran."""

    before: dict[str, int]
    after: dict[str, int]
    ran: bool
    warnings: list[str] = field(default_factory=list)
    exit_status: int | None = None

    @property
    def changed(self) -> set[str]:
        """Return the registers and flags the cell changed."""
        return {name for name, value in self.after.items() if self.before.get(name) != value}


@dataclass
class _Placed:
    label: str
    cell: LinkedCell
    source: list[str]


class Machine:
    """The process a notebook's cells share."""

    def __init__(
        self,
        assembler: Assembler | None = None,
        emulator: Callable[[], Emulator] = Icicle,
    ) -> None:
        """Find an assembler (unless given) and start with a clean CPU."""
        self.assembler = assembler or find_assembler()
        self._new_emulator = emulator
        self.timeout = DEFAULT_TIMEOUT
        self.checks = set(traps.CHECKS)  # which run-time checks are on (%check)
        self.reset()

    # --- state ------------------------------------------------------------------------------

    def reset(self) -> None:
        """Start again: clean CPU, memory and labels."""
        self.cpu = self._new_emulator()
        self.symbols: dict[str, int] = {}
        self.cursor = PROGRAM_BASE  # next free byte of the program area
        self._pages: set[int] = set()  # mapped program pages
        self._permissions: tuple[bool, bool] | None = None  # of the last allocation
        self._placed: list[_Placed] = []
        self._current = ""
        self._checker = traps.Checker()
        self._written = 0  # bytes the running cell has written to stdout and stderr
        self._breakpoints: set[int] = set()
        self.cpu.map(STACK_TOP - STACK_SIZE, STACK_SIZE, writable=True, executable=False)
        self.cpu.set("sp", STACK_TOP)
        self.stack_top = STACK_TOP

    def registers(self) -> dict[str, int]:
        """Return x0-x30, sp, pc and the flags."""
        values = {name: self.cpu.get(name) for name in REGISTERS}
        values.update({flag: self.cpu.get(flag) for flag in arch.FLAGS})
        return values

    def read(self, address: int, size: int) -> bytes:
        """Read memory, raising CellError if any of it is unmapped."""
        try:
            return self.cpu.read(address, size)
        except MemoryAccessError as error:
            msg = f"cannot read {size} bytes at {address:#x}: memory not mapped"
            raise CellError("MemoryError", msg) from error

    # --- cells ------------------------------------------------------------------------------

    def execute(
        self,
        source: str,
        *,
        label: str = "this cell",
        run: bool = True,
        output: Callable[[str, str], None] | None = None,
        trace: Trace | None = None,
    ) -> RunResult:
        """Assemble, link and (if `run`) run one cell.

        `output(stream, text)` receives what the program writes, as it writes it.
        With `trace`, each instruction is recorded there, up to its limit; it keeps
        what was recorded when the cell fails. Raises CellError when the cell fails.
        """
        lines = source.splitlines()
        assembly = self.assembler.assemble(f"{source}\n.text\n{END_LABEL}:\n")
        warnings = [
            _quote(d.line, lines, f"{d.severity}: {d.message}")
            for d in assembly.diagnostics
            if d.severity != "error"
        ]
        if assembly.obj is None:
            details = []
            for d in assembly.diagnostics:
                details.extend(_quote(d.line, lines, f"{d.severity}: {d.message}").splitlines())
            count = len(assembly.errors)
            raise CellError(
                "AssemblyError", f"{count} assembler error{'s' * (count != 1)}", details
            )
        try:
            cell = link(assembly.obj, source, self._allocate, self.symbols)
        except LinkError as error:
            raise CellError(
                "LinkError", str(error), _quote(error.line, lines, str(error)).splitlines()
            ) from error
        for section in cell.sections:
            if section.data:
                self.cpu.write(section.address, bytes(section.data))
            if section.executable:
                self._checker.watch(bytes(section.data), section.address)
        self.symbols.update(cell.symbols)
        self._placed.append(_Placed(label, cell, lines))
        self._current = label
        self.cursor = _round_up(self.cursor, PAGE)  # next cell: fresh pages
        self._permissions = None

        if not run or not cell.has_code:
            before = self.registers()
            return RunResult(before, before, ran=False, warnings=warnings)
        self.cpu.set("pc", cell.start)
        self.cpu.set(arch.LINK_REGISTER, cell.end)  # a top-level `ret` ends the cell
        before = self.registers()
        status = self._run(cell, output or (lambda _stream, _text: None), trace)
        return RunResult(before, self.registers(), ran=True, warnings=warnings, exit_status=status)

    def _allocate(
        self,
        _name: str,
        size: int,
        alignment: int,
        executable: bool,  # noqa: FBT001 - called positionally by the linker
        writable: bool,  # noqa: FBT001
    ) -> int:
        """Place a section in the program area, mapping its pages on demand."""
        permissions = (writable, executable)
        cursor = self.cursor
        if permissions != self._permissions:  # never share a page between permissions
            cursor = _round_up(cursor, PAGE)
            self._permissions = permissions
        address = _round_up(cursor, alignment)
        end = address + size
        if end > PROGRAM_BASE + PROGRAM_SIZE:
            msg = f"out of program memory ({PROGRAM_SIZE >> 20} MiB): use %reset to start again"
            raise CellError("MemoryError", msg)
        for page in range(address // PAGE * PAGE, end, PAGE):
            if page not in self._pages:
                self.cpu.map(page, PAGE, writable=writable, executable=executable)
                self._pages.add(page)
        self.cursor = end
        return address

    def _run(
        self, cell: LinkedCell, output: Callable[[str, str], None], trace: Trace | None
    ) -> int | None:
        cpu = self.cpu
        deadline = time.monotonic() + self.timeout
        self._written = 0
        self._sync_breakpoints()
        self._checker.frames = []
        self._checker.cell_end = cell.end
        first = cpu.icount
        resume = False
        try:
            while True:
                if trace is not None and not trace.full:
                    finished, status = self._traced_step(cell, output, trace)
                else:
                    stop = cpu.run(cell.end, BUDGET, resume=resume)
                    resume = stop.kind is StopKind.BREAKPOINT
                    if resume:
                        self._checkpoint(stop.pc)
                    finished, status = self._handle(stop, output)
                if finished:
                    return status
                if time.monotonic() > deadline:
                    raise self._time_limit(cpu.get("pc"))
        except KeyboardInterrupt:
            raise self._error_at("Interrupted", "interrupted", cpu.get("pc")) from None
        finally:
            if trace is not None:
                trace.executed = cpu.icount - first

    def _traced_step(
        self, cell: LinkedCell, output: Callable[[str, str], None], trace: Trace
    ) -> tuple[bool, int | None]:
        """Run one instruction and record what it did."""
        cpu = self.cpu
        pc = cpu.get("pc")
        if pc == cell.end:  # e.g. after a system call, which moves pc itself
            return True, None
        if pc in self._breakpoints:
            self._checkpoint(pc)
        before = cpu.get_all(STATE)
        word = int.from_bytes(self.read(pc, 4), "little")
        target = stores.write(word, dict(zip(STATE, before, strict=True)).__getitem__)
        old = None
        if target is not None:
            with contextlib.suppress(MemoryAccessError):  # it will fault: no row
                old = cpu.read(*target)
        stop = cpu.step(cell.end)
        result = self._handle(stop, output)
        write = None
        if target is not None and old is not None:
            write = Write(target[0], old, cpu.read(*target))
        trace.record(pc, before, cpu.get_all(STATE), write)
        return result

    def _handle(self, stop: Stop, output: Callable[[str, str], None]) -> tuple[bool, int | None]:
        """Act on why the CPU stopped: (whether the cell is finished, its exit status)."""
        if stop.kind is StopKind.END:
            return True, None
        if stop.kind is StopKind.FAULT:
            where = f" {stop.address:#x}" if stop.address is not None else ""
            raise self._error_at("Fault", f"{stop.detail}{where}", stop.pc)
        if stop.kind is StopKind.SYSCALL:
            status, count = self._syscall(stop.pc, output)
            self._written += count
            if self._written > MAX_OUTPUT:
                msg = f"more than {MAX_OUTPUT >> 20} MiB of output"
                raise self._error_at("OutputLimit", msg, stop.pc)
            if status is not None:
                return True, status
            self.cpu.set("pc", stop.pc + 4)
        return False, None

    def _time_limit(self, pc: int) -> CellError:
        msg = f"still running after {self.timeout:g} s (endless loop?)"
        error = self._error_at("TimeLimit", msg, pc)
        if self._breakpoints:
            error.lines.append(
                "Run-time checks slow down code that makes many calls:"
                " %check off runs it at full speed."
            )
        return error

    def _sync_breakpoints(self) -> None:
        """Stop only where a check that is on needs to: off checks cost nothing."""
        checker = self._checker
        checker.enabled = set(self.checks)
        wanted = {address for address in checker.watched if checker.needs_breakpoint(address)}
        for address in self._breakpoints - wanted:
            self.cpu.remove_breakpoint(address)
        for address in wanted - self._breakpoints:
            self.cpu.add_breakpoint(address)
        self._breakpoints = wanted

    def _checkpoint(self, pc: int) -> None:
        """Run the checks for the watched instruction at pc, before it runs."""
        try:
            self._checker.check(pc, self.cpu.get, self.cpu.get_all, self._describe)
        except traps.Violation as violation:
            error = self._error_at(violation.name, violation.message, pc)
            error.lines.extend(violation.hints)
            raise error from None

    def _syscall(self, pc: int, output: Callable[[str, str], None]) -> tuple[int | None, int]:
        """Handle `svc` at pc. Return (exit status or None, bytes written)."""
        cpu = self.cpu
        word = int.from_bytes(cpu.read(pc, 4), "little")
        number = cpu.get("x8")
        if arch.svc_immediate(word) != 0:
            msg = f"unsupported svc #{arch.svc_immediate(word)} (use svc #0)"
            raise self._error_at("SystemCallError", msg, pc)
        if number == arch.SYS_EXIT:
            return cpu.get("x0") & 0xFF, 0
        if number == arch.SYS_WRITE:
            fd, address, size = cpu.get("x0"), cpu.get("x1"), cpu.get("x2")
            if fd not in {1, 2}:
                msg = f"write to file descriptor {fd}: only 1 (stdout) and 2 (stderr) exist"
                raise self._error_at("SystemCallError", msg, pc)
            if size > MAX_OUTPUT:
                msg = f"write of {size} bytes is too large"
                raise self._error_at("OutputLimit", msg, pc)
            try:
                data = cpu.read(address, size)
            except MemoryAccessError:
                msg = f"write from unmapped memory {address:#x}"
                raise self._error_at("SystemCallError", msg, pc) from None
            output("stdout" if fd == 1 else "stderr", data.decode("utf-8", errors="replace"))
            cpu.set("x0", size)
            return None, size
        msg = f"unsupported system call {number} in x8 (supported: 64 write, 93 exit)"
        raise self._error_at("SystemCallError", msg, pc)

    def where(self, pc: int) -> tuple[str, int, str] | None:
        """Return (cell label, line number, line text) for an instruction address."""
        for placed in reversed(self._placed):
            line = placed.cell.line_at(pc)
            if line is not None and 0 < line <= len(placed.source):
                return placed.label, line, placed.source[line - 1]
        return None

    def locate(self, pc: int) -> tuple[str, str]:
        """Return (line, source) for an instruction: "4", or "cell [2]:7" in another cell."""
        found = self.where(pc)
        if found is None:
            return f"{pc:#x}", "?"
        label, line, text = found
        return (str(line) if label == self._current else f"{label}:{line}"), text.strip()

    def _describe(self, address: int) -> str:
        """Name a place for a message: a label, a line, or an address."""
        names = [name for name, value in self.symbols.items() if value == address]
        found = self.where(address)
        if found is None:
            return names[-1] if names else f"{address:#x}"
        label, line, _text = found
        place = f"line {line}" if label == self._current else f"{label}, line {line}"
        return f"{names[-1]} ({place})" if names else place

    def _error_at(self, name: str, message: str, pc: int) -> CellError:
        found = self.where(pc)
        if found is None:
            return CellError(name, f"{message} at pc {pc:#x}")
        label, line, text = found
        place = f"line {line}" if label == self._current else f"{label}, line {line}"
        return CellError(name, f"{message} at {place} (pc {pc:#x})", [f"    {text.strip()}"])


def _round_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def _quote(line: int | None, lines: list[str], message: str) -> str:
    if line is None or not 0 < line <= len(lines):
        return message
    return f"line {line}: {message}\n    {lines[line - 1].strip()}"
