"""Shared pytest handling for opt-in real acquisition bundles.

Real fixtures are deliberately not redistributed in the public Git tree.  A
``real`` test that references one of the standard rainbow bundles must skip
when that bundle is absent, while synthetic tests and real tests for other
sample families remain independent.  Installing a fixture therefore opts the
corresponding test back in without changing any command-line flags.
"""
from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import pytest


_STANDARD_BUNDLES = frozenset({"amber.D", "copper.D", "gold.D", "orange.D"})


def _standard_bundle_name(value: Any) -> str | None:
    """Return a standard bundle name for a path-like parameter, if any."""
    if isinstance(value, (str, Path)):
        name = Path(value).name
        if name in _STANDARD_BUNDLES:
            return name
    return None


def _referenced_standard_bundles(item: pytest.Item) -> set[str]:
    """Find standard bundles referenced directly or through module aliases."""
    try:
        source = inspect.getsource(item.obj)
    except (OSError, TypeError):
        return set()

    required = {
        name for name in _STANDARD_BUNDLES if name in source
    }
    namespace = getattr(item.obj, "__globals__", {})
    for alias, value in namespace.items():
        if alias not in source:
            continue
        name = _standard_bundle_name(value)
        if name is not None:
            required.add(name)

    callspec = getattr(item, "callspec", None)
    for value in getattr(callspec, "params", {}).values():
        name = _standard_bundle_name(value)
        if name is not None:
            required.add(name)
    return required


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Skip only real tests whose own opt-in input bundle is unavailable."""
    if item.get_closest_marker("real") is None:
        return
    required = _referenced_standard_bundles(item)
    fixture_root = Path(str(item.fspath)).parent / "fixtures"
    missing = sorted(name for name in required if not (fixture_root / name).is_dir())
    if missing:
        pytest.skip(
            "opt-in real fixture(s) absent: "
            + ", ".join(missing)
            + "; run scripts/fetch_rainbow_fixtures.py to enable"
        )

    # Corpus-wide audits have no single bundle parameter or alias to inspect.
    # They remain active whenever at least one opt-in bundle is installed.
    source = inspect.getsource(item.obj)
    if "_committed_fixtures(" in source and not any(
        (fixture_root / name).is_dir() for name in _STANDARD_BUNDLES
    ):
        pytest.skip("no opt-in real fixtures installed for corpus audit")
