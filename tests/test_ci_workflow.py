"""Static validation of the agilent-raw CI workflow.

These checks parse ``.github/workflows/ci.yml`` locally; they do not launch a
GitHub Actions runner. The cross-platform matrix, the required pipeline steps,
and the secret/fixture boundaries are verified structurally.

Verification boundary: the local environment cannot start a macOS runner, so
macOS coverage is asserted from the workflow matrix here rather than by
executing the macOS job. See ``docs/CI.md`` for the same boundary statement.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "ci.yml"
DOCS_PATH = ROOT / "docs" / "CI.md"

EXPECTED_OS = {"ubuntu-latest", "macos-latest"}
EXPECTED_PYTHON = {"3.10", "3.12", "3.13"}


@pytest.fixture(scope="module")
def workflow() -> dict:
    assert WORKFLOW_PATH.is_file(), f"missing workflow: {WORKFLOW_PATH}"
    loaded = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), "workflow must be a YAML mapping"
    return loaded


def _triggers(workflow: dict) -> dict:
    # PyYAML parses the bare `on:` key as the boolean ``True``.
    return workflow.get("on") or workflow.get(True) or {}


def _steps(job: dict) -> list[dict]:
    return job.get("steps", [])


def _step_text(step: dict) -> str:
    return " ".join(str(value) for value in step.values()).lower()


def _job_text(job: dict) -> str:
    return yaml.safe_dump(job, sort_keys=False).lower()


# --- Structure and triggers -------------------------------------------------


def test_workflow_defines_required_jobs(workflow: dict):
    jobs = workflow.get("jobs", {})
    assert set(jobs) >= {"test", "large-corpus"}


def test_routine_triggers_are_push_pull_request_and_manual(workflow: dict):
    triggers = _triggers(workflow)
    assert "push" in triggers
    assert "pull_request" in triggers
    assert "workflow_dispatch" in triggers
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["pull_request"]["branches"] == ["main"]


# --- Matrix -----------------------------------------------------------------


def test_os_matrix_matches_contract(workflow: dict):
    matrix = workflow["jobs"]["test"]["strategy"]["matrix"]
    assert set(matrix["os"]) == EXPECTED_OS


def test_python_matrix_matches_contract(workflow: dict):
    matrix = workflow["jobs"]["test"]["strategy"]["matrix"]
    assert set(matrix["python-version"]) == EXPECTED_PYTHON


def test_macos_is_declared_in_matrix_and_runs(workflow: dict):
    # macOS must be a real matrix entry that feeds `runs-on`, not only a line
    # mentioned in the workflow comment or the documentation.
    test_job = workflow["jobs"]["test"]
    matrix_os = test_job["strategy"]["matrix"]["os"]
    assert "macos-latest" in matrix_os
    assert "${{ matrix.os }}" in test_job["runs-on"]


def test_matrix_does_not_fail_fast_partially(workflow: dict):
    strategy = workflow["jobs"]["test"]["strategy"]
    assert strategy.get("fail-fast") is False


# --- Pipeline steps ----------------------------------------------------------


def test_install_pytest_build_wheel_smoke_and_cli_steps_present(workflow: dict):
    texts = [_step_text(step) for step in _steps(workflow["jobs"]["test"])]

    assert any("pip install" in t and "pytest" in t for t in texts)
    assert any("psutil" in t for t in texts), "psutil (compat checks) missing from tooling"
    assert any("pip install -e" in t for t in texts), "editable install step missing"
    pytest_step = next(t for t in texts if "python -m pytest" in t)
    assert "not external" in pytest_step and "not slow" in pytest_step, (
        "routine CI must deselect external/slow large-data tests"
    )
    assert any("python -m build" in t for t in texts), "build step missing"
    assert any("venv" in t and "dist/*.whl" in t for t in texts), "wheel smoke missing"
    assert any("import agilent_raw" in t for t in texts), "wheel smoke must import the package"
    assert any("agilent_raw" in t and "--help" in t for t in texts), "CLI smoke missing"


def test_wheel_smoke_installs_the_artifact_in_an_isolated_env(workflow: dict):
    smoke = next(
        step for step in _steps(workflow["jobs"]["test"])
        if "wheel" in _step_text(step) and "smoke" in _step_text(step)
    )
    text = _step_text(smoke)
    assert "venv" in text, "wheel smoke must use a fresh virtual environment"
    assert "dist/*.whl" in text
    assert "import agilent_raw" in text
    assert "pip install -e" not in text, "wheel smoke must not reuse the editable install"


def test_cli_smoke_checks_module_or_console_entry(workflow: dict):
    cli = next(
        step for step in _steps(workflow["jobs"]["test"])
        if "cli" in _step_text(step)
    )
    text = _step_text(cli)
    assert "agilent_raw" in text
    assert "--help" in text
    assert "set -e" in text, "CLI smoke must fail loudly when the entry is broken"


# --- Secrets and fixtures ----------------------------------------------------


_HARDCODED_SECRET_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*[\"'][^\"']{12,}[\"']"),
]


def test_no_hardcoded_credentials_in_workflow():
    raw = WORKFLOW_PATH.read_text(encoding="utf-8")
    for pattern in _HARDCODED_SECRET_PATTERNS:
        assert not pattern.search(raw), f"possible hardcoded credential matched: {pattern.pattern}"


def test_routine_job_uses_no_secrets(workflow: dict):
    test_text = _job_text(workflow["jobs"]["test"])
    assert "secrets." not in test_text, "routine CI must not reference repository secrets"


def test_large_corpus_job_is_manual_only(workflow: dict):
    corpus = workflow["jobs"]["large-corpus"]
    condition = str(corpus.get("if", ""))
    assert "workflow_dispatch" in condition
    assert "push" not in condition
    assert "pull_request" not in condition


def test_routine_job_does_not_download_fixtures(workflow: dict):
    for step in _steps(workflow["jobs"]["test"]):
        text = _step_text(step)
        assert "curl" not in text
        assert "wget" not in text
        assert "corpus" not in text, "routine CI must not reference the large corpus fixture"


def test_corpus_job_reads_fixture_config_from_secrets_or_vars(workflow: dict):
    corpus_text = _job_text(workflow["jobs"]["large-corpus"])
    # Any sensitive configuration must arrive at run time from secrets/vars,
    # never as an inline literal in the YAML.
    assert "secrets." in corpus_text or "vars." in corpus_text
    assert "ghp_" not in corpus_text


def test_corpus_job_requires_url_and_sha256_before_pytest(workflow: dict):
    """SEC-06: URL and SHA-256 are validated before any test runs.

    The manual corpus job fails hard when either secret is unset, and the
    downloaded bundle checksum is verified unconditionally (no optional
    ``if [ -n ... ]`` guard around ``sha256sum``).
    """
    corpus = workflow["jobs"]["large-corpus"]
    steps = _steps(corpus)
    resolve_step = next(
        step for step in steps if "fixture" in str(step.get("name", "")).lower()
    )
    script = resolve_step.get("run", "")

    assert '[ -z "${CORPUS_FIXTURE_URL:-}" ]' in script
    assert '[ -z "${CORPUS_FIXTURE_SHA256:-}" ]' in script
    # Each unset guard exits non-zero before the bundle is downloaded.
    assert script.count("exit 1") >= 2
    # Checksum verification is unconditional, not wrapped in an optional guard.
    assert 'if [ -n "${CORPUS_FIXTURE_SHA256:-}" ]' not in script
    assert "sha256sum -c -" in script

    # The validation step precedes the pytest step in job order.
    resolve_index = steps.index(resolve_step)
    pytest_step = next(
        step for step in steps if "python -m pytest" in str(step.get("run", ""))
    )
    assert resolve_index < steps.index(pytest_step)


def test_corpus_job_runs_the_full_suite(workflow: dict):
    corpus_text = _job_text(workflow["jobs"]["large-corpus"])
    assert "python -m pytest" in corpus_text
    assert "not external" not in corpus_text
    assert "not slow" not in corpus_text


# --- Documentation -----------------------------------------------------------


def test_docs_describe_platform_python_matrix_and_boundary():
    assert DOCS_PATH.is_file(), f"missing docs: {DOCS_PATH}"
    docs = DOCS_PATH.read_text(encoding="utf-8").lower()
    for token in EXPECTED_OS | EXPECTED_PYTHON:
        assert token.lower() in docs, f"docs do not mention {token}"
    assert "macos" in docs
    assert "workflow_dispatch" in docs or "manual" in docs
    assert "static" in docs, "docs must state the local static-verification boundary"
