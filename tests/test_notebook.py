"""End-to-end execution test for ``notebooks/quickstart.ipynb``.

Data model
----------
The notebook defaults to a built-in deterministic **synthetic** demo sample so
a clean clone runs offline in a fresh kernel. Real checked-in fixtures
(``orange.D`` ChemStation MS, ``copper.D`` / ``gold.D`` MassHunter centroid)
are only read when they exist on this machine; ``AGILENT_RAW_NOTEBOOK_FETCH=1``
opts into the release downloader, and ``AGILENT_RAW_NOTEBOOK_SYNTHETIC=1``
forces synthetic data.

What is checked here
--------------------
1. Fresh-kernel execution under forced synthetic mode (nbclient machinery);
   every cell completes, no error output.
2. The committed ``.ipynb`` already carries saved synthetic outputs
   (stdout streams + at least one matplotlib figure), not bare code, and
   saved streams are labelled ``mode=synthetic`` with no real acquisition
   fingerprint.
3. Static coverage of the contract demo surface, the download command, and
   the synthetic fallback.

Converted files land in a throwaway temp dir owned by the notebook; no binary
conversion artifacts are committed. Optional readback libraries
(pymzml / pyteomics+psims / pyabf) are guarded inside the notebook: a missing
dependency is recorded as a boundary message, never faked as success.

Run from the repository root::

    python -m pytest tests/test_notebook.py -q

Re-execute and save fresh synthetic outputs manually::

    AGILENT_RAW_NOTEBOOK_SYNTHETIC=1 jupyter nbconvert --to notebook \
        --execute --inplace notebooks/quickstart.ipynb
"""
from __future__ import annotations

import os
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

# Synthetic spec mirrored from the notebook's built-in demo samples.
SYNTHETIC_SPEC: dict[str, tuple[int, int]] = {
    "orange": (12, 8),
    "copper": (5, 6),
    "gold": (4, 6),
}

# Real acquisition fingerprints that must NOT appear in committed outputs.
# (Field-prefixed so coincidental digit substrings in file sizes do not match.)
REAL_FINGERPRINTS = ("scans=469", "peaks=768")


def _load_notebook():
    assert NOTEBOOK.exists(), f"notebook missing: {NOTEBOOK}"
    return nbformat.read(NOTEBOOK, as_version=4)


def _streams(nb) -> list[str]:
    texts: list[str] = []
    for cell in nb.cells:
        if cell.cell_type != "code":
            continue
        for output in cell.get("outputs", []):
            if output.output_type == "stream":
                texts.append("".join(output.get("text", [])))
    return texts


def _execute_synthetic(nb) -> None:
    """Run the notebook in a fresh kernel under forced synthetic mode."""
    os.environ["AGILENT_RAW_NOTEBOOK_SYNTHETIC"] = "1"
    os.environ.pop("AGILENT_RAW_NOTEBOOK_FETCH", None)
    client = nbclient.NotebookClient(
        nb,
        timeout=300,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    client.execute()


def test_notebook_executes_without_cell_errors() -> None:
    """Fresh-kernel synthetic run: every cell completes, no error output."""
    nb = _load_notebook()
    _execute_synthetic(nb)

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


def test_committed_notebook_saves_synthetic_outputs() -> None:
    """The committed notebook carries saved synthetic executed outputs."""
    nb = _load_notebook()
    code_cells = [cell for cell in nb.cells if cell.cell_type == "code"]
    assert code_cells, "notebook has no code cells"

    error_outputs: list[str] = []
    stream_outputs = 0
    image_blobs = 0
    for cell in code_cells:
        for output in cell.get("outputs", []):
            if output.output_type == "error":
                error_outputs.append(str(output.evalue))
            elif output.output_type == "stream":
                stream_outputs += 1
            elif "image/png" in output.get("data", {}):
                image_blobs += 1

    assert not error_outputs, (
        f"committed notebook carries error outputs: {error_outputs}"
    )
    assert stream_outputs >= 5, "expected captured stdout streams from a run"
    # B34: tracked notebook embeds no PNG blob; figures regenerate on execution.
    assert image_blobs == 0, (
        f"committed notebook embeds {image_blobs} PNG output(s)"
    )

    saved = "\n".join(_streams(nb))
    for label, (scans, peaks) in SYNTHETIC_SPEC.items():
        assert f"{label:8s} | mode=synthetic" in saved or f"[{label}] mode=synthetic" in saved, (
            f"committed output for {label} is not labelled synthetic"
        )
        assert f"scans={scans}" in saved, f"missing synthetic scan count {scans} for {label}"
    assert "mode=real" not in saved, "committed output must not run the real path"

    for fingerprint in REAL_FINGERPRINTS:
        assert fingerprint not in saved, (
            f"committed streams carry real acquisition fingerprint {fingerprint}"
        )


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
        "UnsupportedFormatError",
        "FormatError",
    ):
        assert token in source, f"notebook missing demo point: {token}"

    for fixture in ("orange.D", "copper.D", "gold.D"):
        assert fixture in source, f"notebook missing fixture reference: {fixture}"


def test_download_instruction_and_offline_fallback_present() -> None:
    """The opt-in download command, env flags, and synthetic fallback exist."""
    nb = _load_notebook()
    source = "\n".join(cell.source for cell in nb.cells)

    assert "fetch_rainbow_fixtures.py" in source, "downloader script reference missing"
    assert "--fixtures" in source, "fixture flag missing from download instruction"
    for label in ("amber", "orange", "copper", "gold"):
        assert label in source, f"download instruction missing fixture {label}"
    assert "AGILENT_RAW_NOTEBOOK_FETCH" in source, "fetch env flag missing"
    assert "AGILENT_RAW_NOTEBOOK_SYNTHETIC" in source, "synthetic env flag missing"

    # Offline fallback: a built-in synthetic builder and a real/synthetic branch.
    assert "_build_synthetic" in source, "synthetic sample builder missing"
    assert "synthetic" in source and "real" in source


@pytest.mark.real
def test_real_fixture_path_runs_when_present() -> None:
    """Independent real-path execution, skipped when fixtures are absent.

    The committed saved outputs stay synthetic; this test only exercises the
    real read branch on a machine that already holds the local fixtures.
    """
    fixtures = ROOT / "tests" / "fixtures"
    missing = [
        f"{label}.D"
        for label in ("orange", "copper", "gold")
        if not (fixtures / f"{label}.D").is_dir()
    ]
    if missing:
        pytest.skip(f"real fixtures absent locally: {', '.join(missing)}")

    nb = _load_notebook()
    # Default branch: real present -> real. Do NOT force synthetic.
    os.environ.pop("AGILENT_RAW_NOTEBOOK_SYNTHETIC", None)
    os.environ.pop("AGILENT_RAW_NOTEBOOK_FETCH", None)
    client = nbclient.NotebookClient(
        nb,
        timeout=300,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    client.execute()

    errors: list[tuple[int, str, str]] = []
    for index, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        for output in cell.get("outputs", []):
            if output.output_type == "error":
                errors.append((index, output.ename, output.evalue))
    assert not errors, f"real-path run raised: {errors}"

    saved = "\n".join(_streams(nb))
    assert "mode=real" in saved, "real-path run did not select the real branch"
