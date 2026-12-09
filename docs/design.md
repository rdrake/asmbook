# asmbook design (MVP)

A Jupyter kernel for AArch64 assembly. Each cell is assembled by a real
assembler, placed in one persistent emulated process, and run. State persists
until `%reset`.

## Pipeline and plug-in points

```
cell text ──► Assembler ──► ELF .o ──► Linker ──► Emulator ──► views
             (plug-in)              (ours)       (plug-in)
```

| Interface | MVP back ends | Later |
|---|---|---|
| `Assembler` (`assemblers.py`): source → object bytes, diagnostics | GNU `as` (native on the Pi, or `aarch64-linux-gnu-as`), `clang --target=aarch64-linux-gnu` (macOS), `llvm-mc` | zig |
| `Emulator` (`emulators.py`): map, protect, read/write memory and registers, run to an address with an instruction budget, report why it stopped | icicle (JIT off everywhere, with the AArch64 spec fix) | unicorn (separate GPL adapter package), our own interpreter |
| Disassembler | none | capstone or objdump; the encoding explainer |

- **Choosing a back end:** detection picks the first assembler that
  actually produces an AArch64 ELF object, in the order GNU `as`, clang,
  llvm-mc. `ASMBOOK_ASSEMBLER=gnu|clang|llvm` forces one.
- **Architecture profile:** everything specific to AArch64 lives in
  `arch.py`, so A32 or Thumb can be added as another profile without a
  redesign:
  - register names;
  - syscall numbers;
  - relocation kinds;
  - how to decode `svc` and the literal load.

## Memory layout (one process, like a small static Linux program)

| Region | Start | Permissions | Growth |
|---|---|---|---|
| null guard | 0x0 to 0x400000 | unmapped | — |
| program (code and data) | 0x400000, 32 MiB | per page: code read+execute, data read+write, rodata read-only | each cell gets fresh pages for its code, then pages for its data |
| stack | 1 MiB below 0x80000000 | read+write | `sp` starts at 0x80000000 |

- **Why code and data together:** a cell's data sits right after its code,
  so `adr` (±1 MiB) reaches it and recent cells' data. For data further
  away, the link error names the line and suggests `ldr x1, =label`, or
  `adrp` with `:lo12:`, both of which reach anywhere.
- **Why fresh pages:** code is never patched in place. A guest store into
  code is a fault (`SelfModifyingCode`), not stale code.
- **When space runs out:** that's a clear error that suggests `%reset`.

## Cells

- **Magic lines:**
  - A line whose first non-blank character is `%` is a line magic.
  - A cell whose first line starts with `%%` has a cell magic.
  - Magic lines are **blanked, not removed**, so assembler line numbers
    stay equal to cell line numbers.
- **Running:**
  - A cell runs from its first instruction to its end. `x30` (`lr`) is set
    to the end, so a top-level `ret` ends the cell cleanly.
  - `%%define` assembles and links the cell, keeping its labels, data and
    subroutines, but doesn't run it.
  - A cell with no instructions (only data, or only magics) doesn't run.
- **Labels:** these are global across cells. A later definition replaces an
  earlier one for cells assembled afterwards; code assembled earlier keeps
  the old address.
- **`%reset`:** runs before the cell's code, so a cell can start with
  `%reset` and continue. It gives a clean CPU, memory and labels without
  restarting the kernel.
- **View and check magics** run after the code, in order:
  - `%regs [names…] [format]`: registers by name (`x0`, `w3`), range
    (`x0-x3`) or glob (`x1*`), plus `sp`, `pc` and `lr`. Registers this
    cell changed are highlighted.
  - `%flags`: N, Z, C and V.
  - `%mem <label|address> [count] [b|h|w|g] [format]`.
  - `%stack [format]`: from the stack base down to `sp`.
  - Formats are `dec` (the default), `signed`, `hex`, `bin` and `char`.
  - `%assert <expression>`: a Python-like expression over register names,
    the flags `n z c v`, labels (their addresses), integers, `+ - * & | ^ << >>`,
    comparisons, `and`/`or`/`not`, and `signed(x)`. Registers read as
    unsigned. A failed `%assert` fails the cell.
  - `%timeout <seconds>`: the run-time limit for this and later cells
    (default 5).
  - `%check on|off [sp callee lr]`: turn run-time checks on or off for this
    and later cells, all of them or those named; `%check` alone lists them.
    Like `%timeout`, it survives `%reset`.

## Run-time checks

Checks stop the cell at the instruction with the bug, before it runs, rather
than where a wrong value shows up later. They live in `traps.py`.

- **How:** when a cell is linked, its code is decoded once and a breakpoint
  goes on each instruction a check needs: loads and stores whose base is
  `sp`, `bl`/`blr`, and `ret`. Everything else runs at full speed. Only those
  instruction classes are decoded (loads and stores are op0 = x1x0, with the
  base in bits 9:5 except for literal loads), so no disassembler is needed.
  Literal pools in code get decoded too, but they never run.
- **Cost:** a breakpoint hit costs about 2 µs, against about 20 ns for an
  instruction run freely. A loop with 100,000 stack accesses takes about
  0.2 s. Calls cost the most (a typical one stops six times: `bl`, two `stp`,
  two `ldp`, `ret`): recursive fib(25), 250,000 calls, takes 3.4 s against
  0.12 s unchecked. Lab-sized code (thousands of calls) is unaffected.
  Breakpoints are only set for checks that are on, so `%check off` restores
  full speed, and the time-limit error says so when checks are on.
