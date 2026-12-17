"""Linux compatibility validation suite for agilent-raw.

Owned by the Linux runtime worker (see ``INTERFACE_CONTRACT.md``). This module
deliberately does **not** import integrator-owned package modules; it validates
the platform primitives the public contract relies on:

* POSIX path handling and filesystem case sensitivity
* file-descriptor cleanup (context manager and explicit ``close``)
* ``mmap`` usage (read/write flush, private copy-on-write mapping)
* ``pathlib`` POSIX semantics
* streaming read/write patterns that bound resident memory
* Python 3.10+ grammar compatibility
* optional dependency diagnostics (availability only; no hard failure on
  missing optional packages)

Contract constraints checked here: Python 3.10+, Linux/macOS, NumPy 1.26+.
"""

from __future__ import annotations

import ast
import mmap
import os
import platform
import sys
import textwrap
from pathlib import Path

import psutil
import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

#: Resident-set-size ceiling (MB) for the streaming read test. A line-by-line
#: scan of a multi-megabyte file must not pull the whole file into memory.
STREAM_RSS_DELTA_LIMIT_MB = 25.0

#: Repeated open/close loop size for the fd-leak check.
FD_OPEN_CLOSE_ITERATIONS = 50

#: Records processed in the streaming read test.
STREAM_RECORD_COUNT = 100_000

#: Optional packages this project may rely on later. Presence/version is
#: reported as a diagnostic only; a missing optional package must not fail
#: this suite. Integrator-owned code should raise ``DependencyError`` from
#: ``agilent_raw.exceptions`` at the point of use instead.
OPTIONAL_PACKAGES = ("pandas", "pyteomics", "pymzml", "h5py", "scipy")

#: Modules that only exist on Windows. Owned sources must not import them.
WINDOWS_ONLY_MODULES = {"msvcrt", "winreg", "_winapi", "ntpath", "win32api"}


def _fd_count() -> int:
    """Number of open file descriptors for the current process."""
    proc_fd = Path("/proc/self/fd")
    if proc_fd.is_dir():
        return len(os.listdir(proc_fd))
    # Fallback for non-Linux POSIX platforms (e.g. macOS).
    return psutil.Process().num_fds()


def _rss_mb() -> float:
    """Current resident set size in megabytes."""
    return psutil.Process().memory_info().rss / (1024 * 1024)


# ---------------------------------------------------------------------------
# Platform and Python version
# ---------------------------------------------------------------------------


def test_posix_platform_sanity() -> None:
    """The contract targets POSIX systems (Linux and macOS)."""
    assert os.name == "posix"
    assert sys.platform in ("linux", "darwin")


def test_python_version_at_least_3_10() -> None:
    """Contract: all code must support Python 3.10+."""
    assert sys.version_info >= (3, 10)


def test_platform_report() -> None:
    """Print environment facts for the run log (assertions are sanity only)."""
    report = {
        "sys_platform": sys.platform,
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "rss_mb": round(_rss_mb(), 2),
        "fd_count": _fd_count(),
    }
    print("platform report:", report)
    assert report["sys_platform"]


# ---------------------------------------------------------------------------
# Paths and case sensitivity
# ---------------------------------------------------------------------------


def test_filesystem_case_sensitivity(tmp_path: Path) -> None:
    """Linux filesystems are case-sensitive; lowercase variants must not match."""
    named = tmp_path / "AgilentRun.D"
    named.write_text("placeholder", encoding="utf-8")

    assert named.exists()
    assert not (tmp_path / "agilentrun.d").exists()
    assert not (tmp_path / "AGILENTRUN.D").exists()


def test_posix_separators_in_resolved_paths(tmp_path: Path) -> None:
    """Resolved POSIX paths always use ``/`` and never a backslash."""
    nested = tmp_path / "subdir" / "spectrum.raw"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(b"")

    resolved = nested.resolve()
    assert os.sep == "/"
    assert "\\" not in str(resolved)
    assert resolved.is_absolute()


