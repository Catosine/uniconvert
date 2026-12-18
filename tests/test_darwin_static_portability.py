"""Static Darwin (macOS) binary portability audit suite.

Scope and boundary
-------------------
This module audits the owned source for five Darwin-relevant portability
classes. Every check is either a **static** source/AST inspection or a
**synthetic** POSIX primitive exercised in the sandbox:

#. File-path case handling (APFS/HFS+ case-insensitivity vs. case-sensitive
   volumes).
#. ``mmap`` / file-descriptor lifecycle (mapping released before the handle;
   no mmap-backed NumPy view escapes a closed reader).
#. ``struct`` and packed NumPy dtypes pinning an explicit byte order.
#. Non-seekable output streams (pipe/socket) not assumed seekable.
#. Retention-time / wall-clock numeric semantics portable across Darwin
   Python builds.

Explicitly out of scope (do not repeat the existing suites):

* Decoding checked-in Agilent fixtures (``tests/test_redteam_binary.py`` and
  the MassHunter hardening suite already cover real/truncated binaries).
* Any claim that code has been executed on a macOS runner. This suite runs on
  the Linux sandbox; case-sensitivity behavior is reproduced on the
  case-sensitive Linux filesystem, and macOS findings below are otherwise
  source-derived static facts recorded in ``docs/DARWIN_BINARY_AUDIT.md``.

The module does not launch a macOS runner, install native backends, or read a
vendor acquisition.
"""
from __future__ import annotations

import ast
import io
import mmap
import os
import struct
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "uniconvert"
sys.path.insert(0, str(ROOT / "src"))

from uniconvert.exceptions import (  # noqa: E402
    FormatError,
    UnsupportedFormatError,
)
from uniconvert.readers import (  # noqa: E402
    masshunter_openaraw as openaraw_reader,
)
from uniconvert.readers import (  # noqa: E402
    masshunter_rainbow as rainbow_reader,
)

AUDIT_DOC = ROOT / "docs" / "DARWIN_BINARY_AUDIT.md"

#: struct byte-order prefixes. A format without one uses the host native
#: order/alignment (``@``), which is an implicit endian assumption.
ENDIAN_PREFIXES = {"<", ">", "!", "="}
STRUCT_CALLS = {"pack", "pack_into", "unpack", "unpack_from", "calcsize"}

