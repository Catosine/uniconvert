#!/usr/bin/env python3
"""F-01 guard: fail the real-fixture job when backends silently skip broadly.

Problem (F-01, still open)
--------------------------
The real-fixture workflow decodes committed Agilent bundles and reads the
exports back. When a reader backend, oracle dependency, or bundle is missing,
pytest reports the affected cases as ``SKIPPED`` rather than ``FAILED``; a
run can then look green while almost nothing was actually exercised. This
script parses the terminal pytest summary of that job and rejects a log when
any of the following hold:

* ``passed`` is below the pinned floor (real targets were not exercised);
* ``skipped`` exceeds the fixed budget, or a skip sits outside the opt-in
  whitelist;
* the run recorded ``failed``, collection/setup ``errors``, or an
  unguarded ``xpassed``;
* the summary counters disagree with the nodes listed in the short summary
  section (or with the collected total, when that is printed);
* no coherent pytest summary line could be parsed at all (an empty,
  truncated, or half-parsed log is never treated as a pass).

Parser contract (hardened against the adversarial red team)
-------------------------------------------------------------
* Counters are extracted from the **last coherent terminal pytest summary
  line** only. Earlier blocks, prefix comments, tracebacks, skip reasons, and
  prose that merely quotes the pinned baseline never feed the counters.
* A terminal summary line must carry a result counter *and* a trailing
  duration (``in 1.0s``); a line cut mid-token (``4 sk``, ``1 fail``) does
  not match and is rejected as truncated instead of filling a missing token
  with zero.
* ANSI escape sequences are stripped before matching; carriage-return
  overwritten progress lines resolve to the last ``\\r``-segment.
* ``xfailed`` is an explicit, accepted policy state; ``xpassed`` (an expected
  failure that unexpectedly passed) is always a violation.

Whitelist
---------
The only skips allowed by default are the explicitly opt-in large/secondary
``green.D`` cases in ``tests/test_real_samples.py``, skipped unless
``AGILENT_RAW_SAMPLE_INCLUDE_ALL=1`` is set. Every other skip reason -- reader
package not importable, backend/oracle not installed, bundle absent, manifest
missing, evidence JSON absent, etc. -- is treated as a backend-missing signal
and fails the guard.

The whitelist matches on **file + affirmative reason marker**, not on a source
line number, because line numbers drift between snapshots. A reason that only
quotes the env-var marker while describing a backend-missing condition is
never whitelisted.

Usage
-----
From the repository root::

    python scripts/check_real_fixture_log.py <pytest-log>

Exit codes: ``0`` guard satisfied; ``1`` guard violation; ``2`` usage / I/O
error (log unreadable). The script is stdlib-only and does not run pytest,
download fixtures, or touch the network.
"""
from __future__ import annotations

import argparse
import dataclasses
import re
import sys
from pathlib import Path

# Pinned to the fixture-only Linux real-fixture rehearsal with the marker
# filter ``-m 'not external and not slow'``: 54 passed, 4 skipped, 6
# deselected (logs/real_fixture_ci_rehearsal.log). The runner provisions only
# the four public bundles; unsupplied external corpus cases are deselected by
# the marker, not counted as skips. Raising the floor or the skip budget here
# is a deliberate policy change, not a quiet relaxation.
DEFAULT_MIN_PASSED = 54
DEFAULT_MAX_SKIPPED = 4

#: xfailed (expected failure) is an explicit accepted policy state.
ALLOW_XFAILED = True

_RESULT_TOKENS: dict[str, re.Pattern[str]] = {
    "passed": re.compile(r"(\d+)\s+passed\b"),
    "skipped": re.compile(r"(\d+)\s+skipped\b"),
    "failed": re.compile(r"(\d+)\s+failed\b"),
    "errors": re.compile(r"(\d+)\s+errors?\b"),
    "xfailed": re.compile(r"(\d+)\s+xfailed\b"),
    "xpassed": re.compile(r"(\d+)\s+xpassed\b"),
}

#: A terminal summary line ends with a duration: ``in 145.52s`` / ``in 0:02:25``.
_DURATION_RE = re.compile(r"\bin\s+\d+(?::\d{2})?(?:\.\d+)?s\b")
_COLLECTED_RE = re.compile(r"\bcollected\s+(\d+)\s+items?\b")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

#: A SKIPPED short-summary line looks like either:
#   SKIPPED [4] tests/test_real_samples.py:230: <reason>
#   SKIPPED tests/test_x.py::test_y - <reason>
_SKIPPED_RE = re.compile(r"^\s*SKIPPED\s*(?:\[(\d+)\])?\s+(\S.*?)\s*$")


