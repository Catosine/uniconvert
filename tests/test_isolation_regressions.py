"""Isolation regressions: full-suite vs. single-run consistency.

These tests lock in the invariants that, when several tests share one pytest
process, no earlier test leaks state onto a later one. They cover the failure
classes called out in ``docs/TEST_ISOLATION.md``:

* ``agilent_raw.convert`` package attribute must stay the public callable and
  must not be shadowed by the same-named submodule.
* ``sys.modules`` swaps (fake converter / fake backend) must be undone; a
  leftover fake module would otherwise be picked up by later tests.
* The reader registry must not retain fake entry points installed by other
  tests.
* Readers must release their held state on ``close()``; two readers over the
  same fixture must be independent (no shared backend cache).
* A failed conversion must not leave a ``.partial`` staged file behind.
* ``AGILENT_RAW_*`` environment variables must not be mutated by the test run.

Scope: this file only reads public API and read-only internals. It does not
modify ``src/`` or any other test module.

Owner routing for defects found here is recorded in
``docs/TEST_ISOLATION.md``; this file adds regression coverage, not source
fixes.
"""
from __future__ import annotations

import inspect
import os
import sys
import types
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import agilent_raw  # noqa: E402
from agilent_raw import registry  # noqa: E402
from agilent_raw.registry import open_raw  # noqa: E402

FIXTURES = _ROOT / "tests" / "fixtures"
ORANGE = FIXTURES / "orange.D"
COPPER = FIXTURES / "copper.D"

CONVERT_PKG_ATTR = "convert"
CONVERT_MODULE_NAME = "agilent_raw.convert"
CANONICAL_READER_KEYS = frozenset(registry.READER_ENTRY_POINTS)


# --------------------------------------------------------------------------- #
# Process-level isolation snapshot
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def _isolation_snapshot():
    """Snapshot ``agilent_raw.*`` module cache and env before each test.

    Teardown asserts this module's own tests do not remove or in-place replace
    cached ``agilent_raw.*`` entries in ``sys.modules`` and do not change
    ``AGILENT_RAW_*`` environment variables. Lazy first-time reader imports are
    allowed. Any drift means a test leaked global state.
    """
    before_modules = {
        name: id(mod)
        for name, mod in sys.modules.items()
        if name.startswith("agilent_raw")
    }
    before_env = {
        key: os.environ[key]
        for key in os.environ
        if key.startswith("AGILENT_RAW")
    }
    yield
    after_modules = {
        name: id(mod)
        for name, mod in sys.modules.items()
        if name.startswith("agilent_raw")
    }
    after_env = {
        key: os.environ[key]
        for key in os.environ
        if key.startswith("AGILENT_RAW")
    }

    removed = sorted(set(before_modules) - set(after_modules))
    # Reader/writer modules are imported lazily on first use, so *adding* a
    # not-yet-loaded ``agilent_raw.*`` entry during a test is legitimate. The
    # leak to catch is: an entry removed, or an already-cached module replaced
    # in place by a different object (a fake swap left behind).
    swapped = sorted(
        name
        for name in before_modules.keys() & after_modules.keys()
        if before_modules[name] != after_modules[name]
    )
    assert not removed, (
        f"agilent_raw modules removed from sys.modules by this test: {removed}"
    )
    assert not swapped, (
        f"agilent_raw modules replaced in sys.modules by this test: {swapped}"
    )
    leaked_env = {
        key: (before_env.get(key), after_env.get(key))
        for key in set(before_env) | set(after_env)
        if before_env.get(key) != after_env.get(key)
    }
    assert not leaked_env, f"AGILENT_RAW_* env mutated by this test: {leaked_env}"


# --------------------------------------------------------------------------- #
# 1. convert package attribute
# --------------------------------------------------------------------------- #


def test_public_convert_is_callable_function_not_submodule() -> None:
    """``agilent_raw.convert`` must resolve to the public wrapper, not the module.

    The submodule lives at ``sys.modules["agilent_raw.convert"]``; the package
    attribute is deliberately rebound to the wrapper function after package
    import. If a future import/monkeypatch re-shadows it with the submodule,
    every ``agilent_raw.convert(...)`` call fails with
    ``TypeError: 'module' object is not callable``.
    """
    public = getattr(agilent_raw, CONVERT_PKG_ATTR, None)
    assert public is not None
    assert callable(public), "agilent_raw.convert is not callable"
    assert inspect.isfunction(public), (
        "agilent_raw.convert was shadowed by the convert submodule object"
    )

    module = sys.modules.get(CONVERT_MODULE_NAME)
    assert module is not None
    assert isinstance(module, types.ModuleType)
    # The callable and the submodule must be two distinct objects.
    assert public is not module


def test_submodule_reimport_does_not_shadow_public_convert() -> None:
    """Re-importing the convert submodule must not rebind the package attr."""
    from importlib import import_module

    import_module(CONVERT_MODULE_NAME)
    import_module(CONVERT_MODULE_NAME)

    public = agilent_raw.convert
    assert callable(public)
    assert inspect.isfunction(public)


