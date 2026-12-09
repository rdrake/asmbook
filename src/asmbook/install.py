"""Install a kernelspec that runs asmbook with this Python: `python -m asmbook install`.

The wheel already ships a kernelspec, which Jupyter finds when it runs from the
same environment. This command is for a Jupyter elsewhere (another venv, a
`uv tool`, VS Code): the spec names this interpreter by its full path, so the
kernel runs here whichever Jupyter starts it.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

KERNEL_NAME = "asmbook"
DISPLAY_NAME = "AArch64 assembly"


def kernel_spec(python: str, display_name: str = DISPLAY_NAME) -> dict[str, object]:
    """Return the kernel.json contents for a kernel run by `python`."""
    return {
        "argv": [python, "-m", "asmbook", "-f", "{connection_file}"],
        "display_name": display_name,
        "language": "armasm",
        "interrupt_mode": "signal",
        "metadata": {"debugger": False},
    }


def install(
    *,
    user: bool = True,
    prefix: str | None = None,
    name: str = KERNEL_NAME,
    display_name: str = DISPLAY_NAME,
) -> str:
    """Install the kernelspec and return the directory it went to."""
    from jupyter_client.kernelspec import KernelSpecManager  # noqa: PLC0415 - only for install

    with tempfile.TemporaryDirectory() as source:
        spec = kernel_spec(sys.executable, display_name)
        (Path(source) / "kernel.json").write_text(json.dumps(spec, indent=2) + "\n")
        return KernelSpecManager().install_kernel_spec(
            source, kernel_name=name, user=user and prefix is None, prefix=prefix
        )


def main(argv: list[str] | None = None) -> None:
    """Parse the install options and install."""
    parser = argparse.ArgumentParser(
        prog="python -m asmbook install",
        description="Install a Jupyter kernelspec that runs asmbook with this Python.",
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--user", action="store_true", help="install for this user (the default)")
    where.add_argument("--sys-prefix", action="store_true", help=f"install into {sys.prefix}")
    where.add_argument("--prefix", help="install into PREFIX/share/jupyter/kernels")
    parser.add_argument("--name", default=KERNEL_NAME, help="kernelspec name (default: asmbook)")
    parser.add_argument(
        "--display-name", default=DISPLAY_NAME, help="name shown in Jupyter's kernel list"
    )
    args = parser.parse_args(argv)

    prefix = sys.prefix if args.sys_prefix else args.prefix
    path = install(
        user=prefix is None, prefix=prefix, name=args.name, display_name=args.display_name
    )
    print(f"Installed kernelspec {args.name} in {path}")  # noqa: T201 - a command's report
