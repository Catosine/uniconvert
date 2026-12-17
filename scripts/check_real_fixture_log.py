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
* the run recorded ``failed`` or collection/setup ``errors``;
* no pytest summary line could be parsed at all (an empty / truncated log is
  never treated as a pass).

Whitelist
---------
The only skips allowed by default are the explicitly opt-in large/secondary
``green.D`` cases in ``tests/test_real_samples.py``, skipped unless
``AGILENT_RAW_SAMPLE_INCLUDE_ALL=1`` is set. Every other skip reason -- reader
package not importable, backend/oracle not installed, bundle absent, manifest
missing, evidence JSON absent, etc. -- is treated as a backend-missing signal
and fails the guard.

The whitelist matches on **file + reason marker**, not on a source line
number, because line numbers drift between snapshots. The rehearsal baseline
is 58 passed / 4 skipped; the four skips are exactly these opt-in cases.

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

# Pinned to the Linux real-fixture rehearsal: 58 passed, 4 skipped
# (logs/real_fixture_ci_rehearsal.log). Raising the floor or the skip budget
# here is a deliberate policy change, not a quiet relaxation.
DEFAULT_MIN_PASSED = 58
DEFAULT_MAX_SKIPPED = 4

_SUMMARY_TOKENS = {
    "passed": re.compile(r"(\d+)\s+passed"),
    "skipped": re.compile(r"(\d+)\s+skipped"),
    "failed": re.compile(r"(\d+)\s+failed"),
    "errors": re.compile(r"(\d+)\s+errors?"),
    "xfailed": re.compile(r"(\d+)\s+xfailed"),
    "xpassed": re.compile(r"(\d+)\s+xpassed"),
}

# A SKIPPED short-summary line looks like either:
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
    present: bool = False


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


#: Opt-in large/secondary samples only. Reason marker, not line number.
WHITELIST: tuple[WhitelistRule, ...] = (
    WhitelistRule(
        file_suffix="tests/test_real_samples.py",
        reason_regex=re.compile(
            r"non-default \(large/secondary\)|AGILENT_RAW_SAMPLE_INCLUDE_ALL"
        ),
    ),
)


def _location_file(location: str) -> str:
    """Reduce ``tests/test_x.py:230`` / ``tests/test_x.py::test_y`` to a path."""
    path = location.split("::", 1)[0]
    if re.search(r":\d+$", path):
        path = path.rsplit(":", 1)[0]
    return path


def parse_summary(text: str) -> Summary:
    """Extract counters from a pytest terminal summary block.

    A missing token defaults to 0. ``present`` is True only if at least one
    counter token was found, so an empty or non-pytest log is reported as
    absent rather than a clean zero-result run.
    """
    counts: dict[str, int] = {}
    present = False
    for field, pattern in _SUMMARY_TOKENS.items():
        match = pattern.search(text)
        if match:
            present = True
            counts[field] = int(match.group(1))
    return Summary(
        passed=counts.get("passed", 0),
        skipped=counts.get("skipped", 0),
        failed=counts.get("failed", 0),
        errors=counts.get("errors", 0),
        xfailed=counts.get("xfailed", 0),
        xpassed=counts.get("xpassed", 0),
        present=present,
    )


def parse_skips(text: str) -> list[SkipNode]:
    """Parse ``SKIPPED`` lines from the short test summary info section."""
    nodes: list[SkipNode] = []
    for line in text.splitlines():
        match = _SKIPPED_RE.match(line)
        if not match:
            continue
        group_count, rest = match.groups()
        count = int(group_count) if group_count else 1
        # Node-id form uses " - " as separator; file:line form uses ": ".
        if " - " in rest:
            location, reason = rest.split(" - ", 1)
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

    whitelisted = sum(node.count for node in skips if is_whitelisted(node))
    if summary.skipped != whitelisted and not any(
        v.startswith("non-whitelisted skip") for v in violations
    ):
        # Counter vs. parsed-node disagreement not already listed node-by-node.
        violations.append(
            f"skipped counter={summary.skipped} but whitelisted nodes account for {whitelisted}"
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
