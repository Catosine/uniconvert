"""MassHunter ``AcqData`` reader adapter built on the Apache-2.0 ``openaraw`` wheel.

This module consumes the documented public Python API of the ``openaraw``
wheel (``RawReader``, ``Spectrum``, ``run_info``, ``device_info``,
``read_chromatograms``) for run and peak decoding. A narrow standard-library
supplement validates selected 220-byte Q-TOF ``MSScan.bin`` records to recover
``ChargeState`` and ``DDScanID`` when the wheel leaves them unset. It does not
vendor or call any vendor DLL, and no Rust source is copied here.

API evidence
------------
- Wheel (Apache-2.0, Linux/macOS wheels published):
  https://pypi.org/project/openaraw/
- Python API guide:
  https://sigilweaver.app/openaraw/docs/guide/python-api/
- Scan data / polarity / scan-mode semantics:
  https://sigilweaver.app/openaraw/docs/guide/scan-data/
- Source repository: https://github.com/Sigilweaver/OpenARaw

The wheel decodes the modern Agilent MassHunter ``.d/AcqData`` layout
(``MSScan.bin`` index plus ``MSProfile.bin`` / ``MSPeak.bin`` payloads).
Retention time is already reported in **seconds** by the backend; the
``.d`` on-disk value is minutes and the backend converts it.
"""
from __future__ import annotations

import html
import logging
import math
import re
import struct
from pathlib import Path
from typing import Any, Iterator
import xml.etree.ElementTree as ET

import numpy as np

