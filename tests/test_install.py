import json
import os
import subprocess
import sys
from pathlib import Path

from asmbook.install import kernel_spec

ROOT = Path(__file__).resolve().parent.parent


def run_install(*args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "asmbook", "install", *args],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **(env or {})},
    )
    return done.stdout


def test_shipped_kernelspec_matches_the_installed_one() -> None:
    shipped = ROOT / "data" / "share" / "jupyter" / "kernels" / "asmbook" / "kernel.json"
    assert json.loads(shipped.read_text()) == kernel_spec("python")


def test_install_prefix_names_this_python(tmp_path: Path) -> None:
    out = run_install("--prefix", str(tmp_path))
    spec_dir = tmp_path / "share" / "jupyter" / "kernels" / "asmbook"
    assert str(spec_dir) in out
    spec = json.loads((spec_dir / "kernel.json").read_text())
    assert spec == kernel_spec(sys.executable)


def test_install_user_is_the_default(tmp_path: Path) -> None:
    run_install(
        "--name", "asmbook-x", "--display-name", "X", env={"JUPYTER_DATA_DIR": str(tmp_path)}
    )
    spec = json.loads((tmp_path / "kernels" / "asmbook-x" / "kernel.json").read_text())
    assert spec["display_name"] == "X"
    assert spec["argv"][0] == sys.executable