#: Wall-clock / timestamp APIs that tie code to a host clock resolution or
#: epoch. Elapsed timing must use ``time.perf_counter()`` (monotonic).
FORBIDDEN_TIME_APIS = (
    "time.time(",
    "time.time_ns(",
    "time.monotonic_ns(",
    "datetime.now",
    "fromtimestamp",
    "utcfromtimestamp",
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _python_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _tree(path: Path) -> ast.AST:
    return ast.parse(_read(path), filename=str(path))


# --------------------------------------------------------------------------- #
# 1. File-path case handling
# --------------------------------------------------------------------------- #


def test_registry_detection_normalises_entry_case() -> None:
    """Container detection lowercases directory entries before matching."""
    registry = _read(SRC / "registry.py")
    assert ".lower()" in registry, "registry should normalise entry names"
    # The MS payload marker set and suffix set are stored lowercase.
    assert '"msscan.bin"' in registry
    assert '.suffix.lower()' in registry


def test_reader_literal_case_paths_are_recorded_as_risk() -> None:
    """Mixed-case literal bundle paths are an audited case-sensitive risk.

    Detection in the registry is case-insensitive, but the MassHunter readers
    then build ``AcqData/`` and the ``*.bin`` payload names with literal
    mixed case. On a case-sensitive volume (Linux ext4; a case-sensitive
    APFS/HFS+ volume on macOS) a bundle spelled ``acqdata/mspeak.bin`` would
    be detected here and rejected by the reader. On the default Darwin
    case-insensitive volume the lookups resolve, but two names differing
    only in case would collapse. This test pins the risk sites down so the
    caveat stays visible in the audit report.
    """
    risk_literals = ("AcqData", "MSScan.bin", "MSPeak.bin", "MSProfile.bin")
    risk_sites: dict[str, list[str]] = {}
    for py_file in _python_files():
        text = _read(py_file)
        hits = [lit for lit in risk_literals if f'"{lit}"' in text]
        if hits:
            risk_sites[py_file.relative_to(ROOT).as_posix()] = hits
    # The two MassHunter delegates are the expected literal-path sites.
    assert any("masshunter_rainbow.py" in k for k in risk_sites)
    assert any("masshunter_openaraw.py" in k for k in risk_sites)
    # No reader should compare a raw suffix against a literal without
    # normalising case.
    for py_file in _python_files():
        for lineno, line in enumerate(_read(py_file).splitlines(), start=1):
            if ".suffix ==" in line and ".lower()" not in line:
                pytest.fail(f"bare suffix comparison: {py_file}:{lineno}: {line}")


def test_synthetic_path_lowercase_normalisation(tmp_path: Path) -> None:
    """Synthetic POSIX: ``Path.name.lower()`` normalises mixed-case names."""
    bundle = tmp_path / "Sample.D"
    bundle.mkdir()
    marker = bundle / "DATA.MS"
    marker.write_bytes(b"")
    entries = {p.name.lower(): p for p in bundle.iterdir()}
    assert "data.ms" in entries
    assert entries["data.ms"].name == "DATA.MS"


# --------------------------------------------------------------------------- #
# 1b. Real temporary-directory casefold resolution (case-sensitive FS replay)
# --------------------------------------------------------------------------- #


def _make_bundle(
    tmp_path: Path, *children: str, files: tuple[str, ...] = ()
) -> Path:
    bundle = tmp_path / "sample.D"
    bundle.mkdir(exist_ok=True)
    for child in children:
        (bundle / child).mkdir(parents=True)
    for rel in files:
        target = bundle / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x00" * 8)
    return bundle


_READER_MODULES = [rainbow_reader, openaraw_reader]
_READER_CLASSES = {
    rainbow_reader: "MassHunterRainbowReader",
    openaraw_reader: "MassHunterOpenArawReader",
}


@pytest.mark.parametrize("module", _READER_MODULES)
@pytest.mark.parametrize("variant", ["acqdata", "ACQDATA"])
def test_casefold_dir_variant_resolves(
    tmp_path: Path, module: Any, variant: str
) -> None:
    """A lowercase / uppercase ``AcqData`` variant resolves to the unique dir."""
    bundle = _make_bundle(tmp_path, variant)
    resolved = module._casefold_unique(bundle, "AcqData", is_dir=True)
    assert resolved is not None
    assert resolved.name.casefold() == "acqdata"


@pytest.mark.parametrize("module", _READER_MODULES)
def test_casefold_dir_missing_returns_none(tmp_path: Path, module: Any) -> None:
    """No casefold match returns ``None`` for the caller's missing boundary."""
    bundle = _make_bundle(tmp_path)
    assert module._casefold_unique(bundle, "AcqData", is_dir=True) is None


@pytest.mark.parametrize("module", _READER_MODULES)
def test_casefold_dir_ambiguous_raises(tmp_path: Path, module: Any) -> None:
    """Two case-variant ``AcqData`` entries are an ambiguous FormatError."""
    bundle = _make_bundle(tmp_path, "AcqData", "acqdata")
    with pytest.raises(FormatError, match="Ambiguous"):
        module._casefold_unique(bundle, "AcqData", is_dir=True)


@pytest.mark.parametrize("module", _READER_MODULES)
def test_casefold_bin_variant_resolves(tmp_path: Path, module: Any) -> None:
    """A mixed-case payload bin resolves by exact casefold equality."""
    bundle = _make_bundle(tmp_path, "acqdata", files=("acqdata/mspeak.bin",))
    acq = module._casefold_unique(bundle, "AcqData", is_dir=True)
    assert acq is not None
    resolved = module._casefold_unique(acq, "MSPeak.bin", is_dir=False)
    assert resolved is not None and resolved.name == "mspeak.bin"


@pytest.mark.parametrize("module", _READER_MODULES)
def test_casefold_bin_ambiguous_raises(tmp_path: Path, module: Any) -> None:
    """Duplicate case-variant payload bins raise instead of picking one."""
    bundle = _make_bundle(
        tmp_path, "acqdata", files=("acqdata/MSPeak.bin", "acqdata/mspeak.bin")
    )
    acq = module._casefold_unique(bundle, "AcqData", is_dir=True)
    assert acq is not None
    with pytest.raises(FormatError, match="Ambiguous"):
        module._casefold_unique(acq, "MSPeak.bin", is_dir=False)


@pytest.mark.parametrize("module", _READER_MODULES)
def test_casefold_does_not_fuzzy_match_unrelated(tmp_path: Path, module: Any) -> None:
    """Suffixed/backup lookalike names must not match the target bin."""
    bundle = _make_bundle(
        tmp_path,
        "acqdata",
        files=(
            "acqdata/MSScan.bin.bak",
            "acqdata/MSScan_backup.bin",
            "acqdata/MSScan.bin.ext",
        ),
    )
    acq = module._casefold_unique(bundle, "AcqData", is_dir=True)
    assert acq is not None
    assert module._casefold_unique(acq, "MSScan.bin", is_dir=False) is None


def test_rainbow_gate_accepts_lowercase_acqdata(tmp_path: Path) -> None:
    """A lowercase ``acqdata`` passes the reader's layout gate.

    The injected empty datadir short-circuits backend parsing; reaching the
    empty-acquisition guard (FormatError) proves the AcqData existence check
    passed instead of being rejected as a missing directory.
    """
    bundle = _make_bundle(tmp_path, "acqdata")
    stub = types.SimpleNamespace(datafiles=[], metadata={})
    with pytest.raises(FormatError, match="No MS"):
        rainbow_reader.MassHunterRainbowReader(bundle, _datadir=stub)


@pytest.mark.parametrize("module", _READER_MODULES)
def test_readers_reject_missing_acqdata(tmp_path: Path, module: Any) -> None:
    """A bundle with no AcqData variant keeps the UnsupportedFormatError boundary."""
    bundle = _make_bundle(tmp_path)
    reader_cls = getattr(module, _READER_CLASSES[module])
    with pytest.raises(UnsupportedFormatError):
        reader_cls(bundle)


@pytest.mark.parametrize("module", _READER_MODULES)
def test_readers_reject_ambiguous_acqdata(tmp_path: Path, module: Any) -> None:
    """Duplicate case-variant AcqData dirs raise FormatError before backend load."""
    bundle = _make_bundle(tmp_path, "AcqData", "acqdata")
    reader_cls = getattr(module, _READER_CLASSES[module])
    with pytest.raises(FormatError, match="Ambiguous"):
        reader_cls(bundle)


# --------------------------------------------------------------------------- #
# 2. mmap / file-descriptor lifecycle
# --------------------------------------------------------------------------- #


def test_only_one_reader_module_imports_mmap() -> None:
    """``mmap`` is confined to the ChemStation legacy reader."""
    importers: list[str] = []
    for py_file in _python_files():
        tree = _tree(py_file)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(
                alias.name == "mmap" for alias in node.names
            ):
                importers.append(py_file.relative_to(ROOT).as_posix())
    assert importers == ["src/uniconvert/readers/chemstation_ms.py"]


def test_mmap_closed_before_underlying_handle() -> None:
    """The ChemStation channel releases the mapping before the file handle.

    Closing the file first while a mapping is still alive is the classic
    lifecycle mistake; the channel ``close()`` must drop the mmap first.
    """
    source = _read(SRC / "readers" / "chemstation_ms.py")
    close_block = source[source.index("def close(self)") :]
    mmap_pos = close_block.index("self._mmap.close()")
    file_pos = close_block.index("self._file.close()")
    assert mmap_pos < file_pos, "mapping must be closed before the file handle"


def test_decoded_spectra_do_not_escape_mmap_backed_views() -> None:
    """Peak arrays are copied to float64 before leaving the channel.

    If the returned m/z and intensity arrays were views over the mapping,
    closing the reader would hand the caller dangling memory. The decoder
    must materialise independent ``float64`` arrays.
    """
    source = _read(SRC / "readers" / "chemstation_ms.py")
    decode = source[source.index("def _decode_segment") :]
    assert ".astype(np.float64)" in decode, "decoded arrays must be copied"


def test_synthetic_mmap_readonly_lifecycle(tmp_path: Path) -> None:
    """Synthetic POSIX primitive: read-only map, read, close, handle intact.

    This exercises the stdlib ``mmap`` lifecycle on the sandbox; it is not
    evidence of a macOS run.
    """
    payload = b"0123456789ABCDEF"
    mapped = tmp_path / "channel.ms"
    mapped.write_bytes(payload)

    with open(mapped, "rb") as handle:
        mapping = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            assert mapping[:4] == b"0123"
            slice_view = mapping[4:8]
            assert slice_view == b"4567"
        finally:
            mapping.close()
            # A second close is harmless (the reader guards ValueError too).
            mapping.close()

    assert mapped.read_bytes() == payload


def test_synthetic_mmap_on_empty_file_is_rejected() -> None:
    """Synthetic: mapping a zero-byte file raises, matching the reader fallback."""
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".ms", delete=False) as fh:
        fh.write(b"")
        empty = Path(fh.name)
    try:
        with open(empty, "rb") as handle:
            with pytest.raises((ValueError, OSError)):
                mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
    finally:
        empty.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# 3. struct / packed dtype explicit byte order
