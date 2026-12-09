"""Start the installed asmbook kernel by its kernelspec name and run one cell (CI check)."""

from jupyter_client.manager import start_new_kernel

manager, client = start_new_kernel(kernel_name="asmbook", startup_timeout=60)
try:
    client.execute("mov x0, #42\n%assert x0 == 42")
    reply = client.get_shell_msg(timeout=60)["content"]
    assert reply["status"] == "ok", reply  # noqa: S101
    print("installed kernel ran a cell")  # noqa: T201
finally:
    client.stop_channels()
    manager.shutdown_kernel(now=True)
