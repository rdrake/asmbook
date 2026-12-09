"""Prototype linker: place an ELF64 AArch64 relocatable object at given addresses
and apply its RELA relocations in Python (no ld needed)."""
import io, struct
from elftools.elf.elffile import ELFFile
from elftools.elf.enums import ENUM_RELOC_TYPE_AARCH64 as E
T = {v: k[len("R_AARCH64_"):] for k, v in E.items() if k.startswith("R_AARCH64_")}
class LinkError(Exception): pass
def _ins(word, value, lo, bits):  # insert `bits` bits of value at bit lo
    m = (1 << bits) - 1; return (word & ~(m << lo)) | ((value & m) << lo)
def _signed_fits(v, bits): return -(1 << (bits - 1)) <= v < (1 << (bits - 1))
def link(obj: bytes, bases: dict, known: dict):
    """bases: section name -> address (.text/.data/.bss/.rodata). known: earlier symbols.
    Returns (images {name: (addr, bytearray)}, defined {sym: addr}, undefined [(sym, offset, section)])."""
    f = ELFFile(io.BytesIO(obj)); st = f.get_section_by_name(".symtab")
    secs = {}; addr_of = {}
    for i, s in enumerate(f.iter_sections()):
        if s.name in bases:
            data = bytearray(s.data() if s["sh_type"] != "SHT_NOBITS" else bytes(s["sh_size"]))
            secs[s.name] = (bases[s.name], data); addr_of[i] = bases[s.name]
    unknown = sorted({s.name for s in f.iter_sections() if s["sh_flags"] & 2 and s["sh_size"] and s.name not in bases})
    if unknown: raise LinkError(f"unsupported sections: {unknown}")
    defined = {}
    for s in st.iter_symbols():
        if s.name and s["st_shndx"] not in ("SHN_UNDEF", "SHN_ABS") and s["st_info"]["type"] in ("STT_NOTYPE", "STT_FUNC", "STT_OBJECT") and not s.name.startswith("$"):
            defined[s.name] = addr_of[s["st_shndx"]] + s["st_value"]
    missing = []
    for rs in f.iter_sections():
        if rs["sh_type"] != "SHT_RELA": continue
        target = f.get_section(rs["sh_info"]).name
        if target not in secs: continue
        base, data = secs[target]
        for r in rs.iter_relocations():
            sym = st.get_symbol(r["r_info_sym"]); kind = T[r["r_info_type"]]; off = r["r_offset"]; A = r["r_addend"]
            if sym["st_info"]["type"] == "STT_SECTION": S = addr_of[sym["st_shndx"]]
            elif sym.name in defined: S = defined[sym.name]
            elif sym.name in known: S = known[sym.name]
            else: missing.append((sym.name, off, target)); continue
            P = base + off; X = S + A
            w = struct.unpack_from("<I", data, off)[0] if kind not in ("ABS64", "PREL64") else 0
            if kind == "ABS64": struct.pack_into("<Q", data, off, X & (2**64 - 1)); continue
            if kind == "ABS32": struct.pack_into("<I", data, off, X & 0xffffffff); continue
            if kind == "PREL32": struct.pack_into("<i", data, off, X - P); continue
            if kind in ("CALL26", "JUMP26", "CONDBR19", "LD_PREL_LO19", "TSTBR14"):
                bits, lo = {"CALL26": (26, 0), "JUMP26": (26, 0), "CONDBR19": (19, 5), "LD_PREL_LO19": (19, 5), "TSTBR14": (14, 5)}[kind]
                d = X - P
                if d & 3 or not _signed_fits(d >> 2, bits): raise LinkError(f"{sym.name or 'target'} out of range for {kind}")
                w = _ins(w, d >> 2, lo, bits)
            elif kind in ("ADR_PREL_LO21", "ADR_PREL_PG_HI21", "ADR_PREL_PG_HI21_NC"):
                d = X - P if kind == "ADR_PREL_LO21" else ((X & ~0xfff) - (P & ~0xfff)) >> 12
                w = _ins(_ins(w, d, 29, 2), d >> 2, 5, 19)
            elif kind == "ADD_ABS_LO12_NC": w = _ins(w, X, 10, 12)
            elif kind.startswith("LDST") and kind.endswith("_ABS_LO12_NC"):
                shift = {8: 0, 16: 1, 32: 2, 64: 3, 128: 4}[int(kind[4:].split("_")[0])]
                w = _ins(w, (X & 0xfff) >> shift, 10, 12)
            elif kind.startswith("MOVW_UABS_G"):
                w = _ins(w, X >> (16 * int(kind[11])), 5, 16)
            else: raise LinkError(f"unsupported relocation {kind}")
            struct.pack_into("<I", data, off, w)
    return secs, defined, missing
