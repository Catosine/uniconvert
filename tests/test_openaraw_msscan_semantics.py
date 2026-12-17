"""Schema-gated Q-TOF MSScan charge and parent-link recovery."""
from __future__ import annotations

import math
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.exceptions import FormatError  # noqa: E402
from agilent_raw.readers.masshunter_openaraw import (  # noqa: E402
    _read_msscan_qtof_semantics,
)


_SCAN_FIELDS = [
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
]
_SPECTRUM_FIELDS = [
    ("SpectrumFormatID", "xs:int"), ("SpectrumOffset", "xs:long"),
    ("ByteCount", "xs:int"), ("PointCount", "xs:int"),
    ("UncompressedByteCount", "xs:int"), ("MinX", "xs:double"),
    ("MaxX", "xs:double"), ("MinY", "xs:double"), ("MaxY", "xs:double"),
    ("MeasuredNoise", "xs:double"),
]


def _sequence(fields: list[tuple[str, str]]) -> str:
    return "".join(
        f'<xs:element name="{name}" type="{kind}" />' for name, kind in fields
    )


def _xsd(*, drop_charge: bool = False) -> str:
    fields = [row for row in _SCAN_FIELDS if not drop_charge or row[0] != "ChargeState"]
    return f'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:complexType name="ScanRecordType"><xs:sequence>{_sequence(fields)}</xs:sequence></xs:complexType>
  <xs:complexType name="DataDependentScanParamType"><xs:sequence>
    <xs:element name="DDScanID" type="xs:int" />
    <xs:element name="DDScanParamMz" type="xs:double" />
  </xs:sequence></xs:complexType>
  <xs:complexType name="SpectrumParamsType"><xs:sequence>{_sequence(_SPECTRUM_FIELDS)}</xs:sequence></xs:complexType>
</xs:schema>'''


def _record(
    scan_id: int, level: int, rt: float, *, charge: int = 0, parent: int = 0,
    offset: int = 0, byte_count: int = 0, point_count: int = 0,
) -> bytes:
    record = bytearray(220)
    struct.pack_into("<i", record, 0, scan_id)
    struct.pack_into("<d", record, 12, rt)
    struct.pack_into("<i", record, 20, level)
    struct.pack_into("<i", record, 24, 1)
    struct.pack_into("<i", record, 116, charge)
    struct.pack_into("<i", record, 144, parent)
    struct.pack_into("<i", record, 156, 2)
    struct.pack_into("<q", record, 160, offset)
    struct.pack_into("<i", record, 168, byte_count)
    struct.pack_into("<i", record, 172, point_count)
    return bytes(record)


def _bundle(
    tmp_path: Path, records: list[bytes], *, xsd: str | None = None,
    peak_bytes: int = 64,
) -> Path:
    acq = tmp_path / "sample.d" / "AcqData"
    acq.mkdir(parents=True)
    (acq / "MSScan.xsd").write_text(xsd or _xsd(), encoding="utf-8")
    header = bytearray(228)
    struct.pack_into("<H", header, 0, 0x0101)
    struct.pack_into("<I", header, 0x58, len(header))
    (acq / "MSScan.bin").write_bytes(bytes(header) + b"".join(records))
    peak = bytearray(max(4, peak_bytes))
    struct.pack_into("<H", peak, 0, 0x0103)
    (acq / "MSPeak.bin").write_bytes(peak)
    return acq


def test_reads_charge_and_scan_id_parent_link_from_validated_220_records(tmp_path: Path) -> None:
    acq = _bundle(tmp_path, [
        _record(100, 1, 1.0),
        _record(200, 2, 2.0, charge=3, parent=100, offset=4, byte_count=24, point_count=2),
    ])
    rows = _read_msscan_qtof_semantics(acq, expected_count=2)
    assert rows is not None
    assert rows[0]["scan_number"] == 100
    assert rows[0]["precursor_charge"] is None
    assert rows[1]["precursor_charge"] == 3
    assert rows[1]["parent_scan_number"] == 100
    assert rows[1]["parent_index"] == 0
    assert rows[1]["stride"] == 220


def test_zero_ms2_charge_remains_unknown(tmp_path: Path) -> None:
    acq = _bundle(tmp_path, [
        _record(100, 1, 1.0), _record(200, 2, 2.0, parent=100),
    ])
    rows = _read_msscan_qtof_semantics(acq, expected_count=2)
    assert rows is not None and rows[1]["precursor_charge"] is None


def test_missing_files_or_unsupported_geometry_do_not_guess(tmp_path: Path) -> None:
    assert _read_msscan_qtof_semantics(tmp_path, expected_count=2) is None
    acq = _bundle(tmp_path, [_record(100, 1, 1.0), _record(200, 2, 2.0)])
    assert _read_msscan_qtof_semantics(acq, expected_count=1) is None
    (acq / "MSScan.xsd").write_text(_xsd(drop_charge=True), encoding="utf-8")
    assert _read_msscan_qtof_semantics(acq, expected_count=2) is None


def test_noncontiguous_parent_link_is_resolved_by_scan_id(tmp_path: Path) -> None:
    acq = _bundle(tmp_path, [
        _record(100, 1, 1.0), _record(200, 2, 2.0, charge=2, parent=100),
        _record(300, 1, 3.0), _record(400, 2, 4.0, charge=4, parent=300),
    ])
    rows = _read_msscan_qtof_semantics(acq, expected_count=4)
    assert rows is not None
    assert rows[3]["parent_index"] == 2
    assert rows[3]["parent_scan_number"] == 300


@pytest.mark.parametrize(
    "records,match",
    [
        ([_record(100, 1, 1.0), _record(200, 2, 2.0, parent=999)], "parent"),
        ([_record(100, 0, 1.0), _record(200, 2, 2.0, parent=100)], "MSLevel"),
        ([_record(100, 1, 1.0), _record(200, 2, 2.0, charge=-1, parent=100)], "ChargeState"),
        ([_record(100, 1, 1.0), _record(200, 2, 2.0, parent=100, offset=60, byte_count=24, point_count=2)], "MSPeak.bin"),
        ([_record(100, 1, 2.0), _record(200, 2, 1.0, parent=100)], "ScanTime"),
    ],
)
def test_recognized_layout_rejects_inconsistent_records(
    tmp_path: Path, records: list[bytes], match: str
) -> None:
    acq = _bundle(tmp_path, records)
    with pytest.raises(FormatError, match=match):
        _read_msscan_qtof_semantics(acq, expected_count=len(records))


def test_retention_time_must_be_finite(tmp_path: Path) -> None:
    acq = _bundle(tmp_path, [
        _record(100, 1, 1.0), _record(200, 2, math.inf, parent=100),
    ])
    with pytest.raises(FormatError, match="ScanTime"):
        _read_msscan_qtof_semantics(acq, expected_count=2)
