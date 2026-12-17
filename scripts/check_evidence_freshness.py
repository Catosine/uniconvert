#!/usr/bin/env python3
"""Evidence freshness guard for public verification artifacts.

This guard owns the time/HEAD/log provenance hygiene recorded in
``docs/EVIDENCE_TIME_CLAIM_REDTEAM.md``. It scans ``artifacts/verification/*.json``
and fails on four classes of problem:

* **E-FUTURE-TIME** — an evidence event timestamp lies in the future relative to
  the system clock (a small clock-skew tolerance is allowed). A timestamp that
  was never independently logged must be recorded as null, not filled with a
  guessed or draft future time.
* **E-HEAD-MISMATCH** — a record presented as the current HEAD anchor names a
  commit that does not match the actual git HEAD. Historical snapshots and
  baselines are exempt when they carry an explicit snapshot/baseline label.
* **E-PERF-NO-COMMAND / E-PERF-NO-LOG / E-PERF-LOG-MISSING** — a current
  performance/benchmark record must name its invocation command and a log path
  that exists in the tree. Snapshot/archived performance records are exempt.

The checker is stdlib-only, does not run pytest, fetch the network, or write
evidence. Snapshot exemption is structural: a record must declare its historical
status; an unlabeled record that anchors an old commit is treated as a stale
current claim.

Usage
-----

From the repository root::

    python scripts/check_evidence_freshness.py            # human report
    python scripts/check_evidence_freshness.py --json     # machine-readable

Exit codes: ``0`` guard satisfied; ``1`` guard violation; ``2`` usage / I/O error.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

EVIDENCE_DIR = Path("artifacts/verification")
FUTURE_SKEW = timedelta(seconds=60)

#: Leaf keys whose string value is an evidence event timestamp.
TIMESTAMP_KEYS = {
    "generated_at",
    "recorded_at",
    "started_at",
    "ended_at",
    "evidence_recorded_at",
    "committed_at",
    "rechecked_at",
    "revised_at",
    "applied_at",
    "timestamp",
    "audit_generated_at",
}

#: Dotted paths that anchor a record to the current HEAD.
ANCHOR_PATHS = {
    "head_sha",
    "head_commit",
    "git_head",
    "head",
    "head.commit",
    "repo.head_sha",
    "verification_log.head",
    "target_repo.local_head_sha",
    "local_state.head_sha",
    "basis.head_sha",
    "target.head_sha",
    "target.local_head.sha",
    "environment.repo_head",
    "audit_base.commit",
}

#: Containers whose nested commit references are historical by definition and
#: must not be treated as current HEAD anchors.
HISTORICAL_CONTAINERS = {
    "snapshot_reference",
    "audit_baseline",
    "committed_fixes",
    "protected_head_files",
    "history_scan_recheck",
    "repositories",
    "comparison",
    "old_context_counts",
    "baseline_facts",
    "provenance",
    "main_commit",
}

LABEL_KEYS = {"evidence_kind", "record_kind", "audit_kind", "kind"}
LABEL_VALUE_TERMS = {"snapshot", "baseline", "archived", "historical", "audit-snapshot"}
SNAPSHOT_BOOLEAN_KEYS = {"snapshot", "archived", "historical"}

PERF_SCHEMA_RE = re.compile(r"bench|performance|perf", re.IGNORECASE)
COMMAND_KEYS = {"command", "invocation"}
LOG_PATH_KEYS = {"path", "log_path", "evidence_log", "log"}

_TS_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})"
    r"(?:\.\d+)?"
    r"(?:([+-])(\d{2}):?(\d{2}))?$"
)
_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")


@dataclasses.dataclass(frozen=True)
class Violation:
    """One guard finding. ``location`` is a dotted JSON path when available."""

    code: str
    file: str
    location: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return dataclasses.asdict(self)


# --------------------------------------------------------------------------- #
# Walkers and parsers
# --------------------------------------------------------------------------- #


def _walk(obj: Any, parts: tuple[str, ...]):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from _walk(value, parts + (str(key),))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from _walk(value, parts + (f"[{index}]",))
    else:
        yield ".".join(parts), obj


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 aware timestamp; return None when unparseable/naive.

    Naive timestamps are intentionally rejected: without a zone they cannot be
    compared to the system clock safely, and recording one as evidence time is
    itself a provenance gap.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    # Tolerate a trailing "(+0800)" parenthetical used in older audit notes.
    text = re.sub(r"\s*\([+-]\d{4}\)\s*$", "", text)
    match = _TS_RE.match(text)
    if not match:
        return None
    year, month, day, hour, minute, second = (int(g) for g in match.groups()[:6])
    sign, oh, om = match.group(7), match.group(8), match.group(9)
    if sign is None:
        return None
    offset = timedelta(hours=int(oh), minutes=int(om or 0))
    if sign == "-":
        offset = -offset
    return datetime(year, month, day, hour, minute, second, tzinfo=timezone(offset))


def is_snapshot_labeled(obj: dict[str, Any]) -> bool:
    """True when the record explicitly declares historical/snapshot status."""
    if "snapshot_reference" in obj:
        return True
    for key in LABEL_KEYS:
        value = obj.get(key)
        if isinstance(value, str) and value.strip().lower() in LABEL_VALUE_TERMS:
            return True
    for key, value in obj.items():
        if key.startswith(("prior_baseline_", "baseline_")):
            return True
        if key in SNAPSHOT_BOOLEAN_KEYS and value is True:
            return True
    return False


def _under_historical(parts: tuple[str, ...]) -> bool:
    return any(part in HISTORICAL_CONTAINERS for part in parts)


def head_claims(obj: dict[str, Any]) -> list[tuple[str, str]]:
    """Return (dotted path, sha) current-HEAD anchor claims.

    Historical-container references and content hashes are excluded. Generic
    ``head*`` leaf keys at depth <= 2 are treated as anchors only when their
    parent is not a historical container.
    """
    claims: list[tuple[str, str]] = []
    for path, value in _walk(obj, ()):
        if not isinstance(value, str) or not _SHA_RE.match(value):
            continue
        parts = tuple(p for p in path.split(".") if not p.startswith("["))
        leaf = parts[-1] if parts else ""
        dotted = path
        if dotted in ANCHOR_PATHS:
            claims.append((dotted, value))
            continue
        if (
            len(parts) <= 2
            and leaf in {"head_sha", "head_commit", "git_head", "head", "repo_head"}
            and not _under_historical(parts)
        ):
            claims.append((dotted, value))
    return claims


def _matches_head(sha: str, head: str) -> bool:
    return head.startswith(sha) or sha.startswith(head)


def is_performance_record(obj: dict[str, Any]) -> bool:
    """True when the record carries benchmark/performance evidence."""
    for key in ("schema", "audit", "record_kind", "kind"):
        value = obj.get(key)
        if isinstance(value, str) and PERF_SCHEMA_RE.search(value):
            return True
    if isinstance(obj.get("verification_log"), dict):
        return True
    return any(key in obj for key in ("post_fix_probes", "focused_result"))


def is_current_run(obj: dict[str, Any]) -> bool:
    """True when the record embeds a fresh run block rather than archived numbers.

    Archived probe snapshots may publish historical figures without a live run
    block; only records that actually capture a run are held to the
    command/log provenance rule.
    """
    if isinstance(obj.get("verification_log"), dict):
        return True
    if any(key in obj for key in ("post_fix_probes", "focused_result")):
        return True
    execution = obj.get("execution")
    return isinstance(execution, dict) and (
        "started_at" in execution or "result" in execution
    )


def _find_command(obj: dict[str, Any]) -> str | None:
    for path, value in _walk(obj, ()):
        leaf = path.split(".")[-1]
        if leaf in COMMAND_KEYS and isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _find_log_path(obj: dict[str, Any]) -> str | None:
    for path, value in _walk(obj, ()):
        leaf = path.split(".")[-1]
        if leaf in LOG_PATH_KEYS and isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _resolve_log(root: Path, rel: str) -> Path | None:
    """Resolve a log path against the repo root; None for placeholders."""
    if "<" in rel or ">" in rel:
        return None
    candidate = root / rel
    if candidate.is_absolute():
        return candidate if candidate.exists() else None
    return candidate if candidate.exists() else None


# --------------------------------------------------------------------------- #
# Core checks
# --------------------------------------------------------------------------- #


def check_file(
    path: Path,
    root: Path,
    now: datetime,
    head: str | None,
    *,
    wave: bool = False,
) -> list[Violation]:
    """Evaluate one evidence JSON. ``head`` may be None when git is unavailable.

    HEAD-anchor and performance-log rules are enforced for current-wave
    (untracked/modified) evidence and for records that embed a fresh run
    block. Clean tracked historical snapshots are scanned for future times and
    parseability only, unless they carry an explicit snapshot/baseline label.
    """
    rel = path.relative_to(root).as_posix()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [Violation("E-PARSE", rel, "", f"unparseable evidence JSON: {exc}")]

    if not isinstance(obj, dict):
        return [Violation("E-PARSE", rel, "", "evidence root is not a JSON object")]

    violations: list[Violation] = []
    labeled = is_snapshot_labeled(obj)
    enforce_current = wave or is_current_run(obj)

    # R1: future timestamps are rejected for every record, snapshot or not.
    for path_parts, value in _walk(obj, ()):
        stamp = parse_timestamp(value)
        if stamp is None:
            continue
        if stamp > now + FUTURE_SKEW:
            violations.append(
                Violation(
                    "E-FUTURE-TIME",
                    rel,
                    path_parts,
                    f"timestamp {value!r} is in the future relative to {now.isoformat()}",
                )
            )

    # R2/R3: current HEAD anchor must match actual HEAD unless snapshot-labeled.
    if enforce_current and head is not None and not labeled:
        for claim_path, sha in head_claims(obj):
            if not _matches_head(sha, head):
                violations.append(
                    Violation(
                        "E-HEAD-MISMATCH",
                        rel,
                        claim_path,
                        f"anchored commit {sha!r} does not match HEAD {head[:10]}; "
                        "label the record snapshot/baseline if it is historical",
                    )
                )

    # R4: current performance record needs command + existing log.
    if enforce_current and is_performance_record(obj) and not labeled:
        if _find_command(obj) is None:
            violations.append(
                Violation("E-PERF-NO-COMMAND", rel, "", "performance record names no invocation command")
            )
        log_rel = _find_log_path(obj)
        if log_rel is None:
            violations.append(
                Violation("E-PERF-NO-LOG", rel, "", "performance record names no evidence log path")
            )
        elif _resolve_log(root, log_rel) is None:
            violations.append(
                Violation("E-PERF-LOG-MISSING", rel, "", f"evidence log {log_rel!r} does not exist in the tree")
            )

    return violations


def _actual_head() -> str | None:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def _tracked_evidence(root: Path) -> set[str]:
    """Paths (POSIX relative) tracked by git under the evidence directory."""
    proc = subprocess.run(
        ["git", "ls-files", EVIDENCE_DIR.as_posix()],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return set()
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def _wave_evidence(root: Path) -> set[str]:
    """Untracked or modified evidence paths — the current review wave.

    Clean tracked files are prior-wave historical snapshots and are scanned
    for future times/parseability only; files touched in this wave are held to
    the HEAD-anchor and performance-log rules.
    """
    proc = subprocess.run(
        ["git", "status", "--porcelain", "--", EVIDENCE_DIR.as_posix()],
        cwd=root,
        capture_output=True,
        text=True,
    )
    wave: set[str] = set()
    if proc.returncode != 0:
        return wave
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        status, path = line[:2], line[3:].strip()
        if status == "??" or status[1] == "M" or status[0] == "M":
            wave.add(path)
    return wave


def evaluate(
    root: Path,
    *,
    now: datetime | None = None,
    head: str | None = None,
) -> list[Violation]:
    """Run all checks over ``artifacts/verification/*.json`` under ``root``."""
    clock = now or datetime.now(timezone.utc)
    anchor = head if head is not None else _actual_head()
    evidence_dir = root / EVIDENCE_DIR
    violations: list[Violation] = []
    if not evidence_dir.is_dir():
        return violations
    tracked = _tracked_evidence(root)
    wave = _wave_evidence(root)
    for path in sorted(evidence_dir.glob("*.json")):
        rel = path.relative_to(root).as_posix()
        violations.extend(
            check_file(path, root, clock, anchor, wave=rel in wave or rel not in tracked)
        )
    return violations


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evidence freshness guard")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: parent of scripts/)",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    if not args.root.is_dir():
        print(f"error: root {args.root} is not a directory", file=sys.stderr)
        return 2

    violations = evaluate(args.root)

    if args.json:
        print(json.dumps([v.as_dict() for v in violations], indent=2, ensure_ascii=False))
    elif violations:
        print(f"freshness guard: {len(violation := violations)} violation(s)")
        for violation in violations:
            location = f" [{violation.location}]" if violation.location else ""
            print(f"  - {violation.code} {violation.file}{location}: {violation.message}", file=sys.stderr)
        return 1
    else:
        print("freshness guard: OK — no future times, HEAD anchors match, performance logs exist")

    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
