# asmbook roadmap (tentative)

Status: a brainstorm from 2026-12-09, after the MVP. Nothing here is decided;
items get picked for spikes one at a time. Features from the predecessor
project will be added as the maintainer describes them (clean-room: names and
behaviour only, designed fresh).

The aim: students can follow what each instruction does, see it, and find
their mistakes where they make them.

## One recording, many views

icicle has `step()` and `icount`; the MVP uses only `run_until`. A traced
cell (`%%trace`, or a switch) would step one instruction at a time and record,
per instruction:

- address and cell line;
- registers changed, before and after;
- NZCV;
- memory written (the address comes from the decoded instruction: capstone,
  BSD-3-Clause, already shortlisted in [engine-evaluation.md](engine-evaluation.md)).

Stepping from Python is cheap enough to record every cell: measured on an
Apple silicon Mac, `step()` takes about 0.2 µs and reading all 33 registers
after it about 6 µs, so 20,000 instructions cost about 0.1 s. The checks in
section 3 can run on every cell; rows shown are capped as `%mem` and `%stack`
already are. The views and checks below read
this one recording.

Views send `text/html` with a `text/plain` fallback, so nbconvert, nbclient
and grading still see text.

## 1. Following along

| Idea | What the student sees | Effort |
|---|---|---|
| **`%%trace` table** | One row per executed instruction: line, source, registers changed (old → new), flags, memory written | small–medium |
| **Stepper with back-step** | An HTML slider over the recording: current line highlighted, registers and flags beside it; back-step is free because the run is recorded (Python Tutor's model) | medium |
| **Predict first** | In the stepper, "what will `x0` / Z be after this line?" before the answer shows | small, after the stepper |
| **Pointers in `%mem` / `%stack`** | Mark which registers point where: `sp →`, `x1 → nums+4` (pwndbg's telescope) | small |
| **Call stack** | Built from `bl` and `ret`, so no frame pointer is needed (CPUlator's way): `main → helper`, with each frame's saved `lr` | small, with the recording |

Visualisation helps little unless students engage with it (ITiCSE 2002
working group, Naps et al., doi:10.1145/960568.782998). Predict first is what
turns the stepper into a learning tool.

## 2. Inspecting each instruction

| Idea | What the student sees | Effort |
|---|---|---|
| **`%listing`** | Line, address, bytes and source, including where `ldr x1, =nums` put its constant; the DWARF line table is already parsed | small |
| **`%explain <line>`** | A short description plus this run's values: "`ldr w2, [x1, #4]`: load the 32-bit word at x1+4 = 0x401004 into w2 → −10" | medium (mostly writing) |
| **`%encode`** | The 32-bit word as coloured bit fields, each linked to its operand (rvcodec.js's design, SIGCSE 2023); answers "why won't `mov x0, #0x12345` encode?" | medium |
| **Hover and Shift-Tab help** | The same descriptions, through Jupyter's inspect request | small, after `%explain` |

**Data and licences.** Arm's machine-readable ISA data (AARCHMRS,
`Instructions.json`: syntax and encodings) is BSD-licensed but has no prose.
Generate syntax and encodings from it; write our own one-line descriptions
for the roughly 60 instructions the course uses. Avoid asm-lsp's hover text
(redistribution terms unclear). rvcodec.js is AGPL: borrow the design only.

## 3. Catching mistakes where they happen

Checks stop the cell at the line with the bug, not where a wrong value shows
up later (CPUlator's debug assertions, Venus's `-cc` checker). Each is on by
default and can be turned off (`%check`).

1. **`sp` 16-byte alignment** at accesses through `sp` and at `bl`/`ret`.
   **Fidelity gap:** icicle doesn't fault on a misaligned `sp` (checked:
   `sub sp, sp, #8; str x0, [sp]` runs), but Linux on the Pi enables the SP
   alignment check for user programs, so the same code should die with a
   bus error there (to be confirmed on a Pi). An x86 CO course reports
   stack misalignment as its most common subroutine-call crash.
2. **Callee-saved registers clobbered**: a `bl` returns with x19–x28 or `sp`
   changed.
3. **`lr` not saved before a nested `bl`**: the "returns to itself forever"
   bug.
4. **Reading a register never written since `%reset`** (Venus's best-known
   message).
5. **`x18` used**: Apple reserves it, so code that works on the Pi can break
   on a Mac.
6. **w/x hints**, e.g. writing `w0` zeroes the top of `x0`: notes, not errors,
   and tuned to avoid noise.

## 4. Course workflow

- **nbgrader:** works with non-Python kernels once solution delimiters use
  `//` (nbgrader FAQ). A failed `%assert` is an error reply, so it already
  works as a test cell. Mostly a template notebook and docs. otter-grader
  supports only Python and R.
- **Syntax highlighting:** an AArch64 CodeMirror mode in place of `gas` (a
  small JupyterLab extension).
- **Completion:** registers, mnemonics and labels defined so far.

## 5. Later

- **A Jupyter debugger** (DAP over icicle: breakpoints, next, registers as
  variables). Possible, but large, and JupyterLab's debugger is built around
  Python-style variables; the recorded stepper gets most of the value. The
  kernel no longer advertises a debugger it doesn't have.
- **Kernel subshells:** ipykernel still advertises them; the machine isn't
  built for concurrent cells. Decide whether to drop the feature too.
- **A32 and Thumb profiles** through `arch.py`.

## Suggested first slice

1. `sp` alignment check (fidelity with the Pi). **Done** (#4).
2. Recording plus the `%%trace` table. **Done**: `%%trace` records while it
   runs; a recording of every cell, for the stepper, is still to come.
3. Calling-convention checks. **Done** (#4): callee-saved registers and
   `lr`; reading never-written registers, `x18` and the w/x hints are not.
4. `%listing` and pointers in `%mem` / `%stack`.

Second slice: the stepper, predict first, `%explain` and `%encode`, all on the
same recording.

## Sources

- CPUlator documentation: https://cpulator.01xz.net/doc/
- Venus and CS61C lab 4: https://github.com/61c-teach/venus/wiki ,
  https://inst.eecs.berkeley.edu/~cs61c/sp23/labs/lab04/
- MARS (Vollmar and Sanderson, SIGCSE 2006): doi:10.1145/1121341.1121415
- rvcodec.js: https://luplab.cs.ucdavis.edu/2022/06/03/rvcodec-js.html
- Python Tutor (Guo, SIGCSE 2013) and nbtutor: https://github.com/lgpage/nbtutor
- pwndbg context: https://pwndbg.readthedocs.io/en/latest/commands/procinfo/context/
- Arm AARCHMRS (BSD):
  https://developer.arm.com/community/arm-community-blogs/b/architectures-and-processors-blog/posts/getting-started-aarchmrs-features-json-python
- Apple arm64 ABI notes:
  https://developer.apple.com/documentation/xcode/writing-arm64-code-for-apple-platforms
- nbgrader FAQ: https://github.com/jupyter/nbgrader/blob/main/nbgrader/docs/source/user_guide/faq.rst
- Jupyter messaging (debugger, supported_features):
  https://jupyter-client.readthedocs.io/en/latest/messaging.html
