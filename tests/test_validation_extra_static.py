"""Static checks for the ``validation`` extra's PSI-format dependency chain.

Scope and boundary
-------------------
This standalone suite verifies the declarative packaging inputs around the
``validation`` extra: pyteomics 5.0 keeps its PSI-format stack (``lxml``,
``psims``) behind its own ``xml`` extra, so a bare ``pyteomics`` install cannot
parse mzML in a clean interpreter. These checks pin that gap closed in
``pyproject.toml`` and keep the NOTICE provenance entry in sync.

Every check is a static text/regex inspection. The suite does not build a
wheel/sdist, launch an isolated venv, decode a checked-in vendor fixture, or
claim execution on a macOS runner. The real isolated-install end-to-end run is
recorded separately in ``docs/MACOS_PACKAGE_AUDIT.md``.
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


def _section(text: str, header: str) -> str:
    match = re.search(
        rf"^\[{re.escape(header)}\]\s*\n(.*?)(?=^\[[^\]]+\]\s*\n|\Z)",
        text,
        re.S | re.M,
    )
    return match.group(1) if match else ""


@pytest.fixture(scope="module")
def pyproject_text() -> str:
    assert PYPROJECT.is_file(), "missing pyproject.toml"
    return PYPROJECT.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def validation_block(pyproject_text: str) -> str:
    extras = _section(pyproject_text, "project.optional-dependencies")
    match = re.search(r"^validation\s*=\s*\[(.*?)\]", extras, re.S | re.M)
    assert match is not None, "validation extra block missing"
    return match.group(1)


def test_validation_extra_declares_psims(validation_block: str) -> None:
    # pyteomics requires psims for PSI controlled-vocabulary handling; the
    # validation toolchain must resolve it on a clean interpreter, not rely on
    # a pre-existing system install.
    assert re.search(r'psims\s*>=\s*1\.4', validation_block), (
        "validation extra must declare psims>=1.4"
    )


def test_validation_extra_keeps_reference_parsers(validation_block: str) -> None:
    for pkg in ("pymzml", "pyteomics", "pyabf"):
        assert pkg in validation_block, f"validation extra missing {pkg}"


def test_psims_is_not_a_core_dependency(pyproject_text: str) -> None:
    match = re.search(r"^dependencies\s*=\s*\[(.*?)\]", pyproject_text, re.S | re.M)
    assert match is not None, "core dependencies array missing"
    assert "psims" not in match.group(1), (
        "psims is a validation-only optional dependency, must not enter core"
    )


def test_notice_records_psims_provenance() -> None:
    notice = NOTICE.read_text(encoding="utf-8")
    assert "psims" in notice, "NOTICE.md missing psims provenance"
    assert "Apache-2.0" in notice, "psims license must be recorded in NOTICE.md"



