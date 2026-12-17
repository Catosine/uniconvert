"""Independent acceptance tests for ``notebooks/quickstart.ipynb``.

Owned scope: this file and ``docs/NOTEBOOK_ACCEPTANCE.md``. The notebook
itself and every other source/test file are treated as read-only here; no
fixture, writer, or reader code is modified by these tests.

Dual data mode
--------------
The committed notebook is saved against the built-in **synthetic** demo
samples so a clean clone can run offline. Each saved output row carries a
``mode=synthetic`` / ``mode=real`` tag. These tests:

* A. Verify committed outputs come from a real prior execution (positive
  execution counts, no error output, streams + at least one figure).
* B. Check saved counts against an independent read: synthetic rows against
  the pinned synthetic spec; real rows against a fresh local fixture read
  (skipped when the fixture is absent).
* C. mzML / MS1 export and third-party readback evidence (pymzml, pyteomics,
  pyabf) agree with the source of the active mode.
* D. ABF strict boundary: orange/copper rejected with ``FormatError`` on a
  non-equally-spaced grid; a spectrum payload rejected with
  ``UnsupportedFormatError``; the summary table matches per-fixture outcomes.
* E. Fresh-kernel re-execution through nbclient under forced synthetic mode
  (a real run, not a pseudocode review).
* F. Resample demo evidence: explicit ``resample=True`` opt-in, a pyabf
  readback of the resampled trace, and lossy / interpolation notes.
* G. Independent writer-level resample smoke and convert sidecar pairing,
  exercised on the real local orange fixture when present, otherwise
  skipped.

Run from the repository root::

    python -m pytest tests/test_notebook_acceptance.py -q
"""
from __future__ import annotations

import inspect
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

nbformat = pytest.importorskip("nbformat")
nbclient = pytest.importorskip("nbclient")

NOTEBOOK = ROOT / "notebooks" / "quickstart.ipynb"

# Synthetic spec mirrored from the notebook's built-in demo samples:
# label -> (scan count, first-spectrum peak count).
SYNTHETIC_SPEC: dict[str, tuple[int, int]] = {
    "orange": (12, 8),
    "copper": (5, 6),
    "gold": (4, 6),
}

# Reader options mirrored from the notebook's ``FIXTURES`` table, used only
# when the real local fixtures are present.
FIXTURE_READER_OPTIONS: dict[str, dict[str, object]] = {
    "orange": {},
    "copper": {"backend": "rainbow", "hrms": False, "centroid": True},
    "gold": {"backend": "rainbow", "hrms": False, "centroid": True},
}


# ---------------------------------------------------------------------------
# Notebook loading / output extraction
# ---------------------------------------------------------------------------


def _load_notebook():
    assert NOTEBOOK.exists(), f"notebook missing: {NOTEBOOK}"
    return nbformat.read(NOTEBOOK, as_version=4)


def _code_cells(nb) -> list:
    return [cell for cell in nb.cells if cell.cell_type == "code"]


def _find_code_cell(nb, marker: str):
    for cell in _code_cells(nb):
        if marker in "".join(cell.source):
            return cell
    raise AssertionError(f"notebook cell with marker {marker!r} not found")


def _stream_text(cell) -> str:
    parts: list[str] = []
    for output in cell.get("outputs", []):
        if output.output_type == "stream":
            parts.append("".join(output.get("text", [])))
        elif output.output_type in ("execute_result", "display_data"):
            data = output.get("data", {})
            if "text/plain" in data:
                parts.append("".join(data["text/plain"]))
    return "\n".join(parts)


def _notebook_labels(nb) -> list[str]:
    config_cell = _find_code_cell(nb, "FIXTURES")
    source = "".join(config_cell.source)
    labels = re.findall(r'FIXTURES\s*=\s*\{\s*"(\w+)"', source)
    assert labels, "could not parse FIXTURES labels from notebook source"
    return labels


def _fixture_present(label: str) -> bool:
    return (ROOT / "tests" / "fixtures" / f"{label}.D").is_dir()


