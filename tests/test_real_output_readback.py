"""Independent readback tests for real Agilent sample exports.

Scope mirrors ``scripts/verify_real_outputs.py``: the committed
``orange.D`` / ``copper.D`` / ``gold.D`` / ``amber.D`` fixtures plus the
external ``silver.D`` ICP-MS bundle are converted to mzML / MS1 / MS2 /
MGF / MSP / CSV, then read back by the independent parsers in that script
(pyteomics.mzml + pymzml for mzML, pyteomics.ms2 for MS2, explicit text
parsers otherwise).

Rules enforced here:

* A writer reasonably rejecting an incompatible ms_level input is an
  **expected format boundary**, recorded separately from blockers; no
  synthetic/mock spectrum fills a missing real export.
* Negative intensity values are accepted by the parsers; sign alone is
  never treated as an invalid value.
* CSV empty-spectrum sentinel rows (paired-empty mz/intensity) keep scan
  identity, are not coerced to NaN, and are not dropped.
* Yellow Scan and SIM streams are both retained (manifest-level guard;
  the yellow bundle itself is not a committed fixture).

These tests validate writer roundtrip fidelity and metadata plumbing, not
vendor-instrument scientific accuracy.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
SCRIPTS_DIR = ROOT / "scripts"

if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_real_outputs as audit  # noqa: E402

pytestmark = pytest.mark.real


def _agilent_importable() -> bool:
    try:
        import uniconvert  # noqa: F401
        return True
    except ImportError:
        return False


def _committed_fixtures_present() -> bool:
    return all(
        (audit.FIXTURE_DIR / entry["directory"]).exists()
        for entry in audit.SCOPE_SAMPLES
        if entry["directory"] != "silver.D"
    )


if not _agilent_importable():
    pytest.skip("uniconvert reader package not importable", allow_module_level=True)
if not _committed_fixtures_present():
    pytest.skip("committed real fixtures are not present", allow_module_level=True)


@pytest.fixture(scope="session")
def audit_result(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Run the full audit once for the whole test module."""
    work_dir = tmp_path_factory.mktemp("real_output_audit")
    return audit.run_audit(work_dir=work_dir)


def _ok_exports(audit_result: dict) -> list[tuple[str, str, dict]]:
    rows: list[tuple[str, str, dict]] = []
    for sample_id, sample in audit_result["samples"].items():
        for format_key, export in sample["exports"].items():
            if export["status"] == "ok":
                rows.append((sample_id, format_key, export))
    return rows


def _sample(audit_result: dict, sample_id: str) -> dict:
    return audit_result["samples"][sample_id]


# ---------------------------------------------------------------------------
# Status taxonomy
# ---------------------------------------------------------------------------


def test_audit_statuses_are_complete_and_labeled(audit_result: dict) -> None:
    """Every sample/format cell is ok, an expected boundary, or a blocker."""
    expected_cells = len(audit.SCOPE_SAMPLES) * len(audit.FORMATS)
    flat = [
        export
        for sample in audit_result["samples"].values()
        for export in sample["exports"].values()
    ]
    assert len(flat) == expected_cells

    for export in flat:
        if export["status"] == "ok":
            assert export.get("bytes") is not None
            assert export.get("sha256")
        elif export["status"] == "boundary":
            error = export.get("error") or {}
            assert error.get("classification") == "expected_format_boundary"
            assert error.get("type")
            assert error.get("message")
        else:
            error = export.get("error") or {}
            assert error.get("type"), "blocker must record an error type"
            assert error.get("message"), "blocker must record a message"
            assert error.get("stage"), "blocker must record the failing stage"


def test_ms_level_mismatch_rejections_are_expected_boundaries(audit_result: dict) -> None:
    """MS1-only -> MS2 and MS2-only -> MS1 rejections are format boundaries."""
    boundaries = {(b["sample"], b["format"]) for b in audit_result["expected_boundaries"]}
    blockers = {(b["sample"], b["format"]) for b in audit_result["blockers"]}

    # The four MS1 real samples are reasonably rejected by the MS2 writer.
    for sample_id in ("orange-chemstation-ms", "copper-masshunter-centroid",
                       "gold-masshunter-centroid", "amber-masshunter-profile"):
        assert (sample_id, "MS2") in boundaries
        assert (sample_id, "MS2") not in blockers

    # Silver is ms_level 2; the MS1 writer reasonably rejects it.
    silver_path, _ = audit.resolve_sample_dir("silver.D")
    if silver_path is not None:
        assert ("silver-masshunter-icpms", "MS1") in boundaries
        assert ("silver-masshunter-icpms", "MS1") not in blockers

    # Boundary exports must not leave a fabricated output behind.
    for boundary in audit_result["expected_boundaries"]:
        sample = _sample(audit_result, boundary["sample"])
        fmt_key = next(k for k, e in sample["exports"].items()
                       if e["format"] == boundary["format"])
        assert sample["exports"][fmt_key]["output"] is None


