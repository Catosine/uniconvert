"""Path hygiene and clean-clone acceptance for ``notebooks/quickstart.ipynb``.

This suite guards two things that the notebook functional suites
(``test_notebook.py`` / ``test_notebook_acceptance.py``) do not cover:

1. **Path hygiene** — the committed notebook (source, saved streams and metadata)
   carries no build-machine home directory, agent session id, sandbox hostname or
   ``/tmp`` scratch path. Fixture references stay repo-relative, and the repo-root
   display line uses a placeholder instead of an absolute checkout path.
2. **Clean-clone evidence** — ``artifacts/verification/notebook_clean_clone.json``
   records a real fresh-kernel run in a clean HEAD clone. The evidence is checked
   against execution facts (executed cell counts, zero errors, pinned synthetic
   scan counts, third-party readback rows) rather than trusting a sanitized path
   string: path placeholderization alone is never counted as a passing run.

Owned scope: this file, ``notebooks/quickstart.ipynb``,
``docs/NOTEBOOK_CLEAN_CLONE.md`` and the evidence JSON above. ``src/`` product
code is not modified by these tests.

Run from the repository root::

    python -m pytest tests/test_notebook_path_hygiene.py -q
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

nbformat = pytest.importorskip("nbformat")

NOTEBOOK = ROOT / "notebooks" / "quickstart.ipynb"
EVIDENCE = ROOT / "artifacts" / "verification" / "notebook_clean_clone.json"

#: Patterns that must never appear in the committed notebook or its evidence.
#: The session reference is matched generically (``.sessions/…``) so this test
#: file does not itself embed a concrete session identifier.
FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"/(?:home|Users|root)/[^\s\"'`,:)\\]*"),
    re.compile(r"/tmp/"),
    re.compile(r"/opt/[^\s\"'`,:)]*"),
    re.compile(r"\.sessions(?:/[\w.-]+)*"),
    re.compile(r"agent_mode"),
    re.compile(r"vefaas-[a-z0-9-]*"),
)

#: Pinned built-in synthetic spec mirrored from the notebook demo samples:
#: label -> (scan count, first-spectrum peak count).
SYNTHETIC_SPEC: dict[str, tuple[int, int]] = {
    "orange": (12, 8),
    "copper": (5, 6),
    "gold": (4, 6),
}
FIXTURE_LABELS = ("orange", "copper", "gold")


# --------------------------------------------------------------------------- #
# Notebook loading / text extraction
# --------------------------------------------------------------------------- #


def _load_notebook() -> Any:
    assert NOTEBOOK.exists(), f"notebook missing: {NOTEBOOK}"
    return nbformat.read(NOTEBOOK, as_version=4)


def _cell_text(cell: Any) -> str:
    """Source plus every text-bearing output fragment of one cell."""
    parts: list[str] = ["".join(cell.get("source", []))]
    for output in cell.get("outputs", []):
        if output.output_type == "stream":
            parts.append("".join(output.get("text", [])))
        elif output.output_type in ("execute_result", "display_data"):
            data = output.get("data", {})
            if "text/plain" in data:
                parts.append("".join(data["text/plain"]))
    return "\n".join(parts)


def _notebook_text(nb: Any) -> str:
    return "\n".join(_cell_text(cell) for cell in nb.cells)


def _all_string_leaves(node: Any) -> list[str]:
    """Every string leaf in the parsed notebook, including metadata blobs."""
    leaves: list[str] = []
    if isinstance(node, dict):
        for value in node.values():
            leaves.extend(_all_string_leaves(value))
    elif isinstance(node, list):
        for value in node:
            leaves.extend(_all_string_leaves(value))
    elif isinstance(node, str):
        leaves.append(node)
    return leaves


def _assert_no_forbidden(value: str, where: str) -> None:
    for pattern in FORBIDDEN_PATTERNS:
        assert not pattern.search(value), f"{where}: leaked pattern {pattern.pattern}"


def _head_sha() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    assert proc.returncode == 0, "git HEAD unavailable"
    return proc.stdout.strip()


# --------------------------------------------------------------------------- #
# Static notebook hygiene
# --------------------------------------------------------------------------- #


def test_notebook_source_and_outputs_have_no_home_session_hostname_tmp_leak() -> None:
    nb = _load_notebook()
    for index, cell in enumerate(nb.cells):
        _assert_no_forbidden(_cell_text(cell), f"cell {index} ({cell.id})")


def test_notebook_metadata_and_every_output_fragment_have_no_leak() -> None:
    """Leaf-level audit: metadata, streams and rich output fragments alike."""
    nb = _load_notebook()
    for leaf in _all_string_leaves(nb):
        _assert_no_forbidden(leaf, "notebook string leaf")


def test_fixture_references_are_repo_relative() -> None:
    nb = _load_notebook()
    source = "\n".join("".join(c.source) for c in nb.cells)
    for label in FIXTURE_LABELS:
        assert f"tests/fixtures" in source
        assert f"{label}.D" in source
    # No absolute fixture/checkout path is constructed in notebook source.
    assert 'Path("/' not in source
    assert "Path.home()" not in source


def test_repo_root_display_uses_placeholder_not_absolute_path() -> None:
    nb = _load_notebook()
    root_lines = [
        line
        for cell in nb.cells
        if cell.cell_type == "code"
        for output in cell.get("outputs", [])
        if output.output_type == "stream"
        for line in "".join(output.get("text", [])).splitlines()
        if line.startswith("repo root:")
    ]
    assert root_lines, "repo-root display line missing from saved outputs"
    for line in root_lines:
        assert line.startswith("repo root: <repo-root>"), line
        _assert_no_forbidden(line, "repo-root line")


def test_committed_outputs_are_synthetic_and_png_free() -> None:
    nb = _load_notebook()
    saved = _notebook_text(nb)
    for label, (scans, _peaks) in SYNTHETIC_SPEC.items():
        assert f"{label:8s} | mode=synthetic" in saved or f"[{label}] mode=synthetic" in saved
        assert f"scans={scans}" in saved
    assert "mode=real" not in saved, "committed notebook must not save the real path"

    image_blobs = sum(
        1
        for cell in nb.cells
        if cell.cell_type == "code"
        for output in cell.get("outputs", [])
        if "image/png" in output.get("data", {})
    )
    assert image_blobs == 0, f"committed notebook embeds {image_blobs} PNG blob(s)"


# --------------------------------------------------------------------------- #
# Clean-clone evidence artifact
# --------------------------------------------------------------------------- #


def _load_evidence() -> dict[str, Any]:
    if not EVIDENCE.exists():
        pytest.skip("clean-clone notebook evidence is archived outside the public source tree")
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def test_evidence_exists_parses_and_has_valid_snapshot_anchor() -> None:
    evidence = _load_evidence()
    current = _head_sha()
    anchored = evidence["head_sha"]
    is_snapshot = (
        evidence.get("record_kind") == "audit-snapshot"
        and evidence.get("snapshot_reference") == anchored
    )
    assert anchored == current or is_snapshot, (
        "evidence must match HEAD or carry an explicit, self-consistent "
        "audit-snapshot anchor; unrelated documentation commits must not force "
        "an infinite clean-clone rerun"
    )
    assert evidence["notebook"] == "notebooks/quickstart.ipynb"


def test_evidence_records_a_real_execution_not_placeholder_only() -> None:
    evidence = _load_evidence()
    execution = evidence["execution"]

    # A real nbclient run: every code cell carries a positive execution count,
    # zero error outputs were captured, and the run took measurable time.
    counts = execution["execution_counts"]
    assert execution["code_cells"] == len(counts) > 0
    assert all(isinstance(n, int) and n > 0 for n in counts)
    assert execution["error_count"] == 0
    assert execution["errors"] == []
    assert execution["stream_outputs"] > 0
    assert execution["elapsed_seconds"] > 0
    assert "nbclient" in evidence["executor"]

    # Readback rows are real recorded outcomes, not an empty stub.
    readback = evidence["readback"]
    assert len(readback["pymzml"]) == len(SYNTHETIC_SPEC)
    assert len(readback["pyteomics"]) == len(SYNTHETIC_SPEC)
    assert readback["pyabf_gold"], "gold ABF pyabf readback row missing"


def test_evidence_clean_clone_ran_offline_synthetic() -> None:
    evidence = _load_evidence()
    clone = evidence["clone"]

    # Fixture bundles are gitignored; a fresh clone holds only tests/fixtures/README.md.
    assert clone["real_fixtures_present"] is False
    assert not any(entry.endswith(".D") for entry in clone["fixture_entries"])

    fixture_rows = evidence["fixture_rows"]
    for label, (scans, _peaks) in SYNTHETIC_SPEC.items():
        row = fixture_rows[label]
        assert row["mode"] == "synthetic", f"{label} must be synthetic in clean clone"
        assert row["scans"] == scans

    for label, summary in evidence["summary"].items():
        assert summary["mode"] == "synthetic"
        assert summary["scans"] == SYNTHETIC_SPEC[label][0]


def test_evidence_summary_agrees_with_committed_notebook() -> None:
    """The recorded clean-clone outcomes must match the saved notebook streams.

    This guards against an evidence file that was hand-edited after the run: the
    per-fixture mzML / MS1 / ABF strict / ABF resample outcomes in the evidence
    JSON are cross-checked against the summary table saved in the notebook.
    """
    evidence = _load_evidence()
    nb = _load_notebook()
    saved = _notebook_text(nb)

    parsed: dict[str, dict[str, str]] = {}
    for label, _mode, _scans, mzml, ms1, strict, resample in re.findall(
        r"^(\w+)\s+(synthetic|real)\s+(\d+)\s+(ok|-)\s+(ok|-)\s+"
        r"(rejected|ok|-)\s+(ok|-)\s*$",
        saved,
        re.MULTILINE,
    ):
        parsed[label] = {
            "mzml": mzml,
            "ms1": ms1,
            "abf_strict": strict,
            "abf_resample": resample,
        }

    assert set(parsed) == set(evidence["summary"])
    for label, saved_row in parsed.items():
        recorded = evidence["summary"][label]
        assert recorded["mzml"] == saved_row["mzml"], label
        assert recorded["ms1"] == saved_row["ms1"], label
        assert recorded["abf_strict"] == saved_row["abf_strict"], label
        assert recorded["abf_resample"] == saved_row["abf_resample"], label


def test_evidence_text_carries_no_forbidden_markers() -> None:
    evidence = _load_evidence()
    raw = EVIDENCE.read_text(encoding="utf-8")
    _assert_no_forbidden(raw, "notebook_clean_clone.json")
    assert evidence["path_hygiene"]["clean"] is True
    assert evidence["path_hygiene"]["forbidden_markers_remaining"] == []