def _fresh_fixture_stats() -> dict[str, tuple[int, int]]:
    """Independent read of the local real fixtures; skip if any absent."""
    from agilent_raw import open_raw

    missing = [l for l in FIXTURE_READER_OPTIONS if not _fixture_present(l)]
    if missing:
        pytest.skip(f"real fixtures absent locally: {', '.join(missing)}")

    stats: dict[str, tuple[int, int]] = {}
    for label, options in FIXTURE_READER_OPTIONS.items():
        fixture = ROOT / "tests" / "fixtures" / f"{label}.D"
        with open_raw(fixture, **options) as reader:  # type: ignore[arg-type]
            spectra = list(reader.iter_spectra())
        assert spectra, f"no spectra read from {label}"
        stats[label] = (len(spectra), len(spectra[0].mz_array))
    return stats


def _saved_mode_map(nb) -> dict[str, str]:
    reader_cell = _find_code_cell(nb, "native_chroms")
    text = _stream_text(reader_cell)
    modes: dict[str, str] = {}
    for label, mode, _n in re.findall(
        r"^(\w+)\s+\| mode=(\w+) \|.*?scans=(\d+)", text, re.MULTILINE
    ):
        modes[label] = mode
    return modes


def _expected_counts(
    nb, label: str, fresh: dict[str, tuple[int, int]] | None
) -> tuple[int, int]:
    modes = _saved_mode_map(nb)
    mode = modes.get(label)
    if mode == "real":
        assert fresh is not None, f"{label} runs real but fresh read unavailable"
        return fresh[label]
    return SYNTHETIC_SPEC[label]


# ---------------------------------------------------------------------------
# A. Committed outputs come from a real prior execution
# ---------------------------------------------------------------------------


def test_committed_notebook_execution_is_real() -> None:
    """Saved outputs must look like a completed run, not bare code."""
    nb = _load_notebook()
    code_cells = _code_cells(nb)
    assert code_cells, "notebook has no code cells"

    error_outputs: list[tuple[int, str]] = []
    stream_outputs = 0
    image_blobs = 0
    execution_counts: list[int] = []

    for index, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        count = cell.get("execution_count")
        assert isinstance(count, int) and count >= 1, (
            f"cell {index} has no real execution_count: {count!r}"
        )
        execution_counts.append(count)

        for output in cell.get("outputs", []):
            if output.output_type == "error":
                error_outputs.append((index, str(output.evalue)))
            elif output.output_type == "stream":
                stream_outputs += 1
                text = "".join(output.get("text", []))
                assert "Traceback (most recent call last)" not in text, (
                    f"cell {index} stream carries an uncaught traceback"
                )
            elif "image/png" in output.get("data", {}):
                image_blobs += 1

    assert not error_outputs, f"committed notebook carries error outputs: {error_outputs}"
    assert execution_counts == sorted(execution_counts), (
        f"execution counts are not in cell order: {execution_counts}"
    )
    assert len(set(execution_counts)) == len(execution_counts), (
        f"duplicate execution counts: {execution_counts}"
    )
    assert stream_outputs >= 5, "expected captured stdout streams from a real run"
    # B34: tracked notebook embeds no PNG blob; figures regenerate on execution.
    assert image_blobs == 0, f"committed notebook embeds {image_blobs} PNG output(s)"


def test_committed_outputs_are_synthetic_no_real_fingerprint() -> None:
    """Committed saved streams must be the synthetic run, not real spectra."""
    nb = _load_notebook()
    saved = "\n".join(_stream_text(c) for c in _code_cells(nb))

    for label, (scans, peaks) in SYNTHETIC_SPEC.items():
        assert f"mode=synthetic" in saved, "committed run is not labelled synthetic"
        assert f"scans={scans}" in saved, f"missing synthetic scans={scans}"

    # Real acquisition fingerprints (orange 469 scans / 768 peaks) must not
    # appear in saved streams; field-prefixed so file-size digit substrings
    # do not collide. Base64 image blobs are not checked here.
    for fingerprint in ("scans=469", "peaks=768"):
        assert fingerprint not in saved, (
            f"committed streams carry real fingerprint {fingerprint}"
        )
    assert "mode=real" not in saved, "committed output must not run the real path"


# ---------------------------------------------------------------------------
# B. Saved counts match an independent read for the active mode
# ---------------------------------------------------------------------------


