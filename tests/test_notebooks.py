"""Every example notebook runs top to bottom on the real kernel."""

from __future__ import annotations

from pathlib import Path

import nbformat
import pytest
from nbclient import NotebookClient

EXAMPLES = sorted((Path(__file__).parent.parent / "examples").glob("*.ipynb"))
LAB10_SOLUTION = """\
    mov w0, #0              /* total */
    mov w1, #1              /* i */
top:
    add w0, w0, w1
    add w1, w1, #1
    cmp w1, #10
    ble top
"""


def _run(notebook: nbformat.NotebookNode, kernelspec: str) -> None:
    NotebookClient(notebook, kernel_name=kernelspec, timeout=60).execute()


@pytest.mark.parametrize("path", EXAMPLES, ids=[p.name for p in EXAMPLES])
def test_example_runs_top_to_bottom(path: Path, kernelspec: str) -> None:
    notebook = nbformat.read(path, as_version=4)
    for cell in notebook.cells:
        if "exercise" in cell.metadata.get("tags", []):
            cell.source = LAB10_SOLUTION
    _run(notebook, kernelspec)


def test_unfinished_exercise_stops_the_notebook(kernelspec: str) -> None:
    notebook = nbformat.read(EXAMPLES[0].parent / "lab10-assembly.ipynb", as_version=4)
    with pytest.raises(Exception, match="AssertionError"):
        _run(notebook, kernelspec)
