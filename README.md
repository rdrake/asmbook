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

asmbook is not on PyPI yet, so give a checkout or a wheel where these say
`asmbook`.

The kernelspec ships in the wheel, so a Jupyter **in the same environment**
finds it with no extra step:

```
uvx --from jupyterlab --with asmbook jupyter-lab     # run once
uv tool install jupyterlab --with asmbook            # or keep it: then run jupyter-lab
uv pip install asmbook jupyterlab                    # or into your own venv
```

To use asmbook from a Jupyter **in another environment** (VS Code, a
JupyterLab you already have), install it anywhere and register it:

```
python -m asmbook install            # for this user (the default)
python -m asmbook install --sys-prefix
python -m asmbook install --prefix <dir> [--name <name>] [--display-name <text>]
```

This kernelspec names that Python by its full path, so the kernel runs in the
environment you installed asmbook in, whichever Jupyter starts it. Run it from
an environment that stays put (a venv, a project, `uv tool`), not a one-off
`uvx`, whose Python lives in a cache that can be cleared.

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
- **Run-time checks** stop a cell at the line with the bug: a load or store
  through `sp` when `sp` is not a multiple of 16 (a Pi stops there with "Bus
  error"); a function that returns with x19–x29 or `sp` changed; and a `ret`
  that doesn't go back to the caller, usually because a nested `bl`
  overwrote `lr`. Each is on by default.

| Magic | What it does |
|---|---|
| `%regs [x0 w3 x0-x7 x1* sp pc lr] [dec\|signed\|hex\|bin\|char]` | show registers; those the cell changed are highlighted |
| `%flags` | show N, Z, C and V |
| `%mem <label\|address> [count] [b\|h\|w\|g] [format]` | show memory as bytes, half-words, words or 64-bit giant words |
| `%stack [format]` | show the stack from its base down to `sp` |
| `%assert <expression>` | fail the cell unless the expression holds, e.g. `%assert x0 == 55 and z == 1` |
| `%reset` | clean CPU, memory and labels, without restarting the kernel |
| `%timeout <seconds>` | run-time limit (default 5 s) |
| `%check [on\|off] [sp callee lr]` | turn run-time checks on or off (all, or those named); alone, list them |
| `%%define` (first line) | assemble and keep labels, but don't run |
| `%%trace [rows] [auto\|dec\|signed\|hex]` (first line) | run one instruction at a time and show a table: each line, the registers it changed, flags, and memory written (first 100 rows by default) |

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
uv run jupyter lab examples/     # JupyterLab is in the dev group
```

Restart the kernel to pick up an edit in `src/`. Don't use `uv run --with
jupyterlab` here: uv links its own `share/jupyter` into the overlay, which
hides the asmbook kernelspec in `.venv`
([astral-sh/uv#15219](https://github.com/astral-sh/uv/issues/15219)).

unicorn (GPL-2.0) is a **test-only** dependency: the differential tests use
it to check icicle's results. It is never a runtime dependency of the
package.
