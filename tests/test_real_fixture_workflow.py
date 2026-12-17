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


def _job_text(workflow: dict) -> str:
    return yaml.safe_dump(workflow["jobs"]["real-fixtures"], sort_keys=False)


def test_real_fixture_job_runs_on_both_contract_platforms(workflow: dict) -> None:
    job = workflow["jobs"]["real-fixtures"]
    assert job["runs-on"] == "${{ matrix.os }}"
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "macos-latest"}
    assert job["strategy"]["matrix"]["python-version"] == ["3.12"]
    assert job["strategy"]["fail-fast"] is False


def test_real_fixture_job_fetches_verified_samples_without_secrets(workflow: dict) -> None:
    raw = WORKFLOW.read_text(encoding="utf-8")
    text = _job_text(workflow)
    assert "scripts/fetch_rainbow_fixtures.py" in text
    assert "--fixtures amber orange copper gold" in text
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


def test_real_fixture_triggers_cover_push_pr_and_manual(workflow: dict) -> None:
    triggers = workflow.get("on") or workflow.get(True) or {}
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["pull_request"]["branches"] == ["main"]
    assert "workflow_dispatch" in triggers


def test_ci_docs_distinguish_static_checks_from_runner_evidence() -> None:
    docs = (ROOT / "docs" / "CI.md").read_text(encoding="utf-8")
    assert "real-fixtures.yml" in docs
    assert "amber orange copper gold" in docs
    assert "58 passed" in docs and "4 skipped" in docs
    assert "macOS" in docs
    assert "not evidence that a hosted macOS runner has executed" in docs
