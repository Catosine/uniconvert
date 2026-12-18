"""SEC-06 independent CI security redteam: corpus URL/SHA guard and secrets scan.

Ownership and boundary
-----------------------
This module is the SEC-06 redteam worker's only test surface. It does **not**
modify the implementation-owned ``.github/workflows/ci.yml`` or
``tests/test_ci_workflow.py``; it reads them statically.

Verification layers (no network, no Actions runner, no real secret):

* **Reference guard simulation** — a test-local function encodes the SEC-06
  contract: a corpus URL and SHA-256 are both required, the hash must be
  well-formed and match the downloaded bytes, and rejection happens before any
  test step.
* **Static workflow inspection** — the large-corpus job's fetch step must guard
  an empty URL and an empty SHA-256, run ``sha256sum -c`` unconditionally under
  ``set -euo pipefail``, and place that verification ahead of the pytest step.
* **Fetch-script behavior** — the pinned manifest downloader
  (``scripts/fetch_rainbow_fixtures.py``) rejects unknown fixtures, and its
  embedded manifest digests are well-formed hex; tampered staged bytes are
  flagged.
* **Committed-fixture secrets scan** — text files under ``tests/fixtures`` are
  scanned for credential patterns; measurement binaries are skipped so raw
  vendor data cannot produce a false positive.

No test is marked ``xfail`` or skipped; any non-blocking observation is
recorded factually in ``docs/CI_SECURITY_REDTEAM.md`` rather than worked around.
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
REAL_WORKFLOW = ROOT / ".github" / "workflows" / "real-fixtures.yml"
FETCH_SCRIPT = ROOT / "scripts" / "fetch_rainbow_fixtures.py"
FIXTURES_DIR = ROOT / "tests" / "fixtures"

#: 64 lowercase/uppercase hex SHA-256 (full-string match).
SHA256_RE = re.compile(r"[0-9a-fA-F]{64}")
COMMIT_SHA_RE = re.compile(r"[0-9a-f]{40}")

#: Credential patterns, mirrored from the CI static guard but kept independent.
SECRET_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*[\"'][^\"']{12,}[\"']"),
]

#: Vendor measurement binaries skipped by the fixture secrets scan. Raw binary
#: bytes are not credential text; scanning them would only create false
#: positives. Text-bearing vendor sidecars (.xml/.xsd/.reg/.mth/.ini/.txt/
#: .log/.mac/.bak) are still decoded and scanned.
BINARY_SUFFIXES = {".bin", ".ms", ".ch", ".msp"}


class CorpusRejection(Exception):
    """The simulated corpus guard rejected an unsafe/incomplete configuration."""


# --------------------------------------------------------------------------- #
# Reference guard simulation (SEC-06 contract)
# --------------------------------------------------------------------------- #


def simulate_corpus_guard(
    *,
    url: str | None,
    sha256: str | None,
    bundle_bytes: bytes = b"",
    require_sha: bool = True,
) -> dict[str, str]:
    """Enforce the SEC-06 corpus download contract on synthetic inputs.

    Returns the normalized configuration on success; raises
    :class:`CorpusRejection` otherwise. This mirrors the guard the manual
    large-corpus job is expected to apply before pytest runs.
    """
    normalized_url = (url or "").strip()
    if not normalized_url:
        raise CorpusRejection("corpus URL is empty")

    normalized_sha = (sha256 or "").strip()
    if require_sha and not normalized_sha:
        raise CorpusRejection("corpus SHA256 is empty")
    if normalized_sha and not SHA256_RE.fullmatch(normalized_sha):
        raise CorpusRejection("corpus SHA256 is not a 64-hex digest")

    if bundle_bytes and normalized_sha:
        actual = hashlib.sha256(bundle_bytes).hexdigest()
        if actual != normalized_sha.lower():
            raise CorpusRejection("corpus bundle SHA256 mismatch")

    return {"url": normalized_url, "sha256": normalized_sha.lower()}


# --- URL / SHA presence ------------------------------------------------------


def test_empty_url_is_rejected() -> None:
    for blank in ("", "   ", None):
        with pytest.raises(CorpusRejection, match="URL"):
            simulate_corpus_guard(url=blank, sha256="a" * 64)


def test_empty_sha_is_rejected_when_required() -> None:
    for blank in ("", "   ", None):
        with pytest.raises(CorpusRejection, match="SHA256"):
            simulate_corpus_guard(url="https://example.test/corpus.bundle", sha256=blank)


def test_malformed_sha_is_rejected_before_checksum() -> None:
    bad_hashes = [
        "a" * 63,  # too short
        "a" * 65,  # too long
        "g" + "a" * 63,  # non-hex char
        "z" * 64,  # non-hex char
        "",
    ]
    for bad in bad_hashes:
        with pytest.raises(CorpusRejection, match="SHA256"):
            simulate_corpus_guard(
                url="https://example.test/corpus.bundle", sha256=bad
            )


def test_matching_hash_proceeds_and_normalizes_case() -> None:
    payload = b"sealed corpus bundle\n"
    digest = hashlib.sha256(payload).hexdigest()
    config = simulate_corpus_guard(
        url="https://example.test/corpus.bundle",
        sha256=digest.upper(),
        bundle_bytes=payload,
    )
    assert config["sha256"] == digest


def test_mismatched_hash_is_rejected() -> None:
    payload = b"downloaded bytes"
    wrong = hashlib.sha256(b"other bytes").hexdigest()
    with pytest.raises(CorpusRejection, match="mismatch"):
        simulate_corpus_guard(
            url="https://example.test/corpus.bundle",
            sha256=wrong,
            bundle_bytes=payload,
        )


# --------------------------------------------------------------------------- #
# Static workflow inspection
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def ci_workflow() -> dict[str, Any]:
    assert CI_WORKFLOW.is_file(), f"missing workflow: {CI_WORKFLOW}"
    loaded = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return job.get("steps", [])


def _step_run(step: dict[str, Any]) -> str:
    return str(step.get("run", ""))


def _corpus_job(workflow: dict[str, Any]) -> dict[str, Any]:
    return workflow["jobs"]["large-corpus"]


def test_corpus_job_guards_empty_url_before_download(ci_workflow: dict[str, Any]) -> None:
    """An empty CORPUS_FIXTURE_URL must abort with a nonzero exit before curl."""
    fetch = next(
        step for step in _steps(_corpus_job(ci_workflow))
        if "fixture location" in str(step.get("name", "")).lower()
    )
    run = _step_run(fetch)
    assert "CORPUS_FIXTURE_URL" in run
    assert "[ -z" in run, "URL emptiness must be tested"
    assert "exit 1" in run, "empty URL must abort the job"
    # Guard sits ahead of the download in the same script.
    assert run.index("CORPUS_FIXTURE_URL") < run.index("curl")


def test_checksum_verification_precedes_pytest_step(ci_workflow: dict[str, Any]) -> None:
    """A bad hash must fail in the fetch step, before the pytest step runs."""
    steps = _steps(_corpus_job(ci_workflow))
    fetch_index = next(
        i for i, s in enumerate(steps)
        if "fixture location" in str(s.get("name", "")).lower()
    )
    pytest_index = next(
        i for i, s in enumerate(steps)
        if "python -m pytest" in _step_run(s)
    )
    assert fetch_index < pytest_index, "checksum verification must precede pytest"
    fetch_run = _step_run(steps[fetch_index])
    assert "sha256sum" in fetch_run and "-c" in fetch_run
    # Pipefail so a failing checksum aborts instead of slipping through.
    assert "set -euo pipefail" in fetch_run


def test_corpus_sha_is_required_and_checked_unconditionally(
    ci_workflow: dict[str, Any],
) -> None:
    """SEC-06: an empty SHA aborts like an empty URL; the checksum is not optional.

    The SHA guard mirrors the URL guard, and ``sha256sum -c`` runs for every
    download rather than being wrapped in a non-empty conditional.
    """
    fetch_run = _step_run(
        next(
            step for step in _steps(_corpus_job(ci_workflow))
            if "fixture location" in str(step.get("name", "")).lower()
        )
    )
    assert "CORPUS_FIXTURE_SHA256" in fetch_run
    # Empty-SHA guard present, same shape as the URL guard.
    assert re.search(r"if \[ -z[^\n]*CORPUS_FIXTURE_SHA256", fetch_run)
    assert "exit 1" in fetch_run
    # Checksum is unconditional: no `[ -n ]` opt-out around sha256sum.
    assert "[ -n" not in fetch_run
    assert "sha256sum -c -" in fetch_run


def test_corpus_config_arrives_from_secrets_or_vars_not_inline(
    ci_workflow: dict[str, Any],
) -> None:
    job_text = yaml.safe_dump(_corpus_job(ci_workflow), sort_keys=False)
    assert "secrets.CORPUS_FIXTURE_URL" in job_text
    assert "secrets.CORPUS_FIXTURE_SHA256" in job_text
    assert "vars.CORPUS_FIXTURE_DIR" in job_text
    # No concrete download URL or digest is committed inline.
    assert "https://" not in job_text
    assert not SHA256_RE.search(job_text)


def test_no_hardcoded_credentials_in_ci_workflow() -> None:
    raw = CI_WORKFLOW.read_text(encoding="utf-8")
    for pattern in SECRET_PATTERNS:
        assert not pattern.search(raw), f"credential matched in ci.yml: {pattern.pattern}"


# --------------------------------------------------------------------------- #
# Pinned manifest fetch-script behavior
# --------------------------------------------------------------------------- #


def _load_fetch_script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "fetch_rainbow_fixtures", FETCH_SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_manifest_digests_and_commit_are_well_formed() -> None:
    script = _load_fetch_script()
    assert COMMIT_SHA_RE.fullmatch(script.COMMIT)
    for fixture, entry in script.FIXTURES.items():
        for _rel, digest in entry["files"]:
            assert SHA256_RE.fullmatch(digest), f"{fixture}: bad digest {digest}"


def test_fetch_rejects_unknown_fixture_without_network(tmp_path: Path) -> None:
    script = _load_fetch_script()
    rc = script.fetch(["does-not-exist"], tmp_path, force=False)
    assert rc == 2


def test_sha256_digest_is_deterministic_and_tamper_aware(tmp_path: Path) -> None:
    script = _load_fetch_script()
    target = tmp_path / "sample.bin"
    target.write_bytes(b"abcdef")
    first = script._sha256(target)
    second = script._sha256(target)
    assert first == second and SHA256_RE.fullmatch(first)
    target.write_bytes(b"changed")
    assert script._sha256(target) != first


def test_classify_flags_missing_and_tampered_entries(tmp_path: Path) -> None:
    script = _load_fetch_script()
    fixture = "amber"
    bundle = script.FIXTURES[fixture]["bundle"]
    rel, expected = script.FIXTURES[fixture]["files"][0]
    # Present-but-tampered: random bytes cannot match the pinned digest.
    (tmp_path / bundle / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / bundle / rel).write_bytes(b"tampered")
    missing, mismatch, ok = script._classify(fixture, tmp_path)
    assert mismatch, "tampered staged file must be classified mismatch"
    assert not ok
    # A second absent entry is reported missing rather than silently ignored.
    assert any(entry[0] != rel for entry in missing)


def test_tarball_member_traversal_is_rejected() -> None:
    """Untrusted archive members must not escape the staging root."""
    script = _load_fetch_script()
    for unsafe in ("../escape.bin", "/etc/passwd", "a/../../b.bin"):
        with pytest.raises(ValueError, match="unsafe tarball member"):
            script._safe_member_name(unsafe)
    # A normal nested member is normalized and kept under the bundle.
    safe = script._safe_member_name("bundle.D/AcqData/f.bin")
    assert safe == "bundle.D/AcqData/f.bin" and not safe.startswith("/")


# --------------------------------------------------------------------------- #
# Committed-fixture secrets scan
# --------------------------------------------------------------------------- #


def test_real_fixture_workflow_carries_no_secrets() -> None:
    raw = REAL_WORKFLOW.read_text(encoding="utf-8")
    assert "secrets." not in raw
    assert "CORPUS_FIXTURE_URL" not in raw
    assert "CORPUS_FIXTURE_SHA256" not in raw


def test_committed_fixtures_contain_no_hardcoded_secrets() -> None:
    matches: list[str] = []
    scanned_text = 0
    for path in sorted(FIXTURES_DIR.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned_text += 1
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                matches.append(f"{path.relative_to(ROOT)}: {pattern.pattern}")
    assert scanned_text > 0, "expected to scan the committed fixture text files"
    assert not matches, f"possible hardcoded secrets in fixtures: {matches}"


def test_fixture_scanner_skips_measurement_binaries(tmp_path: Path) -> None:
    """Binary filtering is testable without redistributing vendor fixtures."""
    for name in ("scan.bin", "legacy.ms", "channel.ch", "spectrum.msp", "notes.txt"):
        (tmp_path / name).write_bytes(b"test payload")

    scanned = [
        path.name
        for path in tmp_path.iterdir()
        if path.is_file() and path.suffix.lower() not in BINARY_SUFFIXES
    ]
    assert scanned == ["notes.txt"]
