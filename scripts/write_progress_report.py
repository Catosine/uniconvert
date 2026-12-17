#!/usr/bin/env python3
"""Hourly auditable progress snapshot for agilent-raw.

Collects a fixed set of reproducible signals for one hourly run and writes a
timestamped JSON report plus a rendered Markdown briefing under
``artifacts/progress/``. Raw command output (pytest / benchmark logs) lands in
``artifacts/progress/raw/`` and is git-ignored; the JSON/Markdown reports are
the auditable trail.

Collected signals
-----------------
* Environment snapshot (interpreter, platform, relevant packages).
* Git branch / HEAD / working-tree status.
* Full pytest numbers (collected, passed, failed, errors, skipped, xfailed,
  xpassed, duration, exit code, capped failure list).
* Real-fixture smoke: each checked-in ``tests/fixtures/*.D`` is opened through
  the contract reader and counted; failures are recorded with a reason.
* Available benchmark summary: ``benchmarks/bench_decode.py`` run once; blocked
  backends carry a reason, missing numbers stay ``null`` and are never imputed.
* Derived blockers and next-hour suggestions.
* Active agent count: **not** auto-detected. The process list in this VM cannot
  be mapped reliably to agent identities, so ``active_count`` is ``null`` and
  marked as conversation-layer input. A filesystem directory listing is kept
  only as an explicitly labeled proxy.
* Scheduling feasibility: probes for cron daemon, installed crontab, systemd
  PID 1, and the ``at`` daemon. No persistent scheduler and no chat-push
  channel are assumed; if probes show none, the report states automation is
  not implemented rather than claiming an unattended hourly loop.

Exit codes
----------
* ``0`` — report written and all checked signals green (pytest exit 0, every
  fixture smoke opened).
* ``1`` — report written, but one or more checked signals failed.
* ``2`` — infrastructure failure: the report could not be written at all.

Manual repeatability: the script is stateless apart from reading the previous
snapshot for trend comparison. Re-running it produces a fresh timestamped
pair of artifacts; it never installs a daemon, cron entry, or system service.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

REPORT_SCHEMA = "agilent-raw-hourly-progress/1"
TIMEZONE_NAME = "Asia/Shanghai"
#: Fixed audit window: from task creation through 2026-12-18 09:00 local.
WINDOW_END = datetime(2026, 12, 18, 9, 0, 0, tzinfo=timezone(timedelta(hours=8)))
FIXTURE_NAMES = ("amber.D", "copper.D", "gold.D", "orange.D")
MAX_PORCELAIN_ENTRIES = 100
MAX_FAILURE_ENTRIES = 20
MAX_REASON_CHARS = 500

# --------------------------------------------------------------------------- #
# Secret redaction
# --------------------------------------------------------------------------- #

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(token|secret|password|passwd|api[_-]?key|authorization)"
               r"(\s*[:=]\s*)(\S+)"),
    re.compile(r"(?i)(https?://)([^/\s:@]+):([^/\s@]+)@"),
    re.compile(r"(?i)([?&](?:token|access[_-]?token|key)=)([^&\s]+)"),
)


def mask_secrets(text: Optional[str]) -> Optional[str]:
    """Mask credential-looking values before anything is written to a report.

    The redaction is conservative: assignment-style secrets, userinfo in URLs,
    and token query parameters are replaced with ``<redacted>``. Non-secret
    text is returned unchanged.
    """
    if text is None:
        return None
    redacted = str(text)
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 3:
            redacted = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", redacted)
        elif pattern.groups == 2:
            redacted = pattern.sub(lambda m: f"{m.group(1)}<redacted>", redacted)
        else:
            redacted = pattern.sub("<redacted>", redacted)
    return redacted


def _truncate_reason(exc: BaseException | str) -> str:
    raw = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
    raw = mask_secrets(raw) or ""
    return raw[:MAX_REASON_CHARS]


# --------------------------------------------------------------------------- #
# Environment and git
# --------------------------------------------------------------------------- #


def _package_version(name: str) -> Optional[str]:
    try:
        module = __import__(name)
        return str(getattr(module, "__version__", "unknown"))
    except ImportError:
        return None


def collect_environment() -> dict[str, Any]:
    relevant = ("numpy", "pytest", "psutil", "rainbow", "openaraw", "pyteomics")
    packages = {name: _package_version(name) for name in relevant}
    return {
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cwd": str(REPO_ROOT),
        "timezone_name": TIMEZONE_NAME,
        "packages": packages,
    }


def collect_git_status(repo_root: Path) -> dict[str, Any]:
    def _git(args: Sequence[str]) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=repo_root, capture_output=True, text=True, check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"])
    head = _git(["rev-parse", "HEAD"])
    porcelain = _git(["status", "--porcelain"])
    entries = [line for line in porcelain.splitlines() if line.strip()]
    return {
        "branch": branch or None,
        "head_sha": head or None,
        "dirty": bool(entries),
        "changed_entry_count": len(entries),
        "changed_entries": entries[:MAX_PORCELAIN_ENTRIES],
        "truncated": len(entries) > MAX_PORCELAIN_ENTRIES,
    }


# --------------------------------------------------------------------------- #
# Pytest collection
# --------------------------------------------------------------------------- #

_PYTEST_COUNT = re.compile(
    r"(\d+)\s+(passed|failed|error|errors|skipped|xfailed|xpassed)", re.IGNORECASE
)
_PYTEST_DURATION = re.compile(r"in\s+([\d.]+)\s*s", re.IGNORECASE)
_PYTEST_FAILURE_LINE = re.compile(r"^(FAILED|ERRORS)\s+(\S+)(?:\s*-\s*(.*))?")


def parse_pytest_summary(output: str) -> dict[str, Any]:
    """Parse the terminal pytest summary line into counts.

    Missing counts are ``null`` rather than zero; an unparseable summary marks
    the run as errored.
    """
    counts: dict[str, Optional[int]] = {
        "passed": None, "failed": None, "errors": None, "skipped": None,
        "xfailed": None, "xpassed": None,
    }
    duration: Optional[float] = None
    for match in _PYTEST_COUNT.finditer(output):
        value = int(match.group(1))
        label = match.group(2).lower()
        label = "errors" if label == "error" else label
        counts[label] = value
    dur_match = _PYTEST_DURATION.search(output)
    if dur_match:
        duration = float(dur_match.group(1))

    failures: list[dict[str, str]] = []
    for line in output.splitlines():
        fm = _PYTEST_FAILURE_LINE.match(line.strip())
        if fm and len(failures) < MAX_FAILURE_ENTRIES:
            failures.append({
                "nodeid": fm.group(2),
                "reason": mask_secrets(fm.group(3) or "") or None,
            })

    total = sum(v for v in counts.values() if v is not None)
    parsed = total > 0 or duration is not None
    status = "unknown"
    if parsed:
        if (counts["failed"] or 0) > 0 or (counts["errors"] or 0) > 0:
            status = "fail"
        else:
            status = "pass"
    return {
        "counts": counts,
        "collected": total if parsed else None,
        "duration_seconds": duration,
        "failures": failures,
        "status": status,
    }


def run_pytest(repo_root: Path, raw_log_dir: Path, stamp: str) -> dict[str, Any]:
    command = [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=line", "-ra"]
    log_path = raw_log_dir / f"pytest_{stamp}.log"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src") + os.pathsep + env.get("PYTHONPATH", "")

    started = time.perf_counter()
    proc = subprocess.run(command, cwd=repo_root, env=env,
                          capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - started
    output = proc.stdout + "\n" + proc.stderr
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(mask_secrets(output) or "", encoding="utf-8")

    summary = parse_pytest_summary(output)
    if proc.returncode != 0 and summary["status"] == "pass":
        summary["status"] = "error"
    summary["command"] = command
    summary["exit_code"] = proc.returncode
    summary["duration_seconds"] = summary["duration_seconds"] or round(elapsed, 3)
    summary["log_path"] = str(log_path.relative_to(repo_root))
    summary["selection_note"] = (
        "Full tests/ suite run locally. Markers external/slow are defined in "
        "pytest.ini for the optional large-corpus job; routine CI deselects "
        "them, but this hourly snapshot does not impute skipped external work."
    )
    return summary


# --------------------------------------------------------------------------- #
# Real-fixture smoke
# --------------------------------------------------------------------------- #


def smoke_fixtures(repo_root: Path) -> dict[str, Any]:
    from agilent_raw import open_raw  # noqa: E402

    fixtures_dir = repo_root / "tests" / "fixtures"
    entries: list[dict[str, Any]] = []
    for name in FIXTURE_NAMES:
        path = fixtures_dir / name
        entry: dict[str, Any] = {
            "name": name,
            "path": str(path.relative_to(repo_root)),
            "exists": path.exists(),
            "status": "blocked",
            "spectra": None,
            "peaks": None,
            "retention_time_seen": None,
            "reason": None,
        }
        if not path.exists():
            entry["reason"] = "fixture directory missing"
            entries.append(entry)
            continue
        try:
            with open_raw(path) as reader:
                spectra = list(reader.iter_spectra())
                peaks = 0
                rt_seen = False
                for spec in spectra:
                    peaks += int(spec.mz_array.size)
                    if spec.retention_time is not None:
                        rt_seen = True
                entry.update({
                    "status": "ok",
                    "spectra": len(spectra),
                    "peaks": peaks,
                    "retention_time_seen": rt_seen,
                })
        except Exception as exc:  # smoke boundary: record, do not mask out
            entry["status"] = "error"
            entry["reason"] = _truncate_reason(exc)
        entries.append(entry)

    ok = sum(e["status"] == "ok" for e in entries)
    if ok == len(entries):
        overall = "ok"
    elif ok == 0:
        overall = "blocked"
    else:
        overall = "partial"
    return {"status": overall, "fixtures": entries}


# --------------------------------------------------------------------------- #
# Benchmark summary
# --------------------------------------------------------------------------- #


def run_benchmark(repo_root: Path, raw_log_dir: Path, stamp: str,
                  skip: bool) -> dict[str, Any]:
    base: dict[str, Any] = {
        "status": "blocked" if skip else "error",
        "benchmark_module": "benchmarks/bench_decode.py",
        "runs": 1,
        "real": [],
        "synthetic": [],
        "blocked": [],
        "report_path": None,
        "note": ("Synthetic figures measure harness plumbing only and are "
                 "flagged provisional; they must not be quoted as vendor-file "
                 "throughput."),
        "reason": "benchmark skipped on request" if skip else None,
    }
    if skip:
        return base

    json_out = raw_log_dir / f"bench_{stamp}.json"
    command = [sys.executable, "benchmarks/bench_decode.py", "--runs", "1",
               "--json-out", str(json_out)]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(command, cwd=repo_root, env=env,
                           capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not json_out.exists():
        base["status"] = "error"
        base["reason"] = _truncate_reason(
            f"benchmark exited {proc.returncode}: "
            + (proc.stderr or proc.stdout)[-MAX_REASON_CHARS:]
        )
        return base

    try:
        report = json.loads(json_out.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        base["status"] = "error"
        base["reason"] = _truncate_reason(f"benchmark JSON unreadable: {exc}")
        return base

    def _summarize(entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "backend": entry.get("backend"),
            "dataset": entry.get("dataset"),
            "status": entry.get("status"),
            "scans": entry.get("scans"),
            "peaks": entry.get("peaks"),
            "decode_s": entry.get("decode_s"),
            "peaks_per_s": entry.get("peaks_per_s"),
            "provisional": entry.get("provisional", False),
            "reason": mask_secrets(entry.get("reason")),
        }

    base["real"] = [_summarize(e) for e in report.get("real", [])]
    base["synthetic"] = [_summarize(e) for e in report.get("synthetic", [])]
    base["blocked"] = report.get("blocked", [])
    base["report_path"] = str(json_out.relative_to(repo_root))
    base["status"] = "ok"
    return base


# --------------------------------------------------------------------------- #
# Active agents (conversation-layer input)
# --------------------------------------------------------------------------- #


def _default_agent_dir() -> Optional[Path]:
    """Resolve the agent-workspace proxy directory from an explicit env var.

    No absolute workspace, session, or home path is hardcoded. When
    ``AGENT_WORKSPACE_DIR`` is unset, blank, or points at a missing directory,
    the proxy is reported as unavailable rather than probing a built-in
    location.
    """
    raw = os.environ.get("AGENT_WORKSPACE_DIR", "").strip()
    if not raw:
        return None
    candidate = Path(raw).expanduser()
    return candidate if candidate.is_dir() else None


def snapshot_active_agents(agent_dir: Optional[Path] = None) -> dict[str, Any]:
    """Report active agents as unknown unless the conversation layer supplies it.

    The VM process list cannot be mapped to agent identities: agent runtimes
    share a host supervisor, and PIDs cannot be attributed reliably. A
    directory listing of the agent workspace is recorded only as a filesystem
    proxy, never as a live active count.
    """
    resolved = agent_dir or _default_agent_dir()
    proxy_count: Optional[int] = None
    proxy_note = "agent workspace directory not found"
    if resolved is not None and resolved.is_dir():
        proxy_count = sum(1 for child in resolved.iterdir() if child.is_dir())
        proxy_note = ("filesystem listing of agent workspace directories; "
                       "stale/finished agents still occupy a directory, so "
                       "this is not a live active count")

    return {
        "active_count": None,
        "source": "conversation-layer input required",
        "process_probe": {
            "matched_processes": None,
            "method": "no reliable agent-pid mapping exposed in this VM; "
                      "processes are not attributed to agent identities",
        },
        "workspace_proxy": {
            "agent_dir": str(resolved) if resolved else None,
            "directory_count": proxy_count,
            "interpretation": proxy_note,
        },
        "note": ("Active agent count cannot be auto-detected from processes. "
                 "Do not impute a number (e.g. do not default to 20); the "
                 "orchestrator supplies the live count at conversation layer."),
    }


# --------------------------------------------------------------------------- #
# Scheduling feasibility
# --------------------------------------------------------------------------- #


def _process_matches(comm_name: str) -> bool:
    try:
        proc_entries = list(Path("/proc").iterdir())
    except OSError:
        return False
    for proc in proc_entries:
        if not proc.name.isdigit():
            continue
        try:
            comm = (proc / "comm").read_text().strip()
        except OSError:
            continue
        if comm == comm_name:
            return True
    return False


def probe_scheduling() -> dict[str, Any]:
    pid1_comm = ""
    try:
        pid1_comm = Path("/proc/1/comm").read_text().strip()
    except OSError:
        pass

    cron_daemon = _process_matches("cron") or _process_matches("crond")
    crontab_installed = False
    crontab_check = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
    if crontab_check.returncode == 0 and crontab_check.stdout.strip():
        crontab_installed = True

    systemd_active = pid1_comm == "systemd" and shutil.which("systemctl") is not None
    at_available = shutil.which("at") is not None

    persistent = cron_daemon or crontab_installed or systemd_active or at_available
    automation_state = "not_implemented" if not persistent else "detected"

    conclusion = (
        "No persistent scheduler daemon is running in this VM. Hourly reports "
        "are produced only when this script is invoked manually; there is no "
        "unattended hourly loop. A host-level cron/systemd unit would be "
        "required for unattended execution; installing one is out of scope "
        "for this worker and has not been done."
        if not persistent else
        "A persistent scheduler appears present; verify its entries before "
        "trusting unattended execution."
    )
    return {
        "pid1_comm": pid1_comm or None,
        "cron_daemon_running": cron_daemon,
        "crontab_installed": crontab_installed,
        "systemd_active": systemd_active,
        "at_daemon_available": at_available,
        "persistent_scheduler_detected": persistent,
        "automation_state": automation_state,
        "push_channel": {
            "available": False,
            "channel": None,
            "note": ("No reliable chat/CEO push channel is configured for "
                     "this task. Reports are written to local artifacts "
                     "only; nothing is sent to a chat group or person "
                     "automatically."),
        },
        "conclusion": conclusion,
    }


# --------------------------------------------------------------------------- #
# Blockers, suggestions, previous-snapshot trend
# --------------------------------------------------------------------------- #


def derive_blockers(report: dict[str, Any]) -> list[dict[str, Any]]:
    blockers: list[dict[str, Any]] = []
    pytest = report["pytest"]
    if pytest["status"] in ("fail", "error"):
        blockers.append({
            "id": "pytest-nonzero",
            "severity": "high",
            "source": "pytest",
            "detail": (f"pytest exit {pytest['exit_code']}: "
                       f"{pytest['failed'] or 0} failed, "
                       f"{pytest['errors'] or 0} errors, "
                       f"{pytest['skipped'] or 0} skipped. See "
                       f"{pytest['log_path']}."),
        })
    for fx in report["fixture_smoke"]["fixtures"]:
        if fx["status"] == "error":
            blockers.append({
                "id": f"fixture-{fx['name']}",
                "severity": "high",
                "source": "fixture",
                "detail": f"{fx['name']} smoke failed: {fx['reason']}",
            })
    for entry in report["benchmark"].get("real", []):
        if entry["status"] in ("blocked", "error"):
            blockers.append({
                "id": f"bench-{entry['backend']}",
                "severity": "medium",
                "source": "benchmark",
                "detail": (f"backend {entry['backend']} "
                           f"({entry['dataset']}): {entry['reason']}"),
            })
    if report["scheduling"]["automation_state"] == "not_implemented":
        blockers.append({
            "id": "no-scheduler",
            "severity": "medium",
            "source": "scheduler",
            "detail": ("No persistent scheduler or chat push channel is "
                       "active; this snapshot cannot recur unattended."),
        })
    if report["active_agents"]["active_count"] is None:
        blockers.append({
            "id": "agent-count-unknown",
            "severity": "low",
            "source": "conversation",
            "detail": "Active agent count is unavailable; supply it at "
                      "conversation layer before staffing decisions.",
        })
    return blockers


def derive_suggestions(report: dict[str, Any]) -> list[dict[str, Any]]:
    suggestions: list[dict[str, Any]] = []
    rank = 1
    for blocker in report["blockers"]:
        if blocker["source"] == "pytest":
            basis = "pytest reported failures/errors"
            action = "Open the failing nodeids from the pytest section and fix the top failure before the next hourly run."
        elif blocker["source"] == "fixture":
            basis = blocker["detail"]
            action = "Reproduce the fixture open manually with the contract reader and inspect decoder/registry behavior."
        elif blocker["source"] == "benchmark":
            basis = blocker["detail"]
            action = "Check the optional backend dependency; if it is unavailable, record it as blocked rather than comparing throughput."
        elif blocker["source"] == "scheduler":
            basis = "No daemon is active"
            action = ("Invoke `bash scripts/hourly_validation.sh` manually at "
                      "the next hour boundary; do not assume an unattended loop.")
        else:
            basis = blocker["detail"]
            action = "Provide the missing conversation-layer input in the next briefing."
        suggestions.append({"priority": rank, "suggestion": action, "basis": basis})
        rank += 1

    if not suggestions:
        suggestions.append({
            "priority": rank,
            "suggestion": "Keep the full regression green; compare benchmark "
                         "numbers against the previous snapshot for drift.",
            "basis": "all checked signals green",
        })
    return suggestions


def load_previous_snapshot(out_dir: Path, current_stamp: str) -> Optional[dict[str, Any]]:
    candidates = sorted(out_dir.glob("progress_*.json"))
    for path in reversed(candidates):
        if path.stem != f"progress_{current_stamp}":
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
    return None


def compare_previous(current: dict[str, Any], previous: Optional[dict[str, Any]]) -> dict[str, Any]:
    if previous is None:
        return {"previous_at": None, "note": "no earlier snapshot available"}
    prev_pytest = previous.get("pytest", {})
    delta = {
        "previous_at": previous.get("generated_at"),
        "passed_delta": (current["pytest"]["passed"] or 0) - (prev_pytest.get("passed") or 0),
        "failed_delta": (current["pytest"]["failed"] or 0) - (prev_pytest.get("failed") or 0),
        "errors_delta": (current["pytest"]["errors"] or 0) - (prev_pytest.get("errors") or 0),
    }
    return delta


# --------------------------------------------------------------------------- #
# Report assembly and Markdown rendering
# --------------------------------------------------------------------------- #


def _next_hour_boundary(now: datetime) -> datetime:
    return (now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))


def assemble_report(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = Path(args.repo_root).resolve()
    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = repo_root / out_dir
    raw_log_dir = out_dir / "raw"
    raw_log_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone(timedelta(hours=8)))
    stamp = now.strftime("%Y%m%d_%H%M%S")

    environment = collect_environment()
    git = collect_git_status(repo_root)
    pytest_summary = run_pytest(repo_root, raw_log_dir, stamp)

    # flatten pytest counts into top-level report fields
    counts = pytest_summary["counts"]
    pytest_report: dict[str, Any] = {
        "command": pytest_summary["command"],
        "exit_code": pytest_summary["exit_code"],
        "status": pytest_summary["status"],
        "collected": pytest_summary["collected"],
        "passed": counts["passed"],
        "failed": counts["failed"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
        "xfailed": counts["xfailed"],
        "xpassed": counts["xpassed"],
        "duration_seconds": pytest_summary["duration_seconds"],
        "failures": pytest_summary["failures"],
        "log_path": pytest_summary["log_path"],
        "selection_note": pytest_summary["selection_note"],
    }

    fixture_smoke = smoke_fixtures(repo_root)
    benchmark = run_benchmark(repo_root, raw_log_dir, stamp, skip=bool(args.skip_bench))
    scheduling = probe_scheduling()
    active_agents = snapshot_active_agents(Path(args.agent_dir) if args.agent_dir else None)

    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "generated_at": now.isoformat(),
        "timezone": TIMEZONE_NAME,
        "window": {
            "ends_at": WINDOW_END.isoformat(),
            "inside_window": now <= WINDOW_END,
            "next_suggested_run_at": _next_hour_boundary(now).isoformat(),
        },
        "environment": environment,
        "git": git,
        "pytest": pytest_report,
        "fixture_smoke": fixture_smoke,
        "benchmark": benchmark,
        "active_agents": active_agents,
        "scheduling": scheduling,
    }
    report["blockers"] = derive_blockers(report)
    report["next_hour_suggestions"] = derive_suggestions(report)

    previous = load_previous_snapshot(out_dir, stamp)
    report["comparison_to_previous"] = compare_previous(report, previous)

    report["artifacts"] = {
        "json_path": str((out_dir / f"progress_{stamp}.json").relative_to(repo_root)),
        "markdown_path": str((out_dir / f"progress_{stamp}.md").relative_to(repo_root)),
        "raw_log_dir": str(raw_log_dir.relative_to(repo_root)),
    }
    return report


def _md(value: Any) -> str:
    """Render a possibly-null value for Markdown; nulls show as an em dash."""
    return "—" if value is None else str(value)


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# Hourly progress — {report['generated_at']}")
    lines.append("")
    window = report["window"]
    lines.append(f"- Audit window ends: {window['ends_at']}")
    lines.append(f"- Inside window: {str(window['inside_window']).lower()}")
    lines.append(f"- Next suggested manual run: {window['next_suggested_run_at']}")
    lines.append("")

    env = report["environment"]
    lines.append("## Environment")
    lines.append("")
    lines.append(f"- Python: {env['python_version']} ({env['python_executable']})")
    lines.append(f"- Platform: {env['platform']} / {env['machine']}")
    pkg = env["packages"]
    lines.append("- Relevant packages: " + ", ".join(
        f"{name}={version if version is not None else 'not installed'}"
        for name, version in pkg.items()
    ))
    lines.append("")

    git = report["git"]
    lines.append("## Git")
    lines.append("")
    lines.append(f"- Branch: {git['branch']}  HEAD: {git['head_sha']}")
    lines.append(f"- Dirty: {str(git['dirty']).lower()} ({git['changed_entry_count']} entries)")
    if git["changed_entries"]:
        lines.append("- Changed entries (capped):")
        for entry in git["changed_entries"]:
            lines.append(f"  - `{entry}`")
    lines.append("")

    pt = report["pytest"]
    lines.append("## Pytest")
    lines.append("")
    lines.append(f"- Status: **{pt['status']}**  exit code: {pt['exit_code']}")
    lines.append(f"- Collected: {_md(pt['collected'])} | passed: {_md(pt['passed'])} | "
                 f"failed: {_md(pt['failed'])} | errors: {_md(pt['errors'])} | "
                 f"skipped: {_md(pt['skipped'])} | xfailed: {_md(pt['xfailed'])} | "
                 f"xpassed: {_md(pt['xpassed'])} | duration: {_md(pt['duration_seconds'])}s")
    lines.append(f"- Log: `{pt['log_path']}`")
    if pt["failures"]:
        lines.append("- Failures:")
        for failure in pt["failures"]:
            lines.append(f"  - `{failure['nodeid']}` — {failure.get('reason') or 'see log'}")
    lines.append("")

    smoke = report["fixture_smoke"]
    lines.append("## Real-fixture smoke")
    lines.append("")
    lines.append(f"- Overall: **{smoke['status']}**")
    lines.append("")
    lines.append("| Fixture | Status | Spectra | Peaks | RT seen | Reason |")
    lines.append("|---|---|---|---|---|---|")
    for fx in smoke["fixtures"]:
        lines.append(
            f"| {fx['name']} | {fx['status']} | {_md(fx['spectra'])} | {_md(fx['peaks'])} "
            f"| {_md(fx['retention_time_seen'])} | {fx.get('reason') or ''} |"
        )
    lines.append("")

    bench = report["benchmark"]
    lines.append("## Benchmark summary")
    lines.append("")
    lines.append(f"- Status: **{bench['status']}**  module: `{bench['benchmark_module']}`")
    if bench.get("reason"):
        lines.append(f"- Reason: {bench['reason']}")
    if bench["real"]:
        lines.append("")
        lines.append("| Backend | Dataset | Status | Scans | Peaks | decode s | peaks/s |")
        lines.append("|---|---|---|---|---|---|---|")
        for b in bench["real"]:
            lines.append(
                f"| {b['backend']} | {_md(b['dataset'])} | {b['status']} | {_md(b['scans'])} "
                f"| {_md(b['peaks'])} | {_md(b['decode_s'])} | {_md(b['peaks_per_s'])} |"
            )
    if bench["synthetic"]:
        lines.append("")
        lines.append("- Synthetic (plumbing only, provisional):")
        for b in bench["synthetic"]:
            lines.append(f"  - {b['backend']}: {_md(b['scans'])} scans, {_md(b['peaks'])} peaks, "
                         f"{_md(b['decode_s'])}s")
    lines.append("")
    lines.append(f"- Note: {bench['note']}")
    lines.append("")

    agents = report["active_agents"]
    lines.append("## Active agents")
    lines.append("")
    lines.append(f"- Active count: **unavailable** ({agents['source']})")
    proxy = agents["workspace_proxy"]
    lines.append(f"- Workspace directory proxy: {_md(proxy['directory_count'])} entries "
                 f"({proxy['interpretation']})")
    lines.append(f"- Note: {agents['note']}")
    lines.append("")

    sched = report["scheduling"]
    lines.append("## Scheduling feasibility")
    lines.append("")
    lines.append(f"- PID 1: {sched['pid1_comm']}")
    lines.append(f"- cron daemon running: {str(sched['cron_daemon_running']).lower()}")
    lines.append(f"- crontab installed: {str(sched['crontab_installed']).lower()}")
    lines.append(f"- systemd active: {str(sched['systemd_active']).lower()}")
    lines.append(f"- at daemon available: {str(sched['at_daemon_available']).lower()}")
    lines.append(f"- Persistent scheduler detected: "
                 f"{str(sched['persistent_scheduler_detected']).lower()}")
    lines.append(f"- Automation state: **{sched['automation_state']}**")
    lines.append(f"- Chat push available: {str(sched['push_channel']['available']).lower()} "
                 f"({sched['push_channel']['note']})")
    lines.append("")
    lines.append(f"Conclusion: {sched['conclusion']}")
    lines.append("")

    lines.append("## Blockers")
    lines.append("")
    if report["blockers"]:
        for blocker in report["blockers"]:
            lines.append(f"- **[{blocker['severity']}]** `{blocker['source']}` "
                         f"{blocker['id']}: {blocker['detail']}")
    else:
        lines.append("- None.")
    lines.append("")

    lines.append("## Next-hour suggestions")
    lines.append("")
    for suggestion in report["next_hour_suggestions"]:
        lines.append(f"{suggestion['priority']}. {suggestion['suggestion']} "
                     f"(basis: {suggestion['basis']})")
    lines.append("")

    trend = report["comparison_to_previous"]
    lines.append("## Comparison to previous snapshot")
    lines.append("")
    lines.append(f"- Previous: {trend.get('previous_at') or 'none'}")
    if trend.get("previous_at"):
        lines.append(f"- passed delta: {trend['passed_delta']} | "
                     f"failed delta: {trend['failed_delta']} | "
                     f"errors delta: {trend['errors_delta']}")
    else:
        lines.append(f"- {trend.get('note', '')}")
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict[str, Any], repo_root: Path) -> tuple[Path, Path]:
    out_dir = repo_root / Path(report["artifacts"]["json_path"]).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = repo_root / report["artifacts"]["json_path"]
    md_path = repo_root / report["artifacts"]["markdown_path"]
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


def overall_status(report: dict[str, Any]) -> str:
    if report["pytest"]["status"] != "pass":
        return "fail"
    if any(fx["status"] == "error" for fx in report["fixture_smoke"]["fixtures"]):
        return "fail"
    return "green"


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo-root", default=str(REPO_ROOT))
    parser.add_argument("--out-dir", default="artifacts/progress")
    parser.add_argument("--agent-dir", default=None,
                        help="override agent workspace directory for the proxy listing")
    parser.add_argument("--skip-bench", action="store_true",
                        help="skip the benchmark pass (recorded as blocked)")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    repo_root = Path(args.repo_root).resolve()
    try:
        report = assemble_report(args)
        json_path, md_path = write_report(report, repo_root)
    except Exception as exc:  # infrastructure failure: surface real exit code 2
        print(f"progress report infrastructure failure: {_truncate_reason(exc)}",
              file=sys.stderr)
        return 2

    status = overall_status(report)
    print(f"wrote {json_path.relative_to(repo_root)}")
    print(f"wrote {md_path.relative_to(repo_root)}")
    print(f"overall: {status}")
    return 0 if status == "green" else 1


if __name__ == "__main__":
    raise SystemExit(main())
