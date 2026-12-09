"""Shared fixtures: a real kernel started through jupyter_client."""

from __future__ import annotations

import json
import queue
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest
from jupyter_client.manager import start_new_kernel

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from jupyter_client.blocking.client import BlockingKernelClient
    from jupyter_client.manager import KernelManager

KERNEL_NAME = "asmbook-test"


@pytest.fixture(scope="session")
def kernelspec(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Install a kernelspec that runs this checkout's asmbook with this Python."""
    root: Path = tmp_path_factory.mktemp("jupyter")
    spec = root / "kernels" / KERNEL_NAME
    spec.mkdir(parents=True)
    (spec / "kernel.json").write_text(
        json.dumps(
            {
                "argv": [sys.executable, "-m", "asmbook", "-f", "{connection_file}"],
                "display_name": "asmbook (tests)",
                "language": "armasm",
                "interrupt_mode": "signal",
            }
        )
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("JUPYTER_PATH", str(root))
        yield KERNEL_NAME


@dataclass
class Reply:
    """Everything one execute request produced."""

    content: dict[str, Any]
    stdout: str = ""
    stderr: str = ""
    displays: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Tell whether the cell succeeded."""
        return self.content["status"] == "ok"

    @property
    def message(self) -> str:
        """Return the error name, value and traceback lines as one text."""
        return "\n".join(self.content.get("traceback", []))


class Kernel:
    """A started kernel and a helper to run cells on it."""

    def __init__(self, manager: KernelManager, client: BlockingKernelClient) -> None:
        self.manager = manager
        self.client = client

    def run(self, code: str, *, silent: bool = False, timeout: float = 60) -> Reply:
        msg_id = self.client.execute(code, silent=silent, store_history=not silent)
        reply = Reply({})
        while True:
            try:
                msg = self.client.get_iopub_msg(timeout=timeout)
            except queue.Empty:
                pytest.fail("no idle status from the kernel")
            if msg["parent_header"].get("msg_id") != msg_id:
                continue
            kind, content = msg["msg_type"], msg["content"]
            if kind == "stream":
                if content["name"] == "stdout":
                    reply.stdout += content["text"]
                else:
                    reply.stderr += content["text"]
            elif kind == "display_data":
                reply.displays.append(content["data"]["text/plain"])
            elif kind == "error":
                reply.errors.append(content)
            elif kind == "status" and content["execution_state"] == "idle":
                break
        reply.content = self.reply_to(msg_id, timeout=timeout)["content"]
        return reply

    def reply_to(self, msg_id: str, *, timeout: float = 60) -> dict[str, Any]:
        """Return the shell reply to `msg_id`, skipping stale replies.

        Start-up readiness checks can leave extra kernel_info replies queued.
        """
        while True:
            msg = self.client.get_shell_msg(timeout=timeout)
            if msg["parent_header"].get("msg_id") == msg_id:
                return msg


@pytest.fixture(scope="module")
def kernel(kernelspec: str) -> Iterator[Kernel]:
    """Start one kernel per test module."""
    manager, client = start_new_kernel(kernel_name=kernelspec, startup_timeout=60)
    try:
        yield Kernel(manager, client)
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


@pytest.fixture
def fresh(kernel: Kernel) -> Kernel:
    """The module's kernel, reset to a clean machine."""
    assert kernel.run("%reset").ok
    return kernel
