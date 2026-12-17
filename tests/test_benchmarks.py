"""Tests for the decode/write benchmark harness (owned benchmark worker).

These exercises validate the benchmark plumbing itself: reports run on
synthetic smoke, no file descriptors leak, blocked backends record a reason
instead of crashing, the integrity/equivalence guards reject dropped or
corrupt data, and the CLI help entry points work.

Real-fixture checks are marked ``real``; they use the checked-in
``tests/fixtures/orange.D`` acquisition. No vendor binary is downloaded or
executed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "benchmarks"
FIXTURE_ORANGE = ROOT / "tests" / "fixtures" / "orange.D"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))

import bench_decode as bd  # noqa: E402
import bench_write as bw  # noqa: E402


# --------------------------------------------------------------------------- #
# Synthetic decode smoke
# --------------------------------------------------------------------------- #


def test_synthetic_decode_smoke_runs_and_serializes() -> None:
    report = bd.build_report(
        fixture=None, backends=["agilent"], runs=1, include_synthetic=True
    )
    assert set(report) >= {"synthetic", "real", "blocked", "environment"}
    assert report["real"] == []

    syn = report["synthetic"][0]
    assert syn["status"] == "ok"
    assert syn["scans"] == 120
    assert syn["peaks"] > 0
    assert syn["provisional"] is True
    assert syn["decode_s"] is not None and syn["decode_s"] > 0
    assert syn["peaks_per_s"] is not None and syn["peaks_per_s"] > 0
    # RSS provenance: the sample is recorded under rss_sample_mb; the legacy
    # peak alias is only filled on a real high-water source.
    assert syn["rss_sample_mb"] is not None and syn["rss_sample_mb"] > 0
    assert syn["rss_source"] in ("peak_rss", "current-rss-sample", "ru_maxrss")
    if syn["rss_source"] != "peak_rss":
        assert syn["peak_rss_mb"] is None
    # Report must be JSON-serializable without NaN.
    json.dumps(report, allow_nan=False)


def test_synthetic_generation_is_deterministic() -> None:
    first = bd.generate_synthetic(seed=20261217)
    second = bd.generate_synthetic(seed=20261217)
    assert len(first) == len(second)
    for a, b in zip(first, second):
        np.testing.assert_array_equal(a.mz_array, b.mz_array)
        np.testing.assert_array_equal(a.intensity_array, b.intensity_array)


# --------------------------------------------------------------------------- #
# Write benchmark suspension
# --------------------------------------------------------------------------- #


def test_write_benchmark_is_gated_off_by_default() -> None:
    report = bw.build_write_report(
        fixture=None,
        backends=["agilent-mzml", "msconvert"],
        runs=1,
        include_synthetic=True,
        allow_experimental=False,
        compression="zlib",
        precision=64,
    )
    assert report["writer_status"] == "suspended"
    assert report["suspend_reason"]

    ag = next(e for e in report["synthetic"] if e["backend"] == "agilent-mzml")
    assert ag["status"] == "blocked"
    assert ag["reason"]
    assert ag["output_bytes"] is None
    assert ag["write_s"] is None
    assert ag["readback"] is None

    ms = next(e for e in report["synthetic"] if e["backend"] == "msconvert")
    assert ms["status"] == "blocked"
    assert "PATH" in ms["reason"] or "msconvert" in ms["reason"]

    # No temporary output directory survives a suspended run.
    assert "work_dir" not in report
    json.dumps(report, allow_nan=False)


def test_experimental_writer_flag_marks_provisional() -> None:
    # The flag exists for developer runs; even with it set, a blocked writer
    # stays blocked and its result is flagged provisional.
    report = bw.build_write_report(
        fixture=None,
        backends=["agilent-mzml"],
        runs=1,
        include_synthetic=True,
        allow_experimental=True,
        compression="zlib",
        precision=64,
    )
    ag = report["synthetic"][0]
    assert ag["provisional"] is True


# --------------------------------------------------------------------------- #
# File-descriptor hygiene
# --------------------------------------------------------------------------- #


def test_no_fd_leak_after_benchmark_run() -> None:
    before = bd._open_fd_count()
    bd.build_report(fixture=None, backends=[], runs=1, include_synthetic=True)
    bw.build_write_report(
        fixture=None, backends=[], runs=1, include_synthetic=True,
        allow_experimental=False, compression="zlib", precision=64,
    )
    after = bd._open_fd_count()
    if before >= 0 and after >= 0:
        # Allow a tiny tolerance for interpreter/thread bookkeeping; the bench
        # itself opens no persistent file handles.
        assert after - before <= 5, f"FD count grew: {before} -> {after}"


# --------------------------------------------------------------------------- #
# Integrity and equivalence guards
# --------------------------------------------------------------------------- #


def test_validate_arrays_rejects_length_mismatch() -> None:
    with pytest.raises(bd.BenchmarkIntegrityError):
        bd.validate_arrays(np.array([1.0, 2.0]), np.array([1.0]), "scan 0")


def test_validate_arrays_rejects_nonfinite_and_negative_mz() -> None:
    with pytest.raises(bd.BenchmarkIntegrityError):
        bd.validate_arrays(np.array([1.0, np.nan]), np.array([1.0, 2.0]), "scan 1")
    with pytest.raises(bd.BenchmarkIntegrityError):
        bd.validate_arrays(np.array([-1.0]), np.array([1.0]), "scan 2")


def test_compare_spectra_match_on_identical() -> None:
    spectra = bd.generate_synthetic(seed=7)
    result = bd.compare_spectra(spectra, spectra)
    assert result["status"] == "match"


def test_compare_spectra_detects_scan_drop() -> None:
    ref = bd.generate_synthetic(seed=7)
    cand = ref[:-1]
    result = bd.compare_spectra(ref, cand)
    assert result["status"] == "mismatch"


def test_compare_spectra_detects_peak_count_change() -> None:
    ref = bd.generate_synthetic(seed=7)
    cand = [
        bd.BenchSpectrum(
            scan_id=s.scan_id, index=s.index, retention_time=s.retention_time,
            mz_array=s.mz_array[:-1], intensity_array=s.intensity_array[:-1],
        )
        for s in ref
    ]
    result = bd.compare_spectra(ref, cand)
    assert result["status"] == "mismatch"


# --------------------------------------------------------------------------- #
# Real fixture (checked-in orange.D)
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_orange_fixture_decode_across_backends() -> None:
    if not FIXTURE_ORANGE.exists():
        pytest.skip(f"fixture missing: {FIXTURE_ORANGE}")

    report = bd.build_report(
        fixture=FIXTURE_ORANGE,
        backends=["agilent", "rainbow", "openaraw"],
        runs=1,
        include_synthetic=False,
    )
    by_backend = {e["backend"]: e for e in report["real"]}

    ag = by_backend["agilent"]
    assert ag["status"] == "ok"
    assert ag["scans"] == 469
    assert ag["peaks"] > 0
    assert ag["source_bytes"] > 0
    assert ag["stage_separable"] is True

    rb = by_backend["rainbow"]
    assert rb["status"] == "ok"
    assert rb["scans"] == 469
    # rainbow materialises its dense grid during read(); stages are not
    # separable, and its peak basis is the binned grid, not raw pairs.
    assert rb["stage_separable"] is False
    assert rb["peak_basis"] == "binned-grid-nonzero"

    ow = by_backend["openaraw"]
    assert ow["status"] == "blocked"
    assert ow["reason"]

    blocked = {b["backend"]: b["reason"] for b in report["blocked"]}
    assert "openaraw" in blocked


@pytest.mark.real
def test_orange_reader_reports_no_scan_drop() -> None:
    """Metadata scan count must equal iterated spectrum count."""
    if not FIXTURE_ORANGE.exists():
        pytest.skip(f"fixture missing: {FIXTURE_ORANGE}")
    bd.ensure_src_on_path()
    from agilent_raw import open_raw  # type: ignore[import-not-found]

    with open_raw(str(FIXTURE_ORANGE)) as reader:
        declared = reader.metadata.scan_count
        observed = sum(1 for _ in reader.iter_spectra())
    assert declared == observed


# --------------------------------------------------------------------------- #
# CLI entry points
# --------------------------------------------------------------------------- #


def _run_help(script: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), "--help"],
        capture_output=True, text=True, check=False,
    )


def test_decode_cli_help_exits_zero() -> None:
    proc = _run_help(BENCH / "bench_decode.py")
    assert proc.returncode == 0, proc.stderr
    assert "fixture" in proc.stdout


def test_write_cli_help_exits_zero() -> None:
    proc = _run_help(BENCH / "bench_write.py")
    assert proc.returncode == 0, proc.stderr
    assert "writer" in proc.stdout.lower() or "mzML" in proc.stdout


# --------------------------------------------------------------------------- #
# Read-back validator wiring
# --------------------------------------------------------------------------- #


def test_readback_validator_is_callable() -> None:
    # The independent parser is pyteomics; the validator must be ready to run
    # once the writer is unblocked. This test does not parse a file.
    assert callable(bw.readback_mzml)
    from pyteomics import mzml  # type: ignore[import-not-found]
    assert callable(mzml.read)