def test_dot_d_directory_detection(tmp_path: Path) -> None:
    """A vendor ``.d`` acquisition directory is detected via path suffix."""
    acquisition_dir = tmp_path / "sample.d"
    acquisition_dir.mkdir()

    assert acquisition_dir.is_dir()
    assert acquisition_dir.suffix == ".d"
    # A plain file sharing the stem must not be mistaken for the directory.
    sibling_file = tmp_path / "sample.raw"
    sibling_file.write_text("x", encoding="utf-8")
    assert sibling_file.is_file()
    assert sibling_file.suffix == ".raw"


# ---------------------------------------------------------------------------
# pathlib semantics
# ---------------------------------------------------------------------------


def test_pathlib_posix_semantics(tmp_path: Path) -> None:
    """``pathlib`` joins, splits, and resolves the way reader code expects."""
    candidate = tmp_path / "run" / "spectrum.raw"

    assert isinstance(candidate, Path)
    assert candidate.parts[-2:] == ("run", "spectrum.raw")
    assert candidate.stem == "spectrum"
    assert candidate.suffix == ".raw"
    assert candidate.parent.name == "run"

    resolved = candidate.resolve(strict=False)
    assert resolved.is_absolute()
    assert not resolved.name.endswith("/")
    assert Path.cwd().is_absolute()


# ---------------------------------------------------------------------------
# File-descriptor cleanup
# ---------------------------------------------------------------------------


def test_context_manager_releases_fds(tmp_path: Path) -> None:
    """Files opened through ``with`` must leave no persistent fd behind."""
    before = _fd_count()
    for i in range(FD_OPEN_CLOSE_ITERATIONS):
        file_path = tmp_path / f"f{i:03d}.bin"
        file_path.write_bytes(b"x" * 64)
        with open(file_path, "rb") as handle:
            handle.read(1)

    after = _fd_count()
    # Small tolerance for fds the test harness itself may open concurrently.
    assert after <= before + 2, f"fd leak: {before} -> {after}"


def test_explicit_close_releases_fd() -> None:
    """An explicitly closed fd must reject further ``fstat`` with EBADF."""
    fd = os.open(os.devnull, os.O_RDONLY)
    os.close(fd)
    with pytest.raises(OSError):
        os.fstat(fd)


# ---------------------------------------------------------------------------
# mmap
# ---------------------------------------------------------------------------


def test_mmap_read_write_flush_persists(tmp_path: Path) -> None:
    """A read/write mapping sees the file content and ``flush`` persists it."""
    payload = b"0123456789ABCDEF"
    mapped_file = tmp_path / "mmap.bin"
    mapped_file.write_bytes(payload)

    fd_before = _fd_count()
    with open(mapped_file, "rb+") as handle:
        # ACCESS_WRITE yields a readable+writable shared mapping; the stdlib
        # exposes no ACCESS_READ_WRITE constant (only READ/WRITE/COPY).
        mapping = mmap.mmap(handle.fileno(), len(payload),
                             access=mmap.ACCESS_WRITE)
        assert mapping[:4] == b"0123"
        mapping[4:8] = b"ZZZZ"
        mapping.flush()
        mapping.close()

    assert _fd_count() <= fd_before + 1
    assert mapped_file.read_bytes() == b"0123ZZZZ89ABCDEF"


def test_mmap_private_does_not_touch_disk(tmp_path: Path) -> None:
    """A private (copy-on-write) mapping must not mutate the backing file."""
    payload = b"0123456789ABCDEF"
    private_file = tmp_path / "private.bin"
    private_file.write_bytes(payload)

    with open(private_file, "rb") as handle:
        mapping = mmap.mmap(handle.fileno(), len(payload),
                             access=mmap.ACCESS_COPY)
        mapping[0] = ord("X")
        mapping.close()

    assert private_file.read_bytes()[0:1] == b"0"


# ---------------------------------------------------------------------------
# Streaming memory behavior
# ---------------------------------------------------------------------------


def _write_streaming_source(path: Path, record_count: int) -> None:
    """Write fixed-width tabular records one line at a time."""
    with open(path, "wb") as out:
        for i in range(record_count):
            line = f"{i * 0.001:.6f}\t{i * 1.5:.6f}\n".encode("ascii")
            out.write(line)


