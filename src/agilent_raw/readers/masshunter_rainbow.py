"""MassHunter ``AcqData`` reader adapter built on the ``rainbow-api`` 1.10 backend.

Scope
-----
This reader decodes the modern Agilent MassHunter ``.d/AcqData`` bundle:
``MSScan.bin`` scan index plus ``MSProfile.bin`` (HRMS profile) and
``MSPeak.bin`` (centroid / MRM) payloads, through the documented public
Python API of the `rainbow-api <https://pypi.org/project/rainbow-api/>`_
package. It never vendors or calls a vendor DLL.

Per-scan m/z axis caveat (verified against the rainbow 1.10.0 corpus)
---------------------------------------------------------------------
A centroid file keeps one peak list per scan, and an HRMS profile keeps a
per-scan calibrated m/z axis that drifts with the scan calibration. Neither
exposes one shared m/z array; the correct accessor is ``file.scan(i)`` (or
``file.mass_labels(i)``) for scan ``i``. Reading a shared ``ylabels`` /
``data`` property on these objects raises ``AttributeError`` by design.
Only the legacy shared-grid ``DataFile`` (binned profile, ChemStation
``.MS``) falls back to ``ylabels`` plus a ``data[i]`` row.

Backend evidence (rainbow-api 1.10.0)
-------------------------------------
- PyPI: https://pypi.org/project/rainbow-api/
- Documentation: https://rainbow-api.readthedocs.io/en/latest/
- API reference: https://rainbow-api.readthedocs.io/en/latest/api.html
- DataDirectory: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datadirectory.DataDirectory.html
- DataFile: https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datafile.DataFile.html
- Source repository: https://github.com/evanyeyeye/rainbow
- License: LGPL-3.0-or-later (third-party notices preserved upstream)

Actual rainbow API used
~~~~~~~~~~~~~~~~~~~~~~~
- ``import rainbow as rb``
- ``datadir = rb.read(path, hrms=True, centroid=True)``
- ``DataDirectory.datafiles``; files with ``detector == "MS"`` are mass
  spectra; every other detector is an auxiliary channel owned by the
  auxiliary reader.
- ``DataFile.xlabels``: retention-time array in **minutes** (converted to
  seconds here); ``.metadata["scans"]``: per-scan record arrays
  (``ms_level``, ``polarity``, ``precursor_mz``, ``collision_energy``,
  ``scan_type``, ``cycle``, ``time_segment``, ...).
- ``ProfileDataFile.scan(i)`` / ``CentroidDataFile.scan(i)`` ->
  ``(mz, intensities)`` with the per-scan m/z axis.

Optional ``python-lzf``
-----------------------
LZF-compressed ``MSProfile.bin`` segments need ``python-lzf`` (the
``rainbow-api[hrms]`` extra). If the profile channel cannot be decoded
for that reason, the reader retries with profile parsing disabled and
keeps the centroid channel; a centroid-only bundle still opens. If both
channels are unavailable because of the missing extra, a
:class:`~agilent_raw.exceptions.DependencyError` is raised.
"""
from __future__ import annotations

import importlib
import logging
import math
import struct
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import numpy as np

