"""Start the kernel (`python -m asmbook -f <connection file>`) or install it (`... install`)."""

from __future__ import annotations

import sys


def main() -> None:
    """Install the kernelspec if asked, else launch the kernel application."""
    if sys.argv[1:2] == ["install"]:
        from asmbook.install import main as install  # noqa: PLC0415 - keep `import asmbook` light

        install(sys.argv[2:])
        return

    from ipykernel.kernelapp import IPKernelApp  # noqa: PLC0415 - keep `import asmbook` light

    from asmbook.kernel import AsmbookKernel  # noqa: PLC0415

    IPKernelApp.launch_instance(kernel_class=AsmbookKernel)


if __name__ == "__main__":
    main()