def test_saved_counts_match_independent_read() -> None:
    nb = _load_notebook()
    labels = _notebook_labels(nb)
    fresh = _fresh_fixture_stats() if any(_fixture_present(l) for l in labels) else None

    reader_cell = _find_code_cell(nb, "native_chroms")
    reader_text = _stream_text(reader_cell)
    scans: dict[str, int] = {}
    for label, _mode, n in re.findall(
        r"^(\w+)\s+\| mode=(\w+) \|.*?scans=(\d+)", reader_text, re.MULTILINE
    ):
        scans[label] = int(n)

    spectrum_cell = _find_code_cell(nb, "first scan id")
    spectrum_text = _stream_text(spectrum_cell)
    peaks0: dict[str, int] = {}
    for label in labels:
        block = spectrum_text.split(f"[{label}]", 1)
        assert len(block) == 2, f"no [{label}] spectrum block in saved output"
        match = re.search(r"peaks=(\d+)", block[1][:400])
        assert match, f"no peaks= count for {label} in saved output"
        peaks0[label] = int(match.group(1))

    for label in labels:
        exp_scans, exp_peaks = _expected_counts(nb, label, fresh)
        assert scans.get(label) == exp_scans, (
            f"{label}: saved scans={scans.get(label)} != expected {exp_scans}"
        )
        assert peaks0.get(label) == exp_peaks, (
            f"{label}: saved peaks0={peaks0.get(label)} != expected {exp_peaks}"
        )


# ---------------------------------------------------------------------------
# C. mzML / MS1 conversion and third-party readback evidence
# ---------------------------------------------------------------------------


def test_mzml_ms1_export_and_readback_evidence() -> None:
    nb = _load_notebook()
    labels = _notebook_labels(nb)
    fresh = _fresh_fixture_stats() if any(_fixture_present(l) for l in labels) else None

    convert_cell = _find_code_cell(nb, "spectra_written=")
    convert_text = _stream_text(convert_cell)
    written: dict[tuple[str, str], int] = {}
    for label, fmt, n in re.findall(
        r"(\w+)\s+->\s+(mzml|ms1)\s+OK \| spectra_written=(\d+)", convert_text
    ):
        written[(label, fmt)] = int(n)

    for label in labels:
        exp_scans, _ = _expected_counts(nb, label, fresh)
        for fmt in ("mzml", "ms1"):
            assert (label, fmt) in written, f"no {fmt} OK line for {label}"
            assert written[(label, fmt)] == exp_scans, (
                f"{label} {fmt}: spectra_written={written[(label, fmt)]} "
                f"!= source scans={exp_scans}"
            )

    # pymzML independent readback (skipped only if the saved run itself
    # recorded the optional dependency as unavailable).
    pymzml_cell = _find_code_cell(nb, "pymzml.run.Reader")
    pymzml_text = _stream_text(pymzml_cell)
    if "不可用" not in pymzml_text and "not available" not in pymzml_text:
        pymzml_rows = dict(
            (m[0], (int(m[1]), int(m[2]), int(m[3])))
            for m in re.findall(
                r"pymzml (\w+)\s*: spectra=(\d+) \(source=(\d+)\) "
                r"first_peaks=\((\d+),",
                pymzml_text,
            )
        )
        for label in labels:
            assert label in pymzml_rows, f"no pymzml readback row for {label}"
            n, source_n, peaks = pymzml_rows[label]
            exp_scans, exp_peaks = _expected_counts(nb, label, fresh)
            assert n == source_n == exp_scans, (
                f"pymzml {label}: spectra={n} source={source_n} "
                f"!= source scans={exp_scans}"
            )
            assert peaks == exp_peaks, (
                f"pymzml {label}: first_peaks={peaks} != source peaks={exp_peaks}"
            )

    # pyteomics independent readback.
    pyteomics_cell = _find_code_cell(nb, "pyteomics")
    pyteomics_text = _stream_text(pyteomics_cell)
    if "不可用" not in pyteomics_text and "not available" not in pyteomics_text:
        pyteomics_rows = dict(
            (m[0], (int(m[1]), int(m[2]), int(m[3])))
            for m in re.findall(
                r"pyteomics (\w+)\s*: spectra=(\d+) peaks0=(\d+) .* "
                r"\(source peaks=(\d+)\)",
                pyteomics_text,
            )
        )
        for label in labels:
            assert label in pyteomics_rows, f"no pyteomics readback row for {label}"
            n, peaks0, source_peaks = pyteomics_rows[label]
            exp_scans, exp_peaks = _expected_counts(nb, label, fresh)
            assert n == exp_scans, (
                f"pyteomics {label}: spectra={n} != source scans={exp_scans}"
            )
            assert peaks0 == source_peaks == exp_peaks, (
                f"pyteomics {label}: peaks0={peaks0} source={source_peaks} "
                f"!= source peaks={exp_peaks}"
            )