from ..base import RawReader
from ..exceptions import (
    AgilentRawError,
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from ..models import Chromatogram, RunMetadata, Spectrum
from .masshunter_openaraw import _read_msscan_qtof_semantics

_log = logging.getLogger(__name__)

#: Install hint shown when the optional agilent-raw extra (rainbow backend)
#: is missing.
INSTALL_HINT = "pip install agilent-raw[masshunter]"
#: Direct rainbow install hint kept in error messages for diagnostics.
RAINBOW_INSTALL = "pip install rainbow-api"
#: Extra that provides python-lzf for LZF-compressed profile segments.
HRMS_EXTRA_INSTALL = "pip install rainbow-api[hrms]"

_FORMAT_NAME = "agilent-masshunter-acqdata"

_SECONDS_PER_MINUTE = 60.0
_QTOF_ACTUAL_STRIDE = 220
_QTOF_NORMALIZATION_EVIDENCE = (
    "temporary XSD omits NumOfActualsPerScan; original acquisition is unchanged"
)

#: Little-endian u16 type tags observed at the head of every AcqData binary.
#: Evidence: tests/fixtures/*/AcqData/*.bin, mirrored by the red-team layout
#: regressions in ``tests/test_redteam_binary.py``.
_MSSCAN_MAGIC = 0x0101
_MSPEAK_MAGIC = 0x0103

#: Byte offset of the u32 record-start / global-header-size pointer in
#: ``MSScan.bin`` (rainbow ``read_scan_table`` seeks here).
_MSSCAN_HEADER_POINTER = 0x58
#: A header below 0x5C cannot even carry that pointer; the observed global
#: header in the fixtures is 228 (0xE4) bytes.
_MSSCAN_MIN_BYTES = 0x5C
#: Payload binaries carry a 4-byte tag head; anything shorter is a truncated
#: segment rather than a decoder it can trust.
_PAYLOAD_MIN_BYTES = 4

#: rainbow polarity labels -> contract vocabulary. Rainbow records ``+`` /
#: ``-`` / ``''`` (unassigned); anything else maps to ``unknown``.
_POLARITY_MAP = {"+": "positive", "-": "negative"}

RAINBOW_EVIDENCE: dict[str, str] = {
    "pypi": "https://pypi.org/project/rainbow-api/",
    "docs": "https://rainbow-api.readthedocs.io/en/latest/",
    "api": "https://rainbow-api.readthedocs.io/en/latest/api.html",
    "datadirectory": "https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datadirectory.DataDirectory.html",
    "datafile": "https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datafile.DataFile.html",
    "repository": "https://github.com/evanyeyeye/rainbow",
}


def _casefold_unique(directory: Path, expected: str, *, is_dir: bool) -> Optional[Path]:
    """Return the single child of *directory* whose name casefolds to *expected*.

    Matching is exact after :meth:`str.casefold` — no suffix/prefix fuzzy
    match against unrelated files. Zero matches return ``None`` so the caller
    keeps its existing missing-file boundary; more than one case-variant
    match is an ambiguous duplicate and raises :class:`FormatError`.
    """
    want = expected.casefold()
    matches: list[Path] = []
    for child in directory.iterdir():
        if child.name.casefold() != want:
            continue
        if is_dir:
            if child.is_dir():
                matches.append(child)
        elif child.is_file():
            matches.append(child)
    if len(matches) > 1:
        raise FormatError(
            f"Ambiguous {expected!r}: {len(matches)} case-variant entries in "
            f"{directory}; expected exactly one"
        )
    return matches[0] if matches else None


def _import_rainbow() -> Any:
    """Import the optional rainbow backend, raising :class:`DependencyError`.

    The import is lazy so environments without rainbow can still import this
    module and the registry can route other readers.
    """
    try:
        return importlib.import_module("rainbow")
    except ImportError as exc:
        raise DependencyError(
            "The MassHunter rainbow backend requires the optional 'rainbow-api' "
            f"package. Install it with {INSTALL_HINT} (or {RAINBOW_INSTALL})."
        ) from exc


def _scan_scalar(scans: dict[str, Any], key: str, index: int) -> Any:
    """Read one per-scan record value, or ``None`` when absent/NaN."""
    array = scans.get(key)
    if array is None:
        return None
    try:
        value = array[index]
    except (IndexError, TypeError, ValueError):
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _normalize_polarity(value: Any) -> str:
    """Map rainbow ``+``/``-`` labels onto the contract vocabulary."""
    if value is None:
        return "unknown"
    return _POLARITY_MAP.get(str(value).strip(), "unknown")


def _as_positive_float(value: Any) -> float | None:
    """Coerce a precursor m/z to a finite non-negative float, else ``None``."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0.0:
        return None
    return number


def _as_charge(value: Any) -> int | None:
    """Return a positive integral charge magnitude, preserving sign via polarity."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not number.is_integer() or number == 0:
        return None
    return abs(int(number))


def _as_int_level(value: Any) -> int:
    """Validate an optional backend MS level, defaulting only absence to MS1.

    A present but invalid level is evidence of a malformed or misaligned scan
    record. Relabelling it as MS1 would hide that corruption and can make a
    wrong record stride look like a successful decode.
    """
    if value is None:
        return 1
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise FormatError(
            f"invalid MS level {value!r}; expected a positive integer"
        ) from exc
    if (
        isinstance(value, bool)
        or not math.isfinite(number)
        or not number.is_integer()
        or number < 1
    ):
        raise FormatError(
            f"invalid MS level {value!r}; expected a positive integer"
        )
    return int(number)


def _classify_centroid(datafile: Any) -> bool:
    """Decide whether a rainbow MS file carries centroid or profile data."""
    class_name = type(datafile).__name__
    if class_name == "CentroidDataFile":
        return True
    if class_name == "ProfileDataFile":
        return False
    name = str(getattr(datafile, "name", "")).lower()
    if "peak" in name:
        return True
    if "profile" in name:
        return False
    # Unknown shared-grid file: keep the contract default (centroid).
    return True


def _channel_kind(datafile: Any) -> str:
    """Classify an MS backend file as ``centroid``, ``profile``, or ``grid``.

    Per-scan representations expose ``scan(i)``; the legacy shared-grid
    ``DataFile`` (binned profile / legacy ``.MS``) does not.
    """
    if not hasattr(datafile, "scan"):
        return "grid"
    return "centroid" if _classify_centroid(datafile) else "profile"


def _file_scan_count(datafile: Any) -> int:
    """Number of retention-time scans the backend file advertises."""
    xlabels = getattr(datafile, "xlabels", None)
    if xlabels is None:
        return 0
    try:
        return len(xlabels)
    except TypeError:
        return 0


def _grid_semantic_key(datafile: Any) -> tuple[Any, ...]:
    """Deduplication key for shared-grid files.

    Two grid files are the same semantic channel when their native name and
    m/z axis agree; distinct grids stay separate.
    """
    name = str(getattr(datafile, "name", "")).lower()
    labels = getattr(datafile, "ylabels", None)
    if labels is None:
        return (name,)
    try:
        axis = tuple(np.round(np.asarray(labels, dtype=np.float64), 6).tolist())
    except (TypeError, ValueError):
        axis = ("unavailable", id(labels))
    return (name, axis)


def _read_le_u16(raw: bytes, offset: int) -> int:
    return struct.unpack("<H", raw[offset : offset + 2])[0]


def _validate_msscan_header(acqdata: Path) -> tuple[int, int]:
    """Validate the ``MSScan.bin`` file header and record-region geometry.

    Returns ``(record_start, body)`` where ``body`` is the byte count left for
    scan records after the global header. Raises :class:`FormatError` on a
    missing index, a bad magic tag, a truncated header, or a record-start
    pointer that runs past the end of the file.
    """
    scan_path = _casefold_unique(acqdata, "MSScan.bin", is_dir=False)
    if scan_path is None:
        raise FormatError(
            f"Missing MSScan.bin scan index in {acqdata}; cannot decode the "
            "MassHunter acquisition"
        )
    raw = scan_path.read_bytes()
    if len(raw) < _MSSCAN_MIN_BYTES:
        raise FormatError(
            f"MSScan.bin in {acqdata} is truncated: {len(raw)} bytes, need at "
            f"least {_MSSCAN_MIN_BYTES} bytes for the global header"
        )
    magic = _read_le_u16(raw, 0)
    if magic != _MSSCAN_MAGIC:
        raise FormatError(
            f"Bad MSScan.bin magic 0x{magic:04X} in {acqdata}; expected "
            f"0x{_MSSCAN_MAGIC:04X}"
        )
    record_start = struct.unpack(
        "<I", raw[_MSSCAN_HEADER_POINTER : _MSSCAN_HEADER_POINTER + 4]
    )[0]
    if record_start > len(raw):
        raise FormatError(
            f"MSScan.bin record-start pointer {record_start} runs past the "
            f"{len(raw)}-byte file in {acqdata}"
        )
    body = len(raw) - record_start
    return record_start, body


def _validate_payload_header(
    acqdata: Path, filename: str, expected_magic: int | None = None
) -> None:
    """Validate the minimum length of an AcqData payload binary.

    When ``expected_magic`` is given (the tagged ``MSPeak.bin`` variant), the
    LE u16 tag is checked as well. Profile variants may start with the two
    segment header doubles instead of a tag, so the profile channel only
    gets the minimum-length check.
    """
    path = _casefold_unique(acqdata, filename, is_dir=False)
    if path is None:
        return
    raw = path.read_bytes()
    if len(raw) < _PAYLOAD_MIN_BYTES:
        raise FormatError(
            f"{filename} in {acqdata} is truncated: {len(raw)} bytes, need "
            f"at least {_PAYLOAD_MIN_BYTES} bytes for the header"
        )
    if expected_magic is not None:
        magic = _read_le_u16(raw, 0)
        if magic != expected_magic:
            raise FormatError(
                f"Bad {filename} magic 0x{magic:04X} in {acqdata}; expected "
                f"0x{expected_magic:04X}"
            )


def _file_scan_pair(datafile: Any, index: int) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(mz, intensity)`` for scan ``index`` of one MS file.

    Per-scan-axis files (profile / centroid) go through ``scan(i)``; the
    shared-grid ``DataFile`` falls back to ``ylabels`` and the ``data[i]``
    row.
    """
    if hasattr(datafile, "scan"):
        mz, intensity = datafile.scan(index)
    else:
        mz = datafile.ylabels
        intensity = np.asarray(datafile.data[index])
    return (
        np.asarray(mz, dtype=np.float64),
        np.asarray(intensity, dtype=np.float64),
    )


def _is_lzf_missing(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "lzf" in message or "python-lzf" in message


def _write_qtof_xsd_without_absent_actuals(source: Path, destination: Path) -> None:
    """Write the already validated 220-byte layout as a temporary 220-byte XSD.

    rainbow 1.10 counts every optional numeric XSD field as physically present.
    The exact Q-TOF layout gated by ``_read_msscan_qtof_semantics`` omits only
    ``NumOfActualsPerScan`` from its binary records. Removing that one schema
    declaration is therefore a structural normalization, not field inference.
    """
    try:
        root = ET.parse(source).getroot()
    except (OSError, ET.ParseError) as exc:
        raise FormatError(f"Cannot parse Q-TOF schema {source}: {exc}") from exc
    removed = 0
    for complex_type in root.iter():
        if (
            complex_type.tag.rsplit("}", 1)[-1] != "complexType"
            or complex_type.get("name") != "ScanRecordType"
        ):
            continue
        for sequence in complex_type:
            if sequence.tag.rsplit("}", 1)[-1] != "sequence":
                continue
            for field in list(sequence):
                if field.get("name") != "NumOfActualsPerScan":
                    continue
                if field.get("type") != "xs:int" or field.get("minOccurs") != "0":
                    raise FormatError(
                        f"{source}: NumOfActualsPerScan is not the validated optional xs:int field"
                    )
                sequence.remove(field)
                removed += 1
    if removed != 1:
        raise FormatError(
            f"{source}: expected exactly one NumOfActualsPerScan declaration, found {removed}"
        )
    destination.write_bytes(
        ET.tostring(root, encoding="utf-8", xml_declaration=True)
    )


class MassHunterRainbowReader(RawReader):
    """Context-manager reader for a modern MassHunter ``.d/AcqData`` bundle.

    Parameters
    ----------
    path:
        Path to the ``.d`` directory.
    backend:
        Injectable rainbow-like module (used by tests); normally resolved
        from the installed ``rainbow-api`` package.
    hrms:
        Parse ``MSProfile.bin`` profile segments (rainbow ``hrms=True``).
    centroid:
        Parse ``MSPeak.bin`` centroid / MRM peak lists
        (rainbow ``centroid=True``).
    _datadir:
        Pre-built ``DataDirectory``-like object (test-only injection).
    """

    format_name = _FORMAT_NAME

    def __init__(
        self,
        path: str | Path,
        *,
        backend: Any = None,
        hrms: bool = True,
        centroid: bool = True,
        _datadir: Any = None,
    ) -> None:
        self._path = Path(path)
        self._hrms = bool(hrms)
        self._centroid = bool(centroid)
        self._backend = backend
        self._rb_module: Any = None
        self._datadir: Any = _datadir
        #: ``True`` when a backend or data directory was injected for tests;
        #: on-disk binary validation and the silent-empty guard are then
        #: skipped because the bare test bundles carry no real payloads.
        self._injected = _datadir is not None or backend is not None
        self._ms_files: list[Any] = []
        self._scan_body = -1
        self._qtof_semantics: list[dict[str, Any]] | None = None
        #: Resolved ``AcqData`` bundle directory (casefold single match).
        self._acqdata: Optional[Path] = None
        #: Whether the bundle advertises each channel on disk.
        self._peak_on_disk = False
        self._profile_on_disk = False
        self._closed = False

        if not self._path.is_dir():
            raise UnsupportedFormatError(
                f"Not a directory: {self._path} (MassHunter acquisitions are "
                "a .d folder)"
            )
        self._acqdata = _casefold_unique(self._path, "AcqData", is_dir=True)
        if self._acqdata is None:
            raise UnsupportedFormatError(
                f"{self._path} does not contain an AcqData subdirectory; this "
                "reader targets the modern MassHunter AcqData layout"
            )

        self._open()
        self._metadata = self._build_metadata()
        if not self._ms_files:
            raise FormatError(
                f"No MS spectra decoded from {self._path}; refusing to return "
                "an empty acquisition"
            )
        if self._declared_scan_count() == 0:
            raise FormatError(
                f"No MS scans decoded from {self._path}; refusing to return "
                "an empty acquisition"
            )

    # ------------------------------------------------------------------ open

    # ------------------------------------------------------- on-disk checks

    def _validate_on_disk_layout(self) -> None:
        """Validate the AcqData binaries before handing them to the backend.

        Checks the ``MSScan.bin`` header magic, minimum length and record-start
        pointer bounds, plus the magic tag / minimum length of the payload
        channels this reader was asked to parse. Corrupt or truncated files
        fail here instead of surfacing as a silent empty acquisition.
        """
        acqdata = self._acqdata
        assert acqdata is not None  # resolved in the constructor
        _, body = _validate_msscan_header(acqdata)
        self._scan_body = body
        self._peak_on_disk = (
            _casefold_unique(acqdata, "MSPeak.bin", is_dir=False) is not None
        )
        self._profile_on_disk = (
            _casefold_unique(acqdata, "MSProfile.bin", is_dir=False) is not None
        )
        if self._peak_on_disk:
            _validate_payload_header(
                acqdata, "MSPeak.bin", _MSPEAK_MAGIC
            )
        if self._profile_on_disk:
            # Profile variants start with either the 0x0102 tag or the two
            # segment header doubles, so only the minimum length is enforced.
            _validate_payload_header(acqdata, "MSProfile.bin")

    def _declared_scan_count(self) -> int:
        return sum(_file_scan_count(f) for f in self._ms_files)

    def _validate_record_geometry(self) -> None:
        """Record-region bounds check against the advertised scan count.

        The record stride itself is inferred from ``MSScan.xsd`` by the
        backend; this delegate only checks that the record region is large
        enough for the scans the backend advertises, so a truncated index
        cannot be read as a shorter-but-valid acquisition.
        """
        if self._scan_body <= 0:
            return
        for datafile in self._ms_files:
            count = _file_scan_count(datafile)
            if count == 0:
                continue
            # One scan record carries at least a few dozen bytes; a body
            # shorter than the advertised scan count is a truncated index.
            if self._scan_body < count:
                raise FormatError(
                    f"MSScan.bin record region ({self._scan_body} bytes) "
                    f"cannot hold {count} scans in {self._path}; the index is "
                    "truncated"
                )

    def _validate_scan_levels(self) -> None:
        """Reject impossible backend levels before exposing the acquisition.

        rainbow 1.10 can select an incorrect record stride for some Q-TOF
        layouts and then report zero or otherwise nonsensical levels. Failing
        here prevents those misaligned records from being silently relabelled
        as MS1 during iteration.
        """
        for datafile in self._ms_files:
            scans = self._scan_metadata(datafile)
            if "ms_level" not in scans:
                continue
            native_file = str(getattr(datafile, "name", "MS data"))
            for scan_index in range(_file_scan_count(datafile)):
                value = _scan_scalar(scans, "ms_level", scan_index)
                try:
                    _as_int_level(value)
                except FormatError as exc:
                    raise FormatError(
                        f"{native_file} scan {scan_index}: {exc}; refusing "
                        "to relabel a malformed scan record as MS1"
                    ) from exc

    @contextmanager
    def _backend_source_path(self) -> Iterator[Path]:
        """Normalize only the exact validated 220-byte Q-TOF layout.

        Other layouts are passed to rainbow unchanged. The temporary bundle
        contains symlinks to the original read-only payloads and one rewritten
        XSD; neither the acquisition nor its binary records are modified.
        """
        acqdata = self._acqdata
        assert acqdata is not None
        self._qtof_semantics = None
        if (
            self._injected
            or self._scan_body <= 0
            or self._scan_body % _QTOF_ACTUAL_STRIDE
        ):
            yield self._path
            return
        expected_count = self._scan_body // _QTOF_ACTUAL_STRIDE
        rows = _read_msscan_qtof_semantics(
            acqdata, expected_count=expected_count
        )
        if rows is None:
            yield self._path
            return

        self._qtof_semantics = rows
        with tempfile.TemporaryDirectory(prefix="agilent-raw-qtof-xsd-") as temporary:
            normalized_root = Path(temporary) / self._path.name
            normalized_acqdata = normalized_root / "AcqData"
            normalized_acqdata.mkdir(parents=True)
            for item in self._path.iterdir():
                if item != acqdata:
                    (normalized_root / item.name).symlink_to(
                        item, target_is_directory=item.is_dir()
                    )
            for item in acqdata.iterdir():
                if item.name.casefold() != "msscan.xsd":
                    (normalized_acqdata / item.name).symlink_to(
                        item, target_is_directory=item.is_dir()
                    )
            source_xsd = _casefold_unique(acqdata, "MSScan.xsd", is_dir=False)
            if source_xsd is None:
                raise FormatError(f"{acqdata}: validated Q-TOF layout has no unique MSScan.xsd")
            _write_qtof_xsd_without_absent_actuals(
                source_xsd, normalized_acqdata / "MSScan.xsd"
            )
            yield normalized_root

    def _validate_qtof_backend_alignment(self) -> None:
        """Cross-check every normalized backend row against raw MSScan fields."""
        rows = self._qtof_semantics
        if rows is None:
            return
        if len(self._ms_files) != 1:
            raise FormatError(
                f"{self._path}: normalized Q-TOF layout requires exactly one MS centroid channel"
            )
        datafile = self._ms_files[0]
        if _file_scan_count(datafile) != len(rows):
            raise FormatError(
                f"{self._path}: rainbow scan count does not match raw 220-byte MSScan records"
            )
        scans = self._scan_metadata(datafile)
        if "ms_level" not in scans:
            raise FormatError(f"{self._path}: normalized Q-TOF backend omitted MSLevel")
        xlabels = getattr(datafile, "xlabels", None)
        for index, row in enumerate(rows):
            actual_level = _as_int_level(_scan_scalar(scans, "ms_level", index))
            if actual_level != row["ms_level"]:
                raise FormatError(
                    f"{self._path} scan {index}: rainbow MSLevel disagrees with raw MSScan"
                )
            try:
                actual_minutes = float(xlabels[index])
            except (TypeError, ValueError, IndexError) as exc:
                raise FormatError(
                    f"{self._path} scan {index}: missing normalized retention time"
                ) from exc
            if not math.isfinite(actual_minutes) or not math.isclose(
                actual_minutes,
                row["retention_time"],
                rel_tol=0.0,
                abs_tol=1e-12,
            ):
                raise FormatError(
                    f"{self._path} scan {index}: rainbow ScanTime disagrees with raw MSScan"
                )

    def _open(self) -> None:
        if self._datadir is not None:
            self._collect_ms_files()
            self._validate_scan_levels()
            return

        if self._backend is None:
            self._rb_module = _import_rainbow()
            backend = self._rb_module
        else:
            backend = self._backend

        # Dependency resolution happens before the on-disk header checks so a
        # missing optional backend still surfaces as DependencyError on a bare
        # test bundle; real bundles are validated before the backend parses.
        if not self._injected:
            self._validate_on_disk_layout()

        # The backend centroid flag follows the caller's explicit request.
        # An ``MSPeak.bin`` present on disk still gets its damaged-magic /
        # truncation check in ``_validate_on_disk_layout``, but its presence
        # must not re-enable a centroid read the caller turned off.
        read_centroid = self._centroid
        with self._backend_source_path() as source_path:
            try:
                self._datadir = backend.read(
                    str(source_path), hrms=self._hrms, centroid=read_centroid
                )
            except ModuleNotFoundError as exc:
                if _is_lzf_missing(exc) and self._hrms and read_centroid:
                    # Profile segments need python-lzf; the centroid channel is
                    # independent of that extra, so retry with profile disabled.
                    try:
                        self._datadir = backend.read(
                            str(source_path), hrms=False, centroid=read_centroid
                        )
                    except ModuleNotFoundError as exc2:
                        raise DependencyError(
                            "The profile decoder needs python-lzf (LZF-compressed "
                            f"MSProfile.bin). Install {HRMS_EXTRA_INSTALL} or "
                            f"{INSTALL_HINT}."
                        ) from exc2
                    except Exception as exc2:  # noqa: BLE001 - backend boundary
                        raise FormatError(
                            f"rainbow could not parse {self._path}: {exc2}"
                        ) from exc2
                else:
                    raise DependencyError(
                        f"A rainbow optional dependency is missing: {exc}. "
                        f"Install {INSTALL_HINT} (or {RAINBOW_INSTALL})."
                    ) from exc
            except Exception as exc:  # noqa: BLE001 - backend failure boundary
                raise FormatError(
                    f"rainbow could not parse {self._path}: {exc}"
                ) from exc

        if self._datadir is None:
            raise FormatError(f"backend returned no data directory for {self._path}")
        self._collect_ms_files()
        self._validate_record_geometry()
        self._validate_scan_levels()
        self._validate_qtof_backend_alignment()

    def _collect_ms_files(self) -> None:
        """Select the MS channel(s) the reader was asked for, without duplicates.

        Channel priority: the centroid (``MSPeak.bin``) channel wins when the
        bundle advertises one on disk, unless the caller explicitly requested
        profile only (``centroid=False``); that request must not be served
        the centroid trace as a substitute. The profile (``MSProfile.bin``)
        trace is a separate view, never a stand-in for a damaged or unreadable
        centroid channel: if ``MSPeak.bin`` is present but the centroid channel
        decoded nothing usable, we raise instead of serving profile spectra.
        Shared-grid legacy files are deduplicated by name and m/z axis.
        """
        raw_ms = [
            datafile
            for datafile in getattr(self._datadir, "datafiles", []) or []
            if str(getattr(datafile, "detector", "")).upper() == "MS"
        ]
        centroid_files = [f for f in raw_ms if _channel_kind(f) == "centroid"]
        profile_files = [f for f in raw_ms if _channel_kind(f) == "profile"]
        grid_files = [f for f in raw_ms if _channel_kind(f) == "grid"]

        selected: list[Any] = []
        if self._centroid:
            if centroid_files:
                selected.extend(centroid_files)
            elif self._hrms and profile_files:
                selected.extend(profile_files)
        elif self._hrms and profile_files:
            # Explicit profile request: serve the profile view only. Any
            # centroid channel the backend still reports stays excluded.
            selected.extend(profile_files)

        # Integrity guard, independent of the requested view: an advertised
        # MSPeak.bin that decoded no usable centroid channel must not be
        # hidden behind the profile trace. Refuse rather than substitute.
        if self._peak_on_disk and not centroid_files:
            raise FormatError(
                f"MSPeak.bin is present in {self._path} but the centroid "
                "channel decoded no usable peaks; refusing to substitute "
                "the MSProfile trace for the damaged centroid channel"
            )

        seen: set[tuple[Any, ...]] = set()
        for datafile in grid_files:
            key = _grid_semantic_key(datafile)
            if key in seen:
                continue
            seen.add(key)
            selected.append(datafile)

        self._ms_files = selected

    # ------------------------------------------------------------------ meta

    def _build_metadata(self) -> RunMetadata:
        native_meta: dict[str, Any] = dict(
            getattr(self._datadir, "metadata", None) or {}
        )
        instrument = native_meta.get("instrument")
        acquisition_time = native_meta.get("date") or native_meta.get(
            "acquisition_time"
        )
        if acquisition_time is not None:
            acquisition_time = str(acquisition_time)

        scan_count = 0
        for datafile in self._ms_files:
            scan_count += _file_scan_count(datafile)
        detectors = sorted(
            {
                str(getattr(f, "detector", "")).upper()
                for f in getattr(self._datadir, "datafiles", []) or []
            }
            - {""}
        )

        extra: dict[str, Any] = {
            "backend": "rainbow-api",
            "backend_version": getattr(
                self._rb_module, "__version__", "unknown"
            )
            if self._backend is None
            else "injected-fake-backend",
            "vendor": native_meta.get("vendor"),
            "technique": native_meta.get("technique"),
            "detectors": detectors,
            "hrms": self._hrms,
            "centroid": self._centroid,
            "native_metadata": native_meta,
            "evidence": dict(RAINBOW_EVIDENCE),
        }
        if self._qtof_semantics is not None:
            extra["msscan_xsd_normalization"] = _QTOF_NORMALIZATION_EVIDENCE
            extra["msscan_record_stride"] = _QTOF_ACTUAL_STRIDE
        return RunMetadata(
            source=self._path,
            format_name=self.format_name,
            instrument=instrument if isinstance(instrument, str) else None,
            acquisition_time=acquisition_time,
            scan_count=scan_count,
            extra=extra,
        )

    @property
    def metadata(self) -> RunMetadata:
        return self._metadata

    # ------------------------------------------------------------- spectra

    @staticmethod
    def _scan_metadata(datafile: Any) -> dict[str, Any]:
        metadata = getattr(datafile, "metadata", None)
        if not isinstance(metadata, dict):
            return {}
        scans = metadata.get("scans")
        return scans if isinstance(scans, dict) else {}

    def _map_spectrum(
        self, datafile: Any, file_index: int, scan_index: int, global_index: int
    ) -> Spectrum:
        scans = self._scan_metadata(datafile)
        file_meta = getattr(datafile, "metadata", None)
        file_meta = file_meta if isinstance(file_meta, dict) else {}

        mz, intensity = _file_scan_pair(datafile, scan_index)
        semantic: dict[str, Any] | None = None
        qtof_semantics = getattr(self, "_qtof_semantics", None)
        if qtof_semantics is not None:
            if file_index != 0:
                raise FormatError("normalized Q-TOF semantics require one MS channel")
            semantic = qtof_semantics[scan_index]
            if mz.shape != intensity.shape or mz.size != semantic["peak_point_count"]:
                raise FormatError(
                    f"{self._path} scan {scan_index}: rainbow peak count disagrees with raw MSScan"
                )

        xlabels = getattr(datafile, "xlabels", None)
        retention_time: float | None = None
        try:
            rt_minute = float(xlabels[scan_index])
        except (TypeError, ValueError, IndexError):
            rt_minute = None
        if rt_minute is not None and math.isfinite(rt_minute):
            retention_time = rt_minute * _SECONDS_PER_MINUTE
        else:
            retention_time = None

        ms_level = _as_int_level(_scan_scalar(scans, "ms_level", scan_index))
        polarity = _normalize_polarity(
            _scan_scalar(scans, "polarity", scan_index)
            or file_meta.get("polarity")
        )
        precursor_mz = _as_positive_float(
            _scan_scalar(scans, "precursor_mz", scan_index)
        )
        precursor_charge = _as_charge(
            _scan_scalar(scans, "precursor_charge", scan_index)
        )
        if precursor_charge is None:
            precursor_charge = _as_charge(_scan_scalar(scans, "charge", scan_index))
        if precursor_charge is None and semantic is not None:
            precursor_charge = semantic["precursor_charge"]
        isolation_target_mz = _as_positive_float(
            _scan_scalar(scans, "isolation_target_mz", scan_index)
        )
        if isolation_target_mz is None and semantic is not None and ms_level >= 2:
            # In this exact layout DDScanParamMz is zero; raw MzOfInterest is
            # the recorded precursor/target m/z, cross-checked for every MS2
            # against the independent OpenARaw reader in the real regression.
            isolation_target_mz = precursor_mz
        isolation_lower_offset = _as_positive_float(
            _scan_scalar(scans, "isolation_lower_offset", scan_index)
        )
        isolation_upper_offset = _as_positive_float(
            _scan_scalar(scans, "isolation_upper_offset", scan_index)
        )
        isolation_width = _as_positive_float(
            _scan_scalar(scans, "isolation_width", scan_index)
        )
        collision_energy = _as_positive_float(
            _scan_scalar(scans, "collision_energy", scan_index)
        )
        collision_energy_unit = _scan_scalar(
            scans, "collision_energy_unit", scan_index
        )
        if (
            not isinstance(collision_energy_unit, str)
            or not collision_energy_unit.strip()
        ):
            collision_energy_unit = None
        else:
            collision_energy_unit = collision_energy_unit.strip()
        activation_method = _scan_scalar(scans, "activation_method", scan_index)
        if activation_method is None:
            activation_method = _scan_scalar(scans, "activation", scan_index)
        if not isinstance(activation_method, str) or not activation_method.strip():
            activation_method = None

        native_file = str(getattr(datafile, "name", f"ms-{file_index}"))
        parent_scan_id = None
        if semantic is not None and semantic["parent_index"] is not None:
            parent_scan_id = f"{native_file}:{semantic['parent_index']:06d}"
        scan_type = _scan_scalar(scans, "scan_type", scan_index)
        metadata: dict[str, Any] = {
            "native_file": native_file,
            "file_index": file_index,
            "scan_type": scan_type,
            "monitoring": _scan_scalar(scans, "monitoring", scan_index),
            "cycle": _scan_scalar(scans, "cycle", scan_index),
            "scan_method": _scan_scalar(scans, "scan_method", scan_index),
            "time_segment": _scan_scalar(scans, "time_segment", scan_index),
            "collision_energy": collision_energy,
            "collision_energy_unit": collision_energy_unit,
            "precursor_charge": precursor_charge,
            "isolation_target_mz": isolation_target_mz,
            "isolation_lower_offset": isolation_lower_offset,
            "isolation_upper_offset": isolation_upper_offset,
            "isolation_width": isolation_width,
            "mz_range_min": _scan_scalar(scans, "mz_range_min", scan_index),
            "mz_range_max": _scan_scalar(scans, "mz_range_max", scan_index),
            "acquisition_mode": file_meta.get("acquisition_mode"),
            "analyzer": file_meta.get("analyzer"),
        }
        if semantic is not None:
            metadata.update({
                "scan_number": semantic["scan_number"],
                "dd_scan_id": semantic["dd_scan_id"],
                "parent_scan_number": semantic["parent_scan_number"],
                "msscan_record_stride": semantic["stride"],
                "msscan_xsd_normalization": _QTOF_NORMALIZATION_EVIDENCE,
            })
        # Keep any file-level vendor metadata that is not already mirrored.
        for key, value in file_meta.items():
            if key != "scans" and key not in metadata:
                metadata[key] = value

        return Spectrum(
            scan_id=f"{native_file}:{scan_index:06d}",
            index=global_index,
            retention_time=retention_time,
            mz_array=mz,
            intensity_array=intensity,
            ms_level=ms_level,
            polarity=polarity,
            centroid=_classify_centroid(datafile),
            precursor_mz=precursor_mz,
            precursor_charge=precursor_charge,
            isolation_target_mz=isolation_target_mz,
            isolation_lower_offset=isolation_lower_offset,
            isolation_upper_offset=isolation_upper_offset,
            isolation_width=isolation_width,
            collision_energy=collision_energy,
            collision_energy_unit=collision_energy_unit,
            activation_method=activation_method,
            parent_scan_id=parent_scan_id,
            metadata=metadata,
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        self._ensure_open()
        global_index = 0
        for file_index, datafile in enumerate(self._ms_files):
            scan_count = _file_scan_count(datafile)
            file_points = 0
            for scan_index in range(scan_count):
                try:
                    spectrum = self._map_spectrum(
                        datafile, file_index, scan_index, global_index
                    )
                except FormatError:
                    raise
                except Exception as exc:  # noqa: BLE001 - scan decode boundary
                    raise FormatError(
                        f"Scan {global_index} "
                        f"({getattr(datafile, 'name', '?')}:{scan_index}) "
                        f"could not be decoded: {exc}"
                    ) from exc
                file_points += spectrum.mz_array.shape[0]
                yield spectrum
                global_index += 1
            if not self._injected and file_points == 0:
                raise FormatError(
                    f"Channel {getattr(datafile, 'name', '?')} decoded no "
                    f"m/z peaks from {self._path}; the payload is truncated "
                    "or unreadable, not an empty acquisition"
                )

    def __iter__(self) -> Iterator[Spectrum]:
        return self.iter_spectra()

    # -------------------------------------------------------- chromatograms

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        """Yield native chromatographic channels.

        The rainbow AcqData MS parser exposes mass spectra, not native TIC /
        BPC traces; auxiliary ``.ch`` / ``.cg`` channels are owned by the
        auxiliary reader. Derived TIC/BPC chromatograms are built by the
        converter from the spectra stream.
        """
        self._ensure_open()
        return iter(())

    # ------------------------------------------------------------ lifecycle

    def _ensure_open(self) -> None:
        if self._closed:
            raise AgilentRawError(f"Reader for {self._path} is closed")

    def close(self) -> None:
        self._datadir = None
        self._ms_files = []
        self._closed = True

    def __enter__(self) -> "MassHunterRainbowReader":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def detect(path: str | Path) -> bool:
    """Return ``True`` when ``path`` looks like a modern MassHunter bundle.

    This check only inspects the directory layout; it never imports the
    rainbow backend and does not validate the binary payloads.
    """
    candidate = Path(path)
    if not candidate.is_dir():
        return False
    return any(
        child.name.casefold() == "acqdata" and child.is_dir()
        for child in candidate.iterdir()
    )