- **`sp`** (`BusError`): a load or store through `sp` with `sp` not a multiple
  of 16. Linux turns on the hardware's stack-alignment check for user
  programs, so the Pi should raise SIGBUS there (not yet confirmed on a
  Pi); icicle doesn't model the check.
  Moving `sp` to a misaligned value is fine until it is used.
- **Calls:** each `bl`/`blr` pushes a frame with its return address and
  x19–x29 and `sp`. A `ret` to the top frame's return address pops it.
  - **`callee`** (`CallingConventionError`): that `ret` finds x19–x29 or `sp`
    changed.
  - **`lr`** (`ReturnAddressError`): a `ret` goes somewhere else. If the
    destination follows a `bl`, the message names that `bl` as the one that
    overwrote `lr`. A `ret` to an older frame's return address pops back to
    it without complaint. Outside any call, a `ret` must go to the cell's
    end (where `lr` pointed when the cell started): a top-level `ret` after a
    `bl` otherwise loops forever.
  - Frames start empty in each cell, so a cell's own top-level code is not
    held to the callee-saved rule.


## Tracing (`%%trace`)

`%%trace [rows] [auto|dec|signed|hex]` on a cell's first line records what
each instruction did (`trace.py`, shown by `views.trace`).

- **How:** the machine steps one instruction at a time. Before each step it
  reads x0–x30, `sp` and the flags, and decodes the instruction to see
  whether, where and how much it stores (`stores.py`: every addressing mode
  of `str`/`stp`/`stur`, store-release, store-exclusive and atomics; not
  `st1`–`st4`). After the step it reads them again. A row keeps what changed,
  and the bytes at the store's address before and after.
- **Rows:** the first 100 by default, up to 10,000. After that the cell runs
  at full speed to the end and the view says how many more instructions ran.
- **Checks:** they still run, on the instruction about to be stepped.
- **Failures:** the rows so far are shown above the error, so the steps that
  led to a fault or a failed check are visible.
- **Values:** `auto` (the default) shows values under 0x10000 in decimal and
  bigger ones (addresses) in hex. Memory is shown in 8-byte units, or the
  store's size if smaller.
- **Testing the decoder:** for each store form, the test compares the
  decoded address and size with the bytes that really changed. That is how
  the `STLRB`/`STLRH` spec bug below was found.

## Errors fail the cell

Every failure is an `error` reply, so Run All, nbconvert and nbclient stop.
Stream output written before the failure stays visible.

| Failure | Message |
|---|---|
| Assembler error | every error, each as `line N: <message>` with the cell line quoted |
| Undefined label | `line N: undefined label 'x'`, where N is the first cell line that mentions `x` outside a comment |
| Other link error (such as a label too far away) | the line comes from the `-g` line table at the instruction being patched |
| Memory fault | `fault at <address>: <kind> <address>`, then `line N: <source>` |
| Time limit | `still running after 5 s at line N: <source> (endless loop?)` |
| Unsupported `svc` | `unsupported system call <n> at line N` |
| Interrupt | `interrupted at line N`; state is kept |
| Run-time check | `BusError`, `CallingConventionError` or `ReturnAddressError` at line N, with a hint (see above) |

**System calls:** `svc #0` with `x8` = 64 (`write`, to fd 1 or 2, shown as
the cell's stdout or stderr) or 93 (`exit`, which ends the cell; a non-zero
status is printed). Anything else is the error above.

## Kernel

- **Base:** a subclass of `ipykernel.kernelbase.Kernel`, the
  wrapper-kernel pattern.
- **Language info:** `name: armasm`, `mimetype: text/x-armasm`,
  `file_extension: .s`, `pygments_lexer: gas`, `codemirror_mode: gas`.
- **Kernelspec:** two routes, as octave_kernel does.
  - **Shipped in the wheel** under `share/jupyter/kernels/asmbook/`, with
    `argv[0] = python`. jupyter_client swaps that for its own interpreter,
    so this spec serves a Jupyter in the same environment.
  - **`python -m asmbook install`** writes the same spec with the full path
    of the installing Python. A Jupyter in any environment can then run
    the kernel. The tests install through this route, and a test keeps the
    shipped file equal to `kernel_spec("python")`.
- **Silent executions:** they still run, and send no output.
- **Later** (not in the MVP):
  - completion and Shift-Tab help;
  - syntax highlighting beyond the `gas` mode;
  - disassembly, trace and the encoding explainer;
  - A32 and Thumb profiles.

## The icicle spec fix

icicle compiles Ghidra's AArch64 SLEIGH spec when a CPU starts. asmbook
builds a copy of the spec with three lines fixed (`_SPEC_FIXES` in
`emulators.py`; details in [engine-evaluation.md](engine-evaluation.md)):

- icicle's compiler reads one line differently from Ghidra's, so 64-bit
  `LDR Xt, <literal>` loaded only 4 bytes; the copy makes it `*:8`.
- `STLRB` and `STLRH` stored all 4 bytes of the register; the copy stores
  1 and 2.

There is one copy per user, icicle version and fix list, in the temporary
directory, and it's reused only if it is still the user's private
directory. The build checks that each original line is there.
