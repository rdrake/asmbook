"""Start the kernel: `python -m asmbook -f <connection file>`."""

from __future__ import annotations


def main() -> None:
    """Launch the kernel application."""
    from ipykernel.kernelapp import IPKernelApp  # noqa: PLC0415 - keep `import asmbook` light

    from asmbook.kernel import AsmbookKernel  # noqa: PLC0415

    IPKernelApp.launch_instance(kernel_class=AsmbookKernel)


if __name__ == "__main__":
    main()
