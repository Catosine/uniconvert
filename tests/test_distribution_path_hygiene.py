"""Path hygiene for files bundled into the sdist (docs and notebooks).

``MANIFEST.in`` ships ``docs/*.md`` and ``notebooks/*.ipynb`` in the source
distribution. A build-machine home directory, concrete session identifier,
agent workspace path, sandbox hostname, or ``/tmp`` scratch path baked into
those files would leak into a public sdist. This suite enumerates the tracked
markdown / notebook files the manifest includes and rejects such concrete
paths.

Allowed:

* Deterministic placeholders (``<repo-root>``, ``<workspace-root>``,
  ``<home>``, ``<session-id>``, ``<scratch>/...``, ``<site-packages>`` and
  friends) -- angle-bracket tokens are stripped before matching.
* Deliberate synthetic fixture strings; those live under ``tests/`` and are
  not part of this scan.

This test audits committed/default file content, not runtime-captured
evidence, and does not require any mounted external corpus.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

SESSION_ID = "38461044007572994"

#: Concrete host / session / scratch identifiers that must not ship. Matching
#: mirrors ``scripts/sanitize_public_evidence.py`` boundary rules: the home
#: username and the session id are matched only at path-token boundaries, so
#: a sibling username (``/home/user2``), a mantissa/hex/bare-integer digit
#: run (``9.3846…e2``, ``0x3846…``, ``count=3846…``) is not mistaken for a
#: leak.
_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("home", re.compile(r"/home/user(?![A-Za-z0-9-])")),
    ("session_workspace", re.compile(r"Doubao/chats")),
    ("session_id", re.compile(
        rf"(?<![0-9A-Za-z_.:=#@]){SESSION_ID}(?![0-9A-Za-z_.:])")),
    ("sandbox_host", re.compile(r"vefaas-[A-Za-z0-9-]+sandbox", re.IGNORECASE)),
    ("scratch_tmp", re.compile(
        r"(?<![A-Za-z0-9.-])/tmp/[^\s\"'`,)]*")),
    # Concrete ``.sessions/<id>`` segment; the ``<session-id>`` placeholder
    # is stripped before matching, so a bracketed token here does not match.
    ("session_dir", re.compile(r"\.sessions/[A-Za-z0-9][\w.-]*")),
)

#: The real checkout-root composite. Applied on top of the generic patterns
#: for every shipped file; used alone for fixture-spec docs below.
_REAL_CHECKOUT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("checkout_home", re.compile(r"/home/user/Doubao")),
    ("session_workspace", re.compile(rf"Doubao/chats/{SESSION_ID}")),
)

#: Docs that intentionally quote sanitizer adversarial examples: synthetic
#: usernames, synthetic sandbox hostnames, session digits inside scientific
#: notation / hex / bare integers, and example ``/tmp`` scratch paths. These
#: are deliberate fixture strings, not build-machine paths. They are checked
#: only for the real checkout-root composite; the synthetic rule examples
#: must stay readable as test specifications. If a new internal redteam report
#: is added here, review that it quotes only synthetic examples.
_FIXTURE_SPEC_DOCS = frozenset({"docs/EVIDENCE_SANITIZER_ADVERSARIAL.md"})

#: Placeholder tokens such as ``<repo-root>`` / ``<scratch>/venv``.
_PLACEHOLDER = re.compile(r"<[^>\s]+>")

MANIFEST = ROOT / "MANIFEST.in"


def _tracked_shipped_files() -> list[Path]:
    """Tracked md/ipynb files the manifest bundles into the sdist."""
    try:
        proc = subprocess.run(
            ["git", "ls-files", "docs", "notebooks"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        rels = [
            line for line in proc.stdout.splitlines()
            if line.endswith((".md", ".ipynb"))
        ]
    except (FileNotFoundError, subprocess.CalledProcessError):
        rels = []
        for base, suffix in ((ROOT / "docs", ".md"),
                             (ROOT / "notebooks", ".ipynb")):
            if base.is_dir():
                rels.extend(
                    str(p.relative_to(ROOT)) for p in base.rglob(f"*{suffix}")
                )
    return sorted(ROOT / rel for rel in rels)


def _find_leaks(text: str,
                patterns: tuple[tuple[str, re.Pattern[str]], ...] = _LEAK_PATTERNS
                ) -> list[str]:
    """Return ``kind:match`` leaks after stripping placeholder tokens."""
    scrubbed = _PLACEHOLDER.sub(" ", text)
    leaks: list[str] = []
    for kind, pattern in patterns:
        for match in pattern.finditer(scrubbed):
            # A `/tmp/...` segment inside a public URL is a website path, not
            # a build-machine scratch directory.
            if kind == "scratch_tmp" and "://" in scrubbed[:match.start()]:
                continue
            leaks.append(f"{kind}:{match.group(0)}")
    return leaks


def test_manifest_bundles_docs_and_notebooks() -> None:
    manifest = MANIFEST.read_text(encoding="utf-8")
    assert "recursive-include docs *.md" in manifest
    assert "recursive-include notebooks *.ipynb" in manifest

    files = _tracked_shipped_files()
    assert files, "expected tracked docs/*.md and notebooks/*.ipynb to audit"
    for path in files:
        assert path.relative_to(ROOT).parts[0] in ("docs", "notebooks")


@pytest.mark.parametrize("path", _tracked_shipped_files(),
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_shipped_doc_or_notebook_has_no_concrete_host_path(path: Path) -> None:
    rel = path.relative_to(ROOT).as_posix()
    text = path.read_text(encoding="utf-8")
    if rel in _FIXTURE_SPEC_DOCS:
        # Sanitizer rule-spec report: only the real checkout-root composite is
        # forbidden; synthetic examples are intentional fixture strings.
        leaks = _find_leaks(text, _REAL_CHECKOUT_PATTERNS)
    else:
        leaks = _find_leaks(text)
    assert not leaks, f"{rel}: leaked host paths {leaks}"


def test_fixture_spec_docs_exist_and_are_tracked() -> None:
    # Keep the allowlist honest: every listed spec doc must be a shipped,
    # tracked file, so a deleted or renamed report fails loudly here instead
    # of silently dropping out of the audit.
    tracked = {p.relative_to(ROOT).as_posix() for p in _tracked_shipped_files()}
    missing = sorted(_FIXTURE_SPEC_DOCS - tracked)
    assert not missing, f"fixture-spec docs no longer shipped: {missing}"


def test_placeholder_tokens_do_not_match_leak_patterns() -> None:
    sample = (
        "cd <repo-root>; root=<workspace-root>; home=<home>; "
        "session=<session-id>; venv=<scratch>/venv; "
        "site=<site-packages>/agilent_raw"
    )
    assert _find_leaks(sample) == []
    # A `/tmp/...` segment inside a public URL is not a scratch leak.
    url = "https://www.peptideatlas.org/tmp/mzML1.1.0_plain.html"
    assert _find_leaks(url) == []


def test_home_and_session_boundary_rules() -> None:
    # Guard: the real build-machine home prefix matches, but a sibling
    # username and a session-id digit run inside a mantissa / hex / bare
    # scalar do not.
    assert _find_leaks("/home/user/checkout-a/repo") == ["home:/home/user"]
    assert _find_leaks("/home/user2/checkout-a/repo") == []
    assert _find_leaks("9.38461044007572994e2") == []
    assert _find_leaks("count=38461044007572994") == []
    assert _find_leaks("0x38461044007572994") == []
    checkout_leaks = _find_leaks(f"/home/user/Doubao/chats/{SESSION_ID}/repo")
    assert "home:/home/user" in checkout_leaks
    assert "session_workspace:Doubao/chats" in checkout_leaks
    assert f"session_id:{SESSION_ID}" in checkout_leaks