# --------------------------------------------------------------------------- #


def test_all_struct_formats_pin_explicit_endianness() -> None:
    """Every ``struct`` format in owned source carries an explicit order prefix."""
    offenders: list[str] = []
    for py_file in _python_files():
        tree = ast.parse(_read(py_file), filename=str(py_file))
        for _node, fmt in _collect_struct(tree, py_file):
            if fmt and fmt[0] not in ENDIAN_PREFIXES:
                offenders.append(f"{py_file.relative_to(ROOT)}: {fmt!r}")
    assert not offenders, f"struct formats without explicit endian: {offenders}"


def _collect_struct(
    tree: ast.AST, py_file: Path
) -> list[tuple[ast.Call, str]]:
    found: list[tuple[ast.Call, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr in STRUCT_CALLS):
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            value = node.args[0].value
            if isinstance(value, str):
                found.append((node, value))
    return found


def test_packed_numpy_views_carry_explicit_byte_order() -> None:
    """Fixed-width NumPy views over vendor bytes must prefix the dtype.

    Host-native packed dtypes (e.g. ``"uint16"``, ``"f4"`` without a prefix)
    would read vendor bytes according to the host architecture. Memory-only
    ``float64`` arithmetic and lookup tables are not packed wire types and are
    excluded.
    """
    import re

    offenders: list[str] = []
    packed_dtype_call = {"ndarray", "dtype", "frombuffer"}
    for py_file in _python_files():
        tree = _tree(py_file)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and func.attr in packed_dtype_call):
                continue
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    dtype = arg.value
                    if re.fullmatch(r"[<>!=]?.?[iufc][0-9]+", dtype):
                        if dtype[0] not in ENDIAN_PREFIXES:
                            offenders.append(
                                f"{py_file.relative_to(ROOT)}: {dtype!r}"
                            )
    assert not offenders, f"host-native packed numpy dtypes: {offenders}"