@dataclasses.dataclass(frozen=True)
class Summary:
    """Parsed pytest terminal counters. ``present`` marks a real summary line."""

    passed: int = 0
    skipped: int = 0
    failed: int = 0
    errors: int = 0
    xfailed: int = 0
    xpassed: int = 0
    collected: int | None = None
    present: bool = False
    raw_line: str | None = None


@dataclasses.dataclass(frozen=True)
class SkipNode:
    """One skipped case (or a ``[n]`` grouped skip) from the short summary."""

    location: str
    file: str
    reason: str
    count: int


@dataclasses.dataclass(frozen=True)
class WhitelistRule:
    file_suffix: str
    reason_regex: re.Pattern[str]


#: Opt-in large/secondary samples only. Affirmative marker phrase, not line
#: number. The standalone env-var name is deliberately NOT an alternation: a
#: backend-missing reason that merely quotes the variable must not match.
WHITELIST: tuple[WhitelistRule, ...] = (
    WhitelistRule(
        file_suffix="tests/test_real_samples.py",
        reason_regex=re.compile(r"non-default\s*\(large/secondary\)"),
    ),
)


def _location_file(location: str) -> str:
    """Reduce ``tests/test_x.py:230`` / ``tests/test_x.py::test_y`` to a path."""
    path = location.split("::", 1)[0]
    if re.search(r":\d+$", path):
        path = path.rsplit(":", 1)[0]
    return path


def _clean_line(line: str) -> tuple[str, bool]:
    """Strip ANSI escapes and resolve a carriage-return overwrite.

    A ``\\r``-overwritten progress line keeps only the segment the terminal
    displays last; ANSI color wraps around a token are removed before the
    grammar match. Returns ``(line, had_cr)`` so the caller can treat a
    progress overwrite as a terminal status line.
    """
    had_cr = "\r" in line
    line = _ANSI_RE.sub("", line)
    if had_cr:
        line = line.rsplit("\r", 1)[-1]
    return line.strip(), had_cr


def _match_summary_line(line: str, had_cr: bool = False) -> dict[str, int] | None:
    """Return counters if ``line`` is one coherent terminal summary line.

    Returns ``None`` for prose, tracebacks, skip reasons, warning blocks, and
    truncated/half-parsed lines. Every counter is read from this single line;
    no token may leak from another block. A normal summary line must carry a
    trailing duration; a ``\\r``-overwritten progress line is accepted on its
    complete result tokens alone.
    """
    if not had_cr and not _DURATION_RE.search(line):
        return None
    counts: dict[str, int] = {}
    matched = False
    for field, pattern in _RESULT_TOKENS.items():
        match = pattern.search(line)
        if match:
            counts[field] = int(match.group(1))
            matched = True
    if not matched:
        return None
    return counts


def parse_summary(text: str) -> Summary:
    """Extract counters from the last coherent terminal pytest summary line.

    Scans resolved lines bottom-up and treats the first qualifying line
    encountered as the authoritative summary. A missing result token defaults
    to zero only once a complete summary line has matched; an incomplete or
    absent summary leaves ``present`` False.
    """
    last_counts: dict[str, int] | None = None
    last_line: str | None = None
    collected: int | None = None

    for raw_line in reversed(text.split("\n")):
        line, had_cr = _clean_line(raw_line)
        if not line:
            continue
        counts = _match_summary_line(line, had_cr)
        if counts is not None:
            last_counts = counts
            last_line = line
            collected_match = _COLLECTED_RE.search(line)
            collected = int(collected_match.group(1)) if collected_match else None
            break
        collected_match = _COLLECTED_RE.search(line)
        if collected_match and collected is None:
            collected = int(collected_match.group(1))

    if last_counts is None:
        return Summary(present=False, collected=collected, raw_line=None)

    return Summary(
        passed=last_counts.get("passed", 0),
        skipped=last_counts.get("skipped", 0),
        failed=last_counts.get("failed", 0),
        errors=last_counts.get("errors", 0),
        xfailed=last_counts.get("xfailed", 0),
        xpassed=last_counts.get("xpassed", 0),
        collected=collected,
        present=True,
        raw_line=last_line,
    )


