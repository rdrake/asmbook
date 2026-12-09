# asmbook

A Jupyter kernel for 64-bit ARM (AArch64) assembly.

- **Real assembler:** each cell is assembled by GNU `as`, clang or `llvm-mc`.
- **Emulated CPU:** the cell runs on an emulated CPU whose registers, memory
  and labels persist from cell to cell.
- **Errors fail the cell:** assembler errors, faults and endless loops
  report the cell line they come from.

Status: MVP, version 0.1.0.dev0. MIT licensed.

```
.data
nums: .word 10, -10, 100
.text
    mov w0, #10
    ldr x1, =nums
    ldr w2, [x1, #4]
    bl  helper
    b   done
helper:
    add w3, w0, w2
    ret
done:
%regs w0-w3 signed
```

## Install

asmbook is not on PyPI yet. Install it from a checkout or a wheel:

```
uv pip install <checkout or wheel>
```

The kernelspec ships in the wheel, so there is no separate install step.

You also need an AArch64 assembler, and asmbook uses the first that works:

| Where | Assembler | How to get it |
|---|---|---|
| Raspberry Pi / Linux on ARM | GNU `as` | usually present: `apt install binutils` |
| Linux on x86-64 | GNU cross `as` | `apt install binutils-aarch64-linux-gnu` |
| macOS | `clang` | `xcode-select --install` |
| anywhere | `llvm-mc` | your LLVM package |

`ASMBOOK_ASSEMBLER=gnu|clang|llvm` picks one explicitly.

## Using it

- **Cells:** a cell runs from its first instruction to its end, and a
  top-level `ret` also ends it.
- **Labels:** labels, data and subroutines stay defined for later cells.
- **System calls:** `svc #0` supports `write` (`x8 = 64`, fd 1 or 2) and
  `exit` (`x8 = 93`).

| Magic | What it does |
|---|---|
| `%regs [x0 w3 x0-x7 x1* sp pc lr] [dec\|signed\|hex\|bin\|char]` | show registers; those the cell changed are highlighted |
| `%flags` | show N, Z, C and V |
| `%mem <label\|address> [count] [b\|h\|w\|g] [format]` | show memory as bytes, half-words, words or 64-bit giant words |
| `%stack [format]` | show the stack from its base down to `sp` |
| `%assert <expression>` | fail the cell unless the expression holds, e.g. `%assert x0 == 55 and z == 1` |
| `%reset` | clean CPU, memory and labels, without restarting the kernel |
| `%timeout <seconds>` | run-time limit (default 5 s) |
| `%%define` (first line) | assemble and keep labels, but don't run |

**Example notebooks** are in [`examples/`](examples/): a tour of the
features, and Lab 10 ported to AArch64. Every example runs top to bottom in
the test suite.

## How it works

```
cell ──► assembler (any: GNU as, clang, llvm-mc) ──► ELF object
     ──► our linker (Python) ──► icicle emulator (SLEIGH) ──► views
```

[`docs/design.md`](docs/design.md) covers the design, and
[`docs/engine-evaluation.md`](docs/engine-evaluation.md) covers how the
engines were chosen, including a fix asmbook applies to the AArch64 spec
that icicle uses.

## Development

```
uv sync --locked
uv run ruff format --check . && uv run ruff check . && uv run ty check
uv run pytest
```

unicorn (GPL-2.0) is a **test-only** dependency: the differential tests use
it to check icicle's results. It is never a runtime dependency of the
package.
