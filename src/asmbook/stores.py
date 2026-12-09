"""Where a store instruction writes: its address and size, from the registers before it runs.

Covers the A64 stores a course uses (Arm ARM, "Loads and Stores"): STR/STRB/STRH
and STUR in every addressing mode, STP/STNP, store-exclusive and store-release,
and the atomic read-modify-write instructions. Vector structure stores (ST1-ST4)
are not decoded: `write` returns None for them, as for anything that isn't a store.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

MASK = (1 << 64) - 1


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value >> (bits - 1) & 1 else value


def _base(word: int, get: Callable[[str], int]) -> int:
    rn = word >> 5 & 31
    return get("sp" if rn == 31 else f"x{rn}")  # as a base, register 31 is sp


def _index(word: int, get: Callable[[str], int], shift: int) -> int:
    """Return the register offset of `str xt, [xn, rm{, extend {#amount}}]`."""
    rm, option, scaled = word >> 16 & 31, word >> 13 & 7, word >> 12 & 1
    value = 0 if rm == 31 else get(f"x{rm}")  # as an index, register 31 is xzr
    if option & 3 == 2:  # uxtw, sxtw: the low 32 bits
        value &= 0xFFFF_FFFF
        if option & 4:
            value = _signed(value, 32)
    elif option & 4:  # sxtx
        value = _signed(value, 64)
    return value << (shift if scaled else 0)


def _single(word: int, get: Callable[[str], int]) -> tuple[int, int] | None:
    """Load/store register: unsigned offset, imm9 forms, register offset, atomics."""
    size, vector, opc = word >> 30, word >> 26 & 1, word >> 22 & 3
    unsigned_offset = word >> 24 & 1
    if not unsigned_offset and word >> 21 & 1 and word >> 10 & 3 == 0:  # atomics
        if vector or (word >> 15 & 1 and word >> 12 & 7 == 4):  # ldapr only loads
            return None
        return _base(word, get) & MASK, 1 << size
    if vector:
        if opc & 1:
            return None
        log2 = 4 if opc & 2 and size == 0 else size  # str q: 16 bytes
    else:
        if opc:
            return None
        log2 = size
    base = _base(word, get)
    if unsigned_offset:
        address = base + ((word >> 10 & 0xFFF) << log2)
    elif word >> 21 & 1:
        if word >> 10 & 3 != 2:
            return None  # pointer-authenticated loads
        address = base + _index(word, get, log2)
    else:
        mode = word >> 10 & 3
        address = base if mode == 1 else base + _signed(word >> 12 & 0x1FF, 9)  # 1: post-index
    return address & MASK, 1 << log2


def _pair(word: int, get: Callable[[str], int]) -> tuple[int, int] | None:
    """STP and STNP, in every addressing mode."""
    opc, vector, mode, load = word >> 30, word >> 26 & 1, word >> 23 & 3, word >> 22 & 1
    if load or (not vector and opc & 1) or opc == 3:
        return None  # loads, stgp, ldpsw
    log2 = 2 + opc if vector else 2 + (opc >> 1)  # s/d/q; w/x
    base = _base(word, get)
    address = base if mode == 1 else base + (_signed(word >> 15 & 0x7F, 7) << log2)
    return address & MASK, 2 << log2


def _exclusive(word: int, get: Callable[[str], int]) -> tuple[int, int] | None:
    """Store-exclusive, store-release and their pairs (stxp, stlxp)."""
    size, ordered, load, pair = word >> 30, word >> 23 & 1, word >> 22 & 1, word >> 21 & 1
    if load:
        return None
    count = 2 if pair and not ordered else 1
    return _base(word, get) & MASK, count << size


def write(word: int, get: Callable[[str], int]) -> tuple[int, int] | None:
    """Return (address, bytes) a store writes, or None if it doesn't write memory.

    `get(name)` reads x0-x30 or sp as they are before the instruction runs.
    """
    if word & 0x3B00_0000 in {0x3800_0000, 0x3900_0000}:
        return _single(word, get)
    if word & 0x3A00_0000 == 0x2800_0000:
        return _pair(word, get)
    if word & 0x3F00_0000 == 0x0800_0000:
        return _exclusive(word, get)
    return None