def test_synthetic_little_endian_pack_round_trips() -> None:
    """Synthetic: LE struct codes serialize little-endian on this host.

    x86_64 and arm64 macOS are both little-endian, so the LE layout the
    vendor binaries use decodes identically there and here.
    """
    raw = struct.pack("<Hif", 0x0103, -12345, 1.5)
    assert raw[0:2] == (0x0103).to_bytes(2, "little")
    u16, i32, f32 = struct.unpack("<Hif", raw)
    assert (u16, i32) == (0x0103, -12345)
    assert abs(f32 - 1.5) < 1e-6


# --------------------------------------------------------------------------- #
# 4. Non-seekable output streams
# --------------------------------------------------------------------------- #


def test_writer_probes_stream_seekability() -> None:
    """The mzML writer decides patching vs. buffering via ``seekable()``.

    It must not assume a caller stream is seekable (a pipe/socket/stdout
    redirect is not) and must not key the decision off ``isatty()``.
    """
    mzml = _read(SRC / "writers" / "mzml.py")
    assert ".seekable()" in mzml, "writer must probe seekability"
    assert "isatty()" not in mzml, "seekability must not use isatty()"


def test_nonseekable_sink_is_buffered_until_close() -> None:
    """Static: the non-seekable branch holds header/chunks and emits at close."""
    mzml = _read(SRC / "writers" / "mzml.py")
    assert "_header_text" in mzml and "_chunks" in mzml
    assert "if self._seekable:" in mzml and "else:" in mzml


