"""Semantic regression tests for the ChemStation audit leftovers.

Covers the fixes recorded in ``docs/CHEMSTATION_AUDIT.md``:

* **G3** — spectrum metadata exposes one recording source under both keys:
  ``source_file`` (contract) and ``native_file`` (manifest/rainbow selector
  alias); the two agree for every spectrum.
* **G4** — ``iter_chromatograms`` follows the current filter view: a channel
  removed by ``monitoring`` / ``scan_types`` emits no TIC, and each emitted
  TIC carries only the kept scans of that channel.
* **G5** — an explicit single-file open and a ``main_only`` directory open
  still fill the source label; the label is not reserved for multi-channel
  bundles.
* **G9** — the sequential (partial) walk enforces segment-header sanity:
  scan-type code, RT range, and length-vs-pair-count self-consistency. A
  corrupt alignment stops the walk at the last good scan; it never invents
  scans out of garbage.
* **G2** — RT is non-decreasing *within* a channel; the concatenated
  cross-channel stream is allowed to be non-monotonic and is neither
  reordered nor trimmed.

Synthetic fixtures below encode the binary layout independently of the
reader's helpers. Real-fixture regression lives in
``test_chemstation_scientific.py`` / ``test_chemstation_ms.py``.
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.readers.chemstation_ms import ChemStationMSReader  # noqa: E402

MAGIC = 0x01320000
_LC_TYPE = "MSD Spectral File"
_GC_TYPE = "GC / MS Data File"


# --------------------------------------------------------------------------- #
# Independent synthetic builder
# --------------------------------------------------------------------------- #


def _seg(
    time_ms: int,
    pairs: list[tuple[int, int]],
    scan_type: int,
    tic: int,
    *,
    length_shorts: Optional[int] = None,
) -> bytes:
    count = len(pairs)
    declared = (18 + count * 4 + 10) // 2
    ls = length_shorts if length_shorts is not None else declared
    out = struct.pack(">H", ls)
    out += struct.pack(">I", time_ms)
    out += bytes([0, 0, 0, scan_type, 0, 0])
    out += struct.pack(">H", count)
    out += bytes(4)
    for mz_raw, encoded in pairs:
        out += struct.pack(">HH", mz_raw, encoded)
    out += bytes(6)
    out += struct.pack(">I", tic)
    return out


def _assemble(
    body: bytes,
    *,
    partial: bool = False,
    file_type: str = _LC_TYPE,
    footer_records: Optional[list[tuple[int, int, int]]] = None,
    declared_count: Optional[int] = None,
) -> bytes:
    header = bytearray(0x300)
    data_start = 0x2F2 if partial else 754
    footer = b""
    if partial:
        struct.pack_into(">I", header, 0, 0)
        struct.pack_into(">H", header, 0x10A, 0)
    else:
        struct.pack_into(">I", header, 0, MAGIC)
        header[4] = len(file_type)
        header[5 : 5 + len(file_type)] = file_type.encode("ascii")
        struct.pack_into(">H", header, 0x10A, (data_start + 2) // 2)
        if footer_records:
            body_end = data_start + len(body)
            footer = b"".join(
                struct.pack(">III", (off + 2) // 2, t, tic)
                for off, t, tic in footer_records
            )
            struct.pack_into(">I", header, 0x104, (body_end + 2) // 2)
        else:
            struct.pack_into(">I", header, 0x104, 0)

    count = declared_count if declared_count is not None else len(footer_records or [])
    if file_type == _LC_TYPE:
        struct.pack_into(">I", header, 0x116, count)
    else:
        struct.pack_into("<H", header, 0x142, count)
    return bytes(header[:data_start]) + body + footer


def _write_tmp(data: bytes, suffix: str = ".ms") -> Path:
    fd, name = tempfile.mkstemp(suffix=suffix)
    Path(name).write_bytes(data)
    return Path(name)


def _two_channel_bundle(tmp: Path) -> Path:
    scan = _seg(1420, [(20000, 1287)], 1, 1287)
    sim = _seg(1500, [(13100, 10243)], 3, 10243)
    bundle = Path(tmp)
    (bundle / "data.ms").write_bytes(
        _assemble(scan, footer_records=[(754, 1420, 1287)])
    )
    (bundle / "dataSim.ms").write_bytes(
        _assemble(sim, file_type=_GC_TYPE,
                  footer_records=[(754, 1500, 10243)])
    )
    return bundle


# --------------------------------------------------------------------------- #
# G3: source metadata keys agree (source_file == native_file)
# --------------------------------------------------------------------------- #


def test_metadata_source_keys_agree_in_multi_channel_bundle() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bundle = _two_channel_bundle(tmp)
        reader = ChemStationMSReader(bundle)
        try:
            spectra = list(reader.iter_spectra())
        finally:
            reader.close()

    assert len(spectra) == 2
    for spec, name in zip(spectra, ["data.ms", "dataSim.ms"]):
        assert spec.metadata["source_file"] == name
        # Manifest/rainbow selectors read the native_file alias; both keys
        # must name the same recording.
        assert spec.metadata["native_file"] == name
        assert spec.metadata["native_file"] == spec.metadata["source_file"]


# --------------------------------------------------------------------------- #
# G5: single-file / main_only opens still fill the source label
# --------------------------------------------------------------------------- #


def test_explicit_single_file_fills_source_metadata() -> None:
    blob = _assemble(_seg(1420, [(20000, 1287)], 1, 1287),
                     footer_records=[(754, 1420, 1287)])
    path = _write_tmp(blob)
    try:
        reader = ChemStationMSReader(path)
        try:
            spec = next(iter(reader))
        finally:
            reader.close()
    finally:
        path.unlink(missing_ok=True)

    assert spec.metadata["source_file"] == path.name
    assert spec.metadata["native_file"] == path.name
    assert spec.scan_id == f"{path.name}:1"


def test_main_only_directory_fills_source_metadata() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bundle = _two_channel_bundle(tmp)
        reader = ChemStationMSReader(bundle, main_only=True)
        try:
            spec = next(iter(reader))
        finally:
            reader.close()

    assert spec.metadata["source_file"] == "data.ms"
    assert spec.metadata["native_file"] == "data.ms"
    assert spec.scan_id == "data.ms:1"


# --------------------------------------------------------------------------- #
# G4: chromatograms follow the filter view
# --------------------------------------------------------------------------- #


def test_chromatograms_default_emit_one_per_channel() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bundle = _two_channel_bundle(tmp)
        reader = ChemStationMSReader(bundle)
        try:
            chroms = list(reader.iter_chromatograms())
        finally:
            reader.close()

    assert [c.id for c in chroms] == ["TIC:data.ms", "TIC:dataSim.ms"]
    for chrom in chroms:
        assert len(chrom.times) == 1
        assert chrom.metadata["filtered"] is False
        assert chrom.metadata["native_file"] == chrom.metadata["source_file"]


def test_chromatograms_monitoring_filter_keeps_only_sim_channel() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bundle = _two_channel_bundle(tmp)

        reader = ChemStationMSReader(bundle, monitoring=True)
        try:
            sim_chroms = list(reader.iter_chromatograms())
            sim_specs = list(reader)
        finally:
            reader.close()

        assert len(sim_chroms) == 1
        sim_chrom = sim_chroms[0]
        assert sim_chrom.id == "TIC:dataSim.ms"
        assert sim_chrom.metadata["source_file"] == "dataSim.ms"
        assert sim_chrom.metadata["native_file"] == "dataSim.ms"
        assert sim_chrom.metadata["filtered"] is True
        # TIC length aligns with the kept scans of that channel only.
        assert len(sim_chrom.times) == len(sim_specs) == 1
        assert sim_specs[0].metadata["monitoring"] is True

        reader = ChemStationMSReader(bundle, monitoring=False)
        try:
            scan_chroms = list(reader.iter_chromatograms())
        finally:
            reader.close()

        assert len(scan_chroms) == 1
        assert scan_chroms[0].id == "TIC:data.ms"
        assert len(scan_chroms[0].times) == 1


def test_chromatograms_scan_type_allowlist_keeps_selected_channel() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bundle = _two_channel_bundle(tmp)
        reader = ChemStationMSReader(bundle, scan_types=[3])
        try:
            chroms = list(reader.iter_chromatograms())
        finally:
            reader.close()

    assert [c.id for c in chroms] == ["TIC:dataSim.ms"]
    assert chroms[0].metadata["filtered"] is True


def test_chromatogram_channel_removed_by_filter_emits_nothing() -> None:
    # A Scan-only bundle filtered to SIM must not leak an unfiltered Scan TIC.
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)
        (bundle / "data.ms").write_bytes(
            _assemble(_seg(1420, [(20000, 1287)], 1, 1287),
                      footer_records=[(754, 1420, 1287)])
        )
        reader = ChemStationMSReader(bundle, monitoring=True)
        try:
            assert list(reader) == []
            assert list(reader.iter_chromatograms()) == []
        finally:
            reader.close()


# --------------------------------------------------------------------------- #
# G9: sequential / partial walk sanity guards
# --------------------------------------------------------------------------- #


def test_partial_walk_decodes_valid_partial() -> None:
    body = _seg(1000, [(20000, 1287)], 1, 1287)
    body += _seg(2000, [(19946, 202)], 1, 202)
    path = _write_tmp(_assemble(body, partial=True))
    try:
        reader = ChemStationMSReader(path)
        try:
            spectra = list(reader.iter_spectra())
            assert reader.metadata.extra["is_partial"] is True
            assert reader.metadata.extra["index_source"] == "sequential"
        finally:
            reader.close()
    finally:
        path.unlink(missing_ok=True)

    assert len(spectra) == 2
    assert [s.retention_time for s in spectra] == pytest.approx([1.0, 2.0])


def test_partial_walk_stops_at_unknown_scan_type_garbage() -> None:
    good = _seg(1000, [(20000, 1287)], 1, 1287)
    # Second "segment": valid-looking frame but scan-type code 2 (unknown).
    bad = bytearray(_seg(2000, [(19946, 202)], 2, 202))
    path = _write_tmp(_assemble(good + bytes(bad), partial=True))
    try:
        reader = ChemStationMSReader(path)
        try:
            spectra = list(reader.iter_spectra())
        finally:
            reader.close()
    finally:
        path.unlink(missing_ok=True)

    # The good first scan survives; the garbage alignment must not produce
    # a fabricated second spectrum.
    assert len(spectra) == 1
    assert spectra[0].retention_time == pytest.approx(1.0)


def test_partial_walk_stops_at_length_field_mismatch() -> None:
    good = _seg(1000, [(20000, 1287)], 1, 1287)
    # Declared 999 shorts while the frame carries 1 pair (14 shorts).
    bad = _seg(2000, [(19946, 202)], 1, 202, length_shorts=999)
    path = _write_tmp(_assemble(good + bad, partial=True))
    try:
        reader = ChemStationMSReader(path)
        try:
            spectra = list(reader.iter_spectra())
        finally:
            reader.close()
    finally:
        path.unlink(missing_ok=True)

    assert len(spectra) == 1


def test_partial_walk_stops_at_out_of_range_rt() -> None:
    good = _seg(1000, [(20000, 1287)], 1, 1287)
    bad = _seg(24 * 3600 * 1000 + 1, [(19946, 202)], 1, 202)
    path = _write_tmp(_assemble(good + bad, partial=True))
    try:
        reader = ChemStationMSReader(path)
        try:
            spectra = list(reader.iter_spectra())
        finally:
            reader.close()
    finally:
        path.unlink(missing_ok=True)

    assert len(spectra) == 1


def test_partial_walk_rejects_garbage_first_segment() -> None:
    bad = _seg(2000, [(19946, 202)], 7, 202)
    path = _write_tmp(_assemble(bad, partial=True))
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_partial_overrunning_pair_count_raises_without_fabrication() -> None:
    body = bytearray(_seg(1000, [(20000, 1287)], 1, 1287))
    # Corrupt the pair count of the only segment to an oversized value.
    struct.pack_into(">H", body, 12, 60000)
    path = _write_tmp(_assemble(bytes(body), partial=True))
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# G2: per-channel monotonicity; cross-channel concatenation is not reordered
# --------------------------------------------------------------------------- #


def test_rt_monotonic_per_channel_not_reordered_across_channels() -> None:
    # Channel 1 late RT, channel 2 early RT: the merged stream is deliberately
    # non-global-monotonic. The reader keeps acquisition/block order and does
    # not sort or drop; only per-channel non-decreasing RT is required.
    scan = _seg(4000, [(20000, 1287)], 1, 1287)
    scan2 = _seg(5000, [(19946, 202)], 1, 202)
    sim = _seg(500, [(13100, 10243)], 3, 10243)
    sim2 = _seg(900, [(13099, 1001)], 3, 1001)

    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)
        (bundle / "data.ms").write_bytes(
            _assemble(scan + scan2,
                      footer_records=[(754, 4000, 1287), (754 + len(scan), 5000, 202)])
        )
        (bundle / "dataSim.ms").write_bytes(
            _assemble(sim + sim2, file_type=_GC_TYPE,
                      footer_records=[(754, 500, 10243), (754 + len(sim), 900, 1001)])
        )
        reader = ChemStationMSReader(bundle)
        try:
            spectra = list(reader.iter_spectra())
        finally:
            reader.close()

    by_channel: dict[str, list[float]] = {}
    for spec in spectra:
        by_channel.setdefault(spec.metadata["source_file"], []).append(
            spec.retention_time
        )

    scan_rt = by_channel["data.ms"]
    sim_rt = by_channel["dataSim.ms"]
    assert scan_rt == pytest.approx([4.0, 5.0])
    assert sim_rt == pytest.approx([0.5, 0.9])
    # Per-channel non-decreasing.
    assert np.all(np.diff(scan_rt) >= -1e-9)
    assert np.all(np.diff(sim_rt) >= -1e-9)
    # Block order preserved: no global reordering, no dropped scan.
    assert [s.metadata["source_file"] for s in spectra] == [
        "data.ms", "data.ms", "dataSim.ms", "dataSim.ms"
    ]
    merged_rt = [s.retention_time for s in spectra]
    assert not np.all(np.diff(merged_rt) >= -1e-9)


# --------------------------------------------------------------------------- #
# Lifecycle / option hardening (red-team supplement)
# --------------------------------------------------------------------------- #


def _valid_single_file() -> Path:
    blob = _assemble(
        _seg(1420, [(20000, 1287)], 1, 1287),
        footer_records=[(754, 1420, 1287)],
    )
    return _write_tmp(blob)


def test_unknown_constructor_option_raises_unsupported_not_typeerror() -> None:
    path = _valid_single_file()
    try:
        with pytest.raises(UnsupportedFormatError) as exc:
            ChemStationMSReader(path, backend="rainbow")
        # Public AgilentRawError family, not a bare TypeError.
        assert isinstance(exc.value, AgilentRawError)
        assert "backend" in str(exc.value)

        with pytest.raises(UnsupportedFormatError):
            ChemStationMSReader(path, bogus_option=1, other=2)
    finally:
        path.unlink(missing_ok=True)


def test_open_raw_unknown_option_stays_in_error_family() -> None:
    from agilent_raw import open_raw  # noqa: WPS433

    path = _valid_single_file()
    try:
        with pytest.raises(AgilentRawError) as exc:
            open_raw(str(path), backend="rainbow")
        assert not isinstance(exc.value, TypeError)
    finally:
        path.unlink(missing_ok=True)


def test_access_after_close_raises_format_error_not_valueerror() -> None:
    path = _valid_single_file()
    try:
        reader = ChemStationMSReader(path)
        reader.close()

        with pytest.raises(FormatError) as spectra_exc:
            list(reader.iter_spectra())
        assert not isinstance(spectra_exc.value, ValueError)

        with pytest.raises(FormatError) as chrom_exc:
            list(reader.iter_chromatograms())
        assert not isinstance(chrom_exc.value, ValueError)

        with pytest.raises(FormatError) as meta_exc:
            _ = reader.metadata
        assert not isinstance(meta_exc.value, ValueError)
    finally:
        path.unlink(missing_ok=True)
