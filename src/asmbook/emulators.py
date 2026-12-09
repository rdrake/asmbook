"""Emulator back ends: a CPU with memory that runs until something happens.

The MVP back end is icicle (SLEIGH-based). Others (unicorn in a separate
package, an interpreter of our own) implement the same `Emulator` protocol.
"""

from __future__ import annotations

import atexit
import contextlib
import importlib.metadata
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

import icicle

from asmbook import arch


class MemoryAccessError(Exception):
    """Memory the host tried to read or write is not mapped."""


class StopKind(Enum):
    """Why a run stopped."""

    END = "end"  # reached the stop address
    LIMIT = "limit"  # the instruction budget ran out
    SYSCALL = "syscall"  # an `svc` instruction; pc points at it
    FAULT = "fault"  # a memory fault or an invalid instruction
    BREAKPOINT = "breakpoint"  # pc is at a breakpoint; the instruction has not run


@dataclass(frozen=True)
class Stop:
    """The outcome of `Emulator.run`."""

    kind: StopKind
    pc: int
    detail: str = ""  # for faults: what went wrong
    address: int | None = None  # for faults: the address involved


class Emulator(Protocol):
    """What the machine needs from a CPU back end."""

    def map(self, address: int, size: int, *, writable: bool, executable: bool) -> None:
        """Map zeroed memory."""

    def protect(self, address: int, size: int, *, writable: bool, executable: bool) -> None:
        """Change the permissions of mapped memory."""

    def read(self, address: int, size: int) -> bytes:
        """Read memory (raises MemoryAccessError on unmapped memory)."""

    def write(self, address: int, data: bytes) -> None:
        """Write memory, ignoring permissions."""

    def get(self, register: str) -> int:
        """Read a register: x0-x30, w0-w30, sp, pc, or a flag n/z/c/v."""

    def set(self, register: str, value: int) -> None:
        """Write a register."""

    def get_all(self, registers: tuple[str, ...]) -> tuple[int, ...]:
        """Read several x registers (or sp) at once."""

    def add_breakpoint(self, address: int) -> None:
        """Stop before running the instruction at `address`."""

    def remove_breakpoint(self, address: int) -> None:
        """Remove a breakpoint added with `add_breakpoint`."""

    def run(self, stop: int, budget: int, *, resume: bool = False) -> Stop:
        """Run from pc until `stop`, a breakpoint, a system call, a fault or `budget` instructions.

        With `resume`, the instruction at pc runs even if a breakpoint is there.
        """


# --- icicle --------------------------------------------------------------------------------

_FLAG_REGISTERS = {"n": "NG", "z": "ZR", "c": "CY", "v": "OV"}
_BREAKPOINT = icicle.RunStatus.Breakpoint
_INSTRUCTION_LIMIT = icicle.RunStatus.InstructionLimit
_FAULTS = {
    "ReadUnmapped": "read from unmapped memory",
    "WriteUnmapped": "write to unmapped memory",
    "ReadPerm": "read from protected memory",
    "WritePerm": "write to read-only memory",
    "ExecViolation": "jump to non-executable memory",
    "SelfModifyingCode": "write to code (self-modifying code is not supported)",
    "ReadUnaligned": "unaligned read",
    "WriteUnaligned": "unaligned write",
    "InvalidInstruction": "invalid instruction",
    "UnimplementedOp": "instruction not supported by the emulator",
    "DivisionException": "division error",
}

# icicle compiles Ghidra's SLEIGH spec when a CPU is created. Its compiler reads
# 64-bit LDR (literal) as a 4-byte load; Ghidra's own compiler loads 8 bytes, as the
# architecture does. We run icicle on a copy of the spec with that one line made
# explicit. See docs/engine-evaluation.md.
_SPEC_LINE = (
    ":ldr Rt_GPR64, AddrLoc19\nis size.ldstr=1 & b_2729=3 & v=0 & b_2425=0 & AddrLoc19 "
    "& Rt_GPR64\n{\n\tRt_GPR64 = *:4 AddrLoc19;"
)
_spec_root: Path | None = None


class SpecError(RuntimeError):
    """icicle's bundled spec is not the one the fix was written for."""


def _build_spec(into: Path) -> None:
    """Copy icicle's AArch64 spec into `into` and apply the fix."""
    source = Path(icicle.__file__).parent / "Ghidra" / "Processors" / "AARCH64"
    target = into / "Ghidra" / "Processors" / "AARCH64"
    shutil.copytree(source, target)
    sinc = target / "data" / "languages" / "AARCH64base.sinc"
    text = sinc.read_text(encoding="utf-8")
    if text.count(_SPEC_LINE) != 1:
        msg = "icicle's AArch64 spec changed: re-check the LDR (literal) fix in emulators.py"
        raise SpecError(msg)
    sinc.write_text(text.replace(_SPEC_LINE, _SPEC_LINE.replace("*:4", "*:8")), encoding="utf-8")


def _private(path: Path) -> bool:
    """Tell whether `path` is a real directory that only this user can write to."""
    try:
        info = path.lstat()
    except OSError:
        return False
    owner = getattr(os, "getuid", None)
    return (
        stat.S_ISDIR(info.st_mode)
        and (owner is None or info.st_uid == owner())
        and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    )


