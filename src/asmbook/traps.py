"""Run-time checks that stop a cell at the instruction with the bug.

The machine puts a breakpoint on every instruction a check cares about, found
by decoding each cell's code once when it is linked; everything else runs at
full speed. The checks:

- `sp`: a load or store through `sp` while `sp` is not a multiple of 16.
  Linux on the Pi turns on the hardware's stack-alignment check, so there the
  program dies with "Bus error"; the emulator would carry on.
- `callee`: a function returns (`ret` to the address after its `bl`) with
  x19-x29 or `sp` not as they were at the `bl`.
- `lr`: a function's `ret` goes somewhere other than back to its caller,
  usually because a nested `bl` overwrote `lr` (x30) and it was not saved.

Only the instruction classes needed here are decoded (Arm ARM, "A64
instruction set encoding"), so no disassembler is needed.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

CHECKS = {
    "sp": "loads and stores through sp need sp to be a multiple of 16",
    "callee": "functions must return with x19-x29 and sp as they were at the bl",
    "lr": "ret must return to the caller",
}
CALLEE_SAVED = (*(f"x{n}" for n in range(19, 30)), "sp")
SP = 31  # register number 31 is sp when it is the base of a load or store


class Kind(Enum):
    """What a watched instruction is."""

    SP_ACCESS = "load or store through sp"
    CALL = "bl or blr"
    RET = "ret"


@dataclass(frozen=True)
class Watched:
    """A decoded instruction a check needs to see before it runs."""

    kind: Kind
    target: int | None = None  # bl: the address called
    register: int | None = None  # blr, ret: the register holding the address


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value >> (bits - 1) & 1 else value


def decode(word: int, address: int) -> Watched | None:
    """Return what the instruction at `address` is, if any check watches it."""
    if word & 0xFC00_0000 == 0x9400_0000:  # bl imm26
        return Watched(Kind.CALL, target=address + 4 * _signed(word & 0x03FF_FFFF, 26))
    if word & 0xFFFF_FC1F == 0xD63F_0000:  # blr xn
        return Watched(Kind.CALL, register=word >> 5 & 31)
    if word & 0xFFFF_FC1F == 0xD65F_0000:  # ret {xn}
        return Watched(Kind.RET, register=word >> 5 & 31)
    # Loads and stores are op0 = x1x0 (bits 28:25). All have the base register Rn
    # in bits 9:5 except the PC-relative literal loads (bits 29:28 = 01, bit 24 = 0).
    is_load_store = word & 0x0A00_0000 == 0x0800_0000
    is_literal = word & 0x3100_0000 == 0x1000_0000
    if is_load_store and not is_literal and word >> 5 & 31 == SP:
        return Watched(Kind.SP_ACCESS)
    return None


def scan(code: bytes, address: int) -> dict[int, Watched]:
    """Decode a section of code; data in it (literal pools) is never executed, so is harmless."""
    found = {}
    for offset in range(0, len(code) - 3, 4):
        watched = decode(int.from_bytes(code[offset : offset + 4], "little"), address + offset)
        if watched is not None:
            found[address + offset] = watched
    return found


@dataclass
class Frame:
    """A call in progress: where it returns to, and what it must give back."""

    call: int  # address of the bl
    target: int  # address called
    returns_to: int
    saved: tuple[int, ...]  # CALLEE_SAVED at the call


class Violation(Exception):  # noqa: N818 - named for what it reports
    """A check failed at the instruction about to run."""

    def __init__(self, name: str, message: str, hints: list[str]) -> None:
        """Record the error name, message and hint lines."""
        super().__init__(message)
        self.name = name
        self.message = message
        self.hints = hints


class Checker:
    """The watched instructions of every cell so far, and the calls of the running cell."""

    def __init__(self) -> None:
        """Start with every check on and nothing watched."""
        self.enabled = set(CHECKS)
        self.watched: dict[int, Watched] = {}
        self.frames: list[Frame] = []
        self.cell_end: int | None = None  # where a top-level ret goes: lr at the cell's start

    def watch(self, code: bytes, address: int) -> list[int]:
        """Decode newly linked code; return the addresses that need a breakpoint."""
        found = scan(code, address)
        self.watched.update(found)
        return list(found)

    def needs_breakpoint(self, address: int) -> bool:
        """Tell whether a check that is on needs to stop at `address`."""
        kind = self.watched[address].kind
        if kind is Kind.SP_ACCESS:
            return "sp" in self.enabled
        return bool(self.enabled & {"callee", "lr"})

    def check(
        self,
        pc: int,
        get: Callable[[str], int],
        get_all: Callable[[tuple[str, ...]], tuple[int, ...]],
        describe: Callable[[int], str],
    ) -> None:
        """Run the checks for the instruction at pc, before it runs.

        `get` reads a register and `get_all` several; `describe(address)` names a
        place in the program. Raises Violation.
        """
        watched = self.watched.get(pc)
        if watched is None:
            return
        if watched.kind is Kind.SP_ACCESS:
            sp = get("sp")
            if "sp" in self.enabled and sp % 16:
                raise Violation(
                    "BusError",
                    f"sp = {sp:#x} is not a multiple of 16",
                    [
                        "Loads and stores through sp need sp to be a multiple of 16: on a Pi",
                        "this program stops here with 'Bus error'. Move sp in steps of 16,",
                        "e.g. sub sp, sp, #16 even when 8 bytes are enough.",
                    ],
                )
        elif watched.kind is Kind.CALL:
            target = get(f"x{watched.register}") if watched.target is None else watched.target
            self.frames.append(Frame(pc, target, pc + 4, get_all(CALLEE_SAVED)))
        else:
            self._ret(get(f"x{watched.register}"), get_all, describe)

    def _ret(
        self,
        destination: int,
        get_all: Callable[[tuple[str, ...]], tuple[int, ...]],
        describe: Callable[[int], str],
    ) -> None:
        if not self.frames:
            if destination != self.cell_end and "lr" in self.enabled:
                raise Violation(
                    "ReturnAddressError",
                    "this ret does not end the cell",
                    self._lr_hints(destination, self.cell_end, describe),
                )
            return
        frame = self.frames[-1]
        if destination == frame.returns_to:
            self.frames.pop()
            now = get_all(CALLEE_SAVED)
            if "callee" in self.enabled and now != frame.saved:
                changes = [
                    (name, old, new)
                    for name, old, new in zip(CALLEE_SAVED, frame.saved, now, strict=True)
                    if old != new
                ]
                changed = [name for name, _, _ in changes]
                shown = ", ".join(f"{name} {old:#x} -> {new:#x}" for name, old, new in changes)
                raise Violation(
                    "CallingConventionError",
                    f"{describe(frame.target)} returns with {', '.join(changed)} changed",
                    [
                        f"{shown} (called from {describe(frame.call)})",
                        "A function must give back x19-x29 and sp as it found them:",
                        "save them on the stack first (stp/ldp), or use x9-x15 instead.",
                    ],
                )
            return
        for depth in range(len(self.frames) - 2, -1, -1):  # returning past several calls
            if destination == self.frames[depth].returns_to:
                del self.frames[depth:]
                return
        if "lr" not in self.enabled:
            return
        raise Violation(
            "ReturnAddressError",
            f"ret in {describe(frame.target)} does not return to its caller"
            f" ({describe(frame.call)})",
            self._lr_hints(destination, frame.returns_to, describe),
        )

    def _lr_hints(
        self, destination: int, expected: int | None, describe: Callable[[int], str]
    ) -> list[str]:
        hints = [f"lr (x30) = {destination:#x}, not {expected or 0:#x}"]
        overwritten = self.watched.get(destination - 4)
        if overwritten is not None and overwritten.kind is Kind.CALL:
            hints.append(f"The bl at {describe(destination - 4)} overwrote lr.")
        hints.append("Save lr before calling another function, e.g. stp x29, x30, [sp, #-16]!")
        hints.append("at the start and ldp x29, x30, [sp], #16 before the ret.")
        return hints
