"""The Jupyter kernel: runs cells on a persistent `Machine` and renders views."""

from __future__ import annotations

from typing import Any

from ipykernel.kernelbase import Kernel

from asmbook import __version__, checks, traps, views
from asmbook.assemblers import AssemblerError
from asmbook.cells import Magic, MagicError, parse
from asmbook.machine import CellError, Machine, RunResult
from asmbook.trace import Trace


class AsmbookKernel(Kernel):
    """AArch64 assembly, assembled by a real assembler and run on an emulated CPU."""

    implementation = "asmbook"
    implementation_version = __version__
    banner = f"asmbook {__version__}: AArch64 assembly on an emulated CPU"
    language_info = {  # noqa: RUF012 - required by the Kernel base class
        "name": "armasm",
        "mimetype": "text/x-armasm",
        "file_extension": ".s",
        "pygments_lexer": "gas",
        "codemirror_mode": "gas",
    }

    def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401 - passed through to ipykernel
        """Create the kernel; the machine starts on the first cell."""
        super().__init__(**kwargs)
        self.machine: Machine | None = None

    @property
    def kernel_info(self) -> dict[str, Any]:
        """Return ipykernel's kernel info without "debugger".

        ipykernel lists the debugger whenever debugpy can be imported, but a
        wrapper kernel has no debug handler, so JupyterLab's debugger would fail.
        """
        info = super().kernel_info
        info["supported_features"] = [f for f in info["supported_features"] if f != "debugger"]
        return info

    async def do_execute(
        self,
        code: str,
        silent: bool,  # noqa: FBT001
        store_history: bool = True,  # noqa: ARG002, FBT001, FBT002
        user_expressions: dict | None = None,  # noqa: ARG002
        allow_stdin: bool = False,  # noqa: ARG002, FBT001, FBT002
        **_: Any,  # noqa: ANN401 - newer ipykernels pass cell_id and cell_meta
    ) -> dict[str, Any]:
        """Run one cell; any failure becomes an error reply."""
        self._silent = silent
        try:
            self._run_cell(code)
        except (CellError, MagicError, AssemblerError, views.ViewError, checks.CheckError) as error:
            return self._fail(error)
        except Exception as error:
            self.log.exception("asmbook internal error")
            return self._fail(CellError("InternalError", f"asmbook bug: {error!r}"))
        return {
            "status": "ok",
            "execution_count": self.execution_count,
            "payload": [],
            "user_expressions": {},
        }

    def _run_cell(self, code: str) -> None:
        cell = parse(code)
        machine = self._machine()
        for magic in cell.before():
            self._before(machine, magic)
        result: RunResult | None = None
        recorded, fmt = None, "auto"
        if cell.cell_magic == "trace":
            rows, fmt = views.parse_trace_args(cell.cell_args)
            recorded = Trace(limit=rows)
        if cell.has_source:
            try:
                result = machine.execute(
                    cell.source,
                    label=f"cell [{self.execution_count}]",
                    run=cell.cell_magic != "define",
                    output=self._stream,
                    trace=recorded,
                )
            finally:  # a failed cell still shows the steps that led to the failure
                if recorded is not None and recorded.rows:
                    self._show(views.trace(machine, recorded, fmt))
            for warning in result.warnings:
                self._stream("stderr", warning + "\n")
            if result.exit_status:
                self._stream("stderr", f"exit status {result.exit_status}\n")
        changed = result.changed if result and result.ran else set()
        for magic in cell.after():
            self._after(machine, magic, changed)

    def _machine(self) -> Machine:
        if self.machine is None:
            self.machine = Machine()
        return self.machine

    def _before(self, machine: Machine, magic: Magic) -> None:
        if magic.name == "reset":
            machine.reset()
        elif magic.name == "timeout":
            try:
                seconds = float(magic.args[0]) if len(magic.args) == 1 else 0.0
            except ValueError:
                seconds = 0.0
            if not 0 < seconds <= 600:
                msg = f"line {magic.line}: usage: %timeout <seconds, up to 600>"
                raise MagicError(msg)
            machine.timeout = seconds
        elif magic.name == "check":
            self._check(machine, magic)

    def _check(self, machine: Machine, magic: Magic) -> None:
        """`%check on|off [names...]` turns run-time checks on or off; `%check` lists them."""
        if magic.args:
            switch, *names = magic.args
            unknown = [name for name in names if name not in traps.CHECKS]
            if switch not in {"on", "off"} or unknown:
                known = ", ".join(traps.CHECKS)
                msg = f"line {magic.line}: usage: %check [on|off] [names...] (names: {known})"
                raise MagicError(msg)
            chosen = set(names or traps.CHECKS)
            if switch == "on":
                machine.checks |= chosen
            else:
                machine.checks -= chosen
            return
        lines = [
            f"{'on ' if name in machine.checks else 'off'}  {name}: {about}"
            for name, about in traps.CHECKS.items()
        ]
        self._stream("stdout", "\n".join(lines) + "\n")

    def _after(self, machine: Machine, magic: Magic, changed: set[str]) -> None:
        if magic.name == "regs":
            self._show(views.registers(machine, magic.args, changed))
        elif magic.name == "flags":
            self._show(views.flags(machine, changed))
        elif magic.name == "mem":
            self._show(views.memory(machine, magic.args))
        elif magic.name == "stack":
            self._show(views.stack(machine, magic.args))
        elif magic.name == "assert":
            if not magic.text:
                msg = f"line {magic.line}: usage: %assert <expression>"
                raise MagicError(msg)
            ok, used = checks.evaluate(machine, magic.text)
            if not ok:
                shown = ", ".join(f"{k} = {v} ({v:#x})" for k, v in used.items())
                raise CellError(
                    "AssertionError",
                    f"%assert {magic.text} failed",
                    [f"    {shown}"] if shown else [],
                )

    # --- output --------------------------------------------------------------------------

    def _stream(self, name: str, text: str) -> None:
        if not self._silent:
            self.send_response(self.iopub_socket, "stream", {"name": name, "text": text})

    def _show(self, view: views.View) -> None:
        if not self._silent:
            content = {"data": {"text/plain": view.text, "text/html": view.html}, "metadata": {}}
            self.send_response(self.iopub_socket, "display_data", content)

    def _fail(self, error: Exception) -> dict[str, Any]:
        if isinstance(error, CellError):
            name, message, lines = error.name, error.message, error.lines
        else:
            name, message, lines = type(error).__name__, str(error), []
        content = {"ename": name, "evalue": message, "traceback": [f"{name}: {message}", *lines]}
        if not self._silent:
            self.send_response(self.iopub_socket, "error", content)
        return {"status": "error", "execution_count": self.execution_count, **content}
