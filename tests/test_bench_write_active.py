"""Active evidence tests for the mzML write benchmark.

These lock the invariants that :mod:`benchmarks.bench_write.py` must hold on
the checked-in ``artifacts/verification/bench_write_latest.json`` report:

* every successful write entry passed the independent pyteomics read-back
  with zero scan/peak loss;
* real-fixture counts match the known orange/amber corpus;
* blocked backends (msconvert, absent on PATH) carry a reason and null
  metrics — no numbers are imputed;
* write ``e2e`` is the write pipeline only; source decode is recorded
  separately and never folded into a write timing;
* the master gate stays suspended by default; experimental opt-in entries
  stay provisional;
* cold cache was not invalidated, so no cold-cache figure is published.

The report under test is the artifact produced by the benchmark worker.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "benchmarks"
LATEST = ROOT / "artifacts" / "verification" / "bench_write_latest.json"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))

import bench_write as bw  # noqa: E402


def _load_report() -> dict[str, Any]:
    if not LATEST.exists():
        pytest.skip(f"benchmark artifact missing: {LATEST}")
    return json.loads(LATEST.read_text(encoding="utf-8"))


def _real_entry(report: dict[str, Any], dataset: str) -> dict[str, Any]:
    for entry in report["real"]:
        if entry["dataset"] == dataset and entry["backend"] == "agilent-mzml":
            return entry
    raise AssertionError(f"no agilent-mzml entry for {dataset}")


# --------------------------------------------------------------------------- #
# Report shape
# --------------------------------------------------------------------------- #


def test_report_serializable_and_schema_present() -> None:
    report = _load_report()
    # The checked-in report predates the UniConvert rename; fresh reports use
    # the new schema. Preserve the historical artifact instead of rewriting it.
    assert report["schema"] in {
        "agilent-raw-bench-write/1", "uniconvert-bench-write/1",
    }
    assert report["environment"]
    assert {"python", "platform", "numpy"} <= set(report["environment"])
    # Round-trip serialization with no NaN/Infinity.
    json.dumps(report, allow_nan=False)


def test_write_gate_stays_suspended_by_default() -> None:
    # The default (non-experimental) call must keep the writer blocked and
    # publish no throughput; the latest artifact itself was taken via the
    # explicit opt-in and is flagged provisional.
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml", "msconvert"], runs=1,
        include_synthetic=True, allow_experimental=False,
        compression="zlib", precision=64,
    )
    assert report["schema"] == "uniconvert-bench-write/1"
    assert report["writer_status"] == "suspended"
    ag = next(e for e in report["synthetic"]
              if e["backend"] == "agilent-mzml")
    assert ag["status"] == "blocked"
    assert ag["write_s"] is None
    assert ag["output_bytes"] is None
    assert ag["spectra_per_s"] is None
    assert ag["readback"] is None
    assert ag["provisional"] is True


# --------------------------------------------------------------------------- #
# Per-entry integrity
# --------------------------------------------------------------------------- #


def _check_ok_entry(entry: dict[str, Any], dataset: str) -> None:
    assert entry["status"] == "ok", entry.get("reason")
    assert entry["scans"] and entry["scans"] > 0
    assert entry["peaks"] and entry["peaks"] > 0
    assert entry["output_bytes"] and entry["output_bytes"] > 0

    rb = entry["readback"]
    assert rb["parser"] == "pyteomics.mzml"
    assert rb["status"] == "match"
    assert rb["input_scans"] == rb["readback_scans"] == entry["scans"]
    assert rb["input_peaks"] == rb["readback_peaks"] == entry["peaks"]

    # Stage timings: open/encode/write/close/e2e all recorded and positive.
    for field in ("open_s", "encode_s", "write_s", "close_s", "e2e_s"):
        assert entry[field] is not None and entry[field] > 0, field
    # e2e decomposes into open + write + close (encode is an isolated
    # decomposition pass, not an e2e component).
    expected_e2e = entry["open_s"] + entry["write_s"] + entry["close_s"]
    assert entry["e2e_s"] == pytest.approx(expected_e2e, rel=1e-6)

    # Throughput and RSS are present and positive. RSS: the sample is
    # recorded with its source; the legacy peak alias is only filled on a
    # real high-water source, otherwise it must stay null.
    assert entry["spectra_per_s"] and entry["spectra_per_s"] > 0
    assert entry["peaks_per_s"] and entry["peaks_per_s"] > 0
    assert entry["output_mb_per_s"] and entry["output_mb_per_s"] > 0
    rss_source = entry.get("rss_source")
    if rss_source is not None:
        assert entry["rss_sample_mb"] and entry["rss_sample_mb"] > 0
        if rss_source != "peak_rss":
            assert entry["peak_rss_mb"] is None
    else:
        # Older archived schema: alias present, but no source label (see
        # PERFORMANCE_REDTEAM_HOURLY O4); do not treat it as a high-water mark.
        assert entry["peak_rss_mb"] and entry["peak_rss_mb"] > 0

    # Write e2e never carries a decode-stage field; source decode is separate.
    assert "decode_s" not in entry
    assert entry["cache"] == "warm"
    assert entry["cold_cache_invalidated"] is False
    # Experimental opt-in evidence stays provisional.
    assert entry["provisional"] is True
    assert entry["options"]["compression"] == "zlib"
    assert entry["options"]["precision"] == 64


def test_synthetic_smoke_passes_readback() -> None:
    report = _load_report()
    syn = next(e for e in report["synthetic"]
               if e["backend"] == "agilent-mzml")
    assert syn["scans"] == 120
    assert syn["peaks"] == 12598
    _check_ok_entry(syn, "synthetic")


@pytest.mark.real
def test_orange_real_write_passes_readback() -> None:
    report = _load_report()
    orange = _real_entry(report, "orange.D")
    assert orange["scans"] == 469
    assert orange["peaks"] == 282512
    _check_ok_entry(orange, "orange.D")
    # Source decode is reported separately, outside the write e2e.
    assert orange["fixture_decode_s"] is not None
    assert orange["fixture_decode_s"] > 0


@pytest.mark.real
def test_amber_real_write_passes_readback() -> None:
    report = _load_report()
    amber = _real_entry(report, "amber.D")
    assert amber["scans"] == 500
    assert amber["peaks"] == 103000
    _check_ok_entry(amber, "amber.D")
    assert amber["fixture_decode_s"] is not None
    assert amber["fixture_decode_s"] > 0


# --------------------------------------------------------------------------- #
# Blocked backends
# --------------------------------------------------------------------------- #


def test_msconvert_blocked_with_reason_and_null_metrics() -> None:
    report = _load_report()
    blocked_ms = [e for e in report["real"] + report["synthetic"]
                  if e["backend"] == "msconvert"]
    assert blocked_ms, "msconvert backend must be recorded"
    for entry in blocked_ms:
        assert entry["status"] == "blocked"
        assert entry["reason"]
        assert "msconvert" in entry["reason"]
        # No imputed numbers for an unavailable backend.
        for field in ("scans", "peaks", "output_bytes", "write_s", "e2e_s",
                      "spectra_per_s", "peaks_per_s", "peak_rss_mb",
                      "readback"):
            assert entry[field] is None, field


def test_cold_cache_not_published_as_measurement() -> None:
    report = _load_report()
    assert report["cache"] == "warm"
    assert report["cold_cache_invalidated"] is False
    note = report.get("cache_note")
    # Warm run: note may be null; the fairness note must state cold was not
    # measured. No entry carries a cold-cache timing label.
    assert any("Cold-cache" in n or "cold-cache" in n
               for n in report["fairness_notes"])
    for entry in report["real"] + report["synthetic"]:
        assert entry["cache"] == "warm"
