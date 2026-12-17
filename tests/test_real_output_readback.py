"""Independent readback tests for real Agilent sample exports.

Scope mirrors ``scripts/verify_real_outputs.py``: the committed
``orange.D`` / ``copper.D`` / ``gold.D`` / ``amber.D`` fixtures are
converted to mzML / MS1 / MS2 / MGF / MSP / CSV, then read back by the
independent parsers in that script (pyteomics + pymzml for mzML, explicit
text parsers otherwise).

Rules enforced here:

* A conversion that fails is recorded as a blocker; no synthetic or mock
  spectrum fills a missing real export.
* Negative intensity values are accepted by the parsers; sign alone is
  never treated as an invalid value.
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
        import agilent_raw  # noqa: F401
        return True
    except ImportError:
        return False


def _fixtures_present() -> bool:
    return all(
        (audit.FIXTURE_DIR / entry["directory"]).exists()
        for entry in audit.SCOPE_SAMPLES
    )


if not _agilent_importable():
    pytest.skip("agilent_raw reader package not importable", allow_module_level=True)
if not _fixtures_present():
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


def test_audit_statuses_are_complete_and_labeled(audit_result: dict) -> None:
    """Every sample/format cell is either ok or a labeled blocker."""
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
        else:
            error = export.get("error") or {}
            assert error.get("type"), "blocker must record an error type"
            assert error.get("message"), "blocker must record a message"
            assert error.get("stage"), "blocker must record the failing stage"


def test_ok_exports_roundtrip_count_peaks_rt(audit_result: dict) -> None:
    """Successful exports read back with matching peak values and RT.

    Count may differ for CSV when a source scan is empty: the long-format
    CSV writer emits no rows for an empty spectrum (documented behavior),
    so only peak/RT matching is required there.
    """
    for sample_id, format_key, export in _ok_exports(audit_result):
        readback = export["readback"]
        assert readback["peaks_match"], f"{sample_id} {format_key}: peak values differ"
        assert readback["rt_match"], f"{sample_id} {format_key}: RT differs"
        assert readback["ms_level_match"], f"{sample_id} {format_key}: ms level differs"
        # CSV long format emits no rows for an empty spectrum; other formats
        # keep the empty header block, so scan count must match there.
        if not (format_key == "csv" and readback["empty_source"] > 0):
            assert readback["count_match"], f"{sample_id} {format_key}: scan count differs"
        assert readback["peaks_read_back"] >= 0


def test_secondary_mzml_reader_agrees_on_count(audit_result: dict) -> None:
    """pymzml second reader agrees with pyteomics on spectrum count."""
    for sample_id, _format_key, export in _ok_exports(audit_result):
        secondary = export.get("secondary_reader")
        if secondary is None:
            continue
        assert "error" not in secondary, f"{sample_id}: pymzml readback failed"
        assert secondary["count_match"], f"{sample_id}: pymzml count disagrees"


def test_ms2_exports_are_blocked_not_mocked(audit_result: dict) -> None:
    """All four MS1-only real samples fail MS2 export as a recorded blocker.

    No MS2 output file is fabricated and no synthetic MS/MS spectrum stands
    in for the missing MS/MS scans.
    """
    for sample_id, sample in audit_result["samples"].items():
        ms2 = sample["exports"]["ms2"]
        assert ms2["status"] == "blocked", f"{sample_id}: expected MS2 blocker"
        error = ms2["error"]
        assert error["stage"] == "convert"
        assert error["type"] == "FormatError"
        assert "MS/MS" in error["message"] or "ms_level" in error["message"]
        assert ms2["output"] is None


def test_orange_and_amber_match_pinned_manifest(audit_result: dict) -> None:
    """Samples with captured rainbow reference pass the manifest checks."""
    for sample_id in ("orange-chemstation-ms", "amber-masshunter-profile"):
        sample = audit_result["samples"][sample_id]
        reference = sample["reference"]
        assert reference["available"], f"{sample_id}: manifest reference expected"
        assert reference["checks"]["all_match"], reference["checks"]


def test_copper_gold_reference_gap_recorded(audit_result: dict) -> None:
    """Copper/gold have no captured reference snapshot; this is recorded."""
    for sample_id in ("copper-masshunter-centroid", "gold-masshunter-centroid"):
        sample = audit_result["samples"][sample_id]
        assert sample["reference"]["available"] is False
        assert sample["reader"]["status"] == "ok"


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

    csv_path = tmp_path / "neg.csv"
    csv_path.write_text(
        "scan_id,index,ms_level,retention_time_sec,polarity,precursor_mz,"
        "precursor_charge,mz,intensity\n"
        "scan-neg,0,1,1.5,unknown,,,100.0,-1.0\n",
        encoding="utf-8",
    )
    csv_blocks = audit.read_csv(csv_path)
    assert csv_blocks[0]["intensity"][0] == -1.0

    unified = tmp_path / "neg.ms1"
    unified.write_text(
        "H Extractor agilent-raw\nS 1 1\nI ScanId scan-neg\nI RTimeSec 1.5\n"
        "100.0 -1.0\n",
        encoding="utf-8",
    )
    uni_blocks = audit.read_unified_text(unified, ms2=False)
    assert uni_blocks[0]["intensity"][0] == -1.0


def test_yellow_scan_and_sim_both_retained(audit_result: dict) -> None:
    """Manifest pins Scan and SIM as two non-dropped interleaved streams."""
    guard = audit_result["yellow_guard"]
    assert guard["manifest_scan"] == 1307
    assert guard["manifest_sim"] == 1309
    assert guard["manifest_total"] == 2616
    assert guard["scan_plus_sim_equals_total"] is True


def test_evidence_file_schema_when_present() -> None:
    """The committed evidence JSON (if written) carries the audit schema."""
    if not audit.EVIDENCE_PATH.exists():
        pytest.skip("evidence JSON not written yet; run scripts/verify_real_outputs.py")
    evidence = json.loads(audit.EVIDENCE_PATH.read_text(encoding="utf-8"))
    assert evidence["schema"] == "agilent-raw-real-output-readback/1"
    for key in ("samples", "blockers", "findings", "summary", "policy", "yellow_guard"):
        assert key in evidence
    summary = evidence["summary"]
    assert summary["exports_ok"] + summary["exports_blocked"] == summary["samples"] * len(audit.FORMATS)
