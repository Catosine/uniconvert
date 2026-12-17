"""Unit tests for the hourly progress report collector and renderer.

These tests stay at the parsing / policy / rendering boundary: they do not run
the full pytest suite or the benchmark. Heavy collection paths are exercised
by a manual `scripts/hourly_validation.sh` run; see `docs/HOURLY_OPERATIONS.md`.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import write_progress_report as wpr  # noqa: E402


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


def _base_report() -> dict:
    return {
        "schema": wpr.REPORT_SCHEMA,
        "generated_at": "2026-12-17T18:00:00+08:00",
        "timezone": "Asia/Shanghai",
        "window": {
            "ends_at": "2026-12-18T09:00:00+08:00",
            "inside_window": True,
            "next_suggested_run_at": "2026-12-17T19:00:00+08:00",
        },
        "environment": {
            "python_version": "3.12.11",
            "python_executable": "/usr/bin/python3",
            "platform": "linux",
            "machine": "x86_64",
            "packages": {"numpy": "1.26.0", "pytest": "9.2.0"},
        },
        "git": {
            "branch": "main",
            "head_sha": "abc123",
            "dirty": False,
            "changed_entry_count": 0,
            "changed_entries": [],
            "truncated": False,
        },
        "pytest": {
            "command": ["python3", "-m", "pytest", "tests/", "-q"],
            "exit_code": 0,
            "status": "pass",
            "collected": 10,
            "passed": 10,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
            "xfailed": 0,
            "xpassed": 0,
            "duration_seconds": 1.2,
            "failures": [],
            "log_path": "artifacts/progress/raw/pytest_x.log",
            "selection_note": "",
        },
        "fixture_smoke": {
            "status": "ok",
            "fixtures": [
                {"name": "amber.D", "path": "tests/fixtures/amber.D", "exists": True,
                 "status": "ok", "spectra": 3, "peaks": 100,
                 "retention_time_seen": True, "reason": None},
            ],
        },
        "benchmark": {
            "status": "ok",
            "benchmark_module": "benchmarks/bench_decode.py",
            "runs": 1,
            "real": [],
            "synthetic": [],
            "blocked": [],
            "report_path": None,
            "note": "synthetic plumbing only",
            "reason": None,
        },
        "active_agents": {
            "active_count": None,
            "source": "conversation-layer input required",
            "process_probe": {"matched_processes": None, "method": "no reliable mapping"},
            "workspace_proxy": {"agent_dir": None, "directory_count": None,
                                "interpretation": "directory not found"},
            "note": "do not impute",
        },
        "scheduling": {
            "pid1_comm": "dumb-init",
            "cron_daemon_running": False,
            "crontab_installed": False,
            "systemd_active": False,
            "at_daemon_available": False,
            "persistent_scheduler_detected": False,
            "automation_state": "not_implemented",
            "push_channel": {"available": False, "channel": None, "note": "no push"},
            "conclusion": "no persistent scheduler; manual invocation only",
        },
        "comparison_to_previous": {"previous_at": None, "note": "no earlier snapshot"},
        "blockers": [],
        "next_hour_suggestions": [],
    }


# --------------------------------------------------------------------------- #
# pytest summary parsing
# --------------------------------------------------------------------------- #


def test_parse_pytest_summary_passing():
    output = "======= 42 passed, 2 skipped in 3.21s ======="
    summary = wpr.parse_pytest_summary(output)
    assert summary["status"] == "pass"
    assert summary["counts"]["passed"] == 42
    assert summary["counts"]["skipped"] == 2
    assert summary["counts"]["failed"] is None
    assert summary["counts"]["errors"] is None
    assert summary["collected"] == 44
    assert summary["duration_seconds"] == 3.21


def test_parse_pytest_summary_failures_and_errors():
    output = "======= 2 failed, 10 passed, 1 error, 3 skipped in 5.10s ======="
    summary = wpr.parse_pytest_summary(output)
    assert summary["status"] == "fail"
    assert summary["counts"]["failed"] == 2
    assert summary["counts"]["errors"] == 1
    assert summary["counts"]["passed"] == 10
    assert summary["collected"] == 16


def test_parse_pytest_summary_unparseable_stays_null():
    summary = wpr.parse_pytest_summary("no summary line here")
    assert summary["status"] == "unknown"
    assert summary["collected"] is None
    assert summary["duration_seconds"] is None
    assert summary["counts"]["passed"] is None


def test_parse_pytest_failure_nodeids():
    output = (
        "FAILURES\n"
        "____ test_x.py::test_y ____\n"
        "FAILED tests/test_x.py::test_y - AssertionError: arrays differ\n"
        "ERRORS\n"
        "ERRORS tests/test_z.py::setup - DependencyError: rainbow missing\n"
    )
    summary = wpr.parse_pytest_summary(output)
    nodeids = [f["nodeid"] for f in summary["failures"]]
    assert "tests/test_x.py::test_y" in nodeids
    assert "tests/test_z.py::setup" in nodeids
    assert all(f["reason"] is None or "<redacted>" not in f["reason"] for f in summary["failures"])


# --------------------------------------------------------------------------- #
# Secret redaction
# --------------------------------------------------------------------------- #


def test_mask_secrets_assignment():
    text = "token=abc123secret API_KEY: sk-9f8e7d password=hunter2"
    masked = wpr.mask_secrets(text)
    assert "abc123secret" not in masked
    assert "sk-9f8e7d" not in masked
    assert "hunter2" not in masked
    assert masked.count("<redacted>") == 3


def test_mask_secrets_url_userinfo_and_query():
    url = "https://user:passw0rd@example.com/raw?access_token=tok-xyz&run=1"
    masked = wpr.mask_secrets(url)
    assert "passw0rd" not in masked
    assert "tok-xyz" not in masked
    assert "<redacted>" in masked


def test_mask_secrets_leaves_plain_text_and_none_alone():
    plain = "pytest exited 0; 10 passed in 1.2s"
    assert wpr.mask_secrets(plain) == plain
    assert wpr.mask_secrets(None) is None


# --------------------------------------------------------------------------- #
# Active agent count policy
# --------------------------------------------------------------------------- #


def test_active_agents_count_is_null_and_proxy_labeled(tmp_path):
    for name in ("s_aaa", "o_bbb", "m_ccc"):
        (tmp_path / name).mkdir()
    snapshot = wpr.snapshot_active_agents(agent_dir=tmp_path)

    assert snapshot["active_count"] is None
    assert snapshot["source"] == "conversation-layer input required"
    assert snapshot["process_probe"]["matched_processes"] is None
    assert snapshot["workspace_proxy"]["directory_count"] == 3
    assert "not a live active count" in snapshot["workspace_proxy"]["interpretation"]
    # The proxy count must never be promoted to the active count.
    assert snapshot["active_count"] != snapshot["workspace_proxy"]["directory_count"]


def test_markdown_does_not_impute_agent_count():
    report = _base_report()
    markdown = wpr.render_markdown(report)

    assert "unavailable" in markdown
    assert "conversation-layer input required" in markdown
    # No fabricated default such as 20 agents.
    assert "20 active" not in markdown.lower()
    assert "active count: 20" not in markdown.lower()


# --------------------------------------------------------------------------- #
# Blockers and suggestions
# --------------------------------------------------------------------------- #


def test_derive_blockers_from_pytest_failure():
    report = _base_report()
    report["pytest"]["status"] = "fail"
    report["pytest"]["failed"] = 1
    report["pytest"]["exit_code"] = 1

    blockers = wpr.derive_blockers(report)
    pytest_blockers = [b for b in blockers if b["source"] == "pytest"]
    assert len(pytest_blockers) == 1
    assert pytest_blockers[0]["severity"] == "high"
    assert "pytest exit 1" in pytest_blockers[0]["detail"]


def test_derive_blockers_from_fixture_error():
    report = _base_report()
    report["fixture_smoke"]["status"] = "partial"
    report["fixture_smoke"]["fixtures"].append(
        {"name": "copper.D", "path": "tests/fixtures/copper.D", "exists": True,
         "status": "error", "spectra": None, "peaks": None,
         "retention_time_seen": None, "reason": "FormatError: truncation"}
    )

    blockers = wpr.derive_blockers(report)
    fixture_blockers = [b for b in blockers if b["source"] == "fixture"]
    assert len(fixture_blockers) == 1
    assert fixture_blockers[0]["id"] == "fixture-copper.D"


def test_suggestions_reference_blockers():
    report = _base_report()
    report["pytest"]["status"] = "fail"
    report["pytest"]["failed"] = 1
    report["blockers"] = wpr.derive_blockers(report)
    suggestions = wpr.derive_suggestions(report)

    assert suggestions
    assert all("basis" in s and s["suggestion"] for s in suggestions)
    assert suggestions[0]["priority"] == 1


def test_blocker_detail_does_not_render_none_for_missing_counts():
    report = _base_report()
    report["pytest"]["status"] = "fail"
    report["pytest"]["failed"] = 1
    report["pytest"]["errors"] = None
    report["pytest"]["skipped"] = 4
    blockers = wpr.derive_blockers(report)
    pytest_blocker = next(b for b in blockers if b["source"] == "pytest")
    assert "None" not in pytest_blocker["detail"]
    assert "0 errors" in pytest_blocker["detail"]


def test_md_helper_renders_none_as_dash():
    assert wpr._md(None) == "—"
    assert wpr._md(3) == "3"
    assert wpr._md("ok") == "ok"


def test_overall_status_green_vs_fail():
    green = _base_report()
    assert wpr.overall_status(green) == "green"

    failed = _base_report()
    failed["pytest"]["status"] = "fail"
    assert wpr.overall_status(failed) == "fail"

    fixture_broken = _base_report()
    fixture_broken["fixture_smoke"]["fixtures"][0]["status"] = "error"
    assert wpr.overall_status(fixture_broken) == "fail"


# --------------------------------------------------------------------------- #
# Rendering and scheduling shape
# --------------------------------------------------------------------------- #


def test_markdown_renders_all_sections():
    report = _base_report()
    report["blockers"] = wpr.derive_blockers(report)
    report["next_hour_suggestions"] = wpr.derive_suggestions(report)
    markdown = wpr.render_markdown(report)

    for section in ("Environment", "Git", "Pytest", "Real-fixture smoke",
                    "Benchmark summary", "Active agents", "Scheduling feasibility",
                    "Blockers", "Next-hour suggestions"):
        assert f"## {section}" in markdown, section


def test_scheduling_probe_shape_is_boolean_and_labeled():
    probe = wpr.probe_scheduling()
    for key in ("cron_daemon_running", "crontab_installed", "systemd_active",
                "at_daemon_available", "persistent_scheduler_detected"):
        assert isinstance(probe[key], bool)
    assert probe["automation_state"] in ("not_implemented", "detected")
    assert probe["push_channel"]["available"] is False
    assert "conclusion" in probe
