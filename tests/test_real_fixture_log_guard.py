"""F-01 redteam: guard the real-fixture pytest log against broad silent skips.

Ownership and boundary
----------------------
This suite exercises the standalone guard ``scripts/check_real_fixture_log.py``.
It does **not** edit the workflow files, run pytest, download fixtures, or
touch the network. Logs are either the committed Linux rehearsal log
(``logs/real_fixture_ci_rehearsal.log``) or synthetic fixtures written into
``tmp_path``.

Contract under test
-------------------
* Real-target ``passed`` must reach the pinned floor (54, the fixture-only
  Linux rehearsal baseline); a near-all-skip / backend-missing run fails the guard.
* ``skipped`` stays within the fixed budget (4) and every skip must match the
  opt-in whitelist (large/secondary ``green.D`` cases behind
  ``AGILENT_RAW_SAMPLE_INCLUDE_ALL``). Reader/oracle/bundle-missing skips are
  never whitelisted.
* ``failed`` / collection ``errors`` also fail the guard; a truncated log
  with no summary counters is rejected, not treated as a clean pass.

No test is ``xfail`` or skipped.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUARD_SCRIPT = ROOT / "scripts" / "check_real_fixture_log.py"
REHEARSAL_LOG = ROOT / "logs" / "real_fixture_ci_rehearsal.log"


def _load_guard() -> Any:
    spec = importlib.util.spec_from_file_location("check_real_fixture_log", GUARD_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register before exec so dataclasses can resolve cls.__module__.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def guard():
    return _load_guard()


# --------------------------------------------------------------------------- #
# Parser units
# --------------------------------------------------------------------------- #


def test_summary_counts_are_extracted_in_any_order(guard) -> None:
    summary = guard.parse_summary("1 failed, 46 passed in 2.84s")
    assert summary.passed == 46
    assert summary.failed == 1
    assert summary.skipped == 0
    assert summary.errors == 0
    assert summary.present is True


def test_summary_missing_tokens_default_to_zero(guard) -> None:
    summary = guard.parse_summary("58 passed, 4 skipped, 2837 warnings in 145.52s")
    assert summary.passed == 58
    assert summary.skipped == 4
    assert summary.failed == 0
    assert summary.errors == 0


def test_summary_errors_plural_and_present_flag(guard) -> None:
    summary = guard.parse_summary("2 errors in 0.5s")
    assert summary.errors == 2
    assert summary.present is True


def test_empty_log_has_no_present_summary(guard) -> None:
    summary = guard.parse_summary("")
    assert summary.present is False
    assert summary.passed == 0 and summary.skipped == 0


def test_skip_lines_parse_both_location_forms(guard) -> None:
    text = (
        "SKIPPED [4] tests/test_real_samples.py:240: amber is non-default "
        "(large/secondary); enable with AGILENT_RAW_SAMPLE_INCLUDE_ALL=1\n"
        "SKIPPED tests/test_x.py::test_y - uniconvert reader not importable\n"
    )
    nodes = guard.parse_skips(text)
    assert len(nodes) == 2
    grouped, plain = nodes
    assert grouped.count == 4
    assert grouped.file == "tests/test_real_samples.py"
    assert plain.location == "tests/test_x.py::test_y"
    assert plain.file == "tests/test_x.py"
    assert "not importable" in plain.reason


# --------------------------------------------------------------------------- #
# Whitelist units
# --------------------------------------------------------------------------- #


def test_opt_in_large_sample_is_whitelisted(guard) -> None:
    node = guard.SkipNode(
        location="tests/test_real_samples.py:240",
        file="tests/test_real_samples.py",
        reason="green-chemstation-multi-ms is non-default (large/secondary); "
        "enable with AGILENT_RAW_SAMPLE_INCLUDE_ALL=1",
        count=4,
    )
    assert guard.is_whitelisted(node) is True


@pytest.mark.parametrize(
    "reason",
    [
        "project reader uniconvert not importable: No module named 'uniconvert'",
        "bundle amber.D incomplete; missing: AcqData/MSPeak.bin",
        "rainbow oracle not installed: ModuleNotFoundError",
        "committed real fixtures are not present",
        "standalone channel absent: MSPeak",
    ],
)
def test_backend_missing_reasons_are_not_whitelisted(guard, reason: str) -> None:
    node = guard.SkipNode(
        location="tests/test_real_samples.py:230",
        file="tests/test_real_samples.py",
        reason=reason,
        count=1,
    )
    assert guard.is_whitelisted(node) is False


# --------------------------------------------------------------------------- #
# Positive: committed fixture-only Linux rehearsal 54 passed / 4 skipped
# --------------------------------------------------------------------------- #


def test_committed_rehearsal_log_passes_guard(guard) -> None:
    if not REHEARSAL_LOG.is_file():
        pytest.skip("historical rehearsal log is archived outside the public source tree")
    summary = guard.parse_summary(REHEARSAL_LOG.read_text(encoding="utf-8"))
    assert summary.passed == 54
    assert summary.skipped == 4
    assert summary.failed == 0 and summary.errors == 0

    skips = guard.parse_skips(REHEARSAL_LOG.read_text(encoding="utf-8"))
    assert len(skips) == 1
    assert skips[0].count == 4
    assert guard.is_whitelisted(skips[0]) is True

    violations = guard.evaluate(summary, skips)
    assert violations == []


def test_cli_accepts_rehearsal_log(guard) -> None:
    if not REHEARSAL_LOG.is_file():
        pytest.skip("historical rehearsal log is archived outside the public source tree")
    assert guard.main([str(REHEARSAL_LOG)]) == 0


def test_defaults_are_pinned_to_rehearsal_baseline(guard) -> None:
    assert guard.DEFAULT_MIN_PASSED == 54
    assert guard.DEFAULT_MAX_SKIPPED == 4


# --------------------------------------------------------------------------- #
# Negative fixtures
# --------------------------------------------------------------------------- #


def _write_log(tmp_path: Path, name: str, text: str) -> Path:
    log = tmp_path / name
    log.write_text(text, encoding="utf-8")
    return log


def test_backend_missing_all_skip_fails(guard, tmp_path: Path) -> None:
    """0 passed / 12 skipped: reader or bundle absent must not look green."""
    log = _write_log(
        tmp_path,
        "all-skip.log",
        "SKIPPED [12] tests/test_real_samples.py:230: sample not present: /x\n"
        "0 passed, 12 skipped in 1.0s\n",
    )
    summary = guard.parse_summary(log.read_text())
    skips = guard.parse_skips(log.read_text())
    violations = guard.evaluate(summary, skips)

    assert any("below floor 54" in v for v in violations)
    assert any("exceeds fixed budget 4" in v for v in violations)
    assert any("non-whitelisted skip" in v for v in violations)
    assert guard.main([str(log)]) == 1


def test_new_unexpected_skip_fails(guard, tmp_path: Path) -> None:
    """4 whitelisted opt-in skips plus one new readback skip must be rejected."""
    log = _write_log(
        tmp_path,
        "new-skip.log",
        "SKIPPED [4] tests/test_real_samples.py:240: amber is non-default "
        "(large/secondary); enable with AGILENT_RAW_SAMPLE_INCLUDE_ALL=1\n"
        "SKIPPED tests/test_real_output_readback.py::test_readback - "
        "uniconvert reader package not importable\n"
        "58 passed, 5 skipped in 1.0s\n",
    )
    summary = guard.parse_summary(log.read_text())
    skips = guard.parse_skips(log.read_text())
    violations = guard.evaluate(summary, skips)

    assert any("non-whitelisted skip" in v and "test_readback" in v for v in violations)
    assert any("exceeds fixed budget 4" in v for v in violations)
    assert guard.main([str(log)]) == 1


def test_failed_real_target_fails_guard(guard, tmp_path: Path) -> None:
    log = _write_log(
        tmp_path,
        "failed.log",
        "50 passed, 1 failed, 3 skipped in 1.0s\n",
    )
    summary = guard.parse_summary(log.read_text())
    violations = guard.evaluate(summary, guard.parse_skips(log.read_text()))
    assert any("1 test(s) failed" in v for v in violations)
    assert guard.main([str(log)]) == 1


def test_truncated_log_without_summary_fails(guard, tmp_path: Path) -> None:
    log = _write_log(tmp_path, "truncated.log", "..........\nNo summary here\n")
    summary = guard.parse_summary(log.read_text())
    violations = guard.evaluate(summary, [])
    assert any("no pytest summary counters" in v for v in violations)
    assert guard.main([str(log)]) == 1


def test_missing_log_file_exits_2(guard, tmp_path: Path) -> None:
    assert guard.main([str(tmp_path / "does-not-exist.log")]) == 2
