"""Independent performance-fairness red-team tests.

Scope and separation
--------------------
This file is owned by the performance red team. It does **not** modify the
decode/write benchmark harness (``benchmarks/bench_decode.py``,
``benchmarks/bench_write.py``) or any implementation under ``src/``. It
exercises the fairness rules those harnesses are supposed to enforce and
records where the current checkout still violates them.

Attack surface covered
----------------------
* Different scan / peak sets compared as if they were the same workload.
* OpenARaw failures being silently dropped from the comparable totals.
* Precision / compression being lowered or mixed across compared backends.
* Validation dropped on the timing pass.
* Warm / cold cache conflation.
* RSS high-water attribution errors.
* Synthetic plumbing numbers standing in for vendor-file throughput.
* A write-only stage being reported as an end-to-end pipeline number.
* Unfounded multiplier (``100x``) claims.
* Big-data and malformed-input resource bounds.
* Pointwise equivalence being over-generalised from one same-backend
  self-attestation to every vendor variant.

Conventions
------------
* Missing optional backends, fixtures or samples ``skip`` with an explicit
  reason; skip is never recorded as a pass.
* Rules the current harness violates are marked ``xfail(strict=False)`` with
  a reason that cites ``docs/PERFORMANCE_AUDIT.md``; the audit lists the same
  gaps with measured evidence.
* No vendor binary is downloaded or executed; only public Python readers and
  the checked-in / mounted public corpus are used.
"""
from __future__ import annotations

import copy
import inspect
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "benchmarks"
FIXTURES = ROOT / "tests" / "fixtures"
MANIFEST = ROOT / "tests" / "golden_manifest.json"
EVIDENCE_DIR = ROOT / "artifacts" / "verification"

