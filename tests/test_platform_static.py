"""Static macOS/Linux portability and CI audit for agilent-raw.

Ownership: this file is the platform-static audit worker's only test module.
It reads the checked-out source, ``pyproject.toml`` and the CI workflow; it
does not launch a macOS runner, install optional backends, or execute vendor
binaries.

Execution boundary (mirrors ``docs/PORTABILITY_AUDIT.md``):

* **Linux 实测** — facts observed in this Linux sandbox while writing the
  audit (Python interpreter, local package import, a PEP 517 wheel build
  attempt in a throwaway copy).
* **macOS 静态验证** — facts derived by reading source, packaging metadata
  and dependency wheel tags; they have not been executed on a macOS machine.
* **尚未执行的 macOS Actions** — the ``macos-latest`` matrix entry in
  ``.github/workflows/ci.yml`` is a YAML declaration only. No GitHub Actions
  macOS run has been observed in this audit; workflow presence is not macOS
  execution evidence.

The network-backed wheel-availability tests skip cleanly when PyPI is
unreachable, so the suite remains runnable offline.
"""
from __future__ import annotations

import ast
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "agilent_raw"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
PYPROJECT = ROOT / "pyproject.toml"
AUDIT_DOC = ROOT / "docs" / "PORTABILITY_AUDIT.md"

#: Stdlib/modules that only exist on Windows. Owned source must not import
#: them. ``ctypes`` is listed too: the contract restricts code to documented
#: public Python APIs and no native library is loaded from this repo.
WINDOWS_ONLY_IMPORTS = {
    "msvcrt",
    "winreg",
    "_winapi",
    "ntpath",
    "win32api",
    "win32con",
    "ctypes",
    "cffi",
}

#: struct byte-order prefixes. A format string without one packs in the
#: host's native byte order (``@``), which is an implicit endian assumption.
ENDIAN_PREFIXES = {"<", ">", "!", "="}