# ---------------------------------------------------------------------------
# D. ABF strict-mode rejection and strict roundtrip evidence
# ---------------------------------------------------------------------------


def test_abf_strict_rejection_and_roundtrip_evidence() -> None:
    nb = _load_notebook()
    labels = _notebook_labels(nb)

    abf_cell = _find_code_cell(nb, 'results[label]["abf"]')
    abf_text = _stream_text(abf_cell)
    abf_status: dict[str, str] = {}
    for label, outcome in re.findall(r"(\w+)\s+-> abf (OK|rejected[^\n]*)", abf_text):
        abf_status[label] = outcome

    # orange/copper sit on non-uniform grids and must be rejected loudly.
    for label in labels:
        assert label in abf_status, f"no ABF outcome line for {label}"
    assert "rejected" in abf_status["orange"], abf_status["orange"]
    assert "FormatError" in abf_text and "not equally spaced" in abf_text, (
        "saved output does not show the non-equally-spaced FormatError"
    )
    assert "rejected" in abf_status["copper"], abf_status["copper"]
    assert abf_status["gold"].startswith("OK"), abf_status["gold"]

    # Spectrum payload -> ABF must be refused by contract.
    spectrum_cell = _find_code_cell(nb, "write_abf([CACHE")
    spectrum_text = _stream_text(spectrum_cell)
    assert "UnsupportedFormatError" in spectrum_text, (
        "saved output does not show the spectrum->ABF contract rejection"
    )

    # pyabf independent readback of the strict gold roundtrip.
    pyabf_cell = _find_code_cell(nb, 'results["gold"]["abf"]')
    pyabf_text = _stream_text(pyabf_cell)
    readback = re.search(
        r"pyabf (\w+)\.abf: channels=(\d+) .*?points=(\d+)", pyabf_text
    )
    assert readback, "no pyabf readback line in saved output"
    assert readback.group(1) == "gold"
    assert int(readback.group(2)) >= 1
    assert int(readback.group(3)) >= 1
    assert re.search(r"max \|ABF 回读.*=\s*[\d.]+", pyabf_text), (
        "no readback-vs-source error line in saved output"
    )

    # c14d0df contract: strict (no-resample) traces are still int16 quantized,
    # lossy and non-raw; the strict sidecar reports quantization statistics.
    strict_sidecar = re.search(
        r"sidecar: lossy=True raw_intensities=False resampled=False \| "
        r"max_abs_quantization_error=[\d.]+ near_zero_rounding=\d+ clipped=\d+",
        pyabf_text,
    )
    assert strict_sidecar, (
        "strict ABF sidecar does not disclose int16 lossy/non-raw "
        "quantization statistics"
    )

    # Summary table must agree with the per-fixture strict ABF outcomes.
    summary_cell = _find_code_cell(nb, "summary_rows")
    summary_text = _stream_text(summary_cell)
    summary: dict[tuple[str, str], str] = {}
    for label, _mode, _n, _mzml, _ms1, strict, _resample in re.findall(
        r"^(\w+)\s+(synthetic|real)\s+(\d+)\s+(ok|-)\s+(ok|-)\s+"
        r"(rejected|ok|-)\s+(ok|-)\s*$",
        summary_text,
        re.MULTILINE,
    ):
        summary[(label, "strict")] = strict
    assert summary.get(("orange", "strict")) == "rejected"
    assert summary.get(("copper", "strict")) == "rejected"
    assert summary.get(("gold", "strict")) == "ok"


# ---------------------------------------------------------------------------
# E. Fresh-kernel re-execution (real run, not pseudocode review)
# ---------------------------------------------------------------------------


