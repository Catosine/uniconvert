"""Tests for the legacy ChemStation GC/LC-MS ``.ms`` decoder.

The synthetic fixtures below are built from the real byte layout documented in
``src/uniconvert/readers/chemstation_ms.py`` (big-endian 18-byte segment
header, 4-byte m/z-intensity pairs, 10-byte segment footer, 12-byte footer
scan summaries). They exercise both decode paths (footer scan index and
sequential walk), encoding boundaries, corrupt/truncated data and directory
auto-selection.

The committed real fixture ``tests/fixtures/orange.D`` is checked against
rainbow-api 1.10.0 ground truth captured at implementation time; that test is
marked ``real``.
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from uniconvert.exceptions import (  # noqa: E402
    FormatError,
    UnsupportedFormatError,
)
from uniconvert.readers.chemstation_ms import ChemStationMSReader  # noqa: E402

# --------------------------------------------------------------------------- #
# Synthetic fixture builder
# --------------------------------------------------------------------------- #

MAGIC = 0x01320000
_LC_TYPE = "MSD Spectral File"
_GC_TYPE = "GC / MS Data File"

#: Intensity scale lookup, mirroring the reader's ``_POW8``.
_POW8 = [1, 8, 64, 512]


def encode_intensity(base: int, power: int) -> int:
    """Encode *base* with eight-power *power* (0..3) the way ChemStation does."""
    if not 0 <= power <= 3:
        raise ValueError("power must be 0..3")
    if not 0 <= base <= 0x3FFF:
        raise ValueError("base must fit 14 bits")
    return (power << 14) | base


def expected_intensity(encoded: int) -> int:
    power = encoded >> 14
    base = encoded & 0x3FFF
    return base * _POW8[power]


def _make_segment(time_ms: int, pairs: list[tuple[int, int]], scan_type: int,
                  tic: int) -> bytes:
    count = len(pairs)
    unknown6 = bytes([0, 0, 0, scan_type, 0, 0])
    seg_len_shorts = (18 + count * 4 + 10) // 2
    out = struct.pack(">H", seg_len_shorts)
    out += struct.pack(">I", time_ms)
    out += unknown6
    out += struct.pack(">H", count)
    out += bytes(4)
    for mz_raw, encoded in pairs:
        out += struct.pack(">HH", mz_raw, encoded)
    out += bytes(6)
    out += struct.pack(">I", tic)
    return out


def build_ms(
    segments: list[dict],
    *,
    file_type: str = _LC_TYPE,
    data_start: int = 754,
    footer: bool = True,
    declared_count: int | None = None,
    partial: bool = False,
    corrupt_footer: bool = False,
) -> bytes:
    """Build a synthetic ``.ms`` image.

    *segments*: dicts with ``time_ms``, ``pairs`` (``mz_raw``, encoded
    intensity), ``scan_type`` and ``tic``.
    """
    header = bytearray(0x300)
    if partial:
        struct.pack_into(">I", header, 0, 0)
        struct.pack_into(">H", header, 0x10A, 0)
        data_start = 0x2F2
    else:
        struct.pack_into(">I", header, 0, MAGIC)
        header[0x04] = len(file_type)
        header[0x05 : 0x05 + len(file_type)] = file_type.encode("ascii")
        struct.pack_into(">H", header, 0x10A, (data_start + 2) // 2)

    body = bytearray()
    offsets: list[int] = []
    pos = data_start
    for seg in segments:
        offsets.append(pos)
        blob = _make_segment(
            seg["time_ms"], seg["pairs"], seg.get("scan_type", 1), seg["tic"]
        )
        body += blob
        pos += len(blob)
    body_end = data_start + len(body)

    footer_bytes = b""
    if footer and not partial:
        for offset, seg in zip(offsets, segments):
            offset_shorts = (offset + 2) // 2
            time_ms = seg["time_ms"]
            tic = seg["tic"]
            if corrupt_footer:
                time_ms = time_ms + 1  # disagree with the segment header
            footer_bytes += struct.pack(">III", offset_shorts, time_ms, tic)
        footer_start = body_end
        struct.pack_into(">I", header, 0x104, (footer_start + 2) // 2)
    else:
        struct.pack_into(">I", header, 0x104, 0)

    count = declared_count if declared_count is not None else len(segments)
    if file_type == _LC_TYPE:
        struct.pack_into(">I", header, 0x116, count)
    else:
        struct.pack_into("<H", header, 0x142, count)

    return bytes(header[:data_start]) + bytes(body) + footer_bytes


def write_tmp_file(data: bytes, suffix: str = ".ms") -> Path:
    fd, name = tempfile.mkstemp(suffix=suffix)
    Path(name).write_bytes(data)
    return Path(name)


def sample_segments() -> list[dict]:
    return [
        {
            "time_ms": 1420,
            "scan_type": 1,
            "tic": 1402976,
            "pairs": [
                (20000, encode_intensity(1287, 0)),
                (19946, encode_intensity(202, 0)),
                (19866, encode_intensity(570, 1)),
            ],
        },
        {
            "time_ms": 2840,
            "scan_type": 1,
            "tic": 98211,
            "pairs": [
                (2020, encode_intensity(1156, 0)),
                (2620, encode_intensity(10243, 0)),
            ],
        },
        {
            "time_ms": 4260,
            "scan_type": 3,
            "tic": 4558,
            "pairs": [(5640, encode_intensity(8969, 2))],
        },
    ]


# --------------------------------------------------------------------------- #
# Footer scan-index path
# --------------------------------------------------------------------------- #


def test_footer_path_decodes_each_scan_exactly():
    segments = sample_segments()
    path = write_tmp_file(build_ms(segments))
    try:
        reader = ChemStationMSReader(path)
        assert reader.metadata.scan_count == 3
        assert reader.metadata.extra["index_source"] == "footer"

        spectra = list(reader.iter_spectra())
        assert [s.index for s in spectra] == [0, 1, 2]

        for spec, seg in zip(spectra, segments):
            assert spec.retention_time == pytest.approx(seg["time_ms"] / 1000.0)
            assert spec.mz_array.dtype == np.float64
            assert spec.intensity_array.dtype == np.float64
            assert spec.mz_array.shape == spec.intensity_array.shape
            assert spec.metadata["tic"] == float(seg["tic"])
            assert spec.metadata["pair_count"] == len(seg["pairs"])
            assert spec.metadata["scan_type"] == {1: "Scan", 3: "SIM"}[
                seg["scan_type"]
            ]
            expected = sorted(
                ((mz_raw / 20.0, expected_intensity(encoded))
                 for mz_raw, encoded in seg["pairs"])
            )
            assert list(spec.mz_array) == pytest.approx([mz for mz, _ in expected])
            assert list(spec.intensity_array) == pytest.approx(
                [inten for _, inten in expected]
            )
            # Ascending centroid axis.
            assert np.all(np.diff(spec.mz_array) >= 0)

        chroms = list(reader.iter_chromatograms())
        assert len(chroms) == 1
        tic_chrom = chroms[0]
        assert tic_chrom.kind == "TIC"
        assert tic_chrom.times.dtype == np.float64
        assert list(tic_chrom.times) == pytest.approx(
            [s["time_ms"] / 1000.0 for s in segments]
        )
        assert list(tic_chrom.intensities) == [float(s["tic"]) for s in segments]
        reader.close()
    finally:
        path.unlink(missing_ok=True)


def test_gc_variant_uses_little_endian_scan_count():
    segments = sample_segments()[:2]
    path = write_tmp_file(
        build_ms(segments, file_type=_GC_TYPE)
    )
    try:
        reader = ChemStationMSReader(path)
        assert reader.metadata.extra["instrument_variant"] == "GC-MS"
        assert reader.metadata.scan_count == 2
        spectra = list(reader)
        assert spectra[0].retention_time == pytest.approx(1.42)
        reader.close()
    finally:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Sequential walk path
# --------------------------------------------------------------------------- #


def test_sequential_walk_when_footer_absent():
    segments = sample_segments()
    path = write_tmp_file(build_ms(segments, footer=False))
    try:
        reader = ChemStationMSReader(path)
        assert reader.metadata.extra["index_source"] == "sequential"
        spectra = list(reader.iter_spectra())
        assert len(spectra) == 3
        assert spectra[2].metadata["scan_type"] == "SIM"
        reader.close()
    finally:
        path.unlink(missing_ok=True)


def test_partial_zero_magic_walks_from_common_offset():
    segments = sample_segments()[:2]
    path = write_tmp_file(build_ms(segments, partial=True))
    try:
        reader = ChemStationMSReader(path)
        assert reader.metadata.extra["is_partial"] is True
        assert reader.metadata.extra["index_source"] == "sequential"
        spectra = list(reader.iter_spectra())
        assert len(spectra) == 2
        assert spectra[0].retention_time == pytest.approx(1.42)
        reader.close()
    finally:
        path.unlink(missing_ok=True)


def test_corrupt_footer_falls_back_to_sequential_walk():
    segments = sample_segments()
    path = write_tmp_file(build_ms(segments, corrupt_footer=True))
    try:
        reader = ChemStationMSReader(path)
        # Footer time disagrees with the segment header, so the index is
        # rejected and the body is walked instead.
        assert reader.metadata.extra["index_source"] == "sequential"
        assert reader.metadata.scan_count == 3
        reader.close()
    finally:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Encoding boundaries
# --------------------------------------------------------------------------- #


def test_intensity_eight_power_and_mz_boundaries():
    pairs: list[tuple[int, int]] = []
    expected_int: list[int] = []
    # Every power 0..3 with a mid-range base.
    for power in range(4):
        base = 1000 + power
        pairs.append((base * 20, encode_intensity(base, power)))
        expected_int.append(base * _POW8[power])
    # Maximum 14-bit base with power 3: 16383 * 512 = 8,388,096.
    pairs.append((0, encode_intensity(0x3FFF, 3)))
    expected_int.append(0x3FFF * 512)
    # m/z lattice boundaries: raw 0 and raw 65535.
    pairs.append((0, encode_intensity(1, 0)))
    expected_int.append(1)
    pairs.append((65535, encode_intensity(2, 0)))
    expected_int.append(2)

    segments = [{
        "time_ms": 1000,
        "scan_type": 1,
        "tic": sum(expected_int),
        "pairs": pairs,
    }]
    path = write_tmp_file(build_ms(segments))
    try:
        reader = ChemStationMSReader(path)
        spec = next(iter(reader))
        # Expected pairs sorted ascending by m/z.
        order = np.argsort([m / 20.0 for m, _ in pairs], kind="stable")
        assert list(spec.intensity_array) == pytest.approx(
            [expected_int[i] for i in order]
        )
        assert spec.mz_array[0] == pytest.approx(0.0)
        assert spec.mz_array[-1] == pytest.approx(65535 / 20.0)
        assert np.all(np.diff(spec.mz_array) >= 0)
        reader.close()
    finally:
        path.unlink(missing_ok=True)


def test_empty_pair_scan_decodes_to_empty_arrays():
    segments = [{
        "time_ms": 1000,
        "scan_type": 1,
        "tic": 0,
        "pairs": [],
    }]
    path = write_tmp_file(build_ms(segments))
    try:
        reader = ChemStationMSReader(path)
        spec = next(iter(reader))
        assert spec.mz_array.shape == (0,)
        assert spec.intensity_array.shape == (0,)
        assert spec.retention_time == pytest.approx(1.0)
        reader.close()
    finally:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Corrupt / rejected input
# --------------------------------------------------------------------------- #


def test_empty_file_raises_format_error():
    path = write_tmp_file(b"")
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_unrecognised_magic_raises_unsupported():
    # Placeholder text file that happens to carry a .ms extension.
    path = write_tmp_file(b"[Sig" + b"\x00" * 2000)
    try:
        with pytest.raises(UnsupportedFormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_truncated_segment_raises_format_error():
    segments = sample_segments()
    data = build_ms(segments)
    # Cut inside the first scan's pair body.
    truncated = data[: 754 + 18 + 5]
    path = write_tmp_file(truncated)
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_pairs_travel_together_when_sorted_with_tie_preserved():
    # Out of m/z order with a duplicated m/z (tie): a stable sort keeps file
    # order inside the tie, and each intensity must stay attached to its m/z.
    pairs = [
        (20000, encode_intensity(1287, 0)),    # 1000.0 / 1287
        (15020, encode_intensity(3083, 0)),    #  751.0 / 3083
        (15020, encode_intensity(1111, 0)),    #  751.0 / 1111 (tie)
        (10100, encode_intensity(1080, 1)),    #  505.0 / 8640
    ]
    segments = [{
        "time_ms": 1000, "scan_type": 1, "tic": sum(p[1] for p in pairs),
        "pairs": pairs,
    }]
    path = write_tmp_file(build_ms(segments))
    try:
        reader = ChemStationMSReader(path)
        spec = next(iter(reader))
        reader.close()
    finally:
        path.unlink(missing_ok=True)

    assert np.all(np.diff(spec.mz_array) >= 0)
    groups: dict[float, list[float]] = {}
    for m, v in zip(spec.mz_array, spec.intensity_array):
        groups.setdefault(round(float(m), 4), []).append(float(v))
    assert groups[751.0] == [3083.0, 1111.0]
    assert groups[505.0] == [8640.0]
    assert groups[1000.0] == [1287.0]
    expected = sorted((m / 20.0, expected_intensity(e)) for m, e in pairs)
    observed = sorted(zip(spec.mz_array.tolist(), spec.intensity_array.tolist()))
    assert [m for m, _ in observed] == pytest.approx([m for m, _ in expected])
    assert [v for _, v in observed] == pytest.approx([v for _, v in expected])


def test_oversize_pair_count_overruns_body():
    buf = bytearray(build_ms([{
        "time_ms": 1000, "pairs": [(20000, 1287)], "tic": 1287,
    }]))
    struct.pack_into(">H", buf, 754 + 12, 60000)  # garbage pair count
    path = write_tmp_file(bytes(buf))
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_declared_count_exceeding_body_does_not_fabricate_scans():
    data = build_ms([{
        "time_ms": 1000, "pairs": [(20000, 1287)], "tic": 1287,
    }], declared_count=9999)
    path = write_tmp_file(data)
    try:
        reader = ChemStationMSReader(path)
        scans = list(reader.iter_spectra())
        reader.close()
    finally:
        path.unlink(missing_ok=True)
    # Body holds one scan; an inflated declared count must not invent the rest.
    assert len(scans) == 1


def test_directory_auto_prefers_data_then_msd1():
    segments = sample_segments()[:1]
    data_bytes = build_ms(segments)

    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)
        (bundle / "data.ms").write_bytes(data_bytes)
        (bundle / "MSD1.ms").write_bytes(build_ms(sample_segments()[:2]))
        reader = ChemStationMSReader(bundle, main_only=True)
        assert reader.metadata.source.name.lower() == "data.ms"
        assert reader.metadata.scan_count == 1
        reader.close()

    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)
        (bundle / "MSD1.ms").write_bytes(data_bytes)
        reader = ChemStationMSReader(bundle)
        assert reader.metadata.source.name.lower() == "msd1.ms"
        reader.close()


def test_directory_keeps_all_channels_by_default_with_filters():
    segments = sample_segments()
    main_bytes = build_ms(segments[:1])  # Scan
    sim_bytes = build_ms(segments[2:3], file_type=_GC_TYPE)  # SIM

    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)
        (bundle / "data.ms").write_bytes(main_bytes)
        (bundle / "dataSim.ms").write_bytes(sim_bytes)

        reader = ChemStationMSReader(bundle)
        try:
            # Default: every channel is kept; Scan and SIM are not dropped.
            assert reader.metadata.scan_count == 2
            assert reader.metadata.extra["channels"] == ["data.ms", "dataSim.ms"]
            spectra = list(reader)
            assert [s.scan_id for s in spectra] == ["data.ms:1", "dataSim.ms:1"]
            assert spectra[0].metadata["source_file"] == "data.ms"
            assert spectra[0].metadata["monitoring"] is False
            assert spectra[1].metadata["source_file"] == "dataSim.ms"
            assert spectra[1].metadata["monitoring"] is True
            chroms = list(reader.iter_chromatograms())
            assert [c.id for c in chroms] == ["TIC:data.ms", "TIC:dataSim.ms"]
        finally:
            reader.close()

        # main_only drops the SIM companion, but the kept channel still
        # carries its source label (G5).
        reader = ChemStationMSReader(bundle, main_only=True)
        try:
            assert reader.metadata.scan_count == 1
            assert reader.metadata.extra["channels"] == ["data.ms"]
            main_spec = list(reader)[0]
            assert main_spec.metadata["source_file"] == "data.ms"
            assert main_spec.metadata["native_file"] == "data.ms"
        finally:
            reader.close()

        # monitoring filter: SIM only / Scan only.
        reader = ChemStationMSReader(bundle, monitoring=True)
        try:
            assert reader.metadata.scan_count == 1
            assert list(reader)[0].metadata["scan_type"] == "SIM"
        finally:
            reader.close()

        reader = ChemStationMSReader(bundle, monitoring=False)
        try:
            assert reader.metadata.scan_count == 1
            assert list(reader)[0].metadata["scan_type"] == "Scan"
        finally:
            reader.close()

        # Raw scan-type code allowlist.
        reader = ChemStationMSReader(bundle, scan_types=[3])
        try:
            assert reader.metadata.scan_count == 1
            assert list(reader)[0].metadata["scan_method"] == 3
        finally:
            reader.close()

    # An explicit SIM file path opens that single channel on its own.
    sim_path = write_tmp_file(sim_bytes)
    try:
        reader = ChemStationMSReader(sim_path)
        try:
            assert reader.metadata.scan_count == 1
            assert reader.metadata.source.name == sim_path.name
        finally:
            reader.close()
    finally:
        sim_path.unlink(missing_ok=True)


def test_context_manager_and_repeated_iteration():
    segments = sample_segments()
    path = write_tmp_file(build_ms(segments))
    try:
        with ChemStationMSReader(path) as reader:
            first = list(reader)
            second = list(reader.iter_spectra())
            assert len(first) == len(second) == 3
            assert first[0].retention_time == second[0].retention_time
        # Context manager closed every channel handle.
        assert all(ch._file.closed for ch in reader._channels)
    finally:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Real committed fixture (rainbow-api 1.10.0 ground truth)
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_real_orange_fixture_lc_ms():
    bundle = ROOT / "tests" / "fixtures" / "orange.D"
    if not (bundle / "MSD1.MS").exists():
        pytest.skip("committed orange.D fixture is absent")

    reader = ChemStationMSReader(bundle)
    try:
        metadata = reader.metadata
        assert metadata.scan_count == 469
        assert metadata.extra["index_source"] == "footer"
        assert metadata.extra["instrument_variant"] == "LC-MS"
        assert metadata.acquisition_time == "14 Nov 19   3:08 pm -0500"
        assert metadata.extra["method"] == "PURITY_HPLC.M"

        spectra = list(reader.iter_spectra())
        assert len(spectra) == 469

        times = [s.retention_time for s in spectra]
        assert times == pytest.approx(sorted(times))
        assert times[0] == pytest.approx(1.42)
        assert times[-1] == pytest.approx(178.604)

        first = spectra[0]
        assert len(first.mz_array) == 768
        assert first.metadata["tic"] == 1402976.0
        order = np.argsort(first.mz_array)
        assert list(first.mz_array[order][:3]) == pytest.approx(
            [150.2, 151.1, 151.3]
        )
        assert list(first.intensity_array[order][:3]) == [3083, 2310, 2133]

        middle = spectra[234]
        assert middle.retention_time == pytest.approx(90.012)
        assert len(middle.mz_array) == 542
        assert middle.metadata["tic"] == 759149.0

        for spec in spectra:
            assert spec.mz_array.dtype == np.float64
            assert spec.intensity_array.dtype == np.float64
            assert spec.mz_array.shape == spec.intensity_array.shape
            assert np.all(spec.mz_array >= 0)
            assert np.all(np.isfinite(spec.intensity_array))

        chroms = list(reader.iter_chromatograms())
        assert len(chroms) == 1
        assert chroms[0].kind == "TIC"
        assert len(chroms[0].times) == 469
    finally:
        reader.close()
