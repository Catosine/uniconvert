"""Evidence checks for the CEO acceptance report (`docs/CEO_ACCEPTANCE.md`).

This test does not re-run the product test suite. It guards the acceptance
report itself:

1. Every repo-relative evidence link in the report points to a file that
   exists in this checkout.
2. Every quantitative claim the report attributes to a committed log or
   verification artifact matches that artifact's recorded values.
3. The report does not state unverified marketing claims (all platforms,
   arbitrary formats, a reached 100x speedup, an all-green suite, an executed
   macOS runner, a published write throughput).
4. The report carries the required Alpha snapshot boundary statements and
   references the open blocker registry.

Run from the repository root:

    PYTHONPATH=src python3 -m pytest tests/test_acceptance_evidence.py -q
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "docs" / "CEO_ACCEPTANCE.md"
REPORT_DIR = REPORT.parent

AMBER_JSON = REPO / "artifacts" / "verification" / "amber_evidence.json"
BENCH_JSON = REPO / "artifacts" / "verification" / "bench_orange_20261217.json"
LINUX_LOG = REPO / "logs" / "linux_compat_20261217_174510.log"
FULL_LOG = REPO / "logs" / "acceptance_full_suite_20261217.log"
BLOCKERS = REPO / "docs" / "BLOCKERS.md"


@pytest.fixture(scope="module")
def report_text() -> str:
    assert REPORT.is_file(), f"acceptance report missing: {REPORT}"
    return REPORT.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Required boundary statements
# --------------------------------------------------------------------------- #


def test_report_marked_alpha_development_snapshot(report_text: str) -> None:
    assert "Alpha" in report_text, "report must label the snapshot as Alpha"
    assert "未全绿" in report_text or "未通过" in report_text, (
        "report must not describe the suite as green"
    )


def test_report_does_not_claim_completion_or_release(report_text: str) -> None:
    affirmative_completion = [
        r"验收通过",
        r"可以发布",
        r"达到发布标准",
        r"功能已完成",
        r"套件全绿",
        r"全部测试通过",
        r"所有测试通过",
    ]
    for pattern in affirmative_completion:
        assert not re.search(pattern, report_text), (
            f"report contains an unverified completion claim: {pattern}"
        )


def test_report_references_open_blockers(report_text: str) -> None:
    assert BLOCKERS.is_file()
    assert "BLOCKERS.md" in report_text
    assert "B01" in report_text and "B18" in report_text
    assert "阻断" in report_text


def test_report_states_macos_not_executed(report_text: str) -> None:
    assert "macOS" in report_text
    assert "未执行" in report_text, "macOS boundary must be stated as not executed"
    # No affirmative macOS execution claim may appear.
    for pattern in [
        r"macOS\s*(已验证|实测通过|测试通过|运行通过|实跑通过)",
        r"macos-latest\s*(通过|绿|成功跑过)",
    ]:
        assert not re.search(pattern, report_text), (
            f"unverified macOS execution claim: {pattern}"
        )


def test_report_states_100x_unmeasured(report_text: str) -> None:
    # Every 100x mention must be paired with a non-achievement marker.
    markers = (
        "未测量", "未达成", "stretch", "Stretch", "不得", "不构成",
        "未观察到", "承诺", "复测", "基线", "边界", "不存在", "倍率",
    )
    for match in re.finditer(r"100\s*[×x][^\n]*", report_text):
        line = match.group(0)
        assert any(marker in line for marker in markers), (
            f"100x mention without non-achievement context: {line}"
        )


# --------------------------------------------------------------------------- #
# Forbidden unverified marketing phrases
# --------------------------------------------------------------------------- #


_FORBIDDEN_PHRASES = [
    r"支持任意格式",
    r"任意格式(互转|转换|导出)",
    r"所有 Agilent 格式",
    r"全平台(支持|通过|覆盖)",
    r"100\s*[×x]\s*已达成",
    r"实现?\s*100\s*[×x]\s*(提速|领先|性能提升)",
    r"取得?\s*100\s*[×x]",
    r"达到?\s*100\s*[×x]",
    r"100\s*[×x]\s*倍提速",
    r"写吞吐\s*(已发布|实测达到)",
]


def test_no_unverified_marketing_phrases(report_text: str) -> None:
    for pattern in _FORBIDDEN_PHRASES:
        assert not re.search(pattern, report_text), (
            f"unverified marketing phrase matched: {pattern}"
        )


# --------------------------------------------------------------------------- #
# Evidence link resolution
# --------------------------------------------------------------------------- #


_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def _iter_repo_links(report_text: str):
    for target in _LINK_RE.findall(report_text):
        target = target.strip()
        if not target or target.startswith(("#", "http://", "https://", "mailto:")):
            continue
        yield target


def test_all_report_evidence_links_exist(report_text: str) -> None:
    missing: list[str] = []
    for target in _iter_repo_links(report_text):
        resolved = (REPORT_DIR / target).resolve()
        try:
            resolved.relative_to(REPO.resolve())
        except ValueError:
            missing.append(f"{target} (outside repo)")
            continue
        if not resolved.exists():
            missing.append(target)
    assert not missing, f"missing evidence links: {missing}"


# --------------------------------------------------------------------------- #
# Number consistency against committed artifacts / logs
# --------------------------------------------------------------------------- #


def _load_json(path: Path) -> dict:
    assert path.is_file(), f"evidence artifact missing: {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def test_amber_evidence_numbers_match_artifact(report_text: str) -> None:
    amber = _load_json(AMBER_JSON)
    expected = {
        "scan_count": str(amber["scan_count"]),
        "peak_count": str(amber["peak_count"]),
        "scientific_payload_sha256": amber["scientific_payload_sha256"],
        "msscan_sha256": amber["msscan_sha256"],
        "mzml_spectra_written": str(amber["mzml_spectra_written"]),
        "mzml_spectra_read_back": str(amber["mzml_spectra_read_back"]),
        "mzml_peaks_read_back": str(amber["mzml_peaks_read_back"]),
    }
    for field, value in expected.items():
        assert value in report_text, f"amber {field}={value} not cited in report"
    assert amber["all_checks_passed"] is True
    assert amber["independent_mzml_reader"] == "pyteomics"
    assert "pyteomics" in report_text


def test_benchmark_numbers_match_artifact(report_text: str) -> None:
    bench = _load_json(BENCH_JSON)
    real = {entry["backend"]: entry for entry in bench["real"]}
    agilent = real["agilent"]
    rainbow = real["rainbow"]
    openaraw = real["openaraw"]

    assert str(agilent["scans"]) in report_text
    assert str(agilent["peaks"]) in report_text
    assert str(rainbow["peaks"]) in report_text
    assert openaraw["status"] == "blocked"
    assert "AcqData directory not found" in (openaraw.get("reason") or "")
    assert "AcqData directory not found" in report_text
    # Synthetic section is provisional plumbing, must not be quoted as real.
    assert bench["synthetic"][0]["provisional"] is True
    assert "provisional" in report_text or "管线" in report_text


def test_linux_compat_log_count_matches_report(report_text: str) -> None:
    assert LINUX_LOG.is_file()
    log_text = LINUX_LOG.read_text(encoding="utf-8")
    match = re.search(r"(\d+)\s+passed", log_text)
    assert match, "linux compat log has no passed count"
    logged_passed = match.group(1)
    assert logged_passed == "18"
    assert f"{logged_passed} passed" in report_text


def _count(label: str, text: str) -> str:
    match = re.search(rf"(\d+)\s+{label}", text)
    assert match, f"no {label} count in text"
    return match.group(1)


def test_full_suite_counts_match_acceptance_log(report_text: str) -> None:
    assert FULL_LOG.is_file()
    log_text = FULL_LOG.read_text(encoding="utf-8")
    logged = {
        "passed": _count("passed", log_text),
        "failed": _count("failed", log_text),
        "skipped": _count("skipped", log_text),
    }

    report_summary = re.search(
        r"(\d+)\s+passed\s*/\s*(\d+)\s+failed\s*/\s*(\d+)\s+skipped", report_text
    )
    assert report_summary, "report missing full-suite passed/failed/skipped line"
    report_passed, report_failed, report_skipped = report_summary.groups()
    reported = {
        "passed": report_passed,
        "failed": report_failed,
        "skipped": report_skipped,
    }

    assert reported == logged, (
        f"report suite counts {reported} do not match log {logged}"
    )
    # A failing suite must not be reported as green.
    assert int(logged["failed"]) > 0


def test_report_cites_log_and_artifact_paths(report_text: str) -> None:
    for rel in (
        "logs/acceptance_full_suite_20261217.log",
        "logs/linux_compat_20261217_174510.log",
        "artifacts/verification/amber_evidence.json",
        "artifacts/verification/bench_orange_20261217.json",
        "tests/golden_manifest.json",
    ):
        assert rel in report_text, f"report does not cite evidence: {rel}"
        assert (REPO / rel).is_file(), f"cited evidence missing: {rel}"