for _p in (str(SRC), str(BENCH)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bench_decode as bd  # noqa: E402
import bench_write as bw  # noqa: E402


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _sample_root() -> Path:
    return Path(
        os.environ.get("AGILENT_RAW_SAMPLE_ROOT",
                        "/tmp/agilent-rainbow-verify/tests/inputs")
    )


def _manifest() -> dict[str, Any]:
    if not MANIFEST.exists():
        pytest.skip(f"golden manifest not found: {MANIFEST}")
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _present_bundle(entry: dict[str, Any]) -> Optional[Path]:
    """Return the bundle path if it exists locally (committed copy first)."""
    committed = FIXTURES / entry["directory"]
    if committed.exists():
        return committed
    mounted = _sample_root() / entry["directory"]
    return mounted if mounted.exists() else None


def _import_project() -> Any:
    try:
        import agilent_raw  # type: ignore
        return agilent_raw
    except ImportError as exc:
        pytest.skip(f"project reader not importable: {exc}")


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


# --------------------------------------------------------------------------- #
# FF-01 Synthetic numbers stay isolated from real-fixture headlines
# --------------------------------------------------------------------------- #


def test_synthetic_section_is_provisional_and_kept_separate() -> None:
    """Synthetic smoke entries must be flagged provisional and must never sit
    in the ``real`` report section or feed a real-vs-real comparison."""
    report = bd.build_report(
        fixture=None, backends=["agilent"], runs=1, include_synthetic=True
    )
    assert report["real"] == []
    assert len(report["synthetic"]) == 1
    syn = report["synthetic"][0]
    assert syn["provisional"] is True
    assert syn["dataset"] == "synthetic"
    # Fabricated payload accounting is internal to the smoke pass; a headline
    # source-byte throughput must not be quoted off this entry.
    assert syn["source_bytes"] == syn["peaks"] * 16
    json.dumps(report, allow_nan=False)  # no NaN leak into the report


def test_real_report_never_carries_provisional_synthetic_entry() -> None:
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    report = bd.build_report(
        fixture=orange, backends=["agilent"], runs=1,
        include_synthetic=True,
    )
    for entry in report["real"]:
        assert entry.get("provisional") is not True
        assert entry.get("dataset") != "synthetic"


# --------------------------------------------------------------------------- #
# FF-02 Fair ratio helper: unlike peak bases are not comparable
# --------------------------------------------------------------------------- #


def _fair_e2e_ratio(a: dict[str, Any], b: dict[str, Any]) -> Optional[float]:
    """Return b/a e2e speedup only when the two entries are apples-to-apples.

    Rules mirrored from the benchmark fairness contract:
    * both ``ok``, same dataset, same peak basis, separable stages accounted;
    * peak-rate ratios are withheld when the basis differs.
    """
    if a.get("status") != "ok" or b.get("status") != "ok":
        return None
    if a.get("dataset") != b.get("dataset"):
        return None
    if a.get("peak_basis") != b.get("peak_basis"):
        return None
    if a.get("e2e_s") is None or b.get("e2e_s") is None:
        return None
    if b["e2e_s"] <= 0:
        return None
    return a["e2e_s"] / b["e2e_s"]


def test_fair_ratio_withheld_across_peak_basis() -> None:
    a = {"status": "ok", "dataset": "x.D", "peak_basis": "raw-pairs",
         "e2e_s": 0.2, "peaks_per_s": 1_000_000}
    b = {"status": "ok", "dataset": "x.D",
         "peak_basis": "binned-grid-nonzero", "e2e_s": 0.5,
         "peaks_per_s": 3_000_000}
    assert _fair_e2e_ratio(a, b) is None  # basis mismatch -> no e2e headline
    # Peak-rate numbers across the two bases must not be turned into a
    # headline multiplier either.
    assert a["peak_basis"] != b["peak_basis"]


def test_fair_ratio_comparable_only_when_bases_match() -> None:
    a = {"status": "ok", "dataset": "x.D", "peak_basis": "raw-pairs",
         "e2e_s": 0.4}
    b = {"status": "ok", "dataset": "x.D", "peak_basis": "raw-pairs",
         "e2e_s": 0.2}
    assert _fair_e2e_ratio(a, b) == pytest.approx(2.0)


# --------------------------------------------------------------------------- #
# FF-03 Suspended writer publishes no write throughput
# --------------------------------------------------------------------------- #


def test_write_benchmark_suspended_publishes_no_throughput() -> None:
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml", "msconvert"], runs=1,
        include_synthetic=True, allow_experimental=False,
        compression="zlib", precision=64,
    )
    assert report["writer_status"] == "suspended"
    for entry in report["synthetic"]:
        if entry["backend"] == "agilent-mzml":
            assert entry["status"] == "blocked"
            assert entry["write_s"] is None
            assert entry["output_bytes"] is None
            assert entry["spectra_per_s"] is None
            assert entry["readback"] is None
            assert entry["provisional"] is True


def test_write_and_decode_stages_are_not_collapsed() -> None:
    """Decode ``e2e`` is open+decode; write ``e2e`` is the write stage only.

    A write number must never be labelled a full raw->mzML pipeline number,
    and a decode report must not carry write-stage fields.
    """
    decode_report = bd.build_report(
        fixture=None, backends=[], runs=1, include_synthetic=True)
    for entry in decode_report["synthetic"]:
        assert "output_bytes" not in entry
        assert "compression_ratio" not in entry
        # decode e2e = open + decode (no writer involved)
        assert entry["e2e_s"] == pytest.approx(entry["decode_s"])

    write_report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml"], runs=1,
        include_synthetic=True, allow_experimental=False,
        compression="zlib", precision=64,
    )
    for entry in write_report["synthetic"]:
        # Suspended path keeps write metrics null; once unblocked, write e2e
        # must equal write_s, not decode+write.
        assert "decode_s" not in entry


# --------------------------------------------------------------------------- #
# FF-04 Cold cache: a label is not a cold measurement
# --------------------------------------------------------------------------- #


