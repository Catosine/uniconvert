"""Wall-clock scope red-team: where the acquisition clock may and may not read.

Scope and boundary
-------------------
This standalone suite pins the clock boundary for ``src/agilent_raw``:

* Conversion **elapsed** time must come from ``time.perf_counter()`` (a
  monotonic-ish performance counter), never from a wall clock.
* Same-directory lock deadlines must be computed on ``time.monotonic()``;
  there is no owner-token / wall-timestamp / stale-lock stealing scheme.
* Retention times and chromatogram ``times`` are record-derived seconds read
  out of the vendor acquisition; business code must not synthesize an RT from
  a host clock.
* The scan is an **AST** walk, not a substring search: a ``time.time()``
  mention inside a comment, docstring, or string literal must *not* be flagged,
  while a real call in business code must still be detected.

Out of scope (deliberately not scanned here):

* ``tests/``, ``scripts/`` and ``benchmarks/`` legitimately read wall clock for
  fixture aging, lock-token probes and report timestamps. Those trees are not
  part of the package surface this suite guards.
* This suite does not decode a checked-in vendor fixture, launch a macOS
  runner, or assert any macOS runtime behavior. The Darwin static matrix
  lives in ``tests/test_darwin_static_portability.py``.

Defects found here are routed to the convert / writer owner; this file does
not modify ``src/``. Baseline findings are recorded in
``docs/WALL_CLOCK_SCOPE_REDTEAM.md``.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "agilent_raw"
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

#: Forbidden host-clock call qualifiers. A hit means business code reads a
#: wall-clock epoch, a nanosecond-resolution host timestamp, or converts an
#: epoch back into a calendar time.
_FORBIDDEN_CALLS: dict[tuple[str, str], str] = {
    ("time", "time"): "wall-clock seconds since epoch",
    ("time", "time_ns"): "wall-clock nanoseconds",
    ("time", "monotonic_ns"): "nanosecond-resolution host monotonic clock",
    ("time", "gmtime"): "wall-clock broken-down time",
    ("time", "localtime"): "wall-clock broken-down time",
    ("time", "strftime"): "locale wall-clock formatting",
    ("datetime", "now"): "wall-clock datetime",
    ("datetime", "utcnow"): "UTC wall-clock datetime",
    ("datetime", "fromtimestamp"): "epoch-to-wall-clock conversion",
    ("datetime", "utcfromtimestamp"): "epoch-to-UTC-wall-clock conversion",
    ("datetime.datetime", "now"): "wall-clock datetime",
    ("datetime.datetime", "utcnow"): "UTC wall-clock datetime",
    ("datetime.datetime", "fromtimestamp"): "epoch-to-wall-clock conversion",
    ("datetime.datetime", "utcfromtimestamp"): "epoch-to-UTC-wall-clock conversion",
}

#: Model / record field names whose values must never come from a host clock.
_CLOCK_SOURCED_FIELDS = {"retention_time", "times"}


# --------------------------------------------------------------------------- #
# AST helpers
# --------------------------------------------------------------------------- #


def _source_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _call_qualifier(node: ast.Call) -> tuple[str, str] | None:
    """Resolve a call to ``(root, attribute)`` for the clocks we inspect."""
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id, func.attr
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Attribute)
        and isinstance(func.value.value, ast.Name)
        and func.value.value.id == "datetime"
        and func.value.attr == "datetime"
    ):
        return "datetime.datetime", func.attr
    return None


def _is_forbidden_clock_call(node: Any) -> bool:
    return isinstance(node, ast.Call) and _call_qualifier(node) in _FORBIDDEN_CALLS


def _forbidden_calls(source: str) -> list[tuple[int, str, str]]:
    """Return ``(lineno, qualifier, reason)`` for every forbidden clock call.

    Comments, docstrings and string constants are not AST calls, so mentions
    inside them never appear here.
    """
    tree = ast.parse(source)
    hits: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        qualifier = _call_qualifier(node)
        if qualifier in _FORBIDDEN_CALLS:
            reason = _FORBIDDEN_CALLS[qualifier]
            hits.append((node.lineno, ".".join(qualifier), reason))
    return hits


def _clock_feed_offenders(source: str) -> list[tuple[int, str]]:
    """Field assignments / kwargs fed directly by a forbidden clock call."""
    tree = ast.parse(source)
    offenders: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in _CLOCK_SOURCED_FIELDS:
            if _is_forbidden_clock_call(node.value):
                offenders.append((node.lineno, node.arg))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in _CLOCK_SOURCED_FIELDS:
                    if _is_forbidden_clock_call(node.value):
                        offenders.append((node.lineno, target.id))
    return offenders


# --------------------------------------------------------------------------- #
# Probe snippets: the detector must fail on real wall-clock use, pass on
# monotonic counters, and stay quiet about comments / docstrings.
# --------------------------------------------------------------------------- #


_COMMENT_ONLY = """\
import time

# time.time() must never be called from business code; this comment alone
# must not trip an AST-based wall-clock scan.
def describe() -> str:
    \"\"\"Rule: ``time.time()`` and ``datetime.now()`` stay out of here.\"\"\"
    note = "time.time() must not leak into a runtime path"
    return time.perf_counter()
"""

_ELAPSED_WALL_CLOCK = """\
import time

def convert_elapsed() -> float:
    started = time.time()
    work()
    return time.time() - started
"""

_RT_WALL_CLOCK = """\
import time

def scan_rt() -> float:
    retention_time = time.time()
    return retention_time
"""

_DATETIME_WALL_CLOCK = """\
import datetime

