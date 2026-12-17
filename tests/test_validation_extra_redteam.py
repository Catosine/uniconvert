"""Independent red-team guard for the ``validation`` extra's PSI dependency.

Why this suite exists
---------------------

pyteomics 5.0 parses PSI formats through the ``psims`` controlled-vocabulary
layer: without ``psims`` its mzML parser raises
``PyteomicsError: Parsing PSI formats requires ``psims``` on a clean
interpreter. A bare ``pyteomics`` install therefore cannot read back an
exported mzML artifact, even though pyteomics itself is listed in the
``validation`` extra. These checks pin the packaging declaration so the
validation toolchain resolves ``psims`` on a clean runner, and keep the
NOTICE provenance entry in lockstep.

Scope and boundary
-------------------

* Static, declarative inspection only: ``pyproject.toml`` optional-dependency
  block and ``NOTICE.md``. No wheel/sdist build, no isolated venv, no vendor
  fixture decode here. The isolated-install end-to-end run (``import psims``
  plus amber mzML readback) is recorded in
  ``docs/VALIDATION_EXTRA_REDTEAM.md`` and
  ``artifacts/verification/validation_extra_redteam.json``.
* No ``xfail`` and no skip: a missing declaration or NOTICE gap fails loudly.
* ``psims`` is validation-only; it must not enter the core dependency set.
* This file owns only these red-team guards. ``src/``, ``pyproject.toml``,
  ``NOTICE.md`` and the Main workflow are not edited from here.

The repository avoids a TOML parser dependency to stay on the Python 3.10
floor; the optional-dependencies block is one level deep and is sliced with a
regular expression, matching ``test_packaging.py``.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PYPROJECT = ROOT / "pyproject.toml"
NOTICE = ROOT / "NOTICE.md"

#: Validation-only reference parsers the extra is expected to keep.
_EXPECTED_PARSERS = ("pymzml", "pyteomics", "pyabf")


def _section(text: str, header: str) -> str:
    match = re.search(
        rf"^\[{re.escape(header)}\]\s*\n(.*?)(?=^\[[^\]]+\]\s*\n|\Z)",
        text,
        re.S | re.M,
    )
    return match.group(1) if match else ""


def _extra_specs(extra_block: str) -> list[str]:
    """Extract quoted PEP 508 requirement strings from an extra block."""
    return [m.group(1) for m in re.finditer(r'["\']([^"\']+)["\']', extra_block)]


def _norm(name: str) -> str:
    """PEP 508 normal distribution name: lowercase, underscore -> dash."""
    return name.strip().lower().replace("_", "-")


def _requirement_name(spec: str) -> str:
    # Drop the environment marker, then take the leading distribution name.
    base = spec.split(";", 1)[0].strip()
    match = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", base)
    return _norm(match.group(1)) if match else ""


@pytest.fixture(scope="module")
def pyproject_text() -> str:
    assert PYPROJECT.is_file(), "missing pyproject.toml"
    return PYPROJECT.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def validation_specs(pyproject_text: str) -> list[str]:
    extras = _section(pyproject_text, "project.optional-dependencies")
    match = re.search(r"^validation\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert match is not None, "validation extra block missing"
    return _extra_specs(match.group(1))


@pytest.fixture(scope="module")
def validation_names(validation_specs: list[str]) -> set[str]:
    return {_requirement_name(spec) for spec in validation_specs}


def test_validation_extra_declares_psims_at_least_1_4(
    validation_specs: list[str], validation_names: set[str]
) -> None:
    assert "psims" in validation_names, (
        "validation extra must declare psims; pyteomics mzML parsing requires it"
    )
    psims_spec = next(
        spec for spec in validation_specs if _requirement_name(spec) == "psims"
    )
    # Lower bound must be >= 1.4 (PSI-MS CV layer used by pyteomics 5.0).
    bound = re.search(r">=\s*([0-9][0-9.]+)", psims_spec)
    assert bound is not None, f"psims pin missing a >= lower bound: {psims_spec!r}"
    lower = tuple(int(p) for p in bound.group(1).split(".") if p.isdigit())
    assert lower >= (1, 4), (
        f"psims lower bound {bound.group(1)} is below 1.4: {psims_spec!r}"
    )


def test_validation_extra_keeps_reference_parsers(
    validation_names: set[str],
) -> None:
    for pkg in _EXPECTED_PARSERS:
        assert pkg in validation_names, f"validation extra missing reference parser {pkg}"


def test_psims_is_not_a_core_dependency(pyproject_text: str) -> None:
    match = re.search(r"^dependencies\s*=\s*\[(.*?)\]", pyproject_text, re.S | re.M)
    assert match is not None, "core dependencies array missing"
    core_names = {_requirement_name(s) for s in _extra_specs(match.group(1))}
    assert "psims" not in core_names, (
        "psims is a validation-only optional dependency; it must not enter core"
    )


def test_notice_records_psims_provenance_and_license() -> None:
    notice = NOTICE.read_text(encoding="utf-8")
    assert "psims" in notice, "NOTICE.md missing psims provenance entry"
    psims_line = next(line for line in notice.splitlines() if "psims" in line.lower())
    assert "Apache-2.0" in psims_line, (
        "psims upstream classifier is Apache-2.0; NOTICE.md must record that license"
    )
    assert "github.com/mobiusklein/psims" in psims_line, (
        "NOTICE.md psims entry must carry the upstream URL"
    )


def test_notice_covers_every_validation_dependency(validation_names: set[str]) -> None:
    notice = NOTICE.read_text(encoding="utf-8").lower()
    for pkg in validation_names:
        assert pkg in notice, f"NOTICE.md missing provenance for validation dependency {pkg}"


def test_notice_psims_license_matches_upstream_classifier() -> None:
    # Best-effort metadata cross-check: when the psims distribution is installed,
    # its declared license classifier must agree with the NOTICE entry.
    try:
        import importlib.metadata as metadata
    except ImportError:  # pragma: no cover - importlib.metadata is stdlib on 3.10+
        return
    try:
        dist = metadata.distribution("psims")
    except metadata.PackageNotFoundError:
        return
    classifiers = [c for c in (dist.metadata.get_all("Classifier") or []) if "License" in c]
    notice = NOTICE.read_text(encoding="utf-8")
    if any("Apache Software License" in c for c in classifiers):
        assert "Apache-2.0" in notice, (
            "installed psims classifier is Apache-2.0 but NOTICE.md does not match"
        )