# ---------------------------------------------------------------------------
# Roundtrip readback
# ---------------------------------------------------------------------------


def test_ok_exports_roundtrip_count_peaks_rt(audit_result: dict) -> None:
    """Successful exports read back with matching peak values and RT."""
    for sample_id, format_key, export in _ok_exports(audit_result):
        readback = export["readback"]
        assert readback["peaks_match"], f"{sample_id} {format_key}: peak values differ"
        assert readback["rt_match"], f"{sample_id} {format_key}: RT differs"
        assert readback["ms_level_match"], f"{sample_id} {format_key}: ms level differs"
        assert readback["polarity_match"], f"{sample_id} {format_key}: polarity differs"
        # CSV long format emits a sentinel row per empty spectrum; other
        # formats keep the empty header block, so scan count must match there.
        if not (format_key == "csv" and readback["empty_source"] > 0):
            assert readback["count_match"], f"{sample_id} {format_key}: scan count differs"


def test_secondary_mzml_reader_agrees_on_count(audit_result: dict) -> None:
    """pymzml second reader agrees with pyteomics on spectrum count."""
    for sample_id, _format_key, export in _ok_exports(audit_result):
        secondary = export.get("secondary_reader")
        if secondary is None:
            continue
        assert "error" not in secondary, f"{sample_id}: pymzml readback failed"
        assert secondary["count_match"], f"{sample_id}: pymzml count disagrees"


# ---------------------------------------------------------------------------
# Manifest reference comparison
# ---------------------------------------------------------------------------


def test_orange_amber_silver_match_pinned_manifest(audit_result: dict) -> None:
    """Samples with captured rainbow reference pass the manifest checks."""
    for sample_id in ("orange-chemstation-ms", "amber-masshunter-profile"):
        reference = _sample(audit_result, sample_id)["reference"]
        assert reference["available"], f"{sample_id}: manifest reference expected"
        assert reference["checks"]["all_match"], reference["checks"]

    silver_path, _ = audit.resolve_sample_dir("silver.D")
    if silver_path is not None:
        silver = _sample(audit_result, "silver-masshunter-icpms")
        reference = silver["reference"]
        assert reference["available"]
        assert reference["checks"]["all_match"], reference["checks"]
        neg = reference["checks"]["negative_peaks"]
        assert neg["match"], neg["details"]


def test_copper_gold_reference_gap_recorded(audit_result: dict) -> None:
    """Copper/gold have no captured reference snapshot; this is recorded."""
    for sample_id in ("copper-masshunter-centroid", "gold-masshunter-centroid"):
        sample = _sample(audit_result, sample_id)
        assert sample["reference"]["available"] is False
        assert sample["reader"]["status"] == "ok"


# ---------------------------------------------------------------------------
# Silver MS2 specifics
# ---------------------------------------------------------------------------


def test_silver_ms2_readback_channels_rt_and_negative_peaks(audit_result: dict) -> None:
    """Silver MS2 export read back via pyteomics.ms2: m/z 12/13, RT, -1 points."""
    silver_path, _ = audit.resolve_sample_dir("silver.D")
    if silver_path is None:
        pytest.skip("silver.D bundle not available in this environment")

    silver = _sample(audit_result, "silver-masshunter-icpms")
    ms2 = silver["exports"]["ms2"]
    assert ms2["status"] == "ok"
    readback = ms2["readback"]
    assert readback["spectra_read_back"] == 1861
    assert readback["peaks_read_back"] == 3722
    assert readback["negative_intensity_points"] == 3
    assert ms2["rt_first_sec"] == pytest.approx(0.42297, abs=1e-4)
    assert ms2["rt_last_sec"] == pytest.approx(750.01413, abs=1e-3)

    # Re-read the actual MS2 file through the independent parser to inspect
    # channels and the exact negative-intensity records.
    records = audit.read_ms2_pyteomics(Path(ms2["output"]))
    channels = sorted({round(float(mz), 6) for rec in records[:50] for mz in rec["mz"]})
    assert channels == [12.0, 13.0]
    for scan_index in (174, 177, 178):
        intensity = records[scan_index]["intensity"]
        assert intensity[0] == pytest.approx(-1.0, abs=1e-9)
        assert records[scan_index]["mz"][0] == pytest.approx(12.0, abs=1e-6)


# ---------------------------------------------------------------------------
# Parser-level rules: negative intensity and CSV sentinel
# ---------------------------------------------------------------------------


