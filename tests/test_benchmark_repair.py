"""Regression locks for the benchmark fairness repairs.

Scope
-----
This module owns the checks that pin down the gaps raised in
``docs/PERFORMANCE_AUDIT.md`` and fixed inside ``benchmarks/bench_decode.py``:

* FF-04 cold-cache label is not echoed over a warm timing run;
* FF-05 a zero-scan result on an MS-bearing bundle is blocked/errored;
* FF-07 the ``agilent`` contract reader records its actual delegate backend;
* FF-10 RSS provenance is recorded honestly (sample vs real high-water mark);
* FF-16 AcqData source bytes are recursively counted, including the
  ``MSScan.bin`` scan index;
* FF-02 peak-rate / e2e multipliers are withheld across different peak bases;
* FF-03 blocked OpenARaw entries keep their reason and carry null metrics.

It does not modify the red-team fairness suite; the xfail markers there are
removed by the red team once these locks match their audits.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "benchmarks"
FIXTURES = ROOT / "tests" / "fixtures"

for _p in (str(SRC), str(BENCH)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bench_decode as bd  # noqa: E402


def _has_rainbow() -> bool:
    try:
        import rainbow  # noqa: F401
        return True
    except ImportError:
        return False


def _has_openaraw() -> bool:
    try:
        import openaraw  # noqa: F401
        return True
    except ImportError:
        return False


def _fixture(name: str) -> Optional[Path]:
    path = FIXTURES / name
    return path if path.exists() else None


# --------------------------------------------------------------------------- #
# FF-16 AcqData source byte accounting
# --------------------------------------------------------------------------- #


def test_acqdata_source_bytes_recursive_include_scan_index() -> None:
    """MS payloads and the MSScan.bin index are counted; metadata is excluded."""
    amber = _fixture("amber.D")
    if amber is None:
        pytest.skip("amber fixture absent")
    total, breakdown = bd.collect_source_bytes(amber)
    assert total > 0, "AcqData source_bytes must not be 0"
    joined = "|".join(breakdown.keys())
    assert "MSScan.bin" in joined, "scan index bytes must be counted"
    assert "MSProfile.bin" in joined
    # Metadata XML / XSD are not MS payload bytes.
    assert not any(
        name.lower().endswith((".xml", ".xsd")) for name in breakdown
    )
    assert sum(breakdown.values()) == total


def test_legacy_ms_source_bytes_counted() -> None:
    orange = _fixture("orange.D")
    if orange is None:
        pytest.skip("orange fixture absent")
    total, breakdown = bd.collect_source_bytes(orange)
    assert total > 0
    assert any(name.lower().endswith(".ms") for name in breakdown)


# --------------------------------------------------------------------------- #
# FF-07 Delegate backend is observable on the agilent contract reader
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_agilent_result_records_delegate_backend() -> None:
    amber = _fixture("amber.D")
    if amber is None:
        pytest.skip("amber fixture absent")
    result = bd.run_decode_backend("agilent", amber, "amber.D", runs=1)
    if result.status == "ok":
        assert result.delegate_backend in (
            "openaraw", "rainbow", "chemstation", "auxiliary",
        )
        assert result.to_dict()["delegate_backend"] == result.delegate_backend


@pytest.mark.real
def test_chemstation_reader_is_labeled_chemstation() -> None:
    orange = _fixture("orange.D")
    if orange is None:
        pytest.skip("orange fixture absent")
    result = bd.run_decode_backend("agilent", orange, "orange.D", runs=1)
    assert result.status == "ok"
    assert result.delegate_backend == "chemstation"


# --------------------------------------------------------------------------- #
# FF-10 RSS provenance: sample is not mislabelled as a high-water mark
# --------------------------------------------------------------------------- #


def test_rss_sample_reports_provenance_and_whole_process_note() -> None:
    mb, source, note = bd._rss_sample_mb()
    assert mb > 0
    assert source in ("peak_rss", "current-rss-sample", "ru_maxrss")
    assert note
    assert "whole-process" in note

    synthetic = bd.run_synthetic(runs=1)
    assert synthetic.rss_sample_mb is not None and synthetic.rss_sample_mb > 0
    assert synthetic.rss_source == source
    assert synthetic.rss_note == note
    # The deprecated peak alias is only filled on a real high-water source;
    # an instantaneous whole-process sample must not be published as a peak.
    if source == "peak_rss":
        assert synthetic.peak_rss_mb == synthetic.rss_sample_mb
    else:
        assert synthetic.peak_rss_mb is None


def test_non_peak_source_does_not_populate_peak_alias() -> None:
    """A whole-process instantaneous sample must not ride under the legacy
    ``peak_rss_mb`` alias; only a real high-water source fills that field.
    """
    synthetic = bd.run_synthetic(runs=1)
    entry = synthetic.to_dict()
    if synthetic.rss_source == "peak_rss":
        assert entry["peak_rss_mb"] == entry["rss_sample_mb"]
    else:
        assert entry["peak_rss_mb"] is None
        assert entry["rss_sample_mb"] is not None


# --------------------------------------------------------------------------- #
# FF-04 Cold cache: unavailable without drop_caches, never a fabricated cold run
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_cold_cache_unavailable_is_marked_unsupported_not_timed() -> None:
    invalidated, _note = bd._try_drop_caches()
    if invalidated:
        pytest.skip("page caches can be dropped in this environment")
    orange = _fixture("orange.D")
    if orange is None:
        pytest.skip("orange fixture absent")
    report = bd.build_report(
        fixture=orange, backends=["agilent"], runs=1,
        include_synthetic=False, cache="cold",
    )
    entry = report["real"][0]
    assert entry["cold_cache_invalidated"] is False
    assert entry["cache"] == "unsupported"
    # No timing is recorded under a cold-looking label.
    assert entry["decode_s"] is None
    assert entry["open_s"] is None
    assert entry["e2e_s"] is None
    assert entry["cache_note"]
    json.dumps(report, allow_nan=False)


# --------------------------------------------------------------------------- #
# FF-05 Zero-scan MS bundle is not reported as ok
# --------------------------------------------------------------------------- #


def test_zero_scan_result_is_recorded_as_error(monkeypatch: pytest.MonkeyPatch,
                                                tmp_path: Path) -> None:
    def empty_runner(path: Path) -> tuple[list[bd.BenchSpectrum], float, float, bool]:
        return [], 0.0, 0.0, True

    monkeypatch.setitem(bd._BACKENDS, "fake-zero", empty_runner)
    result = bd.run_decode_backend("fake-zero", tmp_path, "fake.D", runs=1)
    assert result.status in ("blocked", "error")
    assert result.scans is None
    assert result.reason


@pytest.mark.real
def test_rainbow_acqdata_decodes_per_scan_axis() -> None:
    if not _has_rainbow():
        pytest.skip("rainbow-api absent")
    amber = _fixture("amber.D")
    if amber is None:
        pytest.skip("amber fixture absent")
    result = bd.run_decode_backend("rainbow", amber, "amber.D", runs=1)
    assert result.status == "ok"
    assert result.scans > 0
    # Per-scan profile/centroid peak lists are raw pairs, not a binned grid.
    assert result.peak_basis == "raw-pairs"


@pytest.mark.real
def test_rainbow_legacy_grid_keeps_binned_basis() -> None:
    if not _has_rainbow():
        pytest.skip("rainbow-api absent")
    orange = _fixture("orange.D")
    if orange is None:
        pytest.skip("orange fixture absent")
    result = bd.run_decode_backend("rainbow", orange, "orange.D", runs=1)
    assert result.status == "ok"
    assert result.scans > 0
    assert result.peak_basis == "binned-grid-nonzero"


# --------------------------------------------------------------------------- #
# FF-02 Cross-basis comparison withholds multipliers
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_comparison_withholds_cross_basis_multiplier() -> None:
    orange = _fixture("orange.D")
    if orange is None:
        pytest.skip("orange fixture absent")
    report = bd.build_report(
        fixture=orange, backends=["agilent", "rainbow"], runs=1,
        include_synthetic=False,
    )
    pairs = {(c["a"], c["b"]): c for c in report["comparisons"]}
    pair = pairs[("agilent", "rainbow")]
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None
    assert pair["peak_rate_ratio"] is None
    assert "peak basis" in (pair["reason"] or "")


# --------------------------------------------------------------------------- #
# FF-07b Wrapper delegate vs peer backend: same-backend self-comparison
# --------------------------------------------------------------------------- #


def test_comparable_pair_matches_wrapper_delegate_to_rainbow_peer() -> None:
    """agilent(delegate=rainbow) vs backend=rainbow (delegate=None) is the
    same backend; the pair must be withheld with null multipliers.
    """
    wrapper = {
        "status": "ok", "dataset": "amber.D", "backend": "agilent",
        "peak_basis": "raw-pairs", "delegate_backend": "rainbow",
        "e2e_s": 0.265, "peaks_per_s": 1_000_000,
    }
    peer = {
        "status": "ok", "dataset": "amber.D", "backend": "rainbow",
        "peak_basis": "raw-pairs", "delegate_backend": None,
        "e2e_s": 0.116, "peaks_per_s": 2_000_000,
    }
    pair = bd.comparable_pair(wrapper, peer)
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None
    assert pair["peak_rate_ratio"] is None


def test_comparable_pair_matches_chemstation_wrapper_to_peer() -> None:
    """The same rule mirrors the chemstation delegate onto a chemstation peer."""
    wrapper = {
        "status": "ok", "dataset": "orange.D", "backend": "agilent",
        "peak_basis": "raw-pairs", "delegate_backend": "chemstation",
        "e2e_s": 0.12, "peaks_per_s": 1_000_000,
    }
    peer = {
        "status": "ok", "dataset": "orange.D", "backend": "chemstation",
        "peak_basis": "raw-pairs", "delegate_backend": None,
        "e2e_s": 0.10, "peaks_per_s": 1_000_000,
    }
    pair = bd.comparable_pair(wrapper, peer)
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None


@pytest.mark.real
def test_amber_wrapper_over_rainbow_is_not_raced_against_rainbow() -> None:
    amber = _fixture("amber.D")
    if amber is None:
        pytest.skip("amber fixture absent")
    report = bd.build_report(
        fixture=amber, backends=["agilent", "rainbow"], runs=1,
        include_synthetic=False,
    )
    by_backend = {e["backend"]: e for e in report["real"]}
    if by_backend["agilent"]["delegate_backend"] != "rainbow":
        pytest.skip("agilent did not fall back to rainbow on this revision")
    pair = bd.comparable_pair(by_backend["agilent"], by_backend["rainbow"])
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None


# --------------------------------------------------------------------------- #
# FF-03 OpenARaw blocked entries keep the reason and null metrics
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_openaraw_blocked_entry_preserves_reason_and_null_metrics() -> None:
    if not _has_openaraw():
        pytest.skip("openaraw wheel absent")
    orange = _fixture("orange.D")
    if orange is None:
        pytest.skip("orange fixture absent")
    result = bd.run_decode_backend("openaraw", orange, "orange.D", runs=1)
    assert result.status in ("blocked", "error")
    assert result.reason
    assert result.scans is None
    assert result.peaks is None
    assert result.decode_s is None
    assert result.spectra_per_s is None


def test_report_serializes_with_comparison_section() -> None:
    report = bd.build_report(
        fixture=None, backends=[], runs=1, include_synthetic=True,
    )
    assert "comparisons" in report
    assert report["comparisons"] == []
    json.dumps(report, allow_nan=False)
