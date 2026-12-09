# Design notes

## Clean-room provenance

This project is a clean-room successor to an earlier GPLv3 ARM kernel. Its
source, tests, notebooks and docs were not read, downloaded, installed or
searched. The specification is the owner's written brief (behaviour and
black-box facts only) and the owner's own Lab 10 notebook (in
`pi-notebooks`), which was read to see what students do.

## Material derived from elsewhere

| Source | License | What we took |
|---|---|---|
| keystone, unicorn, capstone, icicle-emu, pypcode, ziglang, llvmlite, ppci, Triton: PyPI metadata, wheels and GitHub repository metadata | Each project's own | License facts, release dates and API shapes used in `engine-evaluation.md` and `prototypes/`. No code copied |
| Raspberry Pi kernel package `linux-image-6.18.65+rpt-rpi-2712` (`/boot/config-*`) | GPL-2.0 (kernel) | Config facts only (`CONFIG_COMPAT=y`, 16K pages) |
| Linux EABI syscall numbers (write = 4, exit = 1) | Public ABI facts | Numbers only |

## Phase-1 prototypes

`prototypes/` is throwaway evaluation code, not the kernel. It may be
deleted once the design is chosen. Its own `pyproject.toml` depends on
unicorn (GPL-2.0), as a differential-test oracle, and on pypcode. Neither is
a dependency of the kernel package.
