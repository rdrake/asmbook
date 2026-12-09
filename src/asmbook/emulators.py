"""Emulator back ends: a CPU with memory that runs until something happens.

The MVP back end is icicle (SLEIGH-based). Others (unicorn in a separate
package, an interpreter of our own) implement the same `Emulator` protocol.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import os
import shutil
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

    def run(self, stop: int, budget: int) -> Stop:
        """Run from pc until `stop`, a system call, a fault or `budget` instructions."""


# --- icicle --------------------------------------------------------------------------------

_FLAG_REGISTERS = {"n": "NG", "z": "ZR", "c": "CY", "v": "OV"}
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


def _patched_spec() -> Path:
    """Return a GHIDRA_SRC directory holding icicle's AArch64 spec with the fix applied.

    The copy is shared by every kernel using this icicle version and built once, with an
    atomic rename, in the temporary directory.
    """
    global _spec_root  # noqa: PLW0603 - one lookup per process
    if _spec_root is not None:
        return _spec_root
    version = importlib.metadata.version("icicle-emu")
    root = (
        Path(tempfile.gettempdir())
        / f"asmbook-ghidra-{version}-{os.getuid() if hasattr(os, 'getuid') else 0}"
    )
    if not (root / "Ghidra" / "Processors" / "AARCH64").is_dir():
        building = Path(tempfile.mkdtemp(prefix="asmbook-ghidra-build-"))
        try:
            source = Path(icicle.__file__).parent / "Ghidra" / "Processors" / "AARCH64"
            target = building / "Ghidra" / "Processors" / "AARCH64"
            shutil.copytree(source, target)
            sinc = target / "data" / "languages" / "AARCH64base.sinc"
            text = sinc.read_text(encoding="utf-8")
            if text.count(_SPEC_LINE) != 1:
                msg = (
                    "icicle's AArch64 spec changed: re-check the LDR (literal) fix in emulators.py"
                )
                raise SpecError(msg)
            fixed = _SPEC_LINE.replace("*:4", "*:8")
            sinc.write_text(text.replace(_SPEC_LINE, fixed), encoding="utf-8")
            with contextlib.suppress(OSError):  # another kernel finished first: use its copy
                building.rename(root)
        finally:
            shutil.rmtree(building, ignore_errors=True)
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

    def run(self, stop: int, budget: int) -> Stop:
        """Run until `stop`, a system call, a fault or `budget` instructions."""
        cpu = self._cpu
        cpu.icount_limit = cpu.icount + budget
        cpu.run_until(stop)
        pc = cpu.pc
        if pc == stop:
            return Stop(StopKind.END, pc)
        code = str(cpu.exception_code).rsplit(".", 1)[-1]
        if code == "Syscall":
            return Stop(StopKind.SYSCALL, pc)
        if code in {"InstructionLimit", "NoException"}:
            return Stop(StopKind.LIMIT, pc)
        detail = _FAULTS.get(code, f"emulator stopped ({code})")
        return Stop(StopKind.FAULT, pc, detail, cpu.exception_value)
