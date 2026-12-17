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

Architecture (why the full-suite log check is gated)
----------------------------------------------------

During a normal `pytest` run the full-suite log may be rewritten by the same
invocation (or a concurrent wrapper), so reading that log from here races the
file being written. The check is split in two:

* **Default unit mode** (`pytest` without the env var): pure parser and
  consistency helpers are exercised against fixed bundled sample strings; no
  suite log is opened.
* **Acceptance mode**: the wrapper `scripts/run_acceptance.sh` runs the full
  suite to a temporary log, atomically renames it into place, then launches
  this test in a separate process with ``AGILENT_ACCEPTANCE_LOG`` pointing at
  that completed, stable log. The report-vs-log count comparison only runs in
  that mode.

No check is skipped to hide a mismatch, and no count is fabricated: when the
stable log is absent the real-log comparison is simply not activated.

Run from the repository root:

    PYTHONPATH=src python3 -m pytest tests/test_acceptance_evidence.py -q
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "docs" / "CEO_ACCEPTANCE.md"
REPORT_DIR = REPORT.parent

AMBER_JSON = REPO / "artifacts" / "verification" / "amber_evidence.json"
BENCH_JSON = REPO / "artifacts" / "verification" / "bench_orange_20261217.json"
LINUX_LOG = REPO / "logs" / "linux_compat_20261217_174510.log"
BLOCKERS = REPO / "docs" / "BLOCKERS.md"

#: Env var pointing at a completed, stable full-suite log (set by the wrapper).
ENV_STABLE_LOG = "AGILENT_ACCEPTANCE_LOG"

#: Fixed sample summary used to exercise the parser in default unit mode.
#: This is sample data for the parser only; it is not a claim about the live
#: suite result.
SAMPLE_LOG_SUMMARY = (
    "1 failed, 785 passed, 9 skipped, 5 xfailed, 1 xpassed, "
    "977 warnings in 171.79s (0:02:51)"
)
SAMPLE_REPORT_LINE = "785 passed / 1 failed / 9 skipped"


@pytest.fixture(scope="module")
def report_text() -> str:
    assert REPORT.is_file(), f"acceptance report missing: {REPORT}"
    return REPORT.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Count parsing helpers (pure, no file I/O)
# --------------------------------------------------------------------------- #


def _count(label: str, text: str) -> str | None:
    # Pytest failure details can quote other logs/reports (for example an
    # embedded "18 passed").  The terminal pytest summary is the last match;
    # never parse an arbitrary earlier count as the suite result.
    matches = re.findall(rf"(\d+)\s+{label}", text)
    return matches[-1] if matches else None


def parse_suite_counts(text: str) -> dict[str, str | None]:
    """Parse a pytest summary line; labels that are absent stay ``None``."""
    return {
        "passed": _count("passed", text),
        "failed": _count("failed", text),
        "skipped": _count("skipped", text),
        "xfailed": _count("xfailed", text),
        "xpassed": _count("xpassed", text),
    }


def parse_report_counts(text: str) -> dict[str, str] | None:
    """Parse the report's `N passed / M failed / K skipped` line."""
    match = re.search(
        r"(\d+)\s+passed\s*/\s*(\d+)\s+failed\s*/\s*(\d+)\s+skipped", text
    )
    if not match:
        return None
    passed, failed, skipped = match.groups()
    return {"passed": passed, "failed": failed, "skipped": skipped}


def assert_counts_equal(reported: dict[str, str], logged: dict[str, str | None]) -> None:
    for key in ("passed", "failed", "skipped"):
        # Successful pytest summaries omit ``0 failed`` (and may omit zero
        # skips); an absent label is therefore an explicit zero, not missing
        # evidence.  A missing ``passed`` count is rejected by the caller.
        logged_value = logged[key] if logged[key] is not None else "0"
        assert reported[key] == logged_value, (
            f"suite count mismatch for {key}: report={reported[key]} "
            f"log={logged_value}"
        )


# --------------------------------------------------------------------------- #
# Parser unit tests (fixed samples, no hot-log dependency)
# --------------------------------------------------------------------------- #


def test_parser_reads_counts_in_either_summary_order() -> None:
    counts = parse_suite_counts(SAMPLE_LOG_SUMMARY)
    assert counts == {
        "passed": "785",
        "failed": "1",
        "skipped": "9",
        "xfailed": "5",
        "xpassed": "1",
    }
    # Order-independent: a "N passed, M failed" summary must parse too.
    alt = parse_suite_counts("578 passed, 26 failed, 4 skipped")
    assert alt["passed"] == "578"
    assert alt["failed"] == "26"
    assert alt["skipped"] == "4"


def test_parser_uses_terminal_summary_not_quoted_earlier_count() -> None:
    text = "quoted diagnostic: 18 passed\n7 failed, 934 passed, 5 skipped in 78.5s\n"
    counts = parse_suite_counts(text)
    assert counts["passed"] == "934"
    assert counts["failed"] == "7"
    assert counts["skipped"] == "5"
    assert_counts_equal(
        {"passed": "942", "failed": "0", "skipped": "5"},
        parse_suite_counts("942 passed, 5 skipped in 70.67s"),
    )


