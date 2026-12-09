# Engine evaluation: assembler, emulator, disassembler

> **Decided 2026-12-09:** AArch64, pluggable engines, MIT, the name
> `asmbook`; see ["Decision"](#decision-2026-12-09-aarch64-pluggable-mvp-first)
> and [`design.md`](design.md). The summary just below is the earlier
> 32-bit (A32) recommendation, kept as a record.

Phase 1 of a clean-room, permissively licensed Jupyter kernel for ARM
assembly. Measured 2026-12-09. The prototypes are in `prototypes/`, and how to
rerun them is at the end of this file.

## Summary and recommendation

| Role | Recommended | Fallback |
|---|---|---|
| Assembler and linker | **zig** from the `ziglang` wheel (`zig clang`, LLVM's integrated assembler, then `zig ld.lld`), run as a subprocess | GNU `as`/`ld` from apt; or our own relocation step, which drops the linker |
| Emulator | **icicle-emu** (SLEIGH-based), in-process, **JIT off** | Permissive: **armulator** (MIT, pure Python, about 80k insn/s). GPL, if you accept it: **unicorn** (GPL-2.0; see "If GPL is acceptable") |
| Disassembler | **capstone 5.x** | pypcode's SLEIGH disassembler |
| Test oracle only (never shipped; needs your OK) | unicorn 2.1 as a dev dependency, for differential tests | No oracle: hand-written expected values only |
| Project license | **MIT** (reasons in "License") | Apache-2.0 |

Why this combination:

- It is the only one where every engine is permissive and installs from
  wheels with `uv sync --locked` on Linux x86-64, Linux aarch64 and macOS
  arm64. No apt or Homebrew step is needed, and the lock was verified to have
  wheels for all three platforms for every package.
- It runs the test program correctly. It persists state across cells:
  cross-cell calls, data and label redefinition. It reports every assembler
  error with its line, column and a caret. The exception is an **undefined
  label**: only the link step catches that, without a line number, so the
  kernel must recover the line itself (see "Notes for the design phase"). It
  gives faults with their addresses, `svc` write and exit, and a time limit.
  `reset()` gives a clean CPU in 0.01 ms, with new code at old addresses
  taking effect.
- **Main costs:**
  - The `ziglang` wheel takes 394 MB on disk. That is on the NFS root, not in
    RAM; a cell's assembler run peaks at 43 MB RSS.
  - icicle's Python binding has a single maintainer and is version 0.0.x.
  - In the Linux arm64 VM (4K pages, Apple cores), icicle's JIT failed
    (`JitError`) on every multi-instruction test program. A two-instruction
    program did run with it on. I haven't investigated the cause. With the
    JIT off, every test passes.
- **Condition:** this recommendation depends on a run on the test Pi.
  Neither icicle nor zig has run on the Pi 5's 16K-page kernel yet.

**Existing projects:** nothing found does the job whole, so building the
kernel ourselves is still the plan; the engines are what we reuse. See
"Existing permissive kernels and emulators".

The second choice is GNU binutils as a subprocess (licensing below). It is
the fastest assembler (3 ms per cell) and the smallest (7 MB). The catch is
that it comes from apt, so `uv sync` alone doesn't give a working kernel,
especially on macOS.

## What was tested, and where

- **macOS:** Apple-silicon host, macOS 27.2, Python 3.14 via uv.
- **Linux arm64:** a Debian trixie container in the `pigen` Podman VM on the
  same Mac, with Python 3.13 and 4 KiB pages.
- **Linux x86-64:** a Debian trixie container run under QEMU emulation. It
  was used for correctness and installability only; its timings are
  meaningless.
- **Not tested on a Pi 5.** Expect Pi numbers to be several times slower than
  the Linux arm64 column. That is an estimate, not a measurement; measuring it
  needs the test Pi.

The test program from the brief gives r0=10, r1=&nums+4, r2=-10 (0xfffffff6)
and r3=0 on every working combination. The `svc` variant prints `hi\n`. A
`ldr` from 0x12345678 faults with that address and the PC.

## Assemblers

| Candidate | License, and our use | Maintained | Install: x86-64 / aarch64 Linux / macOS arm64 | `uv sync --locked` | Correctness | Errors | Per cell (asm+link, warm) |
|---|---|---|---|---|---|---|---|
| keystone 0.9.2 | Core GPL-2.0 (COPYING). Only the Python binding is BSD, which is what the PyPI classifier shows. In-process linking: **out** | Last release 2020-06; 243 open issues and PRs | No aarch64 or macOS-arm64 wheels; the sdist builds a wheel uv rejects | No | Reads decimal immediates as hex (from the brief) | No line numbers; can hang or segfault (from the brief) | Not measured; excluded |
| **zig** (`ziglang` 0.17.1: zig, clang and lld) | zig is MIT; the bundled LLVM, clang and lld are Apache-2.0 WITH LLVM-exception. A subprocess, and permissive anyway: **OK** | PyPI release 2026-11-05. The GitHub `zig-pypi` repo is archived because the project moved off GitHub, but releases continue | Wheels for all three (and more); no sdist | **Yes** | `#10` is 10 and `#-10` is `mvn #9`. Literal pools (`ldr r1, =nums`), `.data`, `.asciz`, `.word`, `.byte`, `.hword`, `.space` and `.global` all work | **All** errors, with line, column, caret and candidate fixes. Warnings (such as a register list out of order) go to stderr with exit 0, so the kernel must show them | With `zig clang`: Linux arm64 **6 ms** (cold 79 ms); macOS 69 ms. `zig cc` was slower (Linux 11 ms; macOS 117 ms, and its first call after install took 1.7–2.5 s) because it goes through zig's build cache. `zig clang` calls clang directly, skipping the cache, and that is also what made it work under Wine |
| GNU as + ld (binutils 2.44, `binutils-arm-linux-gnueabihf`) | GPL-3.0, run as a **separate program**: OK, the same as invoking a compiler. We don't link it or ship it | Active (Debian trixie) | apt on Debian/Ubuntu (7 MB). macOS needs Homebrew or a cross build; not checked | No (system package) | Same results as zig on every test, including the cross-cell runs through icicle on Linux arm64 | **All** errors with **line numbers** (no column). Messages are terser, e.g. `invalid constant (12345) after fixup` for `#0x12345`, printed without the `0x` | Linux arm64 **3 ms** (cold 4 ms) |
| LLVM `llvm-mc` + `ld.lld` (Debian LLVM 19) | Apache-2.0 WITH LLVM-exception, as a subprocess: **OK** | Active | apt: about 197 MB for llvm-19, libllvm19 and lld; Homebrew `llvm` and `lld` | No (system package) | Same results as zig; it's the same assembler | Same as zig | Linux arm64 **14 ms** (cold 19 ms) |
| Apple clang (integrated assembler) | Apple's toolchain; subprocess | n/a | macOS only. It builds an ARM ELF `.o` (checked), but there's no ELF linker | No | Same as LLVM | Same as LLVM | Not measured |
| llvmlite 0.50 (LLVM in-process) | BSD-2 plus Apache-2.0 WITH LLVM-exception | Active | Wheels for all three | Yes | — | — | **Unusable:** it exports only the native asm parser. ARM inline asm hits `LLVM ERROR`, which **aborts the process** (`prototypes/llvmlite_probe.py`) |
| ppci 0.5.8 (pure Python) | BSD-2 | Last release 2020-06 | Pure-Python wheel | Yes | Not GNU syntax: on Python 3.12 it rejects `mov r0, #10`, `.word` and `.asciz` (it accepts `ldr r2, [r1, #4]`) | Messages carry line and column | **Unusable:** fails to import on Python 3.13+, because `cgitb` was removed |

**Notes for the design phase:**

- **Line numbers:** user text is written first, so error line numbers equal
  cell line numbers with no remapping. The kernel only appends an end label
  (`__cell_end:`) after the user's code.
- **Warnings:** GNU, LLVM and zig all *warn* on a register list out of order
  and exit 0. Treat warnings as cell output, not silence.
- **Hardware divide:** `sdiv` and `udiv` need a CPU that has them. Target
  `-mcpu=cortex_a76`, the Pi 5's core, and LLVM accepts them. With plain
  `armv7` it rejects them.
- **Undefined labels:** neither assembler errors on an undefined label in a
  separate object; only the link step does, with no line. Assembling with
  `-g` gives a DWARF line table, so each relocation against an undefined
  symbol maps to a cell line. This was checked with zig and GNU: `bl helpr`
  mapped to line 3. For `ldr r1, =label`, the relocation sits in the literal
  pool, so the line must come from the `ldr` that loads that pool entry, not
  from the pool's address.
- **Dropping the linker:** `ld.lld` and `ld` could be replaced by our own
  relocation step (R_ARM_ABS32, CALL/JUMP24 and MOVW/MOVT; about 100 lines).
  That would let any of the assemblers above produce the `.o`, Apple clang
  included. It's a design-phase option, not needed for phase 1.

## Emulators

| Candidate | License, and our use | Maintained | Install / `uv sync --locked` | Hooks and control | Speed (Linux arm64 unless noted) | Verdict |
|---|---|---|---|---|---|---|
| unicorn 2.1.4 | Core is **GPL-2.0** (`COPYING`). The wheel bundles `libunicorn` with **no license file**, and the PyPI metadata wrongly says "BSD License". Importing it in-process forms a combined work: **out** for the package | Release 2025-09; active; 286 open issues and PRs | Wheels for all three; yes | Per-instruction, syscall and interrupt hooks; memory permissions; timeout and count limits; cheap fresh CPU (1 ms) | 2,477 M insn/s; 3.1 M insn/s with a per-instruction Python hook | **Test oracle only** (dev dependency, never in the wheel) |
| **icicle-emu** 0.0.11 | Core Apache-2.0; the binding is BSL-1.0; SLEIGH specs Apache-2.0 (Ghidra). In-process: **OK** | Core active (pushed 2026-12-01; 16 open). The binding was last released 2025-11-06 (12 open) and has one maintainer | Wheels for all three; yes. `architectures()` lists only x86 and aarch64, but `armv7a` works, while a bogus name is rejected | **No hooks.** Instead it offers `step(n)`, `run_until(addr)`, `icount_limit`, and exception codes on stop (`Syscall`, `ReadUnmapped` with the address, `InstructionLimit`, …). Memory map with permissions; registers by name, including the NG/ZR/CY/OV flags. `svc` stops with PC *at* the `svc`, so the kernel must add 4 | **JIT fails on Linux aarch64** (`JitError` at the first instruction); works on macOS arm64 and x86-64. JIT off: **37 M insn/s**; macOS JIT: 0.7–1.3 G insn/s. Fresh CPU 37 ms; `reset()` 0.01 ms; a 500-step trace via `step(1)` plus register reads takes 4 ms | **Recommended**, with the JIT off |
| pypcode 4.1.0 + our p-code interpreter | BSD-2, Apache-2.0 and Zlib: **OK** | Active (pushed 2026-12-07) | Wheels for all three; yes. **Requires Python 3.12 or later** (the floor would rise from 3.11) | Everything is ours: every hook, any limit, any memory model | **70 k insn/s** (a 100k-iteration loop takes 4.3 s). On the VM, about 350 k instructions fit in 5 s; fewer on a Pi | Fallback if icicle dies: same SLEIGH semantics, all in Python |
| Triton | Apache-2.0 | `triton-library` 1.0.0rc4 (2024-05); GitHub active | **x86-64 wheels only** (no aarch64, no macOS arm64) | — | — | Out: it doesn't install on the Pi |
| QEMU user mode (`qemu-arm`) | GPL-2.0, run as a **separate process**: OK | Active | apt; **Linux only**, since QEMU has no user mode on macOS. Not on PyPI | Persistent state needs a long-lived process driven over the gdbstub. A trace needs gdb single-steps or `-d` logging | Not prototyped | Out: Linux-only, two protocols, heavy |
| Native A32 on the Pi 5 | Kernel and CPU only | — | The Pi 5 kernel `linux-image-6.18.65+rpt-rpi-2712` has `CONFIG_COMPAT=y` (with 16K pages), so 32-bit EL0 *should* work. **Not tried on hardware.** Apple silicon has no AArch32, so it can't be tested here | Would need a ptrace runner: single-step for the trace, syscall stops for `svc` | Native, when it works | Out for now: Pi-only, so it needs an emulator anyway; two back ends |
| Our own A32 interpreter | Ours | — | Pure Python | Everything is ours | Like the p-code loop, roughly 0.1–0.3 M insn/s | **Size estimate: 1,500–2,500 lines plus a large test suite** to decode and execute integer A32 (data processing with the barrel shifter and carry rules, multiplies, load/store with every addressing mode, LDM/STM, branches and interworking, SVC, MRS/MSR, extend, reverse, CLZ, divide). VFP and NEON would roughly double that. Not worth it while SLEIGH gives correct semantics for free |

### Correctness: differential test against unicorn

`prototypes/diff3.py` runs 17 snippets on unicorn, icicle and the p-code
interpreter and compares r0–r12, sp and NZCV. The snippets cover conditional
execution, shifter carry, `adc`/`sbc`, `mul`/`mla`/`umull`/`smull`,
`push`/`pop`, `ldrb`/`strh`/`ldrsb`/`ldrsh`, `ldm`/`stm` with writeback,
`clz`/`rev`/extend, `sdiv`/`udiv`/`mls` and a counted loop.

- **Result:** icicle agrees on 16 of 17, on macOS, Linux arm64 and Linux
  x86-64; the p-code interpreter also on 16 of 17. The one difference is the
  mode bits that `mrs rX, apsr` returns: unicorn gives 0x10 and SLEIGH gives
  0. Only the flag bits (NZCVQ, GE) are meaningful to a program, so the
  kernel should mask the rest.
- **Caveat:** icicle and pypcode share Ghidra's SLEIGH spec, so their
  agreement with *each other* proves little. The independent check is
  unicorn, whose CPU comes from QEMU.

### Persistence across cells (`prototypes/xcell.py`)

Each cell is assembled, then linked at the next free address with
`--defsym` for the earlier symbols it uses. This works on one persistent
icicle CPU:

- Cell 2 calls `helper` and reads `nums`, both defined in cell 1.
- Redefining `helper` in a later cell takes effect.
- An undefined label is reported before linking.

**icicle limitation:** it doesn't notice self-modifying code.

- **Writing executed code from Python** raises `SelfModifyingCode` if the
  page was already executed.
- **Unmapping and remapping the page, or a guest `str` into code,** leaves
  icicle running the *old* code (upstream issue icicle-emu#112, open; PR #115,
  also open, addresses self-modifying-code detection).
- **Consequence:** each cell's code must go in a fresh page. Cells are
  appended and never patched in place, which the prototype does. Guest
  self-modifying code would run stale, so document it as unsupported.
- **Redefinition is not patching:** a redefined label affects only cells
  assembled later. Code assembled earlier keeps calling the old address
  until it is re-run.
- **Memory growth:** a page per cell run grows until reset. The prototype's
  fixed 64 KiB text map holds only 16 runs, so the kernel should map pages on
  demand and reset when space runs out.
- **Same on Linux arm64:** cross-cell persistence, `reset()` and faults were
  rerun in a trixie container with zig and with GNU as, with the JIT off. All
  give the same results as on macOS. With the JIT on, every cell stops with
  `UnhandledException`.

### Later modes (Thumb, AArch64): what each engine claims, untested

- **zig/LLVM and GNU:** both assemble Thumb-2 and AArch64.
- **icicle:** accepts `thumbv7m` as a CPU name (checked) and lists `aarch64`.
  Neither has been run.
- **capstone:** has `CS_MODE_THUMB` and `CS_ARCH_ARM64`.
- **pypcode:** ships `ARM:LE:32:v8T` and AArch64 specs.

## Existing permissive kernels and emulators

I searched PyPI and the web for an existing permissive ARM-assembly kernel or
A32 emulator (the predecessor was excluded, by the clean-room rule).

| Project | License | What it is | Status | Verdict |
|---|---|---|---|---|
| IArm (`DeepHorizons/iarm`, PyPI `iarm`) | MIT | A Jupyter kernel with its own interpreter for **ARMv6-M Thumb** (Cortex-M0+), not A32 | Last commit 2018-04; PyPI 0.1.0 (2016); 12 open issues | Not a base: wrong instruction set and unmaintained. Not read beyond its README |
| **armulator** (`matan1008/armulator`) | MIT | A pure-Python ARMv6 emulator (A32 and Thumb) written from the architecture's pseudocode, with a system model (modes, MMU, exceptions). About 24,700 lines; no dependencies | 1.1.3 released 2023-08; one maintainer | **Best permissive fallback emulator.** On the differential test it agrees with unicorn on 16 of 17, with the same harmless `mrs` mode-bit difference, on macOS and Linux arm64. It runs about **80k insn/s**, similar to the p-code interpreter, so the 5 s limit allows roughly 400k instructions. It has no hooks, but the kernel drives `emulate_cycle()` itself, so trace and time limit are ours; `svc` is caught by replacing `call_supervisor` (`prototypes/run_armulator.py`). It must be started in ARM state: set `sctlr.te = 0` before `take_reset()` |
| Other xeus or Calysto kernels (8085, LC-3) | Apache-2.0 / BSD | Assembly kernels for other teaching CPUs | — | Useful only as examples of kernel structure |

No permissive Python A32 emulator faster than icicle turned up. `dynarmic`
(0BSD, a C++ A32/A64 recompiler) has no Python bindings.

## If GPL is acceptable

You said GPL is acceptable if nothing permissive is suitable. It would
change only the emulator: keystone stays out on quality grounds, and the
assemblers above are already permissive or separate programs.

- **unicorn 2.1** is the obvious GPL choice:
  - It's mature and fast (2.5 G insn/s; 3 M insn/s with a per-instruction
    Python hook).
  - It has every hook the brief asks for.
  - It has wheels for every platform here, Windows included.
- **What it means for licensing:** the wheel and lock depend on a GPL-2.0
  library loaded in-process, so the kernel as distributed has to be
  GPL-2.0-compatible. Our own source can still be MIT, because MIT is
  GPLv2-compatible, which Apache-2.0 is not. That's a further reason to pick
  MIT now.
- **When to switch:** only if icicle fails on the Pi *and* armulator's speed
  proves too low for the labs.

## Windows x86-64 (bonus)

Windows wasn't required. I tested it under **wine-11.15 on this Mac**, with
Windows Python 3.14.2 (amd64) running through Rosetta. That shows the Windows
builds work, but not how they behave or perform on real Windows.

| Engine | Windows x86-64 | Result |
|---|---|---|
| zig (`ziglang`) | `win_amd64` wheel (also `win_arm64`) | **Works** with `zig clang` and `zig ld.lld`: correct output and line-numbered errors. `zig cc` failed under Wine (`checking cache failed: manifest_create Unexpected`), so use `zig clang`. Under Wine and Rosetta it took about 770 ms per cell, which says nothing about real Windows |
| icicle-emu | `win_amd64` wheel | **Works** with the JIT on and off: the test program and `svc` output are correct |
| capstone | `win_amd64` wheel | **Works** |
| unicorn | `win_amd64` wheel | **Works** (reference) |
| armulator | Pure Python | Will run anywhere Python runs; not run under Wine |
| pypcode | `win_amd64` wheel | In the lock; not run (my Wine Python was 3.14, and I'd fetched the 3.13 wheel) |
| keystone | `win_amd64` wheel | Not run; excluded anyway |
| GNU as/ld | No native package in Debian's sense; Arm's GNU toolchain and MSYS2 ship Windows builds | Not tested |
| LLVM | Official Windows installers include clang and lld | Not tested |
| QEMU user mode / native A32 | Not available on Windows | — |

- **Windows lesson:** Windows won't delete a file that is still open. The
  prototype now reads the linked ELF into memory before the temporary
  directory goes away; it used to fail with `WinError 32`.
- **Lock coverage:** `uv lock` already resolves every package for Windows,
  and the lock has `win_amd64` wheels for all of them (pyelftools is pure
  Python).

## Disassemblers

| Candidate | License | Maintained | Install | Notes |
|---|---|---|---|---|
| **capstone 5.0.9** | BSD-3-Clause | 5.0.9 released 2026-05; 6.0 is in alpha (alpha 11, 2026-09) with API changes | Wheels for all three; yes (11 MB) | UAL output (`ldr r1, [pc, #0x10]`). Pin `<6` until 6.0 is stable |
| pypcode `disassemble` | as above | as above | as above | Works (`ldr r1,[0x1001c]`, which resolves the literal address). Terse spacing; Python 3.12 or later |
| LLVM / GNU objdump | as above | | system packages | A subprocess per view; unnecessary |

## Memory and disk (Linux arm64)

| Item | Peak RSS | Disk |
|---|---|---|
| `zig cc` (assemble) / `zig ld.lld` | 43 MB / 41 MB | 394 MB (`ziglang`) |
| GNU `as` / `ld` | 4 MB / 4 MB | 7 MB |
| `llvm-mc` | 55 MB | about 197 MB |
| Python + icicle + capstone, with one CPU | 35 MB | 18 MB + 11 MB |

## License

**Recommendation: MIT.** It's the shortest and best-known license, and
compatible with every dependency above. It's also GPL-2.0-compatible, unlike
Apache-2.0, which the FSF holds to be incompatible with GPLv2-only code. That
keeps a door open if anyone later wants to pair the kernel with a GPLv2-only
engine such as unicorn in their own build. Apache-2.0's explicit patent grant
is the main argument the other way, and it matters little for a teaching
tool. Jupyter's own projects use BSD-3-Clause, which is equivalent in
practice.

**Compatibility of the recommended set:**

- **zig/LLVM** is MIT plus Apache-2.0 WITH LLVM-exception, used as a
  subprocess.
- **icicle** is Apache-2.0 and BSL-1.0, imported in-process. Apache-2.0 is
  compatible with an MIT project, because the combined work is distributed
  under both, and we don't vendor icicle.
- **capstone** is BSD-3-Clause.
- **pyelftools** is public domain, with its bundled `construct` under MIT;
  it's optional, since a small ELF reader would do.
- **Optional GNU binutils:** GPL-3.0 as a separate program, never linked.
- **unicorn:** a dev and test dependency only. It's never imported by the
  package and never shipped in the wheel.

## Lab 10 port (proposal)

Lab 10 (`pi-notebooks/Labs/Lab 10 - Assembly.ipynb`) is small:

- **What it does:** it puts values in registers, adds them, and asks students
  to write a loop summing 1 to 10. It shows registers with
  `>>> show registers` and `>>> show registers[0-2]`.
- **What the port changes:**
  - `>>> show …` lines become a line magic, for example `%regs r0-r2`, or
    simply the default register view after each cell.
  - Exercise 2 gets an `assert r0 == 55` cell, so it can be auto-graded.
- **What stays:** both code cells define `.global main` / `main:`. The new
  kernel accepts this, because a later definition replaces an earlier one,
  which the prototype shows. `/* */` comments work with every assembler
  above.

## Package names (PyPI and `github.com/rdrake/…`, checked 2026-12-09)

All of these are free on both PyPI and GitHub: `asmbook`, `regbook`,
`armlet`, `a32-kernel`, `armasm-kernel`, `jupyter-armasm`, `armlab-kernel`,
`nbarm`.

- **"Arm" in the name:** "Arm" is a trademark of Arm Ltd, so names without it
  are the safer choice for a PyPI release.
- **AArch64 later:** `asmbook` and `regbook` would still fit once AArch64 is
  added.
- **Suggestion:** **`asmbook`**, or `a32-kernel` if you want the
  architecture in the name.
- **Caveat:** PyPI can still refuse a name that is too similar to an
  existing one; that only shows at the first upload.

## Rerunning

```
cd prototypes
uv sync --locked                    # Python 3.11+; pypcode only on 3.12+
uv run python run_icicle.py prog.s svc.s fault.s loop.s   # JIT=0 on Linux aarch64
uv run python diff3.py              # differential test against unicorn
uv run python xcell.py              # cross-cell persistence
ASM=zig|gnu|llvm uv run python bench.py   # gnu/llvm need binutils / llvm+lld on PATH
uv run --with armulator python diff_armulator.py   # armulator vs unicorn, and its speed
JIT=0 uv run python ebench.py
```

```
# Windows (bonus): with Windows Python and the wheels installed
python wintest.py
```

## Lighter weight, and pluggable engines (proposal, 2026-12-09)

The owner prefers lighter-weight options, or pluggable engines so that any
acceptable combination can be tried or offered.

**Dropping the linker makes the assembler pluggable.** A32 objects from these
programs need only five relocation types:

- `R_ARM_ABS32`: literal pools and `.word label`;
- `R_ARM_CALL`: `bl`;
- `R_ARM_JUMP24`: `b` and `b<cond>`;
- `R_ARM_MOVW_ABS_NC` and `R_ARM_MOVT_ABS`: `movw` and `movt`.

This was checked with Apple clang on a test file that uses all five. Applying
them in Python is about 100 lines. With that, any assembler that writes an
ARM ELF `.o` can plug in, and no `ld` is needed:

| Assembler back end | Where it comes from | Size |
|---|---|---|
| GNU `as` | apt `binutils-arm-linux-gnueabihf` (the Pi image) | 7 MB |
| `clang` | Preinstalled on macOS (Xcode command line tools); distro clang on Linux | 0 on macOS |
| `llvm-mc` | apt or Homebrew LLVM | large |
| `zig clang` | the `ziglang` wheel, the only one `uv` can install | 394 MB |

**Emulator back ends:**

| Emulator | License | Size | Speed |
|---|---|---|---|
| armulator | MIT, pure Python | 4 MB; about 26 MB RSS with Python | about 80k insn/s |
| icicle | Apache-2.0 / BSL-1.0 | 18 MB | 37 M insn/s, JIT off |
| unicorn | GPL-2.0 | 51 MB | fastest |

unicorn should be an opt-in extra, or better a separate adapter package, so
the base package never depends on GPL code.

**Disassembler back ends:**

- capstone (11 MB);
- `objdump` from the same binutils package, run as a subprocess (no extra
  size on the Pi);
- none: hide the disassembly view.

**Lightest stack:**

- **On the Pi:** GNU `as` (7 MB, in the OS image), our own linker,
  armulator (4 MB) and `objdump`. That is about 11 MB with nothing compiled.
- **On a Mac:** the same, with the preinstalled `clang`.
- **Trade-off:** armulator's speed limits endless-loop runs to about 400k
  instructions in 5 s. That's plenty for Lab 10-sized exercises.

## What the assembler can tell us (insight views)

**Today:** the predecessor assembles in-process with keystone 0.9.2, a 2016
fork of LLVM's assembler (GPL-2.0, last released 2020). That comes from the
brief's black-box facts.

**Available from the candidates** (all checked on the test program):

- **GNU `as -aln=FILE`:** a listing per source line, giving line number,
  address and bytes. The literal-pool `ldr r1, =nums` shows as `10109FE5`
  (`ldr r1, [pc, #16]`).
- **LLVM's `-show-encoding -show-inst`:**
  - **Encoding:** the bytes of each instruction, with unresolved fields
    marked (`[A,A,A,0xeb]`).
  - **Fixups:** each one with its kind (`fixup_arm_uncondbl`,
    `fixup_arm_ldst_pcrel_12`).
  - **Internal instruction:** LLVM's instruction (an MCInst), with its
    opcode name and operands: `ldr r1, =nums` becomes `LDRi12 R1, .Ltmp0`
    plus a pool entry, and `mov r0, #10` becomes `MOVi R0, 10, cond=14`.
  - **How to get it:** `llvm-mc` gives it directly. `clang -cc1as` (Apple
    clang included) and `zig clang -cc1as` give the same, but `-cc1as` is an
    internal interface.
- **Any assembler with `-g`:** a DWARF line table mapping each address to a
  cell line. That's the portable way to map source lines to bytes, and it
  needs no listing parser.
- **capstone in detail mode:** for each instruction, its condition, whether
  it sets flags, the registers it reads and writes, and typed operands.

**Proposed interface:** one result type from any assembler back end.

```python
asm = assembler.assemble(cell)   # any back end
asm.diagnostics   # [Diagnostic(line, column, severity, message, source_line)]
asm.lines         # [Line(number, text, section, address, bytes, insn)]
asm.symbols       # {name: (section, address, defined_on_line)}
asm.relocations   # [Reloc(kind, symbol, address, line)]  # e.g. CALL to helper, line 8
line.insn         # mnemonic, operands, cond, sets_flags, reads, writes
```

- **Where each part comes from:**
  - the object file: symbols and relocations;
  - its `-g` line table: lines to addresses;
  - capstone: the `insn` details.
  - Every back end gives the same view this way. LLVM extras (MCInst names,
    fixup kinds) can be added when that back end is in use.
- **Student-facing views** this enables:
  - a listing (line, address, bytes, source);
  - "where did `ldr r0, =x` put its constant";
  - which registers and flags each line reads and writes, which also feeds
    the trace.
- **Something we'd build, small:** an encoding explainer for the main A32
  formats (data processing, load/store, branch). It would show the bit
  fields and the rotated 8-bit immediate, which explains *why*
  `mov r0, #0x12345` won't encode. Neither LLVM nor capstone exposes named
  fields, so it would be our own table of a few encoding classes.

## Decision (2026-12-09): AArch64, pluggable, MVP first

The owner chose:

- **Instruction set:** **AArch64**, if it's possible; the existing lab code
  should need at most minimal changes.
- **Engines:** **pluggable**.
- **Scope:** an **MVP** first, keeping room for the encoding explainer
  later.
- **License and name:** **MIT**, and the name **`asmbook`** (renaming later
  is fine).
- **unicorn:** acceptable as a **test-only** dependency.

### AArch64 feasibility (`prototypes/a64/`)

**Pipeline:** assembler → our Python linker (`a64/link.py`) → icicle
`aarch64`.

**What runs:** the test program, `svc` write (x8 = 64) and exit (x8 = 93),
Lab 10's loop, and a cross-cell call and data via `ldr x1, =tbl` and
`adrp`/`:lo12:`. Undefined labels are caught, and a fault gives its address.

**Results by platform:**

| Platform | Assembler | Per cell | Link | Notes |
|---|---|---|---|---|
| macOS (Apple silicon) | `clang --target=aarch64-linux-gnu` (preinstalled) | about 17 ms | about 1 ms | icicle JIT works |
| Linux arm64 (trixie, 4K pages) | native GNU `as` 2.44 (what the Pi has) | **1.5 ms** | about 1 ms | icicle **JIT fails** (`JitError`, as with A32); JIT off passes everything |
| Linux arm64 | clang 19 | 7–9 ms | | |
| Linux arm64 | llvm-mc 19 | about 5 ms | | |

**Lab 10 in AArch64:** the code needs only the `r` registers renamed to `w`
(32-bit) or `x` (64-bit). `cmp`, `ble`, `blt` and `b` work as written: both
LLVM and GNU accept `blt` as well as `b.lt`. The lab's own comment already
says "register w0".

**Assembler errors:** GNU `as` reports all errors with line numbers, and
adds "did you mean" hints (`add w0, w1, x2` → `add w0, w1, w2`). clang
reports all errors with line, column and caret.

**Linker:** 14 AArch64 relocation kinds cover branches, calls, `cbz`/`tbz`,
`adr`/`adrp`, `:lo12:` adds and loads, `movz`/`movk` and data words. Each is
a few lines.

### icicle misreads one line of Ghidra's AArch64 spec

- **The line:** Ghidra's `AARCH64base.sinc` (the same on Ghidra `master`)
  writes 64-bit `LDR Xt, <literal>` as `Rt_GPR64 = *:4 AddrLoc19;`.
- **How the compilers differ:** pypcode compiles the line with Ghidra's own
  SLEIGH compiler and gets an 8-byte load, which is correct. icicle's SLEIGH
  compiler honours the `:4`, so `ldr x0, =-77` gives `0xffffffb3` and
  `ldr x0, =0x123456789` gives `0x23456789`. So it's a disagreement between
  the two compilers on an odd line, not proven to be a bug in Ghidra.
- **Checked for others:** this is the only line in the spec that assigns a
  narrower explicit-size load to a 64-bit register.
- **Effect:** on the 13-snippet AArch64 differential test, icicle agrees
  with unicorn on 11. With the line changed to `*:8` it agrees on all 13,
  JIT on or off, on macOS and Linux arm64.
- **How to apply the fix:** icicle compiles SLEIGH at start-up from
  `$GHIDRA_SRC`, which is why a fresh CPU takes about 40 ms. The kernel
  copies icicle's `AARCH64` spec directory (2.6 MB) into a temporary
  directory, applies the fix, and points `GHIDRA_SRC` at the copy. The fix
  asserts that the original line is still there, so an upstream change is
  noticed (`a64/patch_spec.py`).
- **Upstream:** worth reporting to icicle, with the owner's OK.
- **Permanent test:** the differential test against unicorn stays in the
  suite, covering every literal-load form.

### STLRB and STLRH store 4 bytes (found by `%%trace`)

- **The lines:** icicle's copy of `AARCH64base.sinc` writes `stlrb` and
  `stlrh` as `*addrReg = Rt_GPR32;`, a 4-byte store, so they overwrite the 3
  or 2 bytes after the byte or half-word. Every other byte and half-word
  store in the spec truncates (`tmp:1`, `aa_Wt:2`). unicorn writes 1 and 2
  bytes, as the architecture says.
- **Whose bug:** both SLEIGH compilers size the store from the 32-bit
  register, so unlike the LDR line this looks like a bug in the spec itself.
  Not yet checked against Ghidra `master`.
- **Found by:** `%%trace`'s memory column. Its test compares the decoded
  address and size of each store against the bytes that really changed.
- **Fix:** the same patching as the LDR line, writing `Rt_GPR32:1` and
  `Rt_GPR32:2`. The cached copy of the spec is named after a hash of the
  fix list, so a new fix never reuses an old build.
- **Upstream:** worth reporting, with the owner's OK.

### Open design point: cells that only define subroutines

A cell runs from its first instruction, with `lr` set to the cell's end, so
a top-level `ret` ends the cell cleanly. A cell that starts with
`twice: add x0, x0, x0; ret` therefore *runs* `twice` once. The MVP will add
an explicit way to assemble a cell without running it.