def _patched_spec() -> Path:
    """Return a GHIDRA_SRC directory holding icicle's AArch64 spec with the fix applied.

    One copy per user and icicle version is shared between kernels. It is built in a
    private directory (mode 0700) and renamed into place, and reused only if it is still
    this user's private directory; otherwise the kernel builds its own copy.
    """
    global _spec_root  # noqa: PLW0603 - one lookup per process
    if _spec_root is not None:
        return _spec_root
    version = importlib.metadata.version("icicle-emu")
    user = os.getuid() if hasattr(os, "getuid") else 0
    root = Path(tempfile.gettempdir()) / f"asmbook-ghidra-{version}-{user}"
    if not root.exists():
        building = Path(tempfile.mkdtemp(prefix="asmbook-ghidra-build-"))  # mode 0700
        try:
            _build_spec(building)
            with contextlib.suppress(OSError):  # another kernel finished first: use its copy
                building.rename(root)
        finally:
            shutil.rmtree(building, ignore_errors=True)
    done = root / "Ghidra" / "Processors" / "AARCH64"
    if not (_private(root) and done.is_dir() and not done.is_symlink()):
        root = Path(tempfile.mkdtemp(prefix="asmbook-ghidra-"))  # not ours: build privately
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        _build_spec(root)
    _spec_root = root
    return root


def _protection(*, writable: bool, executable: bool) -> icicle.MemoryProtection:
    protection = icicle.MemoryProtection
    if executable:
        return protection.ExecuteReadWrite if writable else protection.ExecuteRead
    return protection.ReadWrite if writable else protection.ReadOnly


class Icicle:
    """The icicle emulator, JIT off (the JIT fails on Linux aarch64 hosts)."""

    name = "icicle"

    def __init__(self) -> None:
        """Create a CPU with no memory mapped."""
        os.environ["GHIDRA_SRC"] = str(_patched_spec())
        self._cpu = icicle.Icicle(arch.ICICLE_ARCH, jit=False)

    def map(self, address: int, size: int, *, writable: bool, executable: bool) -> None:
        """Map zeroed memory."""
        self._cpu.mem_map(address, size, _protection(writable=writable, executable=executable))

    def protect(self, address: int, size: int, *, writable: bool, executable: bool) -> None:
        """Change permissions."""
        self._cpu.mem_protect(address, size, _protection(writable=writable, executable=executable))

    def read(self, address: int, size: int) -> bytes:
        """Read memory."""
        try:
            return bytes(self._cpu.mem_read(address, size))
        except icicle.MemoryException as error:
            msg = f"cannot read {size} bytes at {address:#x}"
            raise MemoryAccessError(msg) from error

    def write(self, address: int, data: bytes) -> None:
        """Write memory."""
        self._cpu.mem_write(address, data)

    def get(self, register: str) -> int:
        """Read a register or flag."""
        return self._cpu.reg_read(_FLAG_REGISTERS.get(register, register))

    def set(self, register: str, value: int) -> None:
        """Write a register or flag."""
        self._cpu.reg_write(_FLAG_REGISTERS.get(register, register), value)

    def get_all(self, registers: tuple[str, ...]) -> tuple[int, ...]:
        """Read several x registers (or sp) at once."""
        return tuple(map(self._cpu.reg_read, registers))

    def add_breakpoint(self, address: int) -> None:
        """Stop before running the instruction at `address`."""
        self._cpu.add_breakpoint(address)

    def remove_breakpoint(self, address: int) -> None:
        """Remove a breakpoint added with `add_breakpoint`."""
        self._cpu.remove_breakpoint(address)

    def run(self, stop: int, budget: int, *, resume: bool = False) -> Stop:
        """Run until `stop`, a breakpoint, a system call, a fault or `budget` instructions."""
        cpu = self._cpu
        if resume:  # icicle won't step past a breakpoint: lift it for one instruction
            pc = cpu.pc
            had = cpu.remove_breakpoint(pc)
            try:
                status = cpu.step(1)
            finally:
                if had:
                    cpu.add_breakpoint(pc)
            if status != _INSTRUCTION_LIMIT:
                return self._stop(status, stop)
            budget -= 1
        cpu.icount_limit = cpu.icount + budget
        return self._stop(cpu.run_until(stop), stop)

    def _stop(self, status: icicle.RunStatus, stop: int) -> Stop:
        cpu = self._cpu
        pc = cpu.pc
        if pc == stop:
            return Stop(StopKind.END, pc)
        if status == _BREAKPOINT:
            return Stop(StopKind.BREAKPOINT, pc)
        code = _name(cpu.exception_code)
        if code == "Syscall":
            return Stop(StopKind.SYSCALL, pc)
        if code in {"InstructionLimit", "NoException"}:
            return Stop(StopKind.LIMIT, pc)
        detail = _FAULTS.get(code, f"emulator stopped ({code})")
        return Stop(StopKind.FAULT, pc, detail, cpu.exception_value)


def _name(value: object) -> str:
    """Return an icicle enum member's name: `RunStatus.Breakpoint` -> "Breakpoint"."""
    return str(value).rsplit(".", 1)[-1]