STRUCT_CALLS = {"pack", "pack_into", "unpack", "unpack_from", "calcsize"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _python_files(package: Path) -> list[Path]:
    return sorted(package.rglob("*.py"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _imported_modules(tree: ast.AST) -> set[str]:
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    return imported


def _struct_formats(tree: ast.AST) -> list[tuple[ast.Call, str]]:
    """Collect ``struct.<call>("format", ...)`` constant format strings."""
    found: list[tuple[ast.Call, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr in STRUCT_CALLS):
            continue
        if not node.args or not isinstance(node.args[0], ast.Constant):
            continue
        format_arg = node.args[0].value
        if isinstance(format_arg, str):
            found.append((node, format_arg))
    return found


def _numpy_endian_dtypes(tree: ast.AST) -> list[str]:
    """Collect explicit numpy dtype strings passed to views/arrays."""
    dtypes: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr in {
            "ndarray", "dtype", "frombuffer", "asarray", "astype"
        }):
            continue
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                dtypes.append(arg.value)
    return dtypes


def _pyproject_text() -> str:
    assert PYPROJECT.is_file(), f"missing packaging metadata: {PYPROJECT}"
    return _read(PYPROJECT)


def _pyproject_section(text: str, heading: str) -> str:
    match = re.search(rf"^\[{re.escape(heading)}\]\n(.*?)(?=^\[|\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


def _pypi_json(project: str) -> dict[str, Any]:
    url = f"https://pypi.org/pypi/{project}/json"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # offline / blocked / DNS failure
        pytest.skip(f"PyPI unreachable for {project}: {exc}")


# --------------------------------------------------------------------------- #
# 1. Windows-only API and native-library dependency scan (static, over src/)
# --------------------------------------------------------------------------- #


def test_source_imports_no_windows_only_modules() -> None:
    """Owned source must not pull Windows-only stdlib or native FFI modules."""
    offenders: list[str] = []
    for py_file in _python_files(SRC):
        tree = ast.parse(_read(py_file), filename=str(py_file))
        imported = _imported_modules(tree) & WINDOWS_ONLY_IMPORTS
        if imported:
            offenders.append(f"{py_file.relative_to(ROOT)}: {sorted(imported)}")
    assert not offenders, "Windows-only / FFI imports found:\n" + "\n".join(offenders)


def test_source_does_not_load_native_libraries() -> None:
    """No ``CDLL`` / ``LoadLibrary`` / ``add_dll_directory`` call in source.

    Vendor DLLs are referenced only in format-evidence docstrings; this guard
    walks AST calls, not comments, so docstring mentions stay allowed.
    """
    loader_attrs = {"CDLL", "LoadLibrary", "LoadLibraryEx", "add_dll_directory"}
    offenders: list[str] = []
    for py_file in _python_files(SRC):
        tree = ast.parse(_read(py_file), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in loader_attrs:
                    offenders.append(f"{py_file.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, f"native library loader calls found: {offenders}"


def test_source_uses_pathlib_not_windows_path_strings() -> None:
    """No hard-coded backslash path joins in owned source string constants."""
    offenders: list[str] = []
    for py_file in _python_files(SRC):
        tree = ast.parse(_read(py_file), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                # A Windows join looks like "dir\\name"; regex escapes and
                # plain backslash-newline continuations are not paths.
                if re.search(r"[A-Za-z0-9_]\x5c[A-Za-z0-9_]", node.value):
                    offenders.append(f"{py_file.relative_to(ROOT)}:{node.lineno}: {node.value!r}")
    assert not offenders, f"backslash path literals found: {offenders}"


# --------------------------------------------------------------------------- #
# 2. Binary endianness and alignment
# --------------------------------------------------------------------------- #


def test_reader_struct_formats_declare_explicit_endianness() -> None:
    """Vendor-binary readers must pin endianness explicitly.

    Host-native struct byte order would silently differ on a big-endian host;
    Agilent binaries are decoded with explicit ``>`` / ``<`` codes.
    """
    readers = SRC / "readers"
    native: list[str] = []
    for py_file in _python_files(readers):
        tree = ast.parse(_read(py_file), filename=str(py_file))
        for _call, fmt in _struct_formats(tree):
            if fmt and fmt[0] not in ENDIAN_PREFIXES:
                native.append(f"{py_file.name}: {fmt!r}")
    assert not native, f"reader struct formats without explicit endian: {native}"


def test_writer_struct_formats_declare_explicit_endianness() -> None:
    """Writers that persist a vendor container must pin endianness explicitly.

    ABF1 is a little-endian pCLAMP container; every ``struct`` format must
    carry the ``<`` prefix so the on-disk byte order does not depend on the
    host. No host-native (``@``) format is allowed in the writers.
    """
    writers = SRC / "writers"
    native: list[str] = []
    for py_file in _python_files(writers):
        tree = ast.parse(_read(py_file), filename=str(py_file))
        for _call, fmt in _struct_formats(tree):
            if fmt and fmt[0] not in ENDIAN_PREFIXES:
                native.append(f"{py_file.name}: {fmt!r}")
    assert not native, f"writer struct formats without explicit endian: {native}"


def test_numpy_binary_views_carry_explicit_endian_dtype() -> None:
    """NumPy views over vendor bytes use an explicit endian-prefixed dtype."""
    offenders: list[str] = []
    for py_file in _python_files(SRC):
        tree = ast.parse(_read(py_file), filename=str(py_file))
        for dtype in _numpy_endian_dtypes(tree):
            # Numeric scalar dtypes without a prefix are host-native; only
            # flag dtypes that describe packed vendor integers/floats.
            if re.fullmatch(r"[<>!=]?.?[iufc][0-9]+", dtype) and dtype[0] not in ENDIAN_PREFIXES:
                offenders.append(f"{py_file.name}: {dtype!r}")
    assert not offenders, f"host-native numpy packed dtypes found: {offenders}"


# --------------------------------------------------------------------------- #
# 3. Case-sensitive path handling
# --------------------------------------------------------------------------- #


def test_registry_detects_entries_case_insensitively() -> None:
    """Container detection lowercases directory entries (case-insensitive)."""
    registry = _read(SRC / "registry.py")
    assert ".lower()" in registry, "registry should match entry names case-insensitively"
    assert '"acqdata"' in registry or '"AcqData"'.lower() in registry.lower()


def test_reader_acqdata_checks_are_recorded_as_case_sensitive_risk() -> None:
    """Readers re-check ``AcqData`` with exact casing.

    Detection in ``registry.py`` is case-insensitive, but the reader
    constructors test ``(path / "AcqData").is_dir()`` with the literal mixed
    case. On a case-sensitive volume (Linux, or a case-sensitive macOS
    APFS/HFS+ volume) a bundle spelled ``acqdata`` / ``ACQDATA`` would be
    detected by the registry and then rejected by the reader. This test pins
    down where those literal checks live so the risk stays visible.
    """
    risk_sites: list[str] = []
    for py_file in _python_files(SRC / "readers"):
        text = _read(py_file)
        if '"AcqData"' in text:
            risk_sites.append(py_file.name)
    assert risk_sites, "expected exact-case AcqData checks to be recorded"
    # The audit doc must carry the case-sensitivity caveat.
    audit = _read(AUDIT_DOC)
    assert "AcqData" in audit
    assert "case-sensitive" in audit.lower() or "大小写敏感" in audit


# --------------------------------------------------------------------------- #
# 4. Packaging metadata: Python floor, extras, markers, console script
# --------------------------------------------------------------------------- #


def test_packaging_declares_python_floor_and_core_dependency() -> None:
    text = _pyproject_text()
    assert re.search(r'requires-python\s*=\s*">=\s*3\.10"', text), (
        "contract requires Python 3.10+"
    )
    project = _pyproject_section(text, "project")
    assert "numpy" in project and "1.26" in project, "NumPy >=1.26 must be a core dependency"


def test_console_script_entry_is_declared() -> None:
    """The CLI smoke fallback ``agilent-raw`` must exist as a packaged script."""
    text = _pyproject_text()
    scripts = _pyproject_section(text, "project.scripts")
    assert "agilent-raw" in scripts, "console script agilent-raw not declared"
    assert "agilent_raw.cli:main" in scripts


def test_rainbow_extra_carries_python_version_marker() -> None:
    """rainbow-api 1.10 requires Python >=3.11; the extra must be marked.

    Without the marker, a Python 3.10 ``pip install`` would resolve an
    incompatible release. The core floor stays 3.10; only the rainbow extra
    is gated.
    """
    text = _pyproject_text()
    rainbow = _pyproject_section(text, "project.optional-dependencies")
    assert re.search(r'rainbow-api[^"\n]*python_version\s*>=\s*\'3\.11\'', rainbow), (
        "rainbow-api extra must carry the python_version >= '3.11' marker"
    )


def test_declared_readme_file_exists() -> None:
    text = _pyproject_text()
    match = re.search(r'readme\s*=\s*"([^"]+)"', text)
    assert match, "no readme declared"
    assert (ROOT / match.group(1)).is_file(), f"readme missing: {match.group(1)}"


def test_license_files_entries_exist() -> None:
    """License/notice files declared in metadata must ship in the tree."""
    text = _pyproject_text()
    for name in re.findall(r'"([^"]+\.(?:md|txt))"', _pyproject_section(text, "project")):
        if name in {"NOTICE.md"} or name.startswith("LICENSE"):
            assert (ROOT / name).is_file(), f"declared license/notice missing: {name}"


# --------------------------------------------------------------------------- #
# 5. CI workflow static checks (supplement to tests/test_ci_workflow.py)
# --------------------------------------------------------------------------- #


def _workflow_yaml() -> dict[str, Any]:
    try:
        import yaml  # type: ignore
    except ImportError as exc:  # pragma: no cover - CI installs pyyaml
        pytest.skip(f"pyyaml unavailable: {exc}")
    assert WORKFLOW.is_file()
    return yaml.safe_load(_read(WORKFLOW))


def test_ci_matrix_targets_posix_only_and_matches_contract() -> None:
    workflow = _workflow_yaml()
    matrix = workflow["jobs"]["test"]["strategy"]["matrix"]
    assert set(matrix["os"]) == {"ubuntu-latest", "macos-latest"}
    assert not any("windows" in os_name for os_name in matrix["os"])
    assert set(matrix["python-version"]) == {"3.10", "3.12", "3.13"}


def test_ci_routine_steps_cover_install_test_build_wheel_cli() -> None:
    workflow = _workflow_yaml()
    steps = workflow["jobs"]["test"]["steps"]
    blob = "\n".join(yaml_dump(step) for step in steps).lower()

    assert "pip install -e" in blob, "editable install step missing"
    assert "python -m pytest" in blob, "test step missing"
    assert "python -m build" in blob, "wheel/sdist build step missing"
    assert "dist/*.whl" in blob and "venv" in blob, "isolated wheel install missing"
    assert "import agilent_raw" in blob, "wheel smoke must import the package"
    assert "--help" in blob, "CLI smoke missing"


def test_ci_routine_job_does_not_install_backend_extras() -> None:
    """Static record: routine CI installs the core package, not backends.

    Reader/auxiliary tests that need openaraw/rainbow must skip gracefully
    when the optional dependency is absent (DependencyError path). This
    test pins the observation so a later change that drops the skip guard
    is visible.
    """
    workflow = _workflow_yaml()
    blob = "\n".join(yaml_dump(step) for step in workflow["jobs"]["test"]["steps"]).lower()
    assert "[masshunter]" not in blob, (
        "routine CI unexpectedly requests the masshunter extra; "
        "backend-dependent tests must skip without it"
    )


def yaml_dump(value: Any) -> str:
    import yaml  # type: ignore

    return yaml.safe_dump(value, sort_keys=False)


# --------------------------------------------------------------------------- #
# 6. Dependency wheel availability (network-guarded; macOS evidence is static)
# --------------------------------------------------------------------------- #


def test_openaraw_publishes_macos_x86_64_and_arm64_wheels() -> None:
    """openaraw 2.0.0 ships abi3 wheels for both macOS arches (static PyPI tag check).

    Linux 实测: the local sandbox has openaraw 2.0.0 importable on
    x86_64 Linux. macOS wheels below are verified from PyPI file tags only;
    they have not been installed or executed on a macOS runner.
    """
    metadata = _pypi_json("openaraw")
    version = metadata["info"]["version"]
    assert metadata["info"].get("requires_python", "").startswith(">=3.10")
    files = [f["filename"] for f in metadata["releases"][version]]
    macos = [f for f in files if "macosx" in f]
    assert any("x86_64" in tag for tag in macos), f"no macOS x86_64 wheel in {files}"
    assert any("arm64" in tag for tag in macos), f"no macOS arm64 wheel in {files}"


def test_rainbow_wheel_macos_intel_coverage_is_recorded_as_gap() -> None:
    """rainbow-api 1.10.0 publishes macOS arm64 wheels only, no Intel wheel.

    This test records the gap from PyPI tags; a macOS Intel runner would
    fall back to the sdist and compile the extension locally.
    """
    metadata = _pypi_json("rainbow-api")
    version = metadata["info"]["version"]
    files = [f["filename"] for f in metadata["releases"][version]]
    macos = [f for f in files if "macosx" in f]
    assert macos, "rainbow-api publishes no macOS wheels at all"
    intel = [f for f in macos if "x86_64" in f]
    arm = [f for f in macos if "arm64" in f]
    assert arm, "expected arm64 macOS wheel"
    # Recorded as a known gap, not silently assumed covered.
    assert not intel, "rainbow-api unexpectedly gained a macOS Intel wheel; update audit"
    assert metadata["info"].get("requires_python", "") >= ">=3.11"


# --------------------------------------------------------------------------- #
# 7. Audit documentation boundary
# --------------------------------------------------------------------------- #


def test_audit_doc_states_execution_boundaries() -> None:
    """The audit report must split Linux 实测 / macOS 静态 / unrun Actions."""
    assert AUDIT_DOC.is_file(), f"missing audit doc: {AUDIT_DOC}"
    text = _read(AUDIT_DOC)
    assert "Linux" in text and "实测" in text
    assert "macOS" in text and "静态" in text
    assert "Actions" in text and ("未执行" in text or "尚未执行" in text)
