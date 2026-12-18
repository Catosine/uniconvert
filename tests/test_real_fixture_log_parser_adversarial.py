"""F-01 adversarial red-team: parser/guard hardening for the real-fixture log.

Scope (independent review, kept separate from the implementer)
--------------------------------------------------------------
This suite targets the standalone guard ``scripts/check_real_fixture_log.py``
only. It does **not** modify the parser, its implementation tests, the
workflow, or any fixture; no test is ``xfail``-ed or skipped. Logs are
synthetic strings written into ``tmp_path`` (or the rehearsal baseline where a
locked anchor is needed).

Adversarial surfaces exercised here
-----------------------------------
* Multiple terminal summary blocks (a stale green block logged before the
  real red block).
* A prefix line / traceback / skip reason that quotes the pinned baseline
  ``54 passed, 4 skipped`` before the live summary.
* Pseudo-terminal suffixes: ANSI escape codes splitting a counter token,
  carriage-return overwritten progress lines, and counters quoted inside
  traceback text or skip reasons.
* Truncation: summary line cut mid-token; skip section cut after counters.
* Repeated ``passed`` / ``skipped`` counters across more than one block.
* Sum inconsistency: summary counter vs. grouped node count; counter vs.
  total parsed nodes when a non-whitelisted node is also present.
* Extra non-whitelisted skips, including a reason that quotes a whitelist
  marker while describing a backend-missing condition.
* Failure logs: ``failed``, collection ``errors``, and the unguarded
  ``xpassed`` state.

Contract under test
--------------------
The guard must treat the **last** coherent pytest summary as authoritative,
extract counters only from terminal summary lines, reject an incomplete or
unparseable summary instead of filling missing tokens with zero, and never
whitelist a skip whose reason merely quotes a marker.

Locked-correct cases assert behavior that already holds; defect cases encode
the required contract and currently fail. Current pass/fail status is tracked
in ``docs/REAL_FIXTURE_PARSER_ADVERSARIAL.md``.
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

WL_REASON = (
    "green-chemstation-multi-ms is non-default (large/secondary); "
    "enable with AGILENT_RAW_SAMPLE_INCLUDE_ALL=1"
)


def _load_guard() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_real_fixture_log_adversarial", GUARD_SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def guard() -> Any:
    return _load_guard()


def _write_log(tmp_path: Path, name: str, text: str) -> Path:
    log = tmp_path / name
    log.write_text(text, encoding="utf-8")
    return log


def _evaluate(guard: Any, text: str) -> tuple[Any, list[Any], list[str]]:
    summary = guard.parse_summary(text)
    skips = guard.parse_skips(text)
    return summary, skips, guard.evaluate(summary, skips)


# --------------------------------------------------------------------------- #
# A. Locked-correct behavior (already holds; regression anchors)
# --------------------------------------------------------------------------- #


def test_clean_rehearsal_shape_passes_guard(guard: Any, tmp_path: Path) -> None:
    text = (
        f"SKIPPED [4] tests/test_real_samples.py:230: {WL_REASON}\n"
        "58 passed, 4 skipped, 2837 warnings in 145.52s\n"
    )
    _, _, violations = _evaluate(guard, text)
    assert violations == []
    log = _write_log(tmp_path, "clean.log", text)
    assert guard.main([str(log)]) == 0


def test_committed_rehearsal_log_still_passes(guard: Any) -> None:
    if not REHEARSAL_LOG.is_file():
        pytest.skip("historical rehearsal log is archived outside the public source tree")
    text = REHEARSAL_LOG.read_text(encoding="utf-8")
    summary, skips, violations = _evaluate(guard, text)
    assert summary.passed == 54 and summary.skipped == 4
    assert summary.failed == 0 and summary.errors == 0
    assert len(skips) == 1 and skips[0].count == 4
    assert guard.is_whitelisted(skips[0]) is True
    assert violations == []


def test_failure_log_with_failed_count_fails_guard(
    guard: Any, tmp_path: Path
) -> None:
    text = "50 passed, 1 failed, 3 skipped in 1.0s\n"
    _, _, violations = _evaluate(guard, text)
    assert any("test(s) failed" in v for v in violations)
    log = _write_log(tmp_path, "failed.log", text)
    assert guard.main([str(log)]) == 1


def test_collection_errors_fail_guard(guard: Any, tmp_path: Path) -> None:
    text = "28 passed, 2 errors in 0.5s\n"
    _, _, violations = _evaluate(guard, text)
    assert any("collection/setup error" in v for v in violations)
    log = _write_log(tmp_path, "errors.log", text)
    assert guard.main([str(log)]) == 1


def test_skip_budget_overflow_rejected(guard: Any, tmp_path: Path) -> None:
    text = "58 passed, 5 skipped in 1.0s\n"
    _, _, violations = _evaluate(guard, text)
    assert any("exceeds fixed budget 4" in v for v in violations)
    log = _write_log(tmp_path, "budget.log", text)
    assert guard.main([str(log)]) == 1


def test_non_whitelisted_file_rejected_even_with_marker_reason(
    guard: Any,
) -> None:
    """The whitelist reason marker must not escape the whitelisted file."""
    node = guard.SkipNode(
        location="tests/test_real_output_readback.py::test_readback",
        file="tests/test_real_output_readback.py",
        reason=WL_REASON,
        count=1,
    )
    assert guard.is_whitelisted(node) is False


def test_backend_missing_reason_in_whitelisted_file_rejected(guard: Any) -> None:
    node = guard.SkipNode(
        location="tests/test_real_samples.py:230",
        file="tests/test_real_samples.py",
        reason="uniconvert reader package not importable",
        count=1,
    )
    assert guard.is_whitelisted(node) is False


def test_counter_vs_grouped_node_count_mismatch_reported(guard: Any) -> None:
    """Summary says 4 skipped; the grouped skip node accounts for 5."""
    text = (
        f"SKIPPED [5] tests/test_real_samples.py:230: {WL_REASON}\n"
        "58 passed, 4 skipped in 1.0s\n"
    )
    _, _, violations = _evaluate(guard, text)
    assert any("counter=4" in v and "account for 5" in v for v in violations)


def test_two_grouped_nodes_overcount_is_reported(guard: Any) -> None:
    text = (
        f"SKIPPED [4] tests/test_real_samples.py:230: {WL_REASON}\n"
        f"SKIPPED [4] tests/test_real_samples.py:240: {WL_REASON}\n"
        "58 passed, 4 skipped in 1.0s\n"
    )
    _, _, violations = _evaluate(guard, text)
    assert any("counter=4" in v and "account for 8" in v for v in violations)


def test_no_counter_present_in_truncated_log_rejected(
    guard: Any, tmp_path: Path
) -> None:
    text = "..........\nNo summary here\n"
    summary, _, violations = _evaluate(guard, text)
    assert summary.present is False
    assert any("no pytest summary counters" in v for v in violations)
    log = _write_log(tmp_path, "truncated.log", text)
    assert guard.main([str(log)]) == 1


def test_skip_section_cut_after_counters_reported_as_mismatch(
    guard: Any, tmp_path: Path
) -> None:
    """Counters say 4 skipped but the short-summary section was cut off."""
    text = "58 passed, 4 skipped in 1.0s\n"
    _, _, violations = _evaluate(guard, text)
    assert any("counter=4" in v and "account for 0" in v for v in violations)
    log = _write_log(tmp_path, "cut-skips.log", text)
    assert guard.main([str(log)]) == 1


# --------------------------------------------------------------------------- #
# B. Multiple summary blocks; prefix quoting the pinned 54/4 baseline
# --------------------------------------------------------------------------- #


def test_latest_summary_block_wins_over_stale_earlier_block(
    guard: Any, tmp_path: Path
) -> None:
    """A stale green block logged before the real red block must not mask it.

    The earlier block carries the whitelisted skip and the pinned green
    counters; the later block is the actual run: 0 passed, 12 skipped. The
    guard must reject the log.
    """
    text = (
        "=========================== short test summary info ============================\n"
        f"SKIPPED [4] tests/test_real_samples.py:230: {WL_REASON}\n"
        "58 passed, 4 skipped in 1.0s\n"
        "=========================== short test summary info ============================\n"
        "0 passed, 12 skipped in 1.0s\n"
    )
    summary, _, violations = _evaluate(guard, text)
    # Contract: the live (latest) block is authoritative.
    assert summary.passed == 0, "stale earlier summary counters leaked through"
    assert summary.skipped == 12
    assert violations, "real red block was masked by the stale green block"
    log = _write_log(tmp_path, "two-blocks.log", text)
    assert guard.main([str(log)]) == 1


def test_prefix_baseline_quote_is_not_treated_as_live_summary(
    guard: Any, tmp_path: Path
) -> None:
    """A comment/line quoting the rehearsal 54/4 baseline must not count.

    The prefix quotes the pinned baseline; the whitelisted skip line belongs
    to that earlier quote; the actual run reports 0 passed, 12 skipped.
    """
    text = (
        "# Rehearsal baseline: 54 passed, 4 skipped "
        "(AGILENT_RAW_SAMPLE_INCLUDE_ALL unset)\n"
        f"SKIPPED [4] tests/test_real_samples.py:230: {WL_REASON}\n"
        "0 passed, 12 skipped in 1.0s\n"
    )
    summary, _, violations = _evaluate(guard, text)
    assert summary.passed == 0, "baseline quote was read as live counters"
    assert summary.skipped == 12
    assert violations, "baseline quote masked the real red run"
    log = _write_log(tmp_path, "prefix-quote.log", text)
    assert guard.main([str(log)]) == 1


def test_repeated_counters_do_not_mix_across_blocks(guard: Any) -> None:
    """Counters must come from one coherent block, not first-match per token.

    First block: 58 passed, 12 skipped. Second block: 46 passed, 4 skipped.
    A latest-wins parser reports 46 passed / 4 skipped; a per-token first-match
    parser reports 58 passed / 12 skipped.
    """
    text = (
        "58 passed, 12 skipped in 1.0s\n"
        "46 passed, 4 skipped in 2.0s\n"
    )
    summary = guard.parse_summary(text)
    assert summary.passed == 46, "passed counter taken from the earlier block"
    assert summary.skipped == 4, "skipped counter taken from the earlier block"


# --------------------------------------------------------------------------- #
# C. Pseudo-terminal suffixes: ANSI escapes, CR overwrite, quoted counters
# --------------------------------------------------------------------------- #


def test_counter_tokens_quoted_in_skip_reason_do_not_pollute_summary(
    guard: Any,
) -> None:
    """Numbers inside a skip reason must not feed the summary counters."""
    text = (
        f"SKIPPED tests/test_x.py::test_y - expected 58 passed, 4 skipped\n"
        "46 passed, 4 skipped in 1.0s\n"
    )
    summary = guard.parse_summary(text)
    assert summary.passed == 46, "counters were read from the skip reason"
    assert summary.skipped == 4


def test_ansi_escape_between_digit_and_token_is_recovered_or_rejected(
    guard: Any,
) -> None:
    """ANSI-wrapped pytest output must not silently drop a counter.

    Either strip the escape sequence before matching, or mark the summary
    absent. Dropping ``passed`` to zero while ``present`` stays True is not
    acceptable: a half-parsed summary can mask later tokens.
    """
    text = "58\x1b[32m passed\x1b[0m, 4 skipped in 1.0s\n"
    summary = guard.parse_summary(text)
    assert summary.passed == 58, "ANSI escape split the passed counter"
    assert summary.present is True


def test_carriage_return_overwritten_line_uses_last_value(guard: Any) -> None:
    """A CR-overwritten progress line: the last value is what the terminal shows."""
    text = "58 passed, 4 skipped\r0 passed, 12 skipped\n"
    summary = guard.parse_summary(text)
    assert summary.passed == 0, "first value survived a CR overwrite"
    assert summary.skipped == 12


# --------------------------------------------------------------------------- #
# D. Truncation
# --------------------------------------------------------------------------- #


def test_incomplete_skipped_token_is_not_treated_as_clean(
    guard: Any, tmp_path: Path
) -> None:
    """Summary cut mid-token: ``4 sk`` must not default skipped to zero."""
    text = "58 passed, 4 sk\n"
    summary, _, violations = _evaluate(guard, text)
    assert summary.present is False or violations, (
        "incomplete summary was treated as a clean run"
    )
    log = _write_log(tmp_path, "partial-skip.log", text)
    assert guard.main([str(log)]) == 1


def test_incomplete_failed_token_is_not_treated_as_clean(
    guard: Any, tmp_path: Path
) -> None:
    """Summary cut mid-token: ``1 fail`` must not default failed to zero."""
    text = "58 passed, 1 fail\n"
    summary, _, violations = _evaluate(guard, text)
    assert summary.present is False or violations, (
        "incomplete failure token was silently dropped"
    )
    log = _write_log(tmp_path, "partial-fail.log", text)
    assert guard.main([str(log)]) == 1


# --------------------------------------------------------------------------- #
# F. Sum inconsistency: counter vs. total parsed nodes
# --------------------------------------------------------------------------- #


def test_counter_vs_total_parsed_nodes_mismatch_reported_even_with_non_whitelist(
    guard: Any,
) -> None:
    """Counter says 3 skipped; parsed nodes account for only 2 total.

    One whitelisted node (count 1) and one non-whitelisted node (count 1).
    The non-whitelist node is already flagged, but the counter-vs-total
    disagreement must still be reported rather than suppressed.
    """
    text = (
        f"SKIPPED [1] tests/test_real_samples.py:230: {WL_REASON}\n"
        "SKIPPED tests/test_x.py::test_y - reader not importable\n"
        "58 passed, 3 skipped in 1.0s\n"
    )
    _, nodes, violations = _evaluate(guard, text)
    total = sum(node.count for node in nodes)
    assert total == 2
    assert any(
        "counter=3" in v and "parsed" in v.lower()
        or ("account for" in v and "2" in v)
        for v in violations
    ), "counter vs. total parsed node count was not reported"


# --------------------------------------------------------------------------- #
# G. Extra non-whitelisted skips
# --------------------------------------------------------------------------- #


def test_grouped_non_whitelisted_skip_is_flagged(guard: Any, tmp_path: Path) -> None:
    text = (
        "SKIPPED [3] tests/test_x.py::test_y - reader not importable\n"
        "58 passed, 3 skipped in 1.0s\n"
    )
    _, _, violations = _evaluate(guard, text)
    assert any("non-whitelisted skip" in v for v in violations)
    log = _write_log(tmp_path, "grouped-nonwl.log", text)
    assert guard.main([str(log)]) == 1


def test_marker_substring_in_backend_missing_reason_is_not_whitelisted(
    guard: Any,
) -> None:
    """A backend-missing reason that merely quotes the env-var marker stays out.

    The reason describes a missing bundle; the marker appears only as quoted
    context. Substring matching on the marker must not whitelist it.
    """
    node = guard.SkipNode(
        location="tests/test_real_samples.py:230",
        file="tests/test_real_samples.py",
        reason="bundle absent; AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 unset",
        count=1,
    )
    assert guard.is_whitelisted(node) is False, "marker substring whitelisted a backend-missing skip"


# --------------------------------------------------------------------------- #
# H. Failure log states
# --------------------------------------------------------------------------- #


def test_xpassed_is_flagged_as_a_guard_violation(
    guard: Any, tmp_path: Path
) -> None:
    """An expected failure that unexpectedly passed (``xpassed``) is not clean."""
    text = "58 passed, 4 skipped, 1 xpassed in 1.0s\n"
    _, _, violations = _evaluate(guard, text)
    assert any("xpassed" in v.lower() for v in violations), (
        "xpassed was parsed but never evaluated"
    )
    log = _write_log(tmp_path, "xpassed.log", text)
    assert guard.main([str(log)]) == 1


def test_failed_and_errors_coexist_both_reported(guard: Any) -> None:
    text = "40 passed, 1 failed, 1 errors, 3 skipped in 1.0s\n"
    _, _, violations = _evaluate(guard, text)
    assert any("test(s) failed" in v for v in violations)
    assert any("collection/setup error" in v for v in violations)
