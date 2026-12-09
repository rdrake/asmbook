"""The AArch64 profile: everything the kernel knows about the instruction set.

Another profile (A32, Thumb) would provide the same names.
"""

from __future__ import annotations

import struct

NAME = "aarch64"
ICICLE_ARCH = "aarch64"
WORD = 8  # bytes in a general-purpose register

# Registers shown by views: x0-x30 plus sp and pc. w0-w30 are the low halves.
GPRS = tuple(f"x{i}" for i in range(31))
SPECIAL = ("sp", "pc")
LINK_REGISTER = "x30"
ALIASES = {"lr": "x30", "fp": "x29"}
FLAGS = ("n", "z", "c", "v")

# Linux AArch64 system calls (number in x8, arguments in x0-x5, result in x0).
SYS_WRITE = 64
SYS_EXIT = 93


def is_svc(word: int) -> bool:
    """Tell whether an instruction word is `svc #imm`."""
    return (word & 0xFFE0001F) == 0xD4000001


def svc_immediate(word: int) -> int:
    """Return the 16-bit immediate of an `svc` instruction."""
    return (word >> 5) & 0xFFFF


def literal_load_target(word: int, address: int) -> int | None:
    """Return the address an `ldr`/`ldrsw`/`prfm` (literal) instruction reads, or None."""
    if (word & 0x3B000000) != 0x18000000:
        return None
    imm19 = (word >> 5) & 0x7FFFF
    if imm19 & 0x40000:
        imm19 -= 1 << 19
    return address + imm19 * 4


class RelocationError(Exception):
    """A relocation cannot be applied (unknown kind, or target out of range)."""


def _insert(word: int, value: int, low: int, bits: int) -> int:
    mask = (1 << bits) - 1
    return (word & ~(mask << low)) | ((value & mask) << low)


def _fits_signed(value: int, bits: int) -> bool:
    return -(1 << (bits - 1)) <= value < (1 << (bits - 1))


_BRANCHES = {
    "CALL26": (0, 26),
    "JUMP26": (0, 26),
    "CONDBR19": (5, 19),
    "LD_PREL_LO19": (5, 19),
    "TSTBR14": (5, 14),
}
_LDST_SHIFT = {"8": 0, "16": 1, "32": 2, "64": 3, "128": 4}


def apply_relocation(data: bytearray, offset: int, kind: str, target: int, place: int) -> None:  # noqa: C901, PLR0912 - one branch per relocation kind
    """Patch `data` at `offset` for relocation `kind` (without the R_AARCH64_ prefix).

    `target` is S + A (symbol plus addend); `place` is P (the patched address).
    """
    if kind == "ABS64":
        struct.pack_into("<Q", data, offset, target % (1 << 64))
        return
    if kind == "ABS32":
        struct.pack_into("<I", data, offset, target % (1 << 32))
        return
    if kind == "PREL32":
        struct.pack_into("<i", data, offset, target - place)
        return
    if kind == "PREL64":
        struct.pack_into("<q", data, offset, target - place)
        return
    (word,) = struct.unpack_from("<I", data, offset)
    if kind in _BRANCHES:
        low, bits = _BRANCHES[kind]
        delta = target - place
        if delta % 4 or not _fits_signed(delta >> 2, bits):
            msg = "label too far away for this branch or load: use `ldr x1, =label` and `br x1`"
            raise RelocationError(msg)
        word = _insert(word, delta >> 2, low, bits)
    elif kind in {"ADR_PREL_LO21", "ADR_PREL_PG_HI21", "ADR_PREL_PG_HI21_NC"}:
        if kind == "ADR_PREL_LO21":
            delta = target - place
        else:
            delta = ((target & ~0xFFF) - (place & ~0xFFF)) >> 12
        if kind != "ADR_PREL_PG_HI21_NC" and not _fits_signed(delta, 21):
            msg = (
                "label too far away for adr (+-1 MiB): use `ldr x1, =label`, "
                "or `adrp x1, label` then `add x1, x1, :lo12:label`"
            )
            raise RelocationError(msg)
        word = _insert(_insert(word, delta, 29, 2), delta >> 2, 5, 19)
    elif kind == "ADD_ABS_LO12_NC":
        word = _insert(word, target, 10, 12)
    elif kind.startswith("LDST") and kind.endswith("_ABS_LO12_NC"):
        shift = _LDST_SHIFT[kind[4:].split("_", maxsplit=1)[0]]
        word = _insert(word, (target & 0xFFF) >> shift, 10, 12)
    elif kind.startswith("MOVW_UABS_G"):
        word = _insert(word, target >> (16 * int(kind[11])), 5, 16)
    else:
        msg = f"unsupported relocation R_AARCH64_{kind}"
        raise RelocationError(msg)
    struct.pack_into("<I", data, offset, word)