def test_readers_are_path_based_not_stream_input() -> None:
    """Static note: readers open filesystem paths; stream input is out of contract.

    The ChemStation channel ``seek()``/``mmap()`` its own ``open(path, "rb")``
    regular file. Readers do not accept a pipe or in-memory stream, which is a
    documented limitation rather than a defect: binary index decoding needs a
    seekable regular file.
    """
    chem = _read(SRC / "readers" / "chemstation_ms.py")
    assert 'open(path, "rb")' in chem
    # No reader constructor accepts a file-like stream parameter. Writers
    # (e.g. the mzML stream writer) are allowed a stream sink.
    readers = SRC / "readers"
    for py_file in sorted(readers.rglob("*.py")):
        tree = _tree(py_file)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "__init__":
                for arg in node.args.args:
                    assert arg.arg not in {"stream", "fh", "handle"}, (
                        f"{py_file}:{node.lineno} reader accepts a stream?"
                    )


def test_synthetic_seekable_probe_semantics() -> None:
    """Synthetic: BytesIO is seekable; a hand-built sink is not."""
    assert io.BytesIO(b"abc").seekable() is True

    class NonSeekableSink:
        def write(self, _data: bytes) -> None:
            pass

        def seekable(self) -> bool:
            return False

    assert NonSeekableSink().seekable() is False


# --------------------------------------------------------------------------- #
# 5. Retention-time / clock numeric semantics
# --------------------------------------------------------------------------- #


def test_no_wall_clock_or_nanosecond_clock_api_in_source() -> None:
    """Source must not read wall-clock time or ns-resolution host timestamps."""
    offenders: list[str] = []
    for py_file in _python_files():
        text = _read(py_file)
        for api in FORBIDDEN_TIME_APIS:
            if api in text:
                offenders.append(f"{py_file.relative_to(ROOT)}: {api}")
    assert not offenders, f"wall-clock/ns clock API in source: {offenders}"


def test_elapsed_timing_uses_monotonic_perf_counter() -> None:
    """Elapsed conversion time must come from ``time.perf_counter()``."""
    convert = _read(SRC / "convert.py")
    assert "time.perf_counter()" in convert
    assert "time.time()" not in convert


def test_retention_time_units_are_seconds_with_float64() -> None:
    """Static: RT enters the model as seconds; conversions are ms/minute only."""
    rainbow = _read(SRC / "readers" / "masshunter_rainbow.py")
    chem = _read(SRC / "readers" / "chemstation_ms.py")
    # minutes -> seconds and milliseconds -> seconds, no ns scaling.
    assert "* _SECONDS_PER_MINUTE" in rainbow or "* 60" in rainbow
    assert "/ 1000.0" in chem
    for py_file in _python_files():
        text = _read(py_file)
        assert "time.time_ns" not in text
        # No nanosecond integer retention-time field.
        assert "retention_time_ns" not in text


def test_synthetic_rt_unit_round_trip() -> None:
    """Synthetic: ms->s and min->s conversions stay finite and non-negative."""
    rt_ms = 2452.0  # ms, matching a typical scan
    rt_sec = rt_ms / 1000.0
    assert rt_sec == pytest.approx(2.452)

    rt_min = 0.04086667
    rt_sec_from_min = rt_min * 60.0
    assert rt_sec_from_min == pytest.approx(2.452, abs=1e-5)

    formatted = "{:.6f}".format(rt_sec)
    assert formatted == "2.452000"
    assert rt_sec >= 0 and rt_sec == rt_sec  # finite, non-negative


# --------------------------------------------------------------------------- #
# 6. Audit documentation boundary
# --------------------------------------------------------------------------- #


def test_audit_doc_records_static_only_boundary() -> None:
    """The audit report must state findings are static, not macOS-executed."""
    if not AUDIT_DOC.is_file():
        pytest.skip("point-in-time Darwin audit is archived outside the public source tree")
    text = _read(AUDIT_DOC)
    assert "静态" in text or "static" in text.lower()
    assert "未" in text and ("macOS" in text or "Darwin" in text)
    assert "未在" in text and ("macOS" in text or "Darwin" in text)
