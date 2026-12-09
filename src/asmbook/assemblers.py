"""Assembler back ends: each turns cell source into an ELF object plus diagnostics.

Every back end runs an existing assembler as a separate program. Detection
picks the first one that really produces an AArch64 ELF object.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

EM_AARCH64 = 183
TIMEOUT_SECONDS = 20  # an assembler that runs longer than this is stuck


@dataclass(frozen=True)
class Diagnostic:
    """One assembler message, tied to a cell line when the assembler gives one."""

    line: int | None
    severity: str  # "error", "warning" or "note"
    message: str
    column: int | None = None


@dataclass
class Assembly:
    """The result of assembling one cell: an object (or None) and diagnostics."""

    obj: bytes | None
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def errors(self) -> list[Diagnostic]:
        """Return the error diagnostics."""
        return [d for d in self.diagnostics if d.severity == "error"]


class AssemblerError(Exception):
    """No usable assembler, or the assembler itself failed to run."""


class Assembler:
    """Base class: run a command on a source file and parse what it prints."""

    name: ClassVar[str]
    _pattern: ClassVar[re.Pattern[str]]

    def __init__(self, command: list[str]) -> None:
        """Use `command`; the source and output paths are appended by `_argv`."""
        self.command = command

    def _argv(self, source: Path, output: Path) -> list[str]:
        raise NotImplementedError

    def assemble(self, text: str) -> Assembly:
        """Assemble `text`; the object is None if there were errors."""
        with tempfile.TemporaryDirectory(prefix="asmbook-") as directory:
            source, output = Path(directory, "cell.s"), Path(directory, "cell.o")
            source.write_text(text, encoding="utf-8")
            try:
                run = subprocess.run(  # noqa: PLW1510 - the return code is checked below
                    self._argv(source, output),
                    capture_output=True,
                    text=True,
                    timeout=TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired as error:
                msg = f"{self.name} assembler did not finish in {TIMEOUT_SECONDS} s"
                raise AssemblerError(msg) from error
            diagnostics = self.parse(run.stderr, str(source))
            if run.returncode != 0 or not output.exists():
                if not any(d.severity == "error" for d in diagnostics):
                    detail = run.stderr.strip() or f"exit status {run.returncode}"
                    diagnostics.append(Diagnostic(None, "error", detail))
                return Assembly(None, diagnostics)
            return Assembly(output.read_bytes(), diagnostics)

    def parse(self, stderr: str, path: str) -> list[Diagnostic]:
        """Turn the assembler's messages into diagnostics."""
        found: list[Diagnostic] = []
        for raw in stderr.splitlines():
            match = self._pattern.match(raw)
            if not match or Path(match["file"]).name != Path(path).name:
                continue
            severity = {"error": "error", "warning": "warning"}.get(
                match["severity"].lower(), "note"
            )
            column = match.groupdict().get("column")
            found.append(
                Diagnostic(
                    int(match["line"]),
                    severity,
                    match["message"].strip(),
                    int(column) if column else None,
                )
            )
        return found


class GnuAs(Assembler):
    """GNU `as` for AArch64: native on the Pi, or a cross assembler elsewhere."""

    name = "gnu"
    _pattern = re.compile(r"^(?P<file>[^:]+):(?P<line>\d+): (?P<severity>\w+): ?(?P<message>.*)$")

    def _argv(self, source: Path, output: Path) -> list[str]:
        return [*self.command, "-g", "-o", str(output), str(source)]


class Clang(Assembler):
    """clang's integrated assembler (preinstalled on macOS)."""

    name = "clang"
    _pattern = re.compile(
        r"^(?P<file>[^:]+):(?P<line>\d+):(?P<column>\d+): "
        r"(?P<severity>error|warning|note): (?P<message>.*)$"
    )

    def _argv(self, source: Path, output: Path) -> list[str]:
        return [
            *self.command,
            "--target=aarch64-linux-gnu",
            "-c",
            "-g",
            str(source),
            "-o",
            str(output),
        ]


class LlvmMc(Clang):
    """LLVM's `llvm-mc`."""

    name = "llvm"

    def _argv(self, source: Path, output: Path) -> list[str]:
        return [
            *self.command,
            "-triple=aarch64-linux-gnu",
            "-filetype=obj",
            "-g",
            "-o",
            str(output),
            str(source),
        ]


CANDIDATES: list[tuple[type[Assembler], list[str]]] = [
    (GnuAs, ["aarch64-linux-gnu-as"]),
    (GnuAs, ["as"]),
    (Clang, ["clang"]),
    (LlvmMc, ["llvm-mc"]),
]


def _produces_aarch64_elf(assembler: Assembler) -> bool:
    try:
        result = assembler.assemble("ret\n")
    except (AssemblerError, OSError):
        return False
    obj = result.obj
    return bool(
        obj
        and obj[:4] == b"\x7fELF"
        and obj[4] == 2  # ELFCLASS64
        and int.from_bytes(obj[18:20], "little") == EM_AARCH64
    )


def find_assembler(preferred: str | None = None) -> Assembler:
    """Return the first working assembler, or the one named by `preferred`.

    `preferred` (or `$ASMBOOK_ASSEMBLER`) is one of "gnu", "clang" or "llvm".
    """
    preferred = preferred or os.environ.get("ASMBOOK_ASSEMBLER") or None
    tried = []
    for kind, command in CANDIDATES:
        if preferred and kind.name != preferred:
            continue
        if shutil.which(command[0]) is None:
            continue
        assembler = kind(command)
        tried.append(command[0])
        if _produces_aarch64_elf(assembler):
            return assembler
    wanted = f"the '{preferred}' assembler" if preferred else "an AArch64 assembler"
    checked = f" (tried: {', '.join(tried)})" if tried else ""
    msg = (
        f"asmbook could not find {wanted}{checked}. Install GNU binutils for AArch64 "
        "(on Debian or Ubuntu: binutils, or binutils-aarch64-linux-gnu on other "
        "architectures), or clang (on macOS: xcode-select --install)."
    )
    raise AssemblerError(msg)