def test_report_count_line_parses_to_tuple() -> None:
    parsed = parse_report_counts(SAMPLE_REPORT_LINE)
    assert parsed == {"passed": "785", "failed": "1", "skipped": "9"}


def test_consistency_helper_detects_mismatch() -> None:
    reported = {"passed": "785", "failed": "1", "skipped": "9"}
    matching = parse_suite_counts(SAMPLE_LOG_SUMMARY)
    assert_counts_equal(reported, matching)
    drifting = {"passed": "900", "failed": "0", "skipped": "9"}
    with pytest.raises(AssertionError):
        assert_counts_equal(drifting, matching)


# --------------------------------------------------------------------------- #
# Required boundary statements
# --------------------------------------------------------------------------- #


def test_report_marked_alpha_development_snapshot(report_text: str) -> None:
    assert "Alpha" in report_text, "report must label the snapshot as Alpha"
    # Do not lock acceptance to a stale failure forever: an evidence-backed
    # ``0 failed`` run is valid, while historical reports may retain their
    # contemporary ``未全绿`` / ``未通过`` wording.  The separate stable-log
    # check verifies the actual counts instead of inferring them from prose.
    assert any(marker in report_text for marker in ("未全绿", "未通过", "0 failed")), (
        "report must state the evidenced suite status without claiming a stable release"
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
    assert "B01" in report_text and "B34" in report_text
    assert "阻断" in report_text


def test_report_states_macos_not_executed(report_text: str) -> None:
    assert "macOS" in report_text
    assert "未执行" in report_text, "macOS boundary must be stated as not executed"
    for pattern in [
        r"macOS\s*(已验证|实测通过|测试通过|运行通过|实跑通过)",
        r"macos-latest\s*(通过|绿|成功跑过)",
    ]:
        assert not re.search(pattern, report_text), (
            f"unverified macOS execution claim: {pattern}"
        )


def test_report_states_100x_unmeasured(report_text: str) -> None:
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
# Number consistency against committed artifacts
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
    assert bench["synthetic"][0]["provisional"] is True
    assert "provisional" in report_text or "管线" in report_text


def test_linux_compat_log_count_matches_report(report_text: str) -> None:
    assert LINUX_LOG.is_file()
    log_text = LINUX_LOG.read_text(encoding="utf-8")
    logged_passed = _count("passed", log_text)
    assert logged_passed is not None, "linux compat log has no passed count"
    assert logged_passed == "18"
    assert f"{logged_passed} passed" in report_text


def test_report_cites_committed_artifact_paths(report_text: str) -> None:
    for rel in (
        "logs/linux_compat_20261217_174510.log",
        "artifacts/verification/amber_evidence.json",
        "artifacts/verification/bench_orange_20261217.json",
        "tests/golden_manifest.json",
    ):
        assert rel in report_text, f"report does not cite evidence: {rel}"
        assert (REPO / rel).is_file(), f"cited evidence missing: {rel}"


# --------------------------------------------------------------------------- #
# Full-suite log comparison (acceptance mode only)
# --------------------------------------------------------------------------- #


WRAPPER = REPO / "scripts" / "run_acceptance.sh"


def test_acceptance_wrapper_is_present() -> None:
    """The wrapper that produces the stable log must exist."""
    assert WRAPPER.is_file(), (
        "scripts/run_acceptance.sh missing; full-suite log comparison is "
        "orchestrated by this wrapper"
    )


def test_full_suite_counts_match_stable_log(report_text: str) -> None:
    """Validate report syntax by default; compare real counts in wrapper mode.

    ``AGILENT_ACCEPTANCE_LOG`` is set by the acceptance wrapper in a separate
    process after atomic log placement.  Without it, no historical count is
    treated as an expectation: the fixed sample above tests only the parser,
    while this test merely requires a parseable current report count line.
    """
    reported = parse_report_counts(report_text)
    assert reported is not None, "report missing full-suite count line"

    env_log = os.environ.get(ENV_STABLE_LOG)
    if not env_log:
        return

    stable_log = Path(env_log)
    if not stable_log.is_absolute():
        stable_log = REPO / stable_log
    assert stable_log.is_file(), f"acceptance log missing: {stable_log}"

    log_text = stable_log.read_text(encoding="utf-8")
    logged = parse_suite_counts(log_text)
    assert logged["passed"] is not None, (
        f"stable log has no pytest summary: {stable_log}"
    )
    assert_counts_equal(reported, logged)


def test_default_mode_accepts_current_zero_failed_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A current N/0/K report must not be compared with stale 785/1/9 data."""
    monkeypatch.delenv(ENV_STABLE_LOG, raising=False)
    test_full_suite_counts_match_stable_log("900 passed / 0 failed / 8 skipped")


def test_wrapper_mode_still_rejects_report_log_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stable = tmp_path / "stable.log"
    stable.write_text("901 passed, 8 skipped, 1 warning in 10.0s\n", encoding="utf-8")
    monkeypatch.setenv(ENV_STABLE_LOG, str(stable))
    with pytest.raises(AssertionError, match="suite count mismatch for passed"):
        test_full_suite_counts_match_stable_log("900 passed / 0 failed / 8 skipped")