def test_negative_intensity_is_parsed_and_preserved(tmp_path: Path) -> None:
    """Parsers accept negative intensity; sign is not flagged illegal."""
    mgf = tmp_path / "neg.mgf"
    mgf.write_text(
        "BEGIN IONS\n"
        "TITLE=scan-neg\nSCANS=1\nMSLEVEL=1\nRTINSECONDS=1.5\n"
        "100.0 -1.0\n101.5 250.0\n"
        "END IONS\n",
        encoding="utf-8",
    )
    blocks = audit.read_mgf(mgf)
    assert len(blocks) == 1
    assert blocks[0]["intensity"][0] == -1.0
    assert blocks[0]["intensity"][1] == 250.0

    unified = tmp_path / "neg.ms1"
    unified.write_text(
        "H Extractor uniconvert\nS 1 1\nI ScanId scan-neg\nI RTimeSec 1.5\n"
        "100.0 -1.0\n",
        encoding="utf-8",
    )
    uni_blocks = audit.read_unified_text(unified, ms2=False)
    assert uni_blocks[0]["intensity"][0] == -1.0


def test_csv_sentinel_keeps_empty_scan_and_mixed_negative(tmp_path: Path) -> None:
    """Paired-empty mz/intensity rows are sentinels, not NaN or dropped rows."""
    csv_path = tmp_path / "mixed.csv"
    csv_path.write_text(
        "scan_id,index,ms_level,retention_time_sec,polarity,precursor_mz,"
        "precursor_charge,mz,intensity\n"
        # Empty spectrum: sentinel row with metadata, empty peak fields.
        "empty,0,1,2.068,positive,,,,\n"
        # Non-empty spectrum with a negative intensity peak.
        "peak,1,1,2.37,positive,,,100.0,-1.0\n"
        "peak,1,1,2.37,positive,,,101.5,250.0\n",
        encoding="utf-8",
    )
    blocks = audit.read_csv(csv_path)
    assert [b["scan_id"] for b in blocks] == ["empty", "peak"]

    empty = blocks[0]
    assert empty["sentinel"] is True
    assert empty["mz"].size == 0
    assert empty["intensity"].size == 0
    assert empty["rt"] == pytest.approx(2.068)

    peak = blocks[1]
    assert peak["sentinel"] is False
    assert peak["intensity"].tolist() == [-1.0, 250.0]
    assert peak["mz"].tolist() == [100.0, 101.5]


def test_copper_csv_reads_all_four_scans(audit_result: dict) -> None:
    """Copper's empty fourth scan survives as a CSV sentinel (4/4)."""
    copper = _sample(audit_result, "copper-masshunter-centroid")
    csv_export = copper["exports"]["csv"]
    assert csv_export["status"] == "ok"
    readback = csv_export["readback"]
    assert readback["empty_source"] == 1
    assert readback["count_match"] is True
    assert readback["spectra_read_back"] == copper["reader"]["scan_count"]


# ---------------------------------------------------------------------------
# Yellow Scan/SIM guard and evidence schema
# ---------------------------------------------------------------------------


def test_yellow_scan_and_sim_both_retained(audit_result: dict) -> None:
    """Manifest pins Scan and SIM as two non-dropped interleaved streams."""
    guard = audit_result["yellow_guard"]
    assert guard["manifest_scan"] == 1307
    assert guard["manifest_sim"] == 1309
    assert guard["manifest_total"] == 2616
    assert guard["scan_plus_sim_equals_total"] is True


def test_fresh_audit_uses_uniconvert_schema(audit_result: dict) -> None:
    assert audit_result["schema"] == "uniconvert-real-output-readback/1"


def test_evidence_file_schema_when_present() -> None:
    """The committed evidence JSON (if written) carries the audit schema."""
    if not audit.EVIDENCE_PATH.exists():
        pytest.skip("evidence JSON not written yet; run scripts/verify_real_outputs.py")
    evidence = json.loads(audit.EVIDENCE_PATH.read_text(encoding="utf-8"))
    # This committed evidence predates the rename. Fresh runs of
    # scripts/verify_real_outputs.py write the UniConvert schema.
    assert evidence["schema"] in {
        "agilent-raw-real-output-readback/1",
        "uniconvert-real-output-readback/1",
    }
    for key in ("samples", "blockers", "expected_boundaries", "findings",
                "summary", "policy", "yellow_guard"):
        assert key in evidence
    summary = evidence["summary"]
    total = summary["samples"] * len(audit.FORMATS)
    assert summary["exports_ok"] + summary["exports_boundary"] + \
        summary["exports_blocked"] == total
