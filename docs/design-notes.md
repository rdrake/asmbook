# Design notes

## Clean-room provenance

This project is a clean-room successor to an earlier GPLv3 ARM kernel. Its
source, tests, notebooks and docs were not read, downloaded, installed or
searched. The specification is the owner's written brief (behaviour and
black-box facts only) and the owner's own Lab 10 notebook (in
`pi-notebooks`), which was read to see what students do.

## Material derived from elsewhere

| Source | License | What we took, and how much we read |
|---|---|---|
| Engine PyPI metadata, wheels and GitHub repository metadata (keystone, unicorn, capstone, icicle-emu, pypcode, ziglang, llvmlite, ppci, Triton) | each project's own | License facts, release dates and API shapes for `engine-evaluation.md` and `prototypes/`. No code copied |
| Ghidra's AArch64 SLEIGH spec, as bundled in icicle-emu (`AARCH64base.sinc`) | Apache-2.0 | One constructor (four lines) quoted in `src/asmbook/emulators.py`, to locate the line we change at run time in a copy. We ship no Ghidra files: the copy is made from the installed icicle wheel |
| Raspberry Pi kernel package `linux-image-6.18.65+rpt-rpi-2712` (`/boot/config-*`) | GPL-2.0 (kernel) | Config facts only (`CONFIG_COMPAT=y`, 16K pages) |
| Linux AArch64 syscall numbers (write = 64, exit = 93) and ELF/AArch64 relocation semantics (the "ELF for the Arm 64-bit Architecture" ABI) | public ABI facts | Numbers and bit-field layouts, written from the ABI's definitions and checked against GNU as and clang output |
| IArm (`DeepHorizons/iarm`) and armulator (`matan1008/armulator`) | MIT | Read their READMEs and PyPI metadata. armulator was run as a black box in `prototypes/run_armulator.py` through its public API; its source was not read beyond the README's API examples |
| Lab 10 (`pi-notebooks`, the owner's teaching material) | the owner's | Ported in `examples/lab10-assembly.ipynb`, with the prose adapted to AArch64. **The owner should confirm it may be published under MIT** before this repository goes public |

## Phase-1 prototypes

`prototypes/` is throwaway evaluation code, not the kernel. It may be
deleted once the design is chosen. Its own `pyproject.toml` depends on
unicorn (GPL-2.0), as a differential-test oracle, and on pypcode. Neither is
a dependency of the kernel package.
