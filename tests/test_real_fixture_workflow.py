"""Static contract for the real-fixture Linux/macOS CI workflow.

These tests validate workflow structure only. They do not claim that a macOS
runner has executed; the run log produced by GitHub Actions remains the required
execution evidence.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "real-fixtures.yml"
EXPECTED_TESTS = {
    "tests/test_integration_regressions.py",
    "tests/test_masshunter_rainbow.py",
    "tests/test_real_samples.py",
    "tests/test_real_output_readback.py",
    "tests/test_standalone_channels.py",
}


@pytest.fixture(scope="module")
def workflow() -> dict:
    assert WORKFLOW.is_file()
    loaded = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _job(workflow: dict) -> dict:
    return workflow["jobs"]["real-fixtures"]


def _steps(workflow: dict) -> list[dict]:
    return _job(workflow).get("steps", [])


def _step_text(step: dict) -> str:
    return " ".join(str(value) for value in step.values())


def _job_text(workflow: dict) -> str:
    return yaml.safe_dump(_job(workflow), sort_keys=False)


def test_real_fixture_job_runs_on_both_contract_platforms(workflow: dict) -> None:
    job = _job(workflow)
    assert job["runs-on"] == "${{ matrix.os }}"
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "macos-latest"}
    assert job["strategy"]["matrix"]["python-version"] == ["3.12"]
    assert job["strategy"]["fail-fast"] is False


def test_real_fixture_job_fetches_verified_samples_without_secrets(workflow: dict) -> None:
    raw = WORKFLOW.read_text(encoding="utf-8")
    text = _job_text(workflow)
    assert "scripts/download_public_samples.py" in raw
    assert "--fixtures amber orange copper gold" in raw
    assert "secrets." not in raw
    assert "openaraw" not in text.lower(), "real-fixture CI must test the portable rainbow path"
    assert '.[rainbow,lzf,validation]' in text


def test_real_fixture_job_runs_decoding_and_independent_readback(workflow: dict) -> None:
    text = _job_text(workflow)
    for test_file in EXPECTED_TESTS:
        assert test_file in text
    assert "python -m pytest" in text
    assert "set -euo pipefail" in text
    assert "tee" in text, "CI must retain the actual pytest output"
    assert "actions/upload-artifact@v4" in text
    assert "always()" in text


def test_pytest_step_deselects_external_and_slow_tests(workflow: dict) -> None:
    pytest_step = next(
        step for step in _steps(workflow)
        if "python -m pytest" in str(step.get("run", ""))
    )
    run = pytest_step["run"]
    assert "not external" in run and "not slow" in run, (
        "real-fixture job must deselect external/slow large-data tests"
    )


def test_log_directory_is_created_before_early_stages(workflow: dict) -> None:
    """W-4a: the diagnostic dir exists before download/install can fail."""
    steps = _steps(workflow)
    names = [str(step.get("name", "")) for step in steps]
    mkdir_index = next(
        i for i, step in enumerate(steps)
        if "mkdir" in str(step.get("run", ""))
    )
    download_index = next(
        i for i, step in enumerate(steps)
        if "download_public_samples" in str(step.get("run", ""))
    )
    assert mkdir_index < download_index, "log dir must exist before the fetch step"
    # Early stages tee their own diagnostic logs into the uploaded directory.
    download_run = steps[download_index].get("run", "")
    assert "tee" in download_run, "fetch stage failure must leave an uploadable log"
    assert any("artifacts/ci" in str(step.get("run", "")) for step in steps[:download_index + 1])
    assert names, "step names must be populated"


def test_lzf_codec_import_is_explicitly_verified(workflow: dict) -> None:
    """W-1: the lzf codec must prove importable after install, before decode."""
    import_step = next(
        step for step in _steps(workflow)
        if "import lzf" in str(step.get("run", ""))
    )
    job_text = _job_text(workflow)
    steps = _steps(workflow)
    install_index = next(
        i for i, step in enumerate(steps) if "pip install" in str(step.get("run", ""))
    )
    import_index = steps.index(import_step)
    pytest_index = next(
        i for i, step in enumerate(steps)
        if "python -m pytest" in str(step.get("run", ""))
    )
    assert install_index < import_index < pytest_index
    assert "import lzf" in str(import_step["run"])
    assert "lzf" in job_text


def test_amber_profile_channel_scans_and_peaks_are_hard_asserted(workflow: dict) -> None:
    """W-2a/W-2b: profile channel identity, 500 scans, 103000 peaks are CI gates."""
    amber_step = next(
        step for step in _steps(workflow)
        if "MSProfile.bin" in str(step.get("run", ""))
    )
    run = str(amber_step["run"])
    assert "MSProfile.bin" in run, "on-disk profile channel must be checked"
    assert "500" in run, "scan count 500 must be an absolute assertion"
    assert "103000" in run, "peak count 103000 must be an absolute assertion"
    assert "MSProfile.bin" in run and "native" in run, (
        "decoded channel identity must be asserted, not only a per-spectrum flag"
    )


def test_guard_step_runs_always_and_reads_the_pytest_log(workflow: dict) -> None:
    """W-3a: the skip guard runs after pytest (always) and fails the job."""
    steps = _steps(workflow)
    pytest_step = next(
        step for step in steps if "python -m pytest" in str(step.get("run", ""))
    )
    guard_step = next(
        step for step in steps
        if "check_real_fixture_log.py" in str(step.get("run", ""))
    )
    pytest_index = steps.index(pytest_step)
    guard_index = steps.index(guard_step)
    assert guard_index > pytest_index
    assert str(guard_step.get("if", "")) == "${{ always() }}"

    pytest_log = next(
        token.strip('"').strip("'")
        for token in pytest_step["run"].split()
        if token.strip('"').strip("'").endswith(".log")
    )
    guard_run = str(guard_step["run"])
    assert pytest_log in guard_run, "guard must inspect the same tee'd pytest log"
    # The guard must not be allowed to swallow a non-zero exit code.
    assert "continue-on-error" not in _job_text(workflow)
    assert "|| true" not in _job_text(workflow)


def test_upload_collects_logs_and_audit_evidence(workflow: dict) -> None:
    upload_step = next(
        step for step in _steps(workflow) if "upload-artifact" in str(step.values())
    )
    assert str(upload_step.get("if", "")) == "${{ always() }}"
    path = str(upload_step.get("with", {}).get("path", ""))
    assert "artifacts/ci/*.log" in path
    assert "artifacts/verification/*.json" in path


def test_real_fixture_triggers_cover_push_pr_and_manual(workflow: dict) -> None:
    triggers = workflow.get("on") or workflow.get(True) or {}
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["pull_request"]["branches"] == ["main"]
    assert "workflow_dispatch" in triggers


def test_ci_docs_distinguish_static_checks_from_runner_evidence() -> None:
    docs = (ROOT / "docs" / "CI.md").read_text(encoding="utf-8")
    assert "real-fixtures.yml" in docs
    assert "amber orange copper gold" in docs
    assert "54 passed" in docs and "4 skipped" in docs
    assert "macOS" in docs
    assert "not evidence that a hosted macOS runner has executed" in docs