def parse_skips(text: str) -> list[SkipNode]:
    """Parse ``SKIPPED`` lines from the short test summary info section."""
    nodes: list[SkipNode] = []
    for raw_line in text.split("\n"):
        line, _had_cr = _clean_line(raw_line)
        match = _SKIPPED_RE.match(line)
        if not match:
            continue
        group_count, rest = match.groups()
        count = int(group_count) if group_count else 1
        # Node-id form (``file::node - reason``) uses " - "; the file:line
        # form splits on the last colon so a " - " inside the reason cannot
        # cut the location in half.
        if "::" in rest:
            location, _, reason = rest.partition(" - ")
        else:
            location, _, reason = rest.rpartition(":")
        location = location.strip()
        reason = reason.strip()
        nodes.append(
            SkipNode(
                location=location,
                file=_location_file(location),
                reason=reason,
                count=count,
            )
        )
    return nodes


def is_whitelisted(node: SkipNode) -> bool:
    """True if the skip matches an opt-in whitelist rule (file + reason)."""
    for rule in WHITELIST:
        if node.file.endswith(rule.file_suffix) and rule.reason_regex.search(
            node.reason
        ):
            return True
    return False


def evaluate(
    summary: Summary,
    skips: list[SkipNode],
    *,
    min_passed: int = DEFAULT_MIN_PASSED,
    max_skipped: int = DEFAULT_MAX_SKIPPED,
) -> list[str]:
    """Return the list of guard violations; empty means the run passed."""
    violations: list[str] = []

    if not summary.present:
        violations.append("no pytest summary counters found in log (truncated or not a pytest run)")
        return violations

    if summary.failed > 0:
        violations.append(f"{summary.failed} test(s) failed; real-fixture failures must not be masked")
    if summary.errors > 0:
        violations.append(f"{summary.errors} collection/setup error(s); backends or fixtures did not load")
    if summary.xpassed > 0:
        violations.append(
            f"{summary.xpassed} xpassed (expected failure unexpectedly passed); "
            "an xpassed state is not a clean run"
        )
    if not ALLOW_XFAILED and summary.xfailed > 0:
        violations.append(
            f"{summary.xfailed} xfailed; expected failures are not accepted "
            "under the current guard policy"
        )

    if summary.passed < min_passed:
        violations.append(
            f"passed={summary.passed} below floor {min_passed}: real targets were not exercised"
        )

    if summary.skipped > max_skipped:
        violations.append(
            f"skipped={summary.skipped} exceeds fixed budget {max_skipped}: "
            "backend-missing cases must not be reported as skips"
        )

    for node in skips:
        if not is_whitelisted(node):
            violations.append(
                f"non-whitelisted skip at {node.location}: {node.reason}"
            )

    # Reconcile the skipped counter against ALL parsed nodes (whitelisted and
    # not), not only the whitelisted subset. A non-whitelisted node being
    # listed separately does not suppress this counter-vs-total disagreement.
    enumerated_skipped = sum(node.count for node in skips)
    if summary.skipped != enumerated_skipped:
        violations.append(
            f"skipped counter={summary.skipped} but parsed short-summary nodes "
            f"account for {enumerated_skipped}"
        )

    # Optional collected-total reconciliation: printed by pytest in some
    # configurations. Result nodes must sum to the collected total.
    if summary.collected is not None:
        result_total = (
            summary.passed
            + summary.skipped
            + summary.failed
            + summary.errors
            + summary.xfailed
            + summary.xpassed
        )
        if result_total != summary.collected:
            violations.append(
                f"result node total={result_total} does not match collected "
                f"{summary.collected} items"
            )

    return violations


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="F-01 real-fixture pytest log skip/pass guard",
    )
    parser.add_argument("log", type=Path, help="pytest terminal output log to inspect")
    parser.add_argument(
        "--min-passed",
        type=int,
        default=DEFAULT_MIN_PASSED,
        help=f"minimum accepted passed count (default {DEFAULT_MIN_PASSED})",
    )
    parser.add_argument(
        "--max-skipped",
        type=int,
        default=DEFAULT_MAX_SKIPPED,
        help=f"maximum accepted skipped count (default {DEFAULT_MAX_SKIPPED})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)

    try:
        text = args.log.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"error: cannot read log {args.log}: {exc}", file=sys.stderr)
        return 2

    summary = parse_summary(text)
    skips = parse_skips(text)
    violations = evaluate(
        summary,
        skips,
        min_passed=args.min_passed,
        max_skipped=args.max_skipped,
    )

    print(
        f"guard: passed={summary.passed} skipped={summary.skipped} "
        f"failed={summary.failed} errors={summary.errors} "
        f"xpassed={summary.xpassed} "
        f"(floor {args.min_passed}, skip budget {args.max_skipped})"
    )
    if violations:
        print("F-01 guard violations:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print("guard: OK — all exercised real targets passed; skips stay within the whitelist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
