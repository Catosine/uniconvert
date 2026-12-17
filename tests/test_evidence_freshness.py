"""Regression guards for evidence freshness (scripts/check_evidence_freshness.py).

These tests encode the findings from ``docs/EVIDENCE_TIME_CLAIM_REDTEAM.md``:

* future evidence timestamps are rejected against the system clock;
* a current-wave record anchored to a commit that differs from git HEAD fails;
* historical snapshots/baselines carry an explicit label and are not flagged;
* a current performance record must name its command and an existing log.

Coverage mapping to the 13 reported findings:

* ETC-01 stale HEAD anchor -> ``test_head_mismatch_unlabeled_current_record_fails``
* ETC-02 stale file count, ETC-03 mixed baseline, ETC-04 stale manifest snapshot,
  ETC-05 status contradiction, ETC-12 triage gap: content-review findings, not
  enforceable by this guard; tracked manually in the redteam report.
* ETC-06 count divergence / ETC-08 probe numbers without log -> R4 command,
  log-path and log-existence cases below.
* ETC-07 aggregate suite counts, ETC-09 pressure-probe artifact: manual; the
  guard only enforces provenance on records that embed a fresh run block.
* ETC-10 local path leak: owned by ``test_evidence_path_hygiene.py``.
* ETC-11 chronology slip -> R1 future-time case; split snapshot/finalization
  times remain a manual cleanup.
* ETC-13 interpreter version drift: manual environment-label cleanup.

Synthetic cases run against a tmp_path root; one integration test scans the
real repository. Known pending violations in the shared worktree are listed in
``KNOWN_PENDING`` so a new, unaccounted failure fails the test.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

spec = importlib.util.spec_from_file_location(
    "check_evidence_freshness", SCRIPTS_DIR / "check_evidence_freshness.py"
)
assert spec is not None and spec.loader is not None
freshness = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = freshness
spec.loader.exec_module(freshness)

TZ = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 12, 17, 21, 30, tzinfo=TZ)
HEAD = "40187479b69fa64cf6607ee7a2468d6baa53fb13"
PAST = "2026-12-17T20:51:46+08:00"


def _evidence_dir(root: Path) -> Path:
    evidence = root / freshness.EVIDENCE_DIR
    evidence.mkdir(parents=True, exist_ok=True)
    return evidence


def _write_record(root: Path, name: str, obj: dict) -> Path:
    path = _evidence_dir(root) / name
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def _run(root: Path, name: str, obj: dict, *, wave: bool = True, head: str | None = HEAD):
    path = _write_record(root, name, obj)
    return freshness.check_file(path, root, NOW, head, wave=wave)


def _codes(violations: list[freshness.Violation]) -> set[str]:
    return {v.code for v in violations}


# --------------------------------------------------------------------------- #
# R1: future timestamps
# --------------------------------------------------------------------------- #


def test_compliant_current_record_passes(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "x.log").write_text("46 passed, 1 skipped\n")
    record = {
        "schema": "bench-x/1",
        "generated_at": PAST,
        "repo": {"head_sha": HEAD},
        "verification_log": {
            "command": "PYTHONPATH=src python -m pytest tests/x.py -q",
            "path": "logs/x.log",
            "head": HEAD,
        },
    }
    assert _codes(_run(tmp_path, "ok.json", record)) == set()


def test_future_timestamp_is_rejected(tmp_path: Path) -> None:
    future = (NOW + dt.timedelta(hours=2)).isoformat()
    record = {"schema": "audit-x/1", "generated_at": future}
    violations = _run(tmp_path, "future.json", record)
    assert _codes(violations) == {"E-FUTURE-TIME"}
    assert violations[0].location == "generated_at"


def test_naive_timestamp_is_not_treated_as_future(tmp_path: Path) -> None:
    # No zone: the parser rejects it rather than guessing local time.
    record = {"schema": "audit-x/1", "generated_at": "2026-12-17 23:59:59"}
    assert _codes(_run(tmp_path, "naive.json", record)) == set()


def test_loose_offset_timestamp_parses(tmp_path: Path) -> None:
    record = {"schema": "audit-x/1", "mtime": "2026-12-17 20:37:31 (+0800)"}
    assert _codes(_run(tmp_path, "loose.json", record)) == set()


def test_unparseable_json_is_reported(tmp_path: Path) -> None:
    evidence = _evidence_dir(tmp_path)
    path = evidence / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    violations = freshness.check_file(path, tmp_path, NOW, HEAD, wave=True)
    assert _codes(violations) == {"E-PARSE"}


# --------------------------------------------------------------------------- #
# R2/R3: HEAD anchor and snapshot labeling
# --------------------------------------------------------------------------- #


def test_head_mismatch_unlabeled_current_record_fails(tmp_path: Path) -> None:
    record = {"schema": "audit-x/1", "head_sha": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"}
    violations = _run(tmp_path, "mismatch.json", record)
    assert _codes(violations) == {"E-HEAD-MISMATCH"}


def test_snapshot_labeled_old_head_is_exempt(tmp_path: Path) -> None:
    record = {
        "evidence_kind": "snapshot",
        "head_commit": "9a14151e2257ca1e1c17c35ada54c936294737b8",
        "snapshot_reference": {"source": "prior full-suite snapshot"},
    }
    assert _codes(_run(tmp_path, "snapshot.json", record)) == set()


def test_prior_baseline_prefix_is_exempt(tmp_path: Path) -> None:
    record = {
        "repo": {
            "head_sha": HEAD,
            "prior_baseline_9a14151": "9a14151e2257ca1e1c17c35ada54c936294737b8",
        }
    }
    assert _codes(_run(tmp_path, "baseline.json", record)) == set()


def test_clean_tracked_record_is_not_held_to_head_rule(tmp_path: Path) -> None:
    # Clean tracked files are prior-wave snapshots: old head ref is scanned for
    # future time only, not treated as a stale current claim.
    record = {"schema": "audit-x/1", "head_commit": "9a14151e2257ca1e1c17c35ada54c936294737b8"}
    violations = _run(tmp_path, "old.json", record, wave=False)
    assert _codes(violations) == set()


def test_head_prefix_matching_is_symmetric() -> None:
    assert freshness._matches_head(HEAD[:10], HEAD)
    assert freshness._matches_head(HEAD, HEAD[:10])
    assert not freshness._matches_head("deadbeef", HEAD)


# --------------------------------------------------------------------------- #
# R4: performance command + existing log
# --------------------------------------------------------------------------- #


def test_performance_record_requires_command(tmp_path: Path) -> None:
    record = {"schema": "performance-bench/1", "post_fix_probes": {}}
    violations = _run(tmp_path, "nocmd.json", record)
    assert "E-PERF-NO-COMMAND" in _codes(violations)
    assert "E-PERF-NO-LOG" in _codes(violations)


def test_performance_record_requires_log_path(tmp_path: Path) -> None:
    record = {
        "schema": "bench-decode/1",
        "verification_log": {"command": "pytest tests/x.py -q"},
    }
    violations = _run(tmp_path, "nolog.json", record)
    assert _codes(violations) == {"E-PERF-NO-LOG"}


def test_performance_missing_log_file_fails(tmp_path: Path) -> None:
    record = {
        "schema": "bench-decode/1",
        "verification_log": {
            "command": "pytest tests/x.py -q",
            "path": "logs/absent.log",
        },
    }
    violations = _run(tmp_path, "missing-log.json", record)
    assert _codes(violations) == {"E-PERF-LOG-MISSING"}


def test_snapshot_performance_record_is_exempt_from_log_rule(tmp_path: Path) -> None:
    record = {
        "audit_kind": "archived",
        "schema": "bench-orange/1",
        "post_fix_probes": {"note": "old-schema archived probe numbers"},
    }
    assert _codes(_run(tmp_path, "archived-bench.json", record)) == set()


def test_performance_log_path_placeholder_is_not_a_real_log(tmp_path: Path) -> None:
    record = {
        "schema": "bench-decode/1",
        "verification_log": {"command": "pytest x -q", "path": "<repo-root>/x.log"},
    }
    violations = _run(tmp_path, "placeholder-log.json", record)
    assert _codes(violations) == {"E-PERF-LOG-MISSING"}


# --------------------------------------------------------------------------- #
# Real repository scan
# --------------------------------------------------------------------------- #

#: Violations already accepted as pending in the shared worktree. A violation
#: not listed here fails the integration test. Keyed by file, then code.
KNOWN_PENDING: dict[str, set[str]] = {}


def test_repo_scan_has_no_parse_errors_or_future_times() -> None:
    violations = freshness.evaluate(ROOT)
    hard = [v for v in violations if v.code in {"E-PARSE", "E-FUTURE-TIME"}]
    assert hard == [], f"unexpected hard failures: {[v.as_dict() for v in hard]}"


def test_repo_scan_current_violations_are_accounted_for() -> None:
    violations = freshness.evaluate(ROOT)
    unexpected = [
        v.as_dict()
        for v in violations
        if v.code not in KNOWN_PENDING.get(v.file, set())
    ]
    assert unexpected == [], f"unaccounted freshness violations: {unexpected}"