def test_streaming_read_bounds_resident_memory(tmp_path: Path) -> None:
    """Iterating a file line-by-line must not load the whole file into RSS."""
    source = tmp_path / "stream.txt"
    _write_streaming_source(source, STREAM_RECORD_COUNT)

    rss_before = _rss_mb()
    record_count = 0
    intensity_sum = 0.0

    with open(source, "rb") as handle:
        for line in handle:  # buffered streaming read; no ``read()``
            rt, intensity = line.split(b"\t")
            record_count += 1
            intensity_sum += float(intensity)

    rss_after = _rss_mb()

    assert record_count == STREAM_RECORD_COUNT
    assert intensity_sum > 0.0
    growth = rss_after - rss_before
    assert growth < STREAM_RSS_DELTA_LIMIT_MB, (
        f"streaming read grew RSS by {growth:.2f} MB"
    )


def test_streaming_writer_emits_one_record_at_a_time(tmp_path: Path) -> None:
    """The writer pattern appends records incrementally without buffering all."""
    output = tmp_path / "stream_out.txt"
    record_count = 10_000

    with open(output, "w", encoding="utf-8") as handle:
        for i in range(record_count):
            handle.write(f"{i}\t{i * 2}\n")

    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == record_count
    assert lines[-1] == f"{record_count - 1}\t{(record_count - 1) * 2}"


# ---------------------------------------------------------------------------
# Python 3.10+ grammar
# ---------------------------------------------------------------------------


def test_310_grammar_compiles_and_runs() -> None:
    """Union types and ``match`` (3.10 grammar) compile and execute here."""
    source = textwrap.dedent(
        """
        def classify(x: int | str) -> dict[int, str]:
            match x:
                case int():
                    return {"kind": "int", "value": str(x)}
                case str():
                    return {"kind": "str", "value": x}
                case _:
                    return {"kind": "other"}
        """
    ).strip()

    code = compile(source, "<3.10-snippet>", "exec")
    namespace: dict[str, object] = {}
    exec(code, namespace)

    classify = namespace["classify"]
    assert classify(7)["kind"] == "int"  # type: ignore[index]
    assert classify("a")["kind"] == "str"  # type: ignore[index]


def test_owned_sources_import_no_windows_only_modules() -> None:
    """Guard owned Python sources against Windows-only stdlib imports."""
    owned_root = Path(__file__).resolve().parent
    for python_file in owned_root.rglob("*.py"):
        tree = ast.parse(python_file.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        forbidden = imported & WINDOWS_ONLY_MODULES
        assert not forbidden, f"{python_file} imports Windows-only: {forbidden}"


# ---------------------------------------------------------------------------
# Optional dependency diagnostics
# ---------------------------------------------------------------------------


def test_required_numpy_present_and_compatible() -> None:
    """Contract: NumPy 1.26+ is a required public data-model dependency."""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - environment dependent
        pytest.fail(f"required dependency missing: numpy ({exc})")

    version_tuple = tuple(int(part) for part in np.__version__.split(".")[:2])
    assert version_tuple >= (1, 26), f"numpy {np.__version__} < 1.26"


def test_optional_dependency_diagnostic_report() -> None:
    """Report optional package availability; missing ones are not failures.

    The integrator surface is expected to raise ``DependencyError`` when an
    optional dependency is actually required for a chosen input/output path.
    """
    report: dict[str, str] = {}
    for package in OPTIONAL_PACKAGES:
        try:
            module = __import__(package)
            report[package] = getattr(module, "__version__", "present")
        except ImportError:
            report[package] = "MISSING"

    print("optional dependency report:", report)
    # Diagnostic only: every listed entry must be accounted for.
    assert set(report) == set(OPTIONAL_PACKAGES)


def test_agilent_raw_package_probe() -> None:
    """Probe the integrator package; skip gracefully while it is absent.

    The project uses an un-installed ``src/`` layout, so ``src`` is added to
    ``sys.path`` the same way the core API tests do before probing.
    """
    source_root = Path(__file__).resolve().parents[1] / "src"
    if source_root.is_dir() and str(source_root) not in sys.path:
        sys.path.insert(0, str(source_root))
    try:
        import agilent_raw  # noqa: F401
    except ImportError as exc:
        pytest.skip(f"integrator package not yet importable: {exc}")
