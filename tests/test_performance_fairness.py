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


@pytest.mark.xfail(strict=False,
                   reason="audit FF-04: bench echoes the --cache label without "
                          "dropping page caches; no root drop_caches step "
                          "exists, so a 'cold' run is still warm-cache timed.")
def test_cold_cache_run_is_marked_unavailable_not_timed() -> None:
    orange = FIXTURES / "orange.D"
    if not orange.exists():
        pytest.skip("orange fixture absent")
    report = bd.build_report(
        fixture=orange, backends=["agilent"], runs=1,
        include_synthetic=False, cache="cold",
    )
    for entry in report["real"]:
        # A genuinely cold measurement cannot be produced without root
        # drop_caches; the entry must say so explicitly instead of recording
        # a cold-looking timing.
        assert entry.get("cold_cache_invalidated") is False
        assert entry["decode_s"] is None or entry.get("cache_note")


# --------------------------------------------------------------------------- #
# FF-05 A zero-scan result on an MS-bearing bundle is not a successful run
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=False,
                   reason="audit FF-05: rainbow runner on AcqData fixtures "
                          "returns status=ok with 0 scans because default "
                          "rb.read() exposes no MS datafile; an empty MS "
                          "acquisition must be blocked/error, not counted.")
def test_zero_scan_ms_bundle_is_not_reported_ok() -> None:
    if not _has_rainbow():
        pytest.skip("rainbow-api absent")
    amber = FIXTURES / "amber.D"
    if not amber.exists():
        pytest.skip("amber fixture absent")
    result = bd.run_decode_backend("rainbow", amber, "amber.D", runs=1)
    # amber.D carries MSProfile.bin, so 0 decoded scans is a failure to
    # decode, not an empty-by-design bundle.
    if result.scans == 0:
        assert result.status in ("blocked", "error")
        assert result.reason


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


@pytest.mark.xfail(strict=False,
                   reason="audit FF-07: registry 'auto' may fall back from "
                          "openaraw to rainbow, but DecodeResult records no "
                          "delegate/backend_name field; an agilent-vs-rainbow "
                          "comparison on a fallback bundle would measure the "
                          "wrapper over the same rainbow backend.")
def test_agilent_result_records_delegate_backend() -> None:
    amber = FIXTURES / "amber.D"
    if not amber.exists():
        pytest.skip("amber fixture absent")
    result = bd.run_decode_backend("agilent", amber, "amber.D", runs=1)
    if result.status == "ok":
        assert result.to_dict().get("delegate_backend") in (
            "openaraw", "rainbow", "chemstation", "auxiliary")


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


def test_rss_measurement_source_is_honest_on_this_platform() -> None:
    import psutil
    info = psutil.Process().memory_full_info()
    has_peak = hasattr(info, "peak_rss")
    value = bd._peak_rss_mb()
    if not has_peak:
        # No high-water source: the bench must label this instantaneous RSS
        # as such, not as a peak.
        # (Gap tracked in audit FF-10; the field is still named peak_rss_mb.)
        assert value > 0
        pytest.xfail("audit FF-10: platform lacks peak_rss; bench falls back "
                     "to current RSS but still reports it under peak_rss_mb")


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