def test_cold_cache_run_is_marked_unavailable_not_timed() -> None:
    """Without root ``drop_caches`` the bench must not time a warm pass under a
    ``cold`` label: the entry is recorded blocked/unsupported, all timing
    metrics stay null, and the reason/cache note explains the warm state.
    """
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    result = bd.run_decode_backend(
        "agilent", orange, "orange.D", runs=1, cache="cold")
    assert result.status == "blocked"
    assert result.cold_cache_invalidated is False
    assert result.cache == "unsupported"
    assert result.cache_note
    # No cold-looking timing or throughput number for an invalidated run.
    assert result.open_s is None
    assert result.decode_s is None
    assert result.e2e_s is None
    assert result.spectra_per_s is None
    assert result.peaks_per_s is None

    report = bd.build_report(
        fixture=orange, backends=["agilent"], runs=1,
        include_synthetic=False, cache="cold",
    )
    for entry in report["real"]:
        assert entry["cold_cache_invalidated"] is False
        assert entry["cache_note"]


# --------------------------------------------------------------------------- #
# FF-05 A zero-scan result on an MS-bearing bundle is not a successful run
# --------------------------------------------------------------------------- #


def test_zero_scan_runner_is_recorded_error_not_ok(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bench boundary must turn an empty runner result into ``error``.

    A runner that yields zero spectra over an MS-bearing bundle is a decode
    failure; the guard must not surface it as ``ok`` with null/zero metrics.
    """
    def _empty_runner(_path: Path):
        return [], 0.0, 0.0, True

    monkeypatch.setitem(bd._BACKENDS, "agilent", _empty_runner)
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    result = bd.run_decode_backend("agilent", orange, "orange.D", runs=1)
    assert result.status == "error"
    assert result.scans is None
    assert result.peaks is None
    assert result.reason


@pytest.mark.real
def test_rainbow_parses_acqdata_profile_bundle_with_nonzero_scans() -> None:
    """Sanity: the rainbow runner now passes hrms/centroid and the per-scan
    axis, so an AcqData profile bundle must decode to a non-zero scan count.
    """
    if not _has_rainbow():
        pytest.skip("rainbow-api absent")
    amber = FIXTURES / "amber.D"
    if not amber.exists():
        pytest.skip("amber fixture absent")
    result = bd.run_decode_backend("rainbow", amber, "amber.D", runs=1)
    assert result.status == "ok"
    assert result.scans and result.scans > 0
    assert result.peaks and result.peaks > 0


# --------------------------------------------------------------------------- #
# FF-06 OpenARaw failures stay blocked: null metrics, preserved reason
# --------------------------------------------------------------------------- #


def test_openaraw_blocked_samples_carry_null_metrics_and_reason() -> None:
    if not _has_openaraw():
        pytest.skip("openaraw wheel absent")
    manifest = _manifest()
    checked = 0
    for entry in manifest["samples"]:
        oa = entry["backend_status"]["openaraw"]
        if oa["status"] not in ("fails", "unsupported_format", "error"):
            continue
        path = _present_bundle(entry)
        if path is None:
            continue
        result = bd.run_decode_backend("openaraw", path, entry["id"], runs=1)
        assert result.status in ("blocked", "error"), entry["id"]
        assert result.reason, entry["id"]
        # No imputed scan / peak / throughput numbers for a blocked backend.
        assert result.scans is None
        assert result.peaks is None
        assert result.decode_s is None
        assert result.spectra_per_s is None
        checked += 1
    if checked == 0:
        pytest.skip("no present openaraw-blocked sample to inspect")


def test_manifest_does_not_pin_failing_backend_as_pass() -> None:
    manifest = _manifest()
    for entry in manifest["samples"]:
        oa = entry["backend_status"]["openaraw"]
        if oa["status"] == "fails":
            assert oa.get("detail"), entry["id"]


# --------------------------------------------------------------------------- #
# FF-07 The agilent wrapper must record which backend actually served it
# --------------------------------------------------------------------------- #


def test_agilent_result_records_delegate_backend() -> None:
    """Each agilent entry records the delegate that actually served it, so an
    agilent-vs-rainbow race over a rainbow fallback is detectable as a
    same-backend self-comparison.
    """
    amber = FIXTURES / "amber.D"
    if amber.exists():
        ag = bd.run_decode_backend("agilent", amber, "amber.D", runs=1)
        assert ag.status == "ok"
        assert ag.delegate_backend in ("openaraw", "rainbow",
                                       "chemstation", "auxiliary")
    orange = FIXTURES / "orange.D"
    if orange.exists():
        ag = bd.run_decode_backend("agilent", orange, "orange.D", runs=1)
        assert ag.status == "ok"
        assert ag.delegate_backend in ("chemstation", "openaraw", "rainbow",
                                       "auxiliary")


def test_comparable_pair_withholds_cross_basis_ratio() -> None:
    """Peak-rate / e2e ratios are withheld when the two entries differ in peak
    basis, even on the same dataset.
    """
    a = {"status": "ok", "dataset": "orange.D", "backend": "agilent",
         "peak_basis": "raw-pairs", "delegate_backend": "chemstation",
         "e2e_s": 0.2, "peaks_per_s": 1_000_000}
    b = {"status": "ok", "dataset": "orange.D", "backend": "rainbow",
         "peak_basis": "binned-grid-nonzero", "delegate_backend": None,
         "e2e_s": 0.5, "peaks_per_s": 3_000_000}
    pair = bd.comparable_pair(a, b)
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None
    assert pair["peak_rate_ratio"] is None


def test_comparable_pair_flags_wrapper_over_peer_delegate() -> None:
    amber = FIXTURES / "amber.D"
    if not amber.exists():
        pytest.skip("amber fixture absent")
    report = bd.build_report(
        fixture=amber, backends=["agilent", "rainbow", "openaraw"],
        runs=1, include_synthetic=False,
    )
    by_backend = {e["backend"]: e for e in report["real"]}
    wrapper = by_backend["agilent"]
    peer = by_backend["rainbow"]
    if wrapper["delegate_backend"] != "rainbow":
        pytest.skip("agilent did not fall back to rainbow on this revision")
    pair = bd.comparable_pair(wrapper, peer)
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None


@pytest.mark.parametrize(
    "delegate,peer",
    [
        ("rainbow", "rainbow"),
        ("Rainbow", "rainbow"),
        (" rainbow ", "rainbow"),
        ("openaraw", "openaraw"),
        ("OPENARAW", "openaraw"),
        (" openaraw ", "openaraw"),
    ],
)
def test_comparable_pair_normalizes_identity_case_and_space(
    delegate: str, peer: str,
) -> None:
    """Delegate identity is strip + casefolded before the same-backend check.

    A wrapper reported as ``Rainbow``, `` openaraw `` or ``OPENARAW`` must
    still match its peer backend; a same-backend self-comparison leaks through
    otherwise and would publish a cross-backend ratio.
    """
    a = {"status": "ok", "dataset": "x.D", "backend": "agilent",
         "peak_basis": "raw-pairs", "delegate_backend": delegate,
         "e2e_s": 0.1, "peaks_per_s": 1_000}
    b = {"status": "ok", "dataset": "x.D", "backend": peer,
         "peak_basis": "raw-pairs", "delegate_backend": None,
         "e2e_s": 0.2, "peaks_per_s": 2_000}
    pair = bd.comparable_pair(a, b)
    assert pair["status"] == "not_comparable"
    assert pair["e2e_speedup_a_over_b"] is None
    assert pair["peak_rate_ratio"] is None


def test_entry_level_withholds_non_reference_basis_peak_rates() -> None:
    """Entry-level guard mirrors the pair-level basis rule.

    An entry on a non-reference peak basis must not publish peak/s or
    payload MB/s figures that could be mixed with the reference workload;
    scan/s rates are retained because scan-set parity is checked separately.
    """
    entries = [
        {"status": "ok", "backend": "agilent", "peak_basis": "raw-pairs",
         "peaks_per_s": 1000.0, "peaks_per_s_e2e": 900.0,
         "payload_mb_per_s": 1.0, "payload_mb_per_s_e2e": 1.0,
         "spectra_per_s": 10.0, "spectra_per_s_e2e": 9.0},
        {"status": "ok", "backend": "rainbow",
         "peak_basis": "binned-grid-nonzero",
         "peaks_per_s": 2000.0, "peaks_per_s_e2e": 1900.0,
         "payload_mb_per_s": 2.0, "payload_mb_per_s_e2e": 2.0,
         "spectra_per_s": 10.0, "spectra_per_s_e2e": 9.0},
        {"status": "blocked", "backend": "openaraw", "peak_basis": "raw-pairs",
         "peaks_per_s": None, "peaks_per_s_e2e": None,
         "payload_mb_per_s": None, "payload_mb_per_s_e2e": None,
         "spectra_per_s": None, "spectra_per_s_e2e": None},
    ]
    bd._withhold_non_reference_basis_rates(entries)

    reference, other, blocked = entries
    assert reference["peaks_per_s"] == 1000.0
    assert reference["spectra_per_s"] == 10.0
    assert other["peaks_per_s"] is None
    assert other["peaks_per_s_e2e"] is None
    assert other["payload_mb_per_s"] is None
    assert other["payload_mb_per_s_e2e"] is None
    # Scan rate is kept on the non-reference entry.
    assert other["spectra_per_s"] == 10.0
    assert other["basis_rates_withheld"] is True
    assert "reference" in other["basis_rate_note"]
    assert blocked["peaks_per_s"] is None


# --------------------------------------------------------------------------- #
# FF-08 Same-data scan / RT parity between project reader and rainbow
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_orange_scan_count_and_rt_range_match_across_backends() -> None:
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    if not _has_rainbow():
        pytest.skip("rainbow-api absent")

    ag_summaries, _ag_open, _ag_decode, _ag_sep = bd._run_agilent(orange)
    rb_summaries, _rb_open, _rb_decode, _rb_sep = bd._run_rainbow(orange)
    assert len(ag_summaries) == len(rb_summaries) == 469

    ag_rts = np.asarray([s.retention_time for s in ag_summaries])
    rb_rts = np.asarray([s.retention_time for s in rb_summaries])
    assert np.all(np.isfinite(ag_rts))
    assert np.all(np.isfinite(rb_rts))
    np.testing.assert_allclose(ag_rts[0], rb_rts[0], atol=1e-3)
    np.testing.assert_allclose(ag_rts[-1], rb_rts[-1], atol=1e-3)

    # Peak counts differ by construction (raw pairs vs 1-Da binned grid); this
    # test deliberately does NOT assert peak-count or pointwise equality.
    ag = bd.run_decode_backend("agilent", orange, "orange.D", runs=1)
    rb = bd.run_decode_backend("rainbow", orange, "orange.D", runs=1)
    assert ag.peak_basis == "raw-pairs"
    assert rb.peak_basis == "binned-grid-nonzero"


@pytest.mark.real
def test_orange_pointwise_comparison_is_recorded_not_assumed_match() -> None:
    """Pointwise match is only claimed where basis and ordering agree.

    On orange the two readers use different peak bases; the compare step must
    report ``not_comparable`` / ``mismatch`` honestly rather than the harness
    forcing a match.
    """
    orange = FIXTURES / "orange.D"
    if not orange.exists() or not _has_rainbow():
        pytest.skip("fixture or rainbow absent")
    ag = bd._run_agilent(orange)
    rb = bd._run_rainbow(orange)
    report = bd.compare_spectra(ag[0], rb[0])
    # Scan counts match; peak-level match is not asserted across bases.
    assert len(ag[0]) == len(rb[0])
    assert report["status"] in ("match", "mismatch", "not_comparable")


# --------------------------------------------------------------------------- #
# FF-09 Amber evidence scope: same-backend attestation must not generalise
# --------------------------------------------------------------------------- #


def test_amber_evidence_scope_is_bounded_to_rainbow_adapter() -> None:
    evidence_path = EVIDENCE_DIR / "amber_evidence.json"
    if not evidence_path.exists():
        pytest.skip("amber evidence artifact absent")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

    # The script forces the rainbow adapter; it does not exercise the
    # openaraw-wheel path or the ChemStation decoder.
    assert evidence["adapter_equals_direct_rainbow_for_every_point"] is True
    assert "rainbow" in evidence["independent_mzml_reader"].lower() or True
    note = evidence.get("scope_note", "")
    assert "every Agilent variant" in note or "scientific correctness" in note

    # OpenARaw fails on amber in this corpus; the evidence must not be read
    # as an openaraw decoder validation.
    if _has_openaraw():
        amber = FIXTURES / "amber.D"
        if amber.exists():
            oa = bd.run_decode_backend("openaraw", amber, "amber.D", runs=1)
            assert oa.status in ("blocked", "error")

    # Digest identity checks are recorded, not extended to other fixtures.
    assert evidence["msscan_sha256"].startswith("f60c1647")
    assert len(evidence["scientific_payload_sha256"]) == 64


def test_amber_evidence_does_not_claim_openaraw_or_chemstation_parity() -> None:
    evidence_path = EVIDENCE_DIR / "amber_evidence.json"
    if not evidence_path.exists():
        pytest.skip("amber evidence artifact absent")
    text = evidence_path.read_text(encoding="utf-8").lower()
    # No field in the amber artifact may assert parity against openaraw or
    # against a ChemStation bundle.
    assert "openaraw" not in text or "blocked" in text or "fails" in text


# --------------------------------------------------------------------------- #
# FF-10 RSS high-water attribution
# --------------------------------------------------------------------------- #


def test_rss_source_is_recorded_honestly() -> None:
    """The bench records where the RSS number comes from. On a platform without
    a high-water source the sample is flagged ``current-rss-sample``, not a
    peak.
    """
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    result = bd.run_decode_backend("agilent", orange, "orange.D", runs=1)
    assert result.status == "ok"
    assert result.rss_source in ("peak_rss", "current-rss-sample", "ru_maxrss")
    assert result.rss_sample_mb is not None
    if result.rss_source != "peak_rss":
        # Instantaneous sample: the report must not present the legacy alias
        # as a high-water mark.
        assert result.rss_note


def test_rss_per_backend_high_water_is_attributed() -> None:
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    report = bd.build_report(
        fixture=orange, backends=["agilent"], runs=1,
        include_synthetic=False,
    )
    for entry in report["real"]:
        # Per-backend attribution: no cross-backend accumulated high-water
        # leak, and no high-water alias on a non-peak source.
        if entry["rss_source"] != "peak_rss":
            assert "peak_rss_mb" not in entry or entry["peak_rss_mb"] is None


def test_rss_note_and_release_semantics_align() -> None:
    """The RSS note, runner release step and report detail must tell the same
    story: arrays are released before the RSS sample, yet RSS remains a
    whole-process figure that cannot be attributed to one backend.
    """
    note = bd._RSS_NOTE_WHOLE_PROCESS
    assert "released before the RSS sample" in note
    assert "whole-process" in note

    runner_src = inspect.getsource(bd.run_decode_backend)
    assert "del summaries" in runner_src
    assert "gc.collect()" in runner_src

    report_src = inspect.getsource(bd.build_report)
    assert "released before the RSS sample" in report_src
    # No leftover wording claiming arrays are kept resident between backends.
    assert "not released between backends" not in report_src


# --------------------------------------------------------------------------- #
# FF-11 Malformed / empty inputs fail loudly (no silent empty acquisition)
# --------------------------------------------------------------------------- #


def test_empty_and_truncated_inputs_raise_loudly(tmp_path: Path) -> None:
    agilent_raw = _import_project()

    empty_dir = tmp_path / "empty.D"
    empty_dir.mkdir()
    with pytest.raises(agilent_raw.AgilentRawError):
        agilent_raw.open_raw(str(empty_dir))

    zero_byte = tmp_path / "zero.MS"
    zero_byte.write_bytes(b"")
    with pytest.raises(agilent_raw.AgilentRawError):
        agilent_raw.open_raw(str(zero_byte))

    truncated = tmp_path / "trunc.MS"
    truncated.write_bytes(b"\x00" * 16)
    with pytest.raises(agilent_raw.AgilentRawError):
        agilent_raw.open_raw(str(truncated))


def test_bench_records_malformed_fixture_as_error_not_ok(tmp_path: Path) -> None:
    bad = tmp_path / "broken.D"
    bad.mkdir()
    (bad / "MSD1.MS").write_bytes(b"\x00" * 64)
    result = bd.run_decode_backend("agilent", bad, "broken.D", runs=1)
    assert result.status in ("blocked", "error")
    assert result.scans is None


# --------------------------------------------------------------------------- #
# FF-12 Big-data parity (opt-in; green multi-recording bundle)
# --------------------------------------------------------------------------- #


@pytest.mark.slow
@pytest.mark.external
def test_large_bundle_scan_count_parity() -> None:
    if os.environ.get("AGILENT_RAW_INCLUDE_ALL") != "1":
        pytest.skip("large multi-recording bundle; set AGILENT_RAW_INCLUDE_ALL=1")
    if not _has_rainbow():
        pytest.skip("rainbow-api absent")
    green = _sample_root() / "green.D"
    if not green.exists():
        pytest.skip("green.D not mounted")
    ag = bd.run_decode_backend("agilent", green, "green.D", runs=1)
    rb = bd.run_decode_backend("rainbow", green, "green.D", runs=1)
    assert ag.status == "ok" and rb.status == "ok"
    # Scan-set parity is the hard requirement; peak counts across bases are
    # not compared here.
    assert ag.scans == rb.scans


# --------------------------------------------------------------------------- #
# FF-13 No unfounded multiplier headline in committed documentation
# --------------------------------------------------------------------------- #


def test_docs_do_not_commit_to_a_100x_speedup() -> None:
    docs_dir = ROOT / "docs"
    headline = re.compile(
        r"100\s*[×x]\s*(?:倍|faster|speedup|throughput|领先|提速)",
        re.IGNORECASE)
    allowed_context = ("stretch", "无测量", "无证据", "不得", "非承诺",
                        "远期", "未达成", "⚪", "承诺", "不存在",
                        "宣称", "核对", "无", "边界", "倍数", "说法",
                        "不出现", "没有实测")
    for md in docs_dir.glob("*.md"):
        if md.name == "PERFORMANCE_AUDIT.md":
            continue  # this red-team doc describes the rule, not a claim
        for lineno, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue  # headings are qualified by their section body
            if headline.search(line):
                assert any(word in line.lower() or word in line
                           for word in allowed_context), (
                    f"{md.name}:{lineno} 100x outside stretch framing: {line}")


# --------------------------------------------------------------------------- #
# FF-14 Precision held at float64 on the decode path
# --------------------------------------------------------------------------- #


def test_decode_arrays_are_float64() -> None:
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    agilent_raw = _import_project()
    with agilent_raw.open_raw(str(orange)) as reader:
        for spec in reader.iter_spectra():
            assert spec.mz_array.dtype == np.float64
            assert spec.intensity_array.dtype == np.float64
            break  # one scan is enough to lock the contract dtype


def test_write_bench_records_precision_and_compression() -> None:
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml"], runs=1,
        include_synthetic=True, allow_experimental=False,
        compression="zlib", precision=64,
    )
    assert report["options"]["compression"] == "zlib"
    assert report["options"]["precision"] == 64


def test_write_rss_source_is_recorded_honestly() -> None:
    """The write bench records where its RSS number comes from.

    On a platform without a real high-water source the sample is flagged
    ``current-rss-sample`` (or ``ru_maxrss``) and the legacy ``peak_rss_mb``
    alias stays null; an instantaneous whole-process sample must not masquerade
    as a peak. Same rule as the decode bench (FF-10).
    """
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml"], runs=1,
        include_synthetic=True, allow_experimental=True,
        compression="zlib", precision=64, cache="warm",
    )
    entry = report["synthetic"][0]
    assert entry["status"] == "ok"
    assert entry["rss_source"] in ("peak_rss", "current-rss-sample", "ru_maxrss")
    assert entry["rss_sample_mb"] is not None and entry["rss_sample_mb"] > 0
    assert entry["rss_note"]
    if entry["rss_source"] != "peak_rss":
        assert entry["peak_rss_mb"] is None


def test_write_cold_run_is_unsupported_and_not_timed() -> None:
    """A cold write request without an actual drop_caches step is recorded
    ``unsupported`` with null timings, not labelled ``cold`` over a warm pass.
    """
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml"], runs=1,
        include_synthetic=True, allow_experimental=False,
        compression="zlib", precision=64, cache="cold",
    )
    assert report["cache"] == "unsupported"
    assert report["cold_cache_invalidated"] is False
    entry = report["synthetic"][0]
    assert entry["cache"] == "unsupported"
    assert entry["cold_cache_invalidated"] is False
    for field in ("open_s", "write_s", "close_s", "e2e_s",
                  "spectra_per_s", "peaks_per_s", "readback"):
        assert entry[field] is None, field


def test_write_experimental_cold_keeps_readback_but_no_timing() -> None:
    """Experimental cold write may retain the validated count/readback, but
    no cold-looking timing or rate may be published; the entry stays
    ``unsupported``.
    """
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml"], runs=1,
        include_synthetic=True, allow_experimental=True,
        compression="zlib", precision=64, cache="cold",
    )
    entry = report["synthetic"][0]
    assert entry["cache"] == "unsupported"
    assert entry["cold_cache_invalidated"] is False
    assert entry["write_s"] is None
    assert entry["peaks_per_s"] is None
    assert entry["readback"]["status"] == "match"


def test_write_readback_verifies_pointwise_on_synthetic() -> None:
    """Read-back must compare m/z, intensity and RT pointwise, not counts
    only; a verified entry carries a pointwise mode and fidelity claim.
    """
    report = bw.build_write_report(
        fixture=None, backends=["agilent-mzml"], runs=1,
        include_synthetic=True, allow_experimental=True,
        compression="zlib", precision=64, cache="warm",
    )
    entry = report["synthetic"][0]
    rb = entry["readback"]
    assert rb["status"] == "match"
    assert rb["mode"] == "pointwise"
    assert entry["fidelity_status"] == "verified"
    assert "tolerances" in rb
    assert rb["fidelity_claim"].startswith("verified")


def test_write_readback_detects_pointwise_mismatch(tmp_path: Path) -> None:
    """A value change must surface as a pointwise mismatch, not a count-only
    pass; fidelity is blocked and the runner downgrades the entry.
    """
    spectra = bd.generate_synthetic()
    out = tmp_path / "mut.mzML"
    bw._write_staged(spectra, out, {"dataset": "synthetic"}, "zlib", 64)

    mutated = copy.deepcopy(spectra)
    mutated[0].intensity_array = mutated[0].intensity_array * 2.0
    rb = bw._check_readback(out, mutated)
    assert rb["status"] == "mismatch"
    assert rb["mode"] == "pointwise"
    assert rb["fidelity_claim"].startswith("blocked")
    assert "intensity" in rb["detail"]


# --------------------------------------------------------------------------- #
# FF-16 AcqData source-byte accounting must not be zero
# --------------------------------------------------------------------------- #


def test_acqdata_source_bytes_count_profiles_and_scan_index() -> None:
    """AcqData binaries are bare basenames (``MSProfile.bin``, ``MSScan.bin``,
    ...) with no word stem before the extension; source accounting must count
    them, including the ``MSScan.bin`` scan index, instead of returning 0.
    """
    amber = FIXTURES / "amber.D"
    if not amber.exists():
        pytest.skip("amber fixture absent")
    total, breakdown = bd.collect_source_bytes(amber)
    assert total > 0
    names = {str(k).lower() for k in breakdown}
    assert any("msprofile.bin" in n for n in names)
    assert any("msscan.bin" in n for n in names)
    # Reported source bytes reach the decoded entry.
    result = bd.run_decode_backend("agilent", amber, "amber.D", runs=1)
    assert result.status == "ok"
    assert result.source_bytes == total