def test_fake_sys_modules_convert_is_restored_after_undo() -> None:
    """A swapped-in fake converter module must be gone after monkeypatch undo.

    Mirrors ``test_convert_is_lazy_delegation``: the delegation test replaces
    ``sys.modules["agilent_raw.convert"]`` with a ``ModuleType`` stub. If that
    swap were not undone, later tests would resolve the stub instead of the
    real converter. This test exercises the swap/undo cycle explicitly and
    asserts the real module is back in ``sys.modules``.
    """
    real_module = sys.modules[CONVERT_MODULE_NAME]

    fake_module = types.ModuleType(CONVERT_MODULE_NAME)

    def _fake_convert(*args: Any, **kwargs: Any) -> Any:  # pragma: no cover - stub
        return "fake"

    fake_module.convert = _fake_convert

    mp = pytest.MonkeyPatch()
    mp.setitem(sys.modules, CONVERT_MODULE_NAME, fake_module)
    assert sys.modules[CONVERT_MODULE_NAME] is fake_module
    mp.undo()

    assert sys.modules[CONVERT_MODULE_NAME] is real_module
    # Public wrapper still resolves the real implementation after undo.
    implementation = getattr(real_module, "convert", None)
    assert callable(implementation)
    assert callable(agilent_raw.convert)


# --------------------------------------------------------------------------- #
# 2. Registry / global reader cache
# --------------------------------------------------------------------------- #


def test_registry_entry_points_have_no_stray_fake_keys() -> None:
    """No fake ``ghost`` reader entry point installed by another test survives.

    Other tests install temporary entries via ``monkeypatch.setitem`` on
    ``READER_ENTRY_POINTS``; monkeypatch removes them at teardown. If a future
    test mutates the dict without monkeypatch, the stray key leaks into later
    detection/loading and can route to the wrong reader.
    """
    keys = set(registry.READER_ENTRY_POINTS)
    assert keys == CANONICAL_READER_KEYS, (
        f"registry leaked extra reader keys: {sorted(keys - CANONICAL_READER_KEYS)}"
    )
    for module_name, class_name in registry.READER_ENTRY_POINTS.values():
        assert module_name.startswith("agilent_raw.readers."), module_name
        assert class_name, "entry point missing class name"


# --------------------------------------------------------------------------- #
# 3. Reader lifecycle: close and independence
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_reader_releases_state_after_close() -> None:
    """A closed reader must refuse further iteration instead of reusing state."""
    reader = open_raw(ORANGE)
    try:
        first = next(iter(reader))
        assert first.index == 0
    finally:
        reader.close()

    with pytest.raises(Exception):  # FormatError / AgilentRawError after close
        list(reader.iter_spectra())


@pytest.mark.real
def test_two_readers_on_same_fixture_are_independent() -> None:
    """Opening the same bundle twice must not share a backend/cache.

    A module-level or class-level backend singleton would let the second
    reader inherit the first reader's position/closed flag. Each reader owns
    its handles independently.
    """
    first = open_raw(ORANGE)
    second = open_raw(ORANGE)
    try:
        s1 = next(iter(first))
        s2 = next(iter(second))
        assert s1.index == s2.index == 0
        # Closing one must not close the other's underlying state.
        first.close()
        assert next(iter(second)).index == 0
    finally:
        second.close()


@pytest.mark.real
def test_masshunter_bundle_reader_closes_cleanly() -> None:
    """Modern AcqData bundle reader closes without leaking a backend handle."""
    reader = open_raw(COPPER, backend="auto")
    reader.close()
    with pytest.raises(Exception):
        list(reader.iter_spectra())


# --------------------------------------------------------------------------- #
# 4. Writer / staged-file conflict
# --------------------------------------------------------------------------- #


def test_failed_conversion_leaves_no_partial_file(tmp_path: Path) -> None:
    """A conversion rejected before writing must not leave a ``.partial`` file.

    The converter stages to ``.<name>.<pid>.partial`` and ``os.replace``s onto
    the destination only on success; the failure path unlinks the partial.
    A leftover partial would collide with a later conversion into the same
    directory (ABF/mzML write conflict).
    """
    destination = tmp_path / "missing_dir" / "out.mzML"
    with pytest.raises(FileNotFoundError):
        agilent_raw.convert(str(ORANGE), str(destination), output_format="mzML")

    leftovers = [p.name for p in tmp_path.rglob("*.partial")]
    assert not leftovers, f"staged partial files leaked: {leftovers}"


def test_destination_exists_without_overwrite_is_rejected(tmp_path: Path) -> None:
    """Re-running into an existing destination without ``overwrite`` errors.

    Guards the write-conflict contract: callers must not silently overwrite an
    earlier test's output, and the error path must not remove the existing file.
    """
    existing = tmp_path / "out.mzML"
    existing.write_text("pre-existing")
    with pytest.raises(FileExistsError):
        agilent_raw.convert(str(ORANGE), str(existing), output_format="mzML")
    assert existing.read_text() == "pre-existing"
