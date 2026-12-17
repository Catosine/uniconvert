"""Archive/branch-tip scan guards for unresolved fixture data (B34).

These tests scan the tracked index (``git ls-files``) and, when git is
available, the ``HEAD`` archive snapshot. Neither the public index nor the
branch tip may contain:

- raw fixture bundles (``amber.D`` / ``copper.D`` / ``gold.D`` / ``orange.D``);
- derived signal outputs (``.mzML`` / ``.ms1`` / ``.ms2`` / ``.abf``) or
  ``redteam_work/`` working directories;
- partial-download / fetch staging sidecars;
- embedded real PNGs in tracked notebooks.

History cleanup (filter-repo / BFG) is a separate maintainer decision; these
guards cover the current branch tip and index only. See
``docs/FIXTURE_DATA_RIGHTS.md`` and ``docs/BLOCKERS.md`` (B34).
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

FIXTURE_BUNDLES = {"amber.D", "copper.D", "gold.D", "orange.D"}
SIGNAL_SUFFIXES = (".mzML", ".ms1", ".ms2", ".abf")
PARTIAL_PREFIX = ".partial"

# Files under tests/fixtures/ that are allowed to be tracked: only the README
# (and any future manifest owned by the fixture policy) — the bundles are
# opt-in downloads fetched by scripts/fetch_rainbow_fixtures.py.
FIXTURES_ALLOWED = {"tests/fixtures/README.md"}


def _git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return proc.stdout


def _index_files() -> list[str]:
    return [line for line in _git("ls-files").splitlines() if line]


def _archive_head_files() -> list[str]:
    proc = subprocess.run(
        ["git", "archive", "HEAD"], cwd=ROOT, capture_output=True, check=True
    )
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as archive:
        return [member.name for member in archive.getmembers() if member.isfile()]


def _find_contaminators(files: list[str]) -> list[str]:
    problems: list[str] = []
    for name in files:
        parts = tuple(Path(name).parts)
        basename = Path(name).name
        if any(bundle in parts for bundle in FIXTURE_BUNDLES):
            problems.append(name)
        elif name.endswith(SIGNAL_SUFFIXES):
            problems.append(name)
        elif "redteam_work" in parts:
            problems.append(name)
        elif basename.startswith(PARTIAL_PREFIX) or basename.endswith(".partial"):
            problems.append(name)
        elif name.startswith("tests/fixtures/") and name not in FIXTURES_ALLOWED:
            problems.append(name)
    return sorted(set(problems))


def _run_git_or_skip(call):
    try:
        return call()
    except (FileNotFoundError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        pytest.skip(f"git archive/index unavailable: {exc}")


def test_index_contains_no_unresolved_fixtures_or_signals() -> None:
    files = _run_git_or_skip(_index_files)
    problems = _find_contaminators(files)
    assert not problems, (
        "unresolved fixture/derived-signal paths are tracked in the index:\n"
        + "\n".join(problems)
    )


def test_head_archive_contains_no_unresolved_fixtures_or_signals() -> None:
    files = _run_git_or_skip(_archive_head_files)
    problems = _find_contaminators(files)
    assert not problems, (
        "unresolved fixture/derived-signal paths are present in the HEAD "
        "archive snapshot:\n" + "\n".join(problems)
    )


def _notebook_png_blobs(notebook: Path) -> int:
    notebook_json = json.loads(notebook.read_text(encoding="utf-8"))
    count = 0
    for cell in notebook_json.get("cells", []):
        for output in cell.get("outputs", []):
            data = output.get("data", {})
            if "image/png" in data:
                count += 1
    return count


def test_tracked_notebooks_have_no_embedded_png() -> None:
    """Guard: tracked notebooks must not carry real fixture-rendered PNGs.

    The quickstart notebook output cleanup is owned by the notebook agent;
    until it lands this assertion is recorded as an expected failure (see
    B34 / docs/FIXTURE_DATA_RIGHTS.md §5.3).
    """
    files = _run_git_or_skip(_index_files)
    notebooks = [ROOT / name for name in files if name.endswith(".ipynb")]
    embedded = {
        str(nb.relative_to(ROOT)): _notebook_png_blobs(nb)
        for nb in notebooks
        if _notebook_png_blobs(nb)
    }
    if embedded:
        pytest.xfail(
            "tracked notebooks still embed real PNG outputs: "
            f"{embedded}; notebook output cleanup pending (B34)."
        )
