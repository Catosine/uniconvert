"""End-to-end execution test for ``notebooks/quickstart.ipynb``.

The notebook demonstrates the public ``open_raw`` / ``convert`` API against the
checked-in real fixtures (``orange.D`` ChemStation MS, ``copper.D`` /
``gold.D`` MassHunter centroid). This test:

1. Executes the committed notebook in a fresh kernel with ``nbclient``
   (nbconvert execution machinery) and fails on any cell error.
2. Checks the committed ``.ipynb`` already carries saved real outputs
   (stdout streams and at least one matplotlib figure), not bare code.
3. Static-checks that the contract demo points and all three fixtures are
   present in the notebook source.

Converted files are written to a throwaway temp dir by the notebook itself;
no binary conversion artifacts are committed. Optional readback libraries
(pymzml / pyteomics+psims / pyabf) are guarded inside the notebook: a missing
dependency is recorded as a boundary message, never faked as success.

Run from the repository root::

    python -m pytest tests/test_notebook.py -q

Re-execute and save fresh outputs manually::

    jupyter nbconvert --to notebook --execute --inplace notebooks/quickstart.ipynb
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

nbformat = pytest.importorskip("nbformat")
nbclient = pytest.importorskip("nbclient")

NOTEBOOK = ROOT / "notebooks" / "quickstart.ipynb"


def _load_notebook():
    assert NOTEBOOK.exists(), f"notebook missing: {NOTEBOOK}"
    return nbformat.read(NOTEBOOK, as_version=4)


@pytest.mark.real
def test_notebook_executes_without_cell_errors() -> None:
    """Fresh-kernel execution: every cell must complete, no error output."""
    nb = _load_notebook()
    client = nbclient.NotebookClient(
        nb,
        timeout=180,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    client.execute()

    error_outputs: list[tuple[int, str, str]] = []
    produced_output = False
    for index, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        for output in cell.get("outputs", []):
            if output.output_type == "error":
                error_outputs.append((index, output.ename, output.evalue))
            if output.output_type in ("stream", "display_data", "execute_result"):
                produced_output = True

    assert not error_outputs, f"notebook cells raised: {error_outputs}"
    assert produced_output, "notebook produced no outputs"


@pytest.mark.real
def test_committed_notebook_saved_real_outputs() -> None:
    """The committed notebook must already carry executed outputs."""
    nb = _load_notebook()
    code_cells = [cell for cell in nb.cells if cell.cell_type == "code"]
    assert code_cells, "notebook has no code cells"

    error_outputs: list[str] = []
    stream_outputs = 0
    image_outputs = 0
    for cell in code_cells:
        for output in cell.get("outputs", []):
            if output.output_type == "error":
                error_outputs.append(str(output.evalue))
            elif output.output_type == "stream":
                stream_outputs += 1
            elif (
                output.output_type == "display_data"
                and "image/png" in output.data
            ):
                image_outputs += 1

    assert not error_outputs, (
        f"committed notebook carries error outputs: {error_outputs}"
    )
    assert stream_outputs >= 5, "expected captured stdout streams from real runs"
    assert image_outputs >= 1, "expected at least one saved matplotlib figure"


def test_notebook_covers_contract_demo_points() -> None:
    """Source-level coverage of the required demo surface."""
    nb = _load_notebook()
    source = "\n".join(cell.source for cell in nb.cells)

    for token in (
        "open_raw",
        "convert",
        "iter_spectra",
        "iter_chromatograms",
        "mzml",
        "ms1",
        "abf",
        "resample",
        "num_points",
        "pymzml",
        "pyteomics",
        "pyabf",
    ):
        assert token in source, f"notebook missing demo point: {token}"

    for fixture in ("orange.D", "copper.D", "gold.D"):
        assert fixture in source, f"notebook missing fixture: {fixture}"