from ..base import RawReader
from ..exceptions import (
    AgilentRawError,
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from ..models import Chromatogram, RunMetadata, Spectrum

_log = logging.getLogger(__name__)

#: Install hint shown when the optional backend wheel is missing.
INSTALL_HINT = "pip install agilent-raw[masshunter]"

#: Backend module name in the ``openaraw`` wheel.
BACKEND_MODULE = "openaraw"

_FORMAT_NAME = "agilent-masshunter-acqdata"

#: Map the backend polarity labels onto the contract vocabulary.
_POLARITY_MAP = {"positive": "positive", "negative": "negative"}


def _casefold_unique(directory: Path, expected: str, *, is_dir: bool) -> Path | None:
    """Return the single child of *directory* whose name casefolds to *expected*.

    Matching is exact after :meth:`str.casefold` — no suffix/prefix fuzzy
    match against unrelated files. Zero matches return ``None`` so the caller
    keeps its existing missing-directory boundary; more than one case-variant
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


def _load_backend() -> Any:
    """Import the ``openaraw`` wheel, raising :class:`DependencyError` if absent.

    The optional dependency is imported lazily so that readers which do not
    target MassHunter bundles never require the wheel to be installed.
    """
    try:
        import openaraw  # type: ignore[import-not-found]
    except ImportError as exc:
        raise DependencyError(
            "The MassHunter AcqData reader requires the optional 'openaraw' "
            f"backend wheel. Install it with: {INSTALL_HINT}"
        ) from exc
    return openaraw


def _normalize_polarity(value: Any) -> str:
    """Map backend polarity onto ``positive`` / ``negative`` / ``unknown``."""
    if value is None:
        return "unknown"
    return _POLARITY_MAP.get(str(value).strip().lower(), "unknown")


def _normalize_centroid(value: Any) -> bool:
    """Map backend ``scan_mode`` onto the contract's profile/centroid flag.

    ``"profile"`` -> ``False``, ``"centroid"`` -> ``True``. A ``None`` scan
    mode means the scan record names no payload block; the contract default
    (``centroid=True``) is kept and the raw mode is preserved in metadata.
    """
    if value is None:
        return True
    mode = str(value).strip().lower()
    if mode == "profile":
        return False
    # "centroid", "Centroid", or anything unrecognised falls back to the
    # contract default rather than guessing a profile/centroid split.
    return True


def _as_float64(values: Any, field: str, scan_ref: Any) -> np.ndarray:
    """Coerce a backend peak/channel array to a one-dimensional float64 array."""
    if values is None:
        return np.zeros(0, dtype=np.float64)
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 1:
        raise FormatError(
            f"{field} for {scan_ref} must be one-dimensional, got shape "
            f"{array.shape}"
        )
    return array


def _first_not_none(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def _chrom_kind(chrom_type: Any, record: dict[str, Any]) -> str:
    """Classify a backend chromatogram record into the contract vocabulary."""
    type_name = ""
    if isinstance(chrom_type, dict):
        type_name = str(chrom_type.get("name") or "").lower()
    if "total ion current" in type_name:
        return "TIC"
    if "base peak" in type_name:
        return "BPC"
    if record.get("precursor_mz") is not None or record.get("product_mz") is not None:
        return "XIC"
    return "other"


def _precursor_fields(precursor: Any) -> tuple[float | None, int | None, dict[str, Any]]:
    """Extract precursor m/z and charge from the backend precursor dict."""
    if not isinstance(precursor, dict):
        return None, None, {}
    precursor_mz = _first_not_none(
        precursor.get("selected_mz"), precursor.get("target_mz")
    )
    charge_raw = precursor.get("charge")
    precursor_charge: int | None = None
    if charge_raw is not None:
        try:
            precursor_charge = int(charge_raw)
        except (TypeError, ValueError):
            precursor_charge = None
    metadata: dict[str, Any] = {}
    for key in (
        "target_mz",
        "selected_mz",
        "isolation_width",
        "charge",
        "intensity",
        "precursor_native_id",
        "activation",
        "collision_energy_unit",
        "analyzer",
        "ccs",
    ):
        if key in precursor:
            metadata[key] = precursor[key]
    energies = precursor.get("collision_energies")
    if energies is not None:
        metadata["collision_energies"] = energies
    return precursor_mz, precursor_charge, metadata


def _precursor_semantics(precursor: Any) -> dict[str, Any]:
    """Promote explicit precursor semantics without inventing missing offsets."""
    if not isinstance(precursor, dict):
        precursor = {}
    energies = precursor.get("collision_energies")
    collision_energy = precursor.get("collision_energy")
    collision_energy_unit = precursor.get("collision_energy_unit")
    if isinstance(energies, list) and energies:
        first = energies[0]
        if isinstance(first, dict):
            if collision_energy is None:
                collision_energy = first.get("value")
            if collision_energy_unit is None:
                collision_energy_unit = first.get("unit", first.get("unit_name"))
        elif collision_energy is None:
            collision_energy = first
    activation = _first_not_none(
        precursor.get("activation_method"), precursor.get("activation")
    )
    if not isinstance(activation, str) or not activation.strip():
        activation = None
    return {
        "isolation_target_mz": _first_not_none(
            precursor.get("isolation_target_mz"), precursor.get("target_mz")
        ),
        "isolation_lower_offset": precursor.get("isolation_lower_offset"),
        "isolation_upper_offset": precursor.get("isolation_upper_offset"),
        "isolation_width": precursor.get("isolation_width"),
        "collision_energy": collision_energy,
        "collision_energy_unit": collision_energy_unit,
        "activation_method": activation,
    }


# A narrow, evidence-gated supplement for a Q-TOF MSScan variant whose binary
# records omit the optional NumOfActualsPerScan field present in their XSD.
# OpenARaw decodes peaks correctly but currently leaves charge and DDScanID
# unset.  No offset is applied unless the complete schema signature and the
# 220-byte geometry match, and every record is cross-checked below.
_QTOF_SCAN_FIELDS = (
    ("ScanID", "xs:int"), ("ScanMethodID", "xs:int"),
    ("TimeSegmentID", "xs:int"), ("ScanTime", "xs:double"),
    ("MSLevel", "xs:int"), ("ScanType", "xs:int"), ("TIC", "xs:double"),
    ("BasePeakMZ", "xs:double"), ("BasePeakValue", "xs:double"),
    ("CalibrationID", "xs:int"), ("CycleNumber", "xs:int"),
    ("IonMode", "xs:int"), ("IonPolarity", "xs:int"),
    ("Fragmentor", "xs:double"), ("CollisionEnergy", "xs:double"),
    ("MzOfInterest", "xs:double"), ("AbundanceLimit", "xs:double"),
    ("SamplingPeriod", "xs:double"), ("Threshold", "xs:double"),
    ("ChargeState", "xs:int"), ("ChromScaleFactor", "xs:double"),
    ("MassCalOffset", "xs:long"), ("ActualsOffset", "xs:long"),
    ("NumOfActualsPerScan", "xs:int"),
    ("DataDependentScanParamType", "DataDependentScanParamType"),
    ("SpectrumParamValues", "SpectrumParamsType"),
)
_QTOF_DD_FIELDS = (("DDScanID", "xs:int"), ("DDScanParamMz", "xs:double"))
_QTOF_SPECTRUM_FIELDS = (
    ("SpectrumFormatID", "xs:int"), ("SpectrumOffset", "xs:long"),
    ("ByteCount", "xs:int"), ("PointCount", "xs:int"),
    ("UncompressedByteCount", "xs:int"), ("MinX", "xs:double"),
    ("MaxX", "xs:double"), ("MinY", "xs:double"), ("MaxY", "xs:double"),
    ("MeasuredNoise", "xs:double"),
)
_QTOF_FIELD_SIZES = {
    "xs:int": 4, "xs:long": 8, "xs:double": 8,
    "DataDependentScanParamType": 12, "SpectrumParamsType": 64,
}


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xsd_field_signature(root: ET.Element, type_name: str) -> tuple[tuple[str, str], ...] | None:
    for element in root.iter():
        if _xml_local(element.tag) != "complexType" or element.get("name") != type_name:
            continue
        for child in element:
            if _xml_local(child.tag) != "sequence":
                continue
            fields = []
            for field in child:
                if _xml_local(field.tag) == "element":
                    fields.append((field.get("name", ""), field.get("type", "")))
            return tuple(fields)
    return None


def _read_msscan_qtof_semantics(
    acqdata: Path, *, expected_count: int
) -> list[dict[str, Any]] | None:
    """Recover charge/parent links only from a fully validated 220-byte layout.

    ``None`` means that the acquisition is outside this narrow supplement.
    Once the exact schema and geometry are recognized, contradictory binary
    values raise :class:`FormatError` instead of being silently ignored.
    """
    xsd_path = acqdata / "MSScan.xsd"
    scan_path = acqdata / "MSScan.bin"
    peak_path = acqdata / "MSPeak.bin"
    if not xsd_path.is_file() or not scan_path.is_file() or not peak_path.is_file():
        return None
    try:
        root = ET.parse(xsd_path).getroot()
    except (OSError, ET.ParseError):
        return None
    if (
        _xsd_field_signature(root, "ScanRecordType") != _QTOF_SCAN_FIELDS
        or _xsd_field_signature(root, "DataDependentScanParamType") != _QTOF_DD_FIELDS
        or _xsd_field_signature(root, "SpectrumParamsType") != _QTOF_SPECTRUM_FIELDS
    ):
        return None
    schema_record_size = sum(_QTOF_FIELD_SIZES[kind] for _, kind in _QTOF_SCAN_FIELDS)
    if schema_record_size != 224:
        return None

    data = scan_path.read_bytes()
    if len(data) < 0x60 or struct.unpack_from("<H", data, 0)[0] != 0x0101:
        return None
    record_start = struct.unpack_from("<I", data, 0x58)[0]
    if record_start < 0x58 or record_start > len(data):
        raise FormatError(f"{scan_path}: invalid record start {record_start}")
    body_size = len(data) - record_start
    if expected_count <= 0 or body_size % expected_count:
        return None
    stride = body_size // expected_count
    # The XSD describes 224 bytes; omission of NumOfActualsPerScan yields 220.
    if stride != schema_record_size - 4:
        return None
    peak_size = peak_path.stat().st_size
    with peak_path.open("rb") as peak_handle:
        peak_magic_bytes = peak_handle.read(4)
    if (
        peak_size < 4
        or len(peak_magic_bytes) < 4
        or struct.unpack_from("<H", peak_magic_bytes, 0)[0] != 0x0103
    ):
        return None

    rows: list[dict[str, Any]] = []
    by_scan_id: dict[int, int] = {}
    previous_time = -math.inf
    for index in range(expected_count):
        offset = record_start + index * stride
        record = data[offset : offset + stride]
        scan_id = struct.unpack_from("<i", record, 0)[0]
        retention_time = struct.unpack_from("<d", record, 12)[0]
        ms_level = struct.unpack_from("<i", record, 20)[0]
        charge = struct.unpack_from("<i", record, 116)[0]
        parent = struct.unpack_from("<i", record, 144)[0]
        spectrum_format = struct.unpack_from("<i", record, 156)[0]
        peak_offset = struct.unpack_from("<q", record, 160)[0]
        byte_count = struct.unpack_from("<i", record, 168)[0]
        point_count = struct.unpack_from("<i", record, 172)[0]

        if scan_id <= 0 or scan_id in by_scan_id:
            raise FormatError(f"{scan_path} scan {index}: invalid or duplicate ScanID {scan_id}")
        if not math.isfinite(retention_time) or retention_time < previous_time:
            raise FormatError(f"{scan_path} scan {index}: non-monotonic or invalid ScanTime")
        previous_time = retention_time
        if ms_level not in (1, 2):
            raise FormatError(f"{scan_path} scan {index}: unsupported MSLevel {ms_level}")
        if charge < 0:
            raise FormatError(f"{scan_path} scan {index}: negative ChargeState {charge}")
        if parent < 0:
            raise FormatError(f"{scan_path} scan {index}: negative DDScanID parent {parent}")
        if spectrum_format != 2:
            return None
        if peak_offset < 0 or byte_count < 0 or point_count < 0:
            raise FormatError(f"{scan_path} scan {index}: negative MSPeak.bin block geometry")
        if peak_offset + byte_count > peak_size:
            raise FormatError(f"{scan_path} scan {index}: MSPeak.bin block exceeds file size")
        if (byte_count == 0) != (point_count == 0):
            raise FormatError(f"{scan_path} scan {index}: inconsistent MSPeak.bin empty block")
        if point_count and (
            byte_count % point_count or byte_count // point_count not in (8, 12, 16)
        ):
            return None

        by_scan_id[scan_id] = index
        rows.append({
            "index": index,
            "scan_number": scan_id,
            "retention_time": retention_time,
            "ms_level": ms_level,
            "precursor_charge": charge if ms_level >= 2 and charge > 0 else None,
            "dd_scan_id": parent,
            "parent_scan_number": None,
            "parent_index": None,
            "peak_point_count": point_count,
            "stride": stride,
        })

    for row in rows:
        if row["ms_level"] < 2 or row["dd_scan_id"] == 0:
            continue
        parent_index = by_scan_id.get(row["dd_scan_id"])
        if parent_index is None or parent_index >= row["index"]:
            raise FormatError(
                f"{scan_path} scan {row['index']}: DDScanID parent does not reference an earlier scan"
            )
        if rows[parent_index]["ms_level"] != 1:
            raise FormatError(
                f"{scan_path} scan {row['index']}: DDScanID parent is not MS1"
            )
        row["parent_index"] = parent_index
        row["parent_scan_number"] = rows[parent_index]["scan_number"]
    return rows


_METHOD_SIZE_LIMIT = 4 * 1024 * 1024
_SECTION_RE = re.compile(r"<SectionInfo>(?P<body>.*?)</SectionInfo>", re.DOTALL)
_ID_RE = re.compile(r"<ID>(?P<value>.*?)</ID>", re.DOTALL)
_PARENT_ID_RE = re.compile(r"<ParentID>(?P<value>.*?)</ParentID>", re.DOTALL)
_VALUE_RE = re.compile(r"<Value>(?P<value>.*?)</Value>", re.DOTALL)
_RAMP_QUANTIZATION_TOLERANCE = 0.005000001


def _method_ramped_collision_energy(path: Path) -> tuple[float, float] | None:
    """Read one unambiguous Q-TOF ramp formula, never infer missing semantics."""
    try:
        if path.stat().st_size > _METHOD_SIZE_LIMIT:
            return None
        method = html.unescape(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    slopes: set[float] = set()
    offsets: set[float] = set()
    for section in _SECTION_RE.finditer(method):
        body = section.group("body")
        identifier = _ID_RE.search(body)
        parent = _PARENT_ID_RE.search(body)
        value = _VALUE_RE.search(body)
        if identifier is None or parent is None or value is None:
            continue
        if not parent.group("value").strip().endswith(
            "AcqAutoMS2_CollisionEnergyRampTable"
        ):
            continue
        name = identifier.group("value").strip()
        try:
            number = float(value.group("value").strip())
        except ValueError:
            continue
        if not math.isfinite(number):
            continue
        if name == "CollisionEnergySlope":
            slopes.add(number)
        elif name == "CollisionEnergyOffset":
            offsets.add(number)
    if len(slopes) != 1 or len(offsets) != 1:
        return None
    return next(iter(slopes)), next(iter(offsets))


def _ramped_energy_unit(
    ramp: tuple[float, float] | None,
    target_mz: Any,
    collision_energy: Any,
) -> str | None:
    """Label volts only when this spectrum matches the acquisition ramp."""
    if ramp is None or target_mz is None or collision_energy is None:
        return None
    try:
        target = float(target_mz)
        energy = float(collision_energy)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(target) or not math.isfinite(energy):
        return None
    slope, offset = ramp
    expected = slope * target / 100.0 + offset
    if not math.isfinite(expected):
        return None
    # Raw records expose two-decimal energies; accept only half-unit rounding.
    if abs(energy - expected) > _RAMP_QUANTIZATION_TOLERANCE:
        return None
    return "V"


class MassHunterOpenArawReader(RawReader):
    """Context-manager reader for a modern MassHunter ``.d/AcqData`` bundle.

    Parameters
    ----------
    path:
        Path to the ``.d`` directory.
    backend:
        Injectable backend namespace (used by tests); normally resolved from
        the ``openaraw`` wheel.
    _reader:
        Pre-built backend reader instance (test-only injection).
    """

    format_name = _FORMAT_NAME

    def __init__(
        self,
        path: str | Path,
        *,
        backend: Any = None,
        _reader: Any = None,
    ) -> None:
        self._path = Path(path)
        self._closed = False
        if not self._path.is_dir():
            raise UnsupportedFormatError(
                f"Not a directory: {self._path} (MassHunter acquisitions are "
                "a .d folder)"
            )
        acqdata = _casefold_unique(self._path, "AcqData", is_dir=True)
        if acqdata is None:
            raise UnsupportedFormatError(
                f"{self._path} does not contain an AcqData subdirectory; this "
                "reader targets the modern MassHunter AcqData layout"
            )

        if backend is None:
            backend = _load_backend()
        self._backend = backend

        try:
            self._reader = _reader or backend.RawReader(str(self._path))
        except DependencyError:
            raise
        except RuntimeError as exc:
            raise FormatError(
                f"Cannot open MassHunter bundle {self._path}: {exc}"
            ) from exc
        except Exception as exc:  # noqa: BLE001 - backend failure boundary
            raise AgilentRawError(
                f"Backend failed to open {self._path}: {exc}"
            ) from exc

        self._ramped_collision_energy = _method_ramped_collision_energy(
            acqdata / "AcqMethod.xml"
        )
        self._metadata = self._build_metadata()
        scan_count = int(self._reader.scan_count)
        if scan_count == 0:
            raise FormatError(
                f"No spectra decoded from {self._path}; refusing to return an "
                "empty acquisition"
            )
        self._msscan_semantics = _read_msscan_qtof_semantics(
            acqdata, expected_count=scan_count
        )

    # ------------------------------------------------------------------ meta

    def _build_metadata(self) -> RunMetadata:
        run_info: dict[str, Any] = {}
        try:
            raw_info = self._reader.run_info()
            if isinstance(raw_info, dict):
                run_info = dict(raw_info)
        except RuntimeError as exc:
            _log.warning("run_info() failed for %s: %s", self._path, exc)

        device: dict[str, Any] | None = None
        try:
            raw_device = self._reader.device_info()
            if isinstance(raw_device, dict):
                device = dict(raw_device)
        except RuntimeError as exc:
            _log.warning("device_info() failed for %s: %s", self._path, exc)

        instrument: str | None = None
        if device:
            instrument = device.get("model") or device.get("name")
        if not instrument:
            instrument_record = run_info.get("instrument")
            if isinstance(instrument_record, dict):
                instrument = instrument_record.get("name") or None

        acquisition_time = run_info.get("start_timestamp")
        if acquisition_time is not None:
            acquisition_time = str(acquisition_time)

        extra: dict[str, Any] = {
            "software_name": run_info.get("software_name"),
            "software_version": run_info.get("software_version"),
            "acquisition_software_name": run_info.get("acquisition_software_name"),
            "acquisition_software_version": run_info.get(
                "acquisition_software_version"
            ),
            "instrument_serial_number": run_info.get("instrument_serial_number"),
            "analyzers": run_info.get("analyzers"),
            "mobility_array_kind": run_info.get("mobility_array_kind"),
            "source_file_format": run_info.get("source_file_format"),
            "native_id_format": run_info.get("native_id_format"),
            "device": device,
        }
        run_extra = run_info.get("extra")
        if isinstance(run_extra, dict):
            extra["backend_extra"] = dict(run_extra)

        return RunMetadata(
            source=self._path,
            format_name=self.format_name,
            instrument=instrument,
            acquisition_time=acquisition_time,
            scan_count=int(self._reader.scan_count),
            extra=extra,
        )

    @property
    def metadata(self) -> RunMetadata:
        return self._metadata

    # ------------------------------------------------------------- spectra

    def _map_spectrum(self, record: Any, index: int) -> Spectrum:
        scan_ref = f"scan {index}"
        mz = _as_float64(getattr(record, "mz", None), "mz", scan_ref)
        intensity = _as_float64(
            getattr(record, "intensity", None), "intensity", scan_ref
        )
        if mz.shape[0] != intensity.shape[0]:
            raise FormatError(
                f"{scan_ref}: m/z array length {mz.shape[0]} does not match "
                f"intensity array length {intensity.shape[0]}"
            )

        precursor_mz, precursor_charge, precursor_meta = _precursor_fields(
            getattr(record, "precursor", None)
        )
        precursor_semantics = _precursor_semantics(getattr(record, "precursor", None))
        unit_evidence: str | None = None
        if not precursor_semantics.get("collision_energy_unit"):
            unit = _ramped_energy_unit(
                getattr(self, "_ramped_collision_energy", None),
                precursor_semantics.get("isolation_target_mz"),
                precursor_semantics.get("collision_energy"),
            )
            if unit is not None:
                precursor_semantics["collision_energy_unit"] = unit
                unit_evidence = (
                    "AcqMethod.xml ramp formula; per-spectrum target/energy match"
                )

        ms_level_raw = getattr(record, "ms_level", 1)
        try:
            ms_level = int(ms_level_raw) if ms_level_raw is not None else 1
        except (TypeError, ValueError):
            ms_level = 1

        native_id = getattr(record, "native_id", None)
        scan_number = getattr(record, "scan_number", None)
        scan_id = str(native_id) if native_id is not None else str(index)

        parent_scan_id: str | None = None
        semantic = None
        if getattr(self, "_msscan_semantics", None) is not None:
            semantic = self._msscan_semantics[index]
            try:
                backend_scan_number = int(scan_number)
            except (TypeError, ValueError) as exc:
                raise FormatError(f"{scan_ref}: missing numeric scan_number") from exc
            if backend_scan_number != semantic["scan_number"]:
                raise FormatError(
                    f"{scan_ref}: OpenARaw scan_number {backend_scan_number} does not "
                    f"match MSScan.bin ScanID {semantic['scan_number']}"
                )
            if ms_level != semantic["ms_level"]:
                raise FormatError(
                    f"{scan_ref}: OpenARaw MS level {ms_level} does not match "
                    f"MSScan.bin MSLevel {semantic['ms_level']}"
                )
            raw_charge = semantic["precursor_charge"]
            if raw_charge is not None:
                if precursor_charge is not None and precursor_charge != raw_charge:
                    raise FormatError(
                        f"{scan_ref}: OpenARaw charge {precursor_charge} conflicts "
                        f"with MSScan.bin ChargeState {raw_charge}"
                    )
                precursor_charge = raw_charge
            parent_number = semantic["parent_scan_number"]
            if parent_number is not None and native_id == f"scanId={backend_scan_number}":
                parent_scan_id = f"scanId={parent_number}"

        record_extra = getattr(record, "extra", None)
        metadata: dict[str, Any] = {
            "scan_number": scan_number,
            "native_id": native_id,
            "analyzer": getattr(record, "analyzer", None),
            "scan_mode": getattr(record, "scan_mode", None),
            "filter": getattr(record, "filter", None),
            "tic": getattr(record, "total_ion_current", None),
            "reported_tic": getattr(record, "reported_total_ion_current", None),
            "base_peak_mz": getattr(record, "base_peak_mz", None),
            "base_peak_intensity": getattr(
                record, "base_peak_intensity", None
            ),
            "reported_base_peak_mz": getattr(
                record, "reported_base_peak_mz", None
            ),
            "reported_base_peak_intensity": getattr(
                record, "reported_base_peak_intensity", None
            ),
            "low_mz": getattr(record, "low_mz", None),
            "high_mz": getattr(record, "high_mz", None),
            "ion_injection_time_ms": getattr(
                record, "ion_injection_time_ms", None
            ),
            "precursor": precursor_meta,
        }
        if semantic is not None:
            metadata["msscan_semantics_evidence"] = (
                "220-byte MSScan.bin; exact XSD signature, record geometry, "
                "MSPeak.bin bounds and OpenARaw scan_number/MS level validated"
            )
            if semantic["precursor_charge"] is not None:
                metadata["charge_state_evidence"] = "MSScan.bin ChargeState"
                precursor_meta["charge"] = precursor_charge
            if semantic["parent_scan_number"] is not None:
                metadata["parent_scan_number"] = semantic["parent_scan_number"]
                metadata["parent_index"] = semantic["parent_index"]
                metadata["parent_link_evidence"] = (
                    "MSScan.bin DDScanID resolved to an earlier MS1 ScanID"
                )
                if parent_scan_id is not None:
                    precursor_meta["precursor_native_id"] = parent_scan_id
        if unit_evidence is not None:
            metadata["collision_energy_unit_evidence"] = unit_evidence
        if isinstance(record_extra, dict):
            metadata["backend_extra"] = dict(record_extra)
        if precursor_meta:
            metadata["precursor"].update(precursor_meta)

        return Spectrum(
            scan_id=scan_id,
            index=index,
            retention_time=getattr(record, "retention_time_sec", None),
            mz_array=mz,
            intensity_array=intensity,
            ms_level=ms_level,
            polarity=_normalize_polarity(getattr(record, "polarity", None)),
            centroid=_normalize_centroid(getattr(record, "scan_mode", None)),
            precursor_mz=precursor_mz,
            precursor_charge=precursor_charge,
            parent_scan_id=parent_scan_id,
            isolation_target_mz=precursor_semantics["isolation_target_mz"],
            isolation_lower_offset=precursor_semantics["isolation_lower_offset"],
            isolation_upper_offset=precursor_semantics["isolation_upper_offset"],
            isolation_width=precursor_semantics["isolation_width"],
            collision_energy=precursor_semantics["collision_energy"],
            collision_energy_unit=precursor_semantics["collision_energy_unit"],
            activation_method=precursor_semantics["activation_method"],
            metadata=metadata,
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        self._ensure_open()
        count = int(self._reader.scan_count)
        for index in range(count):
            try:
                record = self._reader.read_spectrum(index)
            except RuntimeError as exc:
                raise FormatError(
                    f"Scan {index} could not be decoded by the backend: {exc}"
                ) from exc
            yield self._map_spectrum(record, index)

    def __iter__(self) -> Iterator[Spectrum]:
        return self.iter_spectra()

    # -------------------------------------------------------- chromatograms

    def _map_chromatogram(self, record: dict[str, Any]) -> Chromatogram:
        times = _as_float64(record.get("time_sec"), "time_sec", record.get("id"))
        intensities = _as_float64(
            record.get("intensity"), "intensity", record.get("id")
        )
        if times.shape[0] != intensities.shape[0]:
            raise FormatError(
                f"Chromatogram {record.get('id')!r}: time array length "
                f"{times.shape[0]} does not match intensity array length "
                f"{intensities.shape[0]}"
            )
        chrom_id = str(
            record.get("id") or f"chrom-{record.get('index', '?')}"
        )
        metadata: dict[str, Any] = {
            "index": record.get("index"),
            "precursor_mz": record.get("precursor_mz"),
            "product_mz": record.get("product_mz"),
            "chromatogram_type": record.get("chromatogram_type"),
        }
        return Chromatogram(
            id=chrom_id,
            times=times,
            intensities=intensities,
            kind=_chrom_kind(record.get("chromatogram_type"), record),
            wavelength=None,
            metadata=metadata,
        )

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        self._ensure_open()
        try:
            records = self._reader.read_chromatograms()
        except RuntimeError as exc:
            raise FormatError(f"Backend chromatogram read failed: {exc}") from exc
        if records is None:
            return
        for record in records:
            yield self._map_chromatogram(record)

    # ------------------------------------------------------------ lifecycle

    def _ensure_open(self) -> None:
        if self._closed:
            raise AgilentRawError(f"Reader for {self._path} is closed")

    def close(self) -> None:
        self._closed = True

    def __enter__(self) -> "MassHunterOpenArawReader":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class MassHunterReader(RawReader):
    """MassHunter reader with a fast optional backend and a compatible fallback.

    ``backend='auto'`` tries OpenARaw first and falls back to rainbow when the
    former cannot decode a particular acquisition. This per-file fallback is
    essential: OpenARaw 2.0.0 does not cover every publicly available profile
    stride/LZF variant. ``backend='openaraw'`` and ``backend='rainbow'`` force
    one implementation for reproducible comparisons.

    Parameters
    ----------
    path:
        Path to the ``.d`` directory.
    backend:
        ``"auto"`` (OpenARaw first, rainbow fallback), ``"openaraw"`` or
        ``"rainbow"`` to force one implementation. A non-string value is an
        OpenARaw backend injection used by tests.
    centroid:
        Channel preference forwarded to the rainbow fallback delegate
        (rainbow ``centroid=True``). Default ``True`` keeps the centroid
        (``MSPeak.bin``) channel first. The OpenARaw backend does not consume
        this option; its per-scan profile/centroid flag is derived from the
        backend ``scan_mode`` record, not from this preference. An explicit
        ``centroid=False`` is a profile-only request and must not be served
        the centroid channel as a substitute.
    hrms:
        Profile/HRMS parsing hint forwarded to the rainbow delegate
        (rainbow ``hrms=True``); the OpenARaw backend ignores it.
    **options:
        Additional reader options forwarded to whichever delegate opens the
        bundle.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        backend: Any = "auto",
        # Default matches the rainbow delegate and the documented default
        # channel preference: centroid first. The OpenARaw backend ignores
        # this option; it only governs the rainbow fallback delegate. An
        # explicit ``centroid=False`` is an explicit profile request and must
        # not be substituted by the centroid channel.
        centroid: bool = True,
        hrms: bool = True,
        **options: Any,
    ) -> None:
        # Test code may inject an OpenARaw module-like object directly.
        if backend is not None and not isinstance(backend, str):
            self._selected_backend = "openaraw"
            self._delegate: RawReader = MassHunterOpenArawReader(
                path, backend=backend, **options
            )
            self.backend_name = "openaraw"
            return

        selected = (backend or "auto").lower()
        self._selected_backend = selected
        self._reader_options = dict(options)
        self._centroid = centroid
        self._hrms = hrms
        if selected not in {"auto", "openaraw", "rainbow"}:
            raise ValueError("backend must be 'auto', 'openaraw', or 'rainbow'")
        errors: list[str] = []
        self._delegate = None
        if selected in {"auto", "openaraw"}:
            try:
                self._delegate = MassHunterOpenArawReader(path, **options)
                self.backend_name = "openaraw"
            except (AgilentRawError, RuntimeError) as exc:
                errors.append(f"openaraw: {exc}")
                if selected == "openaraw":
                    raise
        if self._delegate is None:
            try:
                from .masshunter_rainbow import MassHunterRainbowReader

                self._delegate = MassHunterRainbowReader(
                    path, centroid=centroid, hrms=hrms, **options
                )
                self.backend_name = "rainbow"
            except Exception as exc:
                errors.append(f"rainbow: {exc}")
                if selected == "auto":
                    raise AgilentRawError(
                        f"All MassHunter backends failed for {path}: " + "; ".join(errors)
                    ) from exc
                raise
        self._fallback_errors = errors

    @property
    def metadata(self) -> RunMetadata:
        return self._delegate.metadata

    def iter_spectra(self) -> Iterator[Spectrum]:
        if self._selected_backend != "auto" or self.backend_name != "openaraw":
            yield from self._delegate.iter_spectra()
            return
        produced = 0
        try:
            for spectrum in self._delegate.iter_spectra():
                produced += 1
                yield spectrum
            return
        except (AgilentRawError, RuntimeError) as exc:
            if produced:
                raise FormatError(
                    "OpenARaw failed after yielding spectra; refusing to restart "
                    "with rainbow because that would duplicate scans"
                ) from exc
            self._fallback_errors.append(f"openaraw iteration: {exc}")
        from .masshunter_rainbow import MassHunterRainbowReader

        self._delegate.close()
        self._delegate = MassHunterRainbowReader(
            self._delegate._path,
            centroid=self._centroid,
            hrms=self._hrms,
            **self._reader_options,
        )
        self.backend_name = "rainbow"
        yield from self._delegate.iter_spectra()

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        return self._delegate.iter_chromatograms()

    def close(self) -> None:
        if self._delegate is not None:
            self._delegate.close()


def detect(path: str | Path) -> bool:
    """Return ``True`` when ``path`` looks like a modern MassHunter bundle.

    This check only inspects the directory layout; it never imports the
    backend wheel and does not validate the binary payloads.
    """
    candidate = Path(path)
    if not candidate.is_dir():
        return False
    return any(
        child.name.casefold() == "acqdata" and child.is_dir()
        for child in candidate.iterdir()
    )