def stamp() -> datetime.datetime:
    return datetime.datetime.now()
"""

_CLEAN_MONOTONIC = """\
import time

def timed_section() -> tuple[float, float]:
    started = time.perf_counter()
    deadline = time.monotonic() + 5.0
    time.sleep(0.01)
    return time.perf_counter() - started, deadline
"""


# --------------------------------------------------------------------------- #
# Detector behavior probes
# --------------------------------------------------------------------------- #


def test_comment_and_docstring_clock_mentions_do_not_trigger() -> None:
    """A comment / docstring / string mention of ``time.time`` is not a call."""
    hits = _forbidden_calls(_COMMENT_ONLY)
    assert hits == [], f"comment-only clock mention flagged: {hits}"
    # Prove the AST distinction: the naive substring approach *would* false
    # positive on this snippet, which is why this suite walks the AST.
    assert "time.time(" in _COMMENT_ONLY
    assert "datetime.now" in _COMMENT_ONLY


def test_elapsed_wall_clock_call_is_still_detected() -> None:
    """Elapsed measured with ``time.time()`` must be flagged, not slip through."""
    hits = _forbidden_calls(_ELAPSED_WALL_CLOCK)
    assert hits, "detector is vacuous: wall-clock elapsed went unnoticed"
    assert all(qualifier == "time.time" for _, qualifier, _ in hits)


def test_retention_time_wall_clock_is_still_detected() -> None:
    """An RT synthesized from ``time.time()`` must be flagged."""
    hits = _forbidden_calls(_RT_WALL_CLOCK)
    assert hits, "wall-clock retention time went unnoticed"
    feeds = _clock_feed_offenders(_RT_WALL_CLOCK)
    assert feeds == [(4, "retention_time")]


def test_datetime_wall_clock_forms_are_detected() -> None:
    hits = _forbidden_calls(_DATETIME_WALL_CLOCK)
    assert hits, "datetime.now() went unnoticed"
    assert any(qualifier == "datetime.datetime.now" for _, qualifier, _ in hits)


def test_perf_counter_and_monotonic_are_allowed() -> None:
    """The allowed clock family (perf_counter / monotonic / sleep) is clean."""
    assert _forbidden_calls(_CLEAN_MONOTONIC) == []


# --------------------------------------------------------------------------- #
# Live source boundary
# --------------------------------------------------------------------------- #


def test_live_source_has_no_forbidden_wall_clock_call() -> None:
    """Every owned source file parses clean of forbidden host-clock calls."""
    offenders: list[str] = []
    for py_file in _source_files():
        for lineno, qualifier, reason in _forbidden_calls(_read(py_file)):
            offenders.append(
                f"{py_file.relative_to(ROOT)}:{lineno}: {qualifier} ({reason})"
            )
    assert not offenders, f"forbidden wall-clock/ns clock call in source: {offenders}"


def test_convert_elapsed_uses_perf_counter() -> None:
    """``convert`` measures elapsed time on ``perf_counter``, not a wall clock."""
    convert_text = _read(SRC / "convert.py")
    tree = ast.parse(convert_text)
    perf_counter_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _call_qualifier(node) == ("time", "perf_counter")
    ]
    assert perf_counter_calls, "convert must time elapsed with time.perf_counter()"
    assert not _forbidden_calls(convert_text), "convert still reads a wall clock"
    # The result object exposes the perf_counter-derived elapsed field.
    assert "elapsed_seconds" in convert_text


def test_lock_deadlines_use_monotonic_in_convert_and_abf() -> None:
    """Both lock helpers bound their retry deadline on ``time.monotonic()``."""
    for module_name in ("convert.py", "writers/abf.py"):
        text = _read(SRC / module_name)
        tree = ast.parse(text)
        monotonic_calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _call_qualifier(node) == ("time", "monotonic")
        ]
        assert monotonic_calls, f"{module_name}: lock deadline must use monotonic()"
        assert not _forbidden_calls(text), f"{module_name}: wall-clock lock API"


def test_rt_and_times_are_not_fed_by_a_clock() -> None:
    """No ``retention_time`` / ``times`` value is taken directly from a clock."""
    offenders: list[str] = []
    for py_file in _source_files():
        for lineno, field in _clock_feed_offenders(_read(py_file)):
            offenders.append(f"{py_file.relative_to(ROOT)}:{lineno}: {field}")
    assert not offenders, f"clock-sourced acquisition time field: {offenders}"


def test_acquisition_time_stays_a_string_passthrough() -> None:
    """Run-level acquisition time is a source string; no epoch conversion here."""
    mzml_text = _read(SRC / "writers" / "mzml.py")
    # The normalizer rewrites the stamp as a string; it must not parse an
    # epoch via fromtimestamp or consult the host clock.
    assert "strptime" not in mzml_text
    assert not _forbidden_calls(mzml_text)
    for py_file in _source_files():
        text = _read(py_file)
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "acquisition_time":
                assert not _is_forbidden_clock_call(node.value), (
                    f"{py_file.relative_to(ROOT)}:{node.lineno}: "
                    "acquisition_time synthesized from a clock"
                )


def test_scan_root_is_the_package_source_only() -> None:
    """The guard walks ``src/agilent_raw``; test/script trees are out of scope."""
    assert all(path.is_relative_to(SRC) for path in _source_files())
    # Counter-evidence: helper / script trees outside SRC do read wall clock
    # and are intentionally not asserted clean by this suite.
    scripts = ROOT / "scripts"
    assert scripts.is_dir(), "scope boundary assumes a scripts/ tree exists"