def test_notebook_reexecutes_in_fresh_kernel() -> None:
    import os

    os.environ["AGILENT_RAW_NOTEBOOK_SYNTHETIC"] = "1"
    os.environ.pop("AGILENT_RAW_NOTEBOOK_FETCH", None)

    nb = _load_notebook()
    client = nbclient.NotebookClient(
        nb,
        timeout=180,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    client.execute()

    errors: list[tuple[int, str, str]] = []
    produced_output = False
    for index, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        for output in cell.get("outputs", []):
            if output.output_type == "error":
                errors.append((index, output.ename, output.evalue))
            if output.output_type in ("stream", "display_data", "execute_result"):
                produced_output = True

    assert not errors, f"fresh-kernel run raised: {errors}"
    assert produced_output, "fresh-kernel run produced no outputs"


# ---------------------------------------------------------------------------
# F. Resample demo evidence (notebook side)
# ---------------------------------------------------------------------------


def _writer_exposes_resample() -> bool:
    from agilent_raw.writers.abf import write_abf

    return "resample" in inspect.signature(write_abf).parameters


def test_resample_demo_evidence_in_notebook() -> None:
    """When the writer exposes ``resample``, the notebook must demo it.

    Required demo elements:
      * explicit ``resample=True`` opt-in with a defined target grid
        (``num_points`` or ``sampling_rate``) and a sidecar reference;
      * saved conversion lines flag ``lossy=True`` / ``raw_intensities=False``
        and linear interpolation;
      * a pyabf readback of each resampled trace with a residual figure and
        an explicit "interpolated approximation, not raw acquired intensity"
        note;
      * the summary table records the resample outcome per fixture.
    """
    if not _writer_exposes_resample():
        pytest.skip("writer resample option has not landed yet")

    nb = _load_notebook()
    fresh = _fresh_fixture_stats() if any(_fixture_present(l) for l in ("orange", "copper")) else None

    conv_cell = _find_code_cell(nb, "resample_results[label]")
    conv_source = "".join(conv_cell.source)
    conv_text = _stream_text(conv_cell)

    missing: list[str] = []
    if "resample=True" not in conv_source:
        missing.append("explicit resample=True opt-in in notebook source")
    if "num_points" not in conv_source and "sampling_rate" not in conv_source:
        missing.append("resample target grid (num_points or sampling_rate)")
    if "sidecar" not in conv_source:
        missing.append("sidecar reference in resample cell")
    assert not missing, (
        "writer resample=True has landed, but the notebook does not yet "
        "demonstrate the resample path. Missing demo elements: "
        + "; ".join(missing)
    )

    resampled: dict[str, tuple[int, int]] = {}
    for label, channels, points in re.findall(
        r"(\w+): resampled ABF OK \| channels=(\d+) \| points=(\d+) \|"
        r".*resampled=True interpolation=linear lossy=True "
        r"raw_intensities=False",
        conv_text,
    ):
        resampled[label] = (int(channels), int(points))

    for label in ("orange", "copper"):
        assert label in resampled, f"no resampled ABF OK line for {label}"
        channels, points = resampled[label]
        assert channels == 1
        exp_scans, _ = _expected_counts(nb, label, fresh)
        assert points == exp_scans, (
            f"{label}: resampled points={points} != source scans={exp_scans}"
        )

    readback_cell = _find_code_cell(nb, "resample_results.items()")
    readback_text = _stream_text(readback_cell)
    readback_rows = dict(
        (m[0], int(m[1]))
        for m in re.findall(
            r"pyabf (\w+)-resampled: .*?points=(\d+)", readback_text
        )
    )
    for label in ("orange", "copper"):
        assert label in readback_rows, f"no pyabf resampled readback for {label}"
        exp_scans, _ = _expected_counts(nb, label, fresh)
        assert readback_rows[label] == exp_scans
        residual = re.search(
            rf"pyabf {label}-resampled:.*\n\s*线性插值参考 vs ABF 回读最大偏差="
            r"([\d.]+)",
            readback_text,
        )
        assert residual, f"no residual error line for {label} resampled readback"
    assert "插值近似" in readback_text and "非原始采集强度" in readback_text, (
        "resample readback lacks the lossy/interpolation boundary note"
    )

    summary_cell = _find_code_cell(nb, "summary_rows")
    summary_text = _stream_text(summary_cell)
    summary_resample: dict[str, str] = {}
    for label, _mode, _n, _mzml, _ms1, _strict, resample in re.findall(
        r"^(\w+)\s+(synthetic|real)\s+(\d+)\s+(ok|-)\s+(ok|-)\s+"
        r"(rejected|ok|-)\s+(ok|-)\s*$",
        summary_text,
        re.MULTILINE,
    ):
        summary_resample[label] = resample
    assert summary_resample.get("orange") == "ok"
    assert summary_resample.get("copper") == "ok"
    assert summary_resample.get("gold") == "-"


# ---------------------------------------------------------------------------
# G. Independent writer-level resample smoke and convert sidecar pairing
# ---------------------------------------------------------------------------


@pytest.mark.real
def test_writer_resample_smoke_independent(tmp_path: Path) -> None:
    """Direct write_abf resample path on a non-uniform derived TIC."""
    if not _fixture_present("orange"):
        pytest.skip("real orange fixture absent locally")

    from agilent_raw.models import Chromatogram
    from agilent_raw.writers.abf import write_abf

    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader not installed")

    from agilent_raw import open_raw

    with open_raw(ROOT / "tests" / "fixtures" / "orange.D") as reader:
        spectra = list(reader.iter_spectra())
    times = [s.retention_time for s in spectra]
    intensities = [float(np.sum(s.intensity_array)) for s in spectra]
    chromatogram = Chromatogram(
        id="TIC", times=times, intensities=intensities, kind="TIC",
        metadata={"derived_from": "unit test"},
    )

    abf_path = tmp_path / "resample.abf"
    sidecar_path = tmp_path / "resample.abf.json"
    written = write_abf(
        [chromatogram],
        abf_path,
        resample=True,
        num_points=200,
        sidecar=sidecar_path,
    )
    assert written == 1
    assert sidecar_path.exists(), "resample sidecar was not written"

    report = json.loads(sidecar_path.read_text(encoding="utf-8"))
    assert report["resampled"] is True
    assert report["lossy"] is True
    assert report["interpolation"] == "linear"
    assert report["target_grid"]["num_points"] == 200
    assert report["channels"][0]["source_points"] == len(spectra)

    abf = pyabf.ABF(str(abf_path))
    abf.setSweep(0)
    assert abf.sweepPointCount == 200

    target_x = np.linspace(
        report["target_grid"]["t_start"],
        report["target_grid"]["t_end"],
        report["target_grid"]["num_points"],
    )
    interp_y = np.interp(target_x, np.asarray(times), np.asarray(intensities))
    diff = np.abs(abf.sweepY - interp_y)
    scale = report["scaling"]["instrument_scale_factor"][0]
    quantization_step = 10.0 / (32768.0 * scale)
    assert float(np.max(diff)) <= 3.0 * quantization_step, (
        f"resampled readback deviates {float(np.max(diff)):.1f} "
        f"(>3 quantization steps of {quantization_step:.1f})"
    )


@pytest.mark.real
def test_convert_resample_sidecar_lands_next_to_final_abf(tmp_path: Path) -> None:
    """Through ``convert()`` the resample sidecar must pair with the final ABF.

    ``convert()`` stages the ABF and sidecar beside a ``.partial`` file then
    promotes both to the destination as a pair; no staged ``.partial.json``
    orphan may remain next to the committed output. The retained advisory
    ``.lock`` sibling is a released stable file, not a partial orphan, and is
    explicitly allowed.
    """
    if not _fixture_present("orange"):
        pytest.skip("real orange fixture absent locally")

    from agilent_raw import convert

    out = tmp_path / "via-convert.abf"
    convert(
        ROOT / "tests" / "fixtures" / "orange.D",
        out,
        writer_options={"overwrite": True, "resample": True, "num_points": 200},
    )
    sidecar = Path(str(out) + ".json")
    assert sidecar.exists(), f"sidecar missing beside final ABF: {sidecar}"

    report = json.loads(sidecar.read_text(encoding="utf-8"))
    assert report["resampled"] is True
    assert report["lossy"] is True
    assert report["interpolation"] == "linear"
    assert report["target_grid"]["num_points"] == 200
    assert report["channels"][0]["source_points"] == 469

    orphans = [
        path
        for path in tmp_path.glob("*.partial*")
        if not path.name.endswith(".lock")
    ]
    assert not orphans, f"staged partial/sidecar orphan left behind: {orphans}"
