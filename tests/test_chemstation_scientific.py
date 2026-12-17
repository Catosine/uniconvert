"""Independent scientific-semantics audit tests for the legacy ChemStation MS decoder.

Scope
-----
This file is an adversarial, second-opinion check alongside
``test_chemstation_ms.py``. It pins the *scientific* contract that the parser
must satisfy against real acquisitions captured from the public rainbow-api
1.10.0 corpus:

* m/z / intensity pairing must survive any output-axis reordering;
* retention time, scan count, Scan/SIM mode and TIC agree with the rainbow
  oracle per recording;
* a directory that holds several ``.ms`` recordings (full-scan ``data.ms``
  plus SIM ``dataSim.ms``) keeps **every** channel by default and exposes
  filtering per channel; SIM must not be silently dropped;
* boundary inputs (empty, truncated, oversized pair count, partial
  acquisition) fail loudly or degrade to the scans already decoded, never
  fabricate peaks.

These tests do not modify the implementation. Real-fixture tests skip when
the bundle or the rainbow oracle is absent. Synthetic builders below encode
the binary layout independently of the reader's own helpers.

Evidence trail: ``docs/CHEMSTATION_AUDIT.md``,
``docs/evidence/chemstation_scientific_audit_20261217.log``.
"""
from __future__ import annotations

import os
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
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.readers.chemstation_ms import ChemStationMSReader  # noqa: E402

MAGIC = 0x01320000
_LC_TYPE = "MSD Spectral File"
_GC_TYPE = "GC / MS Data File"
_POW8 = [1, 8, 64, 512]

# --------------------------------------------------------------------------- #
# Independent synthetic builder + independent byte walk (audit reference)
# --------------------------------------------------------------------------- #


def encode_intensity(base: int, power: int) -> int:
    return (power << 14) | (base & 0x3FFF)


def _segment(time_ms: int, pairs: list[tuple[int, int]], scan_type: int,
             tic: int) -> bytes:
    count = len(pairs)
    out = struct.pack(">H", (18 + count * 4 + 10) // 2)
    out += struct.pack(">I", time_ms)
    out += bytes([0, 0, 0, scan_type, 0, 0])
    out += struct.pack(">H", count)
    out += bytes(4)
    for mz_raw, encoded in pairs:
        out += struct.pack(">HH", mz_raw, encoded)
    out += bytes(6)
    out += struct.pack(">I", tic)
    return out


def build_ms(
    segments: list[dict[str, Any]],
    *,
    file_type: str = _LC_TYPE,
    data_start: int = 754,
    footer: bool = True,
    declared_count: Optional[int] = None,
) -> bytes:
    header = bytearray(0x300)
    struct.pack_into(">I", header, 0, MAGIC)
    header[4] = len(file_type)
    header[5 : 5 + len(file_type)] = file_type.encode("ascii")
    struct.pack_into(">H", header, 0x10A, (data_start + 2) // 2)

    body = bytearray()
    offsets: list[int] = []
    pos = data_start
    for seg in segments:
        offsets.append(pos)
        body += _segment(seg["time_ms"], seg["pairs"],
                          seg.get("scan_type", 1), seg["tic"])
        pos += len(_segment(seg["time_ms"], seg["pairs"],
                            seg.get("scan_type", 1), seg["tic"]))
    body_end = data_start + len(body)

    footer_bytes = b""
    if footer:
        for offset, seg in zip(offsets, segments):
            footer_bytes += struct.pack(
                ">III", (offset + 2) // 2, seg["time_ms"], seg["tic"]
            )
        struct.pack_into(">I", header, 0x104, (body_end + 2) // 2)
    else:
        struct.pack_into(">I", header, 0x104, 0)

    count = declared_count if declared_count is not None else len(segments)
    if file_type == _LC_TYPE:
        struct.pack_into(">I", header, 0x116, count)
    else:
        struct.pack_into("<H", header, 0x142, count)
    return bytes(header[:data_start]) + bytes(body) + footer_bytes


def independent_walk(path: Path) -> list[dict[str, Any]]:
    """Third-party-style byte walk: no reader code reused, layout only."""
    buf = path.read_bytes()
    footer_word, = struct.unpack(">I", buf[0x104:0x108])
    header_word, = struct.unpack(">H", buf[0x10A:0x10C])
    footer_start = footer_word * 2 - 2 if footer_word else 0
    data_start = header_word * 2 - 2 if header_word else 0x2F2
    stop = footer_start if 0 < footer_start <= len(buf) and data_start < footer_start else len(buf)

    scans: list[dict[str, Any]] = []
    pos = data_start
    while pos < stop:
        if pos + 18 > len(buf):
            break
        _, = struct.unpack(">H", buf[pos:pos + 2])
        time_ms, = struct.unpack(">I", buf[pos + 2:pos + 6])
        scan_type = buf[pos + 9]
        count, = struct.unpack(">H", buf[pos + 12:pos + 14])
        body = pos + 18
        footer_off = body + count * 4
        if footer_off + 10 > len(buf):
            break
        tic, = struct.unpack(">I", buf[footer_off + 6:footer_off + 10])
        mz_raw = np.ndarray(count, ">H", buf, body, 4)
        enc = np.ndarray(count, ">H", buf, body + 2, 4)
        inten = (enc & 0x3FFF) * np.array(_POW8, dtype=np.uint32)[enc >> 14]
        scans.append({
            "time_ms": time_ms,
            "scan_type": scan_type,
            "tic": tic,
            "mz": (mz_raw / 20.0).astype(np.float64),
            "inten": inten.astype(np.float64),
        })
        pos = footer_off + 10
    return scans


def write_tmp(data: bytes, suffix: str = ".ms") -> Path:
    fd, name = tempfile.mkstemp(suffix=suffix)
    Path(name).write_bytes(data)
    return Path(name)


def nominal_bins(mz: np.ndarray, inten: np.ndarray) -> dict[int, float]:
    """Sum intensities into nearest-integer nominal m/z (rainbow 1 Da bins)."""
    out: dict[int, float] = {}
    for k, v in zip(np.rint(np.asarray(mz)).astype(int), np.asarray(inten)):
        out[int(k)] = out.get(int(k), 0.0) + float(v)
    return out


# --------------------------------------------------------------------------- #
# Synthetic: pairing, encoding boundaries, malformed input
# --------------------------------------------------------------------------- #


def test_pairs_travel_together_when_sorted_with_tie_preserved() -> None:
    # Deliberately out of m/z order, with a duplicated m/z (tie) that a stable
    # sort must keep in file order; each intensity must stay attached to its
    # own m/z instead of being scrambled across the permutation.
    pairs = [
        (20000, encode_intensity(1287, 0)),   # 1000.0 / 1287
        (15020, encode_intensity(3083, 0)),   #  751.0 / 3083
        (15020, encode_intensity(1111, 0)),     #  751.0 / 1111  (tie)
        (10100, encode_intensity(1080, 1)),   #  505.0 / 8640
    ]
    seg = [{"time_ms": 1000, "scan_type": 1, "tic": sum(p[1] for p in pairs),
            "pairs": pairs}]
    path = write_tmp(build_ms(seg))
    try:
        reader = ChemStationMSReader(path)
        spec = next(iter(reader))
        reader.close()
    finally:
        path.unlink(missing_ok=True)

    assert np.all(np.diff(spec.mz_array) >= 0)
    # Group by m/z: the two 751.0 ties must carry 3083 and 1111 together. A
    # stable sort keeps file order inside the tie: 3083 precedes 1111.
    groups: dict[float, list[float]] = {}
    for m, v in zip(spec.mz_array, spec.intensity_array):
        groups.setdefault(round(float(m), 4), []).append(float(v))
    assert groups[751.0] == [3083.0, 1111.0]
    assert groups[505.0] == [8640.0]
    assert groups[1000.0] == [1287.0]
    # Multiset equality with the raw input: no pair dropped or duplicated.
    expected = sorted((m / 20.0, (e & 0x3FFF) * _POW8[e >> 14]) for m, e in pairs)
    observed = sorted(zip(spec.mz_array.tolist(), spec.intensity_array.tolist()))
    assert [m for m, _ in observed] == pytest.approx([m for m, _ in expected])
    assert [v for _, v in observed] == pytest.approx([v for _, v in expected])


def test_intensity_power_table_and_mz_lattice_boundaries() -> None:
    pairs: list[tuple[int, int]] = []
    expected: list[tuple[float, float]] = []
    for power in range(4):
        base = 1000 + power
        pairs.append((base * 20, encode_intensity(base, power)))
        expected.append((base, base * _POW8[power]))
    pairs.append((0, encode_intensity(0x3FFF, 3)))
    expected.append((0.0, 0x3FFF * 512))
    pairs.append((65535, encode_intensity(2, 0)))
    expected.append((65535 / 20.0, 2.0))

    seg = [{"time_ms": 1000, "scan_type": 1, "tic": 0, "pairs": pairs}]
    path = write_tmp(build_ms(seg))
    try:
        reader = ChemStationMSReader(path)
        spec = next(iter(reader))
        reader.close()
    finally:
        path.unlink(missing_ok=True)

    expected.sort()
    assert list(spec.intensity_array) == pytest.approx([v for _, v in expected])
    assert spec.mz_array[0] == pytest.approx(0.0)
    assert spec.mz_array[-1] == pytest.approx(65535 / 20.0)


def test_empty_pair_scan_decodes_to_empty_arrays() -> None:
    seg = [{"time_ms": 1000, "scan_type": 1, "tic": 0, "pairs": []}]
    path = write_tmp(build_ms(seg))
    try:
        reader = ChemStationMSReader(path)
        spec = next(iter(reader))
        reader.close()
    finally:
        path.unlink(missing_ok=True)
    assert spec.mz_array.shape == (0,)
    assert spec.intensity_array.shape == (0,)
    assert spec.retention_time == pytest.approx(1.0)


def test_empty_file_raises_format_error() -> None:
    path = write_tmp(b"")
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_truncated_segment_raises_format_error() -> None:
    data = build_ms([{"time_ms": 1000, "pairs": [(20000, 1287), (19946, 202)],
                     "tic": 1489}])
    path = write_tmp(data[:754 + 18 + 3])  # cut inside the pair body
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_oversize_pair_count_overruns_body() -> None:
    buf = bytearray(build_ms([{"time_ms": 1000, "pairs": [(20000, 1287)],
                              "tic": 1287}]))
    struct.pack_into(">H", buf, 754 + 12, 60000)  # garbage pair count
    path = write_tmp(bytes(buf))
    try:
        with pytest.raises(FormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_declared_count_exceeding_body_does_not_fabricate_scans() -> None:
    data = build_ms([{"time_ms": 1000, "pairs": [(20000, 1287)], "tic": 1287}],
                     declared_count=9999)
    path = write_tmp(data)
    try:
        reader = ChemStationMSReader(path)
        scans = list(reader.iter_spectra())
        reader.close()
    finally:
        path.unlink(missing_ok=True)
    # Body holds one scan; an inflated declared count must not invent the rest.
    assert len(scans) == 1


def test_non_magic_text_file_rejected() -> None:
    path = write_tmp(b"[Sig" + b"\x00" * 2000)
    try:
        with pytest.raises(UnsupportedFormatError):
            ChemStationMSReader(path)
    finally:
        path.unlink(missing_ok=True)


def test_directory_keeps_all_channels_and_filters_split() -> None:
    scan_bytes = build_ms([{"time_ms": 1420, "scan_type": 1, "tic": 1287,
                            "pairs": [(20000, 1287)]}])
    sim_bytes = build_ms([{"time_ms": 1500, "scan_type": 3, "tic": 10243,
                           "pairs": [(13100, 10243)]}], file_type=_GC_TYPE)

    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)
        (bundle / "data.ms").write_bytes(scan_bytes)
        (bundle / "dataSim.ms").write_bytes(sim_bytes)

        reader = ChemStationMSReader(bundle)
        try:
            assert reader.metadata.scan_count == 2
            assert reader.metadata.extra["channels"] == ["data.ms", "dataSim.ms"]
            spectra = list(reader.iter_spectra())
            labels = [s.metadata.get("source_file") for s in spectra]
            assert labels == ["data.ms", "dataSim.ms"]
            assert spectra[0].metadata["monitoring"] is False
            assert spectra[1].metadata["monitoring"] is True
        finally:
            reader.close()

        reader = ChemStationMSReader(bundle, monitoring=True)
        try:
            sim_only = list(reader)
            assert len(sim_only) == 1
            assert sim_only[0].metadata["scan_type"] == "SIM"
        finally:
            reader.close()

        reader = ChemStationMSReader(bundle, monitoring=False)
        try:
            scan_only = list(reader)
            assert len(scan_only) == 1
            assert scan_only[0].metadata["scan_type"] == "Scan"
        finally:
            reader.close()

        reader = ChemStationMSReader(bundle, main_only=True)
        try:
            main = list(reader)
            assert len(main) == 1
            assert reader.metadata.extra["channels"] == ["data.ms"]
        finally:
            reader.close()


# --------------------------------------------------------------------------- #
# Real-fixture location helpers
# --------------------------------------------------------------------------- #


def _orange_bundle() -> Path:
    return ROOT / "tests" / "fixtures" / "orange.D"


def _yellow_bundle() -> Optional[Path]:
    override = os.environ.get("AGILENT_RAW_SAMPLE_YELLOW")
    candidates = [
        Path(override) if override else None,
        ROOT.parent / "artifacts" / "samples" / "yellow.D",
        Path(os.environ.get("AGILENT_RAW_SAMPLE_ROOT",
                            "/tmp/agilent-rainbow-verify/tests/inputs")) / "yellow.D",
    ]
    for cand in candidates:
        if cand is not None and (cand / "data.ms").exists():
            return cand
    return None


def _rainbow_oracle():
    try:
        import rainbow as rb  # type: ignore
        return rb
    except ImportError:
        return None


def _require_yellow() -> Path:
    path = _yellow_bundle()
    if path is None:
        pytest.skip("yellow.D bundle absent; set AGILENT_RAW_SAMPLE_YELLOW")
    return path


# --------------------------------------------------------------------------- #
# Real orange.D (committed LC-MS fixture)
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_real_orange_header_counts_and_footer_cap() -> None:
    bundle = _orange_bundle()
    ms_path = bundle / "MSD1.MS"
    if not ms_path.exists():
        pytest.skip("committed orange.D fixture is absent")

    reader = ChemStationMSReader(ms_path)
    try:
        meta = reader.metadata
        assert meta.scan_count == 469
        assert meta.extra["index_source"] == "footer"
        assert meta.extra["instrument_variant"] == "LC-MS"
        spectra = list(reader.iter_spectra())
        assert len(spectra) == 469
        assert {s.metadata["scan_type"] for s in spectra} == {"Scan"}
        times = [s.retention_time for s in spectra]
        assert times == pytest.approx(sorted(times))
        assert times[0] == pytest.approx(1.42)
        assert times[-1] == pytest.approx(178.604)
    finally:
        reader.close()

    # Footer on disk carries 520 summary slots: 469 valid records followed by
    # zero-filled placeholders. The index must be capped at the declared count,
    # not walked into the placeholders.
    buf = ms_path.read_bytes()
    footer_word, = struct.unpack(">I", buf[0x104:0x108])
    footer_start = footer_word * 2 - 2
    slots = (len(buf) - footer_start) // 12
    assert slots == 520
    declared, = struct.unpack(">I", buf[0x116:0x11A])
    assert declared == 469
    trailing = struct.unpack(">III", buf[footer_start + 469 * 12: footer_start + 469 * 12 + 12])
    assert trailing == (0, 0, 0) or trailing[0] * 2 - 2 == -2


@pytest.mark.real
def test_real_orange_pairing_matches_independent_walk() -> None:
    ms_path = _orange_bundle() / "MSD1.MS"
    if not ms_path.exists():
        pytest.skip("committed orange.D fixture is absent")

    reader = ChemStationMSReader(ms_path)
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()
    raw = independent_walk(ms_path)

    assert len(spectra) == len(raw)
    for spec, ref in zip(spectra, raw):
        assert spec.metadata["pair_count"] == len(ref["mz"])
        # Pair multiset: m/z and intensity must agree point-for-point after the
        # reader's ascending reordering.
        ref_groups: dict[float, list[float]] = {}
        for m, v in zip(ref["mz"], ref["inten"]):
            ref_groups.setdefault(round(float(m), 4), []).append(float(v))
        out_groups: dict[float, list[float]] = {}
        for m, v in zip(spec.mz_array, spec.intensity_array):
            out_groups.setdefault(round(float(m), 4), []).append(float(v))
        assert set(ref_groups) == set(out_groups)
        for k in ref_groups:
            assert sorted(ref_groups[k]) == sorted(out_groups[k])


@pytest.mark.real
def test_real_orange_first_peak_on_ascending_axis() -> None:
    ms_path = _orange_bundle() / "MSD1.MS"
    if not ms_path.exists():
        pytest.skip("committed orange.D fixture is absent")

    reader = ChemStationMSReader(ms_path)
    try:
        first = next(iter(reader))
        reader.close()
    finally:
        pass

    # Raw segments are stored high-mass first; the contract exposes the
    # conventional ascending centroid axis. The golden first-nonzero peak is
    # defined on that ascending axis.
    assert len(first.mz_array) == 768
    nz = np.nonzero(first.intensity_array > 0)[0]
    assert float(first.mz_array[nz[0]]) == pytest.approx(150.2, abs=0.002)
    assert float(first.intensity_array[nz[0]]) == pytest.approx(3083.0)
    assert np.all(np.diff(first.mz_array) >= 0)


@pytest.mark.real
def test_real_orange_matches_rainbow_oracle() -> None:
    rb = _rainbow_oracle()
    ms_path = _orange_bundle() / "MSD1.MS"
    if rb is None or not ms_path.exists():
        pytest.skip("rainbow oracle or orange fixture absent")

    dd = rb.read(str(_orange_bundle()), hrms=False)
    oracle = {f.name: f for f in dd.datafiles}["MSD1.MS"]
    o_data = np.asarray(oracle.data)
    o_rt = np.asarray(oracle.xlabels)
    o_y = np.asarray(oracle.ylabels)

    reader = ChemStationMSReader(ms_path)
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()

    assert len(spectra) == o_data.shape[0]
    our_rt = np.array([s.retention_time / 60.0 for s in spectra])
    np.testing.assert_allclose(our_rt, o_rt, atol=1e-6)

    our_sum = np.array([float(s.intensity_array.sum()) for s in spectra])
    o_sum = o_data.sum(axis=1)
    assert int(np.argmax(our_sum)) == int(np.argmax(o_sum))
    np.testing.assert_allclose(our_sum.max(), o_sum.max(), rtol=0.05)
    np.testing.assert_allclose(our_sum.sum(), o_sum.sum(), rtol=0.05)

    bad = 0
    for i, spec in enumerate(spectra):
        ours = nominal_bins(spec.mz_array, spec.intensity_array)
        ref = dict(zip(o_y.tolist(), o_data[i].tolist()))
        for k in set(ours) | set(ref):
            a, b = ours.get(k, 0.0), ref.get(k, 0.0)
            if a == 0 and b == 0:
                continue
            if abs(a - b) / max(b, 1) > 0.05:
                bad += 1
    assert bad == 0


# --------------------------------------------------------------------------- #
# Real yellow.D: dual Scan + SIM recording bundle
# --------------------------------------------------------------------------- #


YELLOW_REF = {
    "data.ms": {"n_scans": 1307, "rt_min_first": 0.09555,
                "rt_min_last": 8.493833333333333, "tic_max": 700220.0,
                "tic_max_index": 403, "tic_total": 307807852.0,
                "peak_mz": 101.0, "peak_int": 1080.0, "type": "Scan"},
    "dataSim.ms": {"n_scans": 1309, "rt_min_first": 0.09353333333333333,
                   "rt_min_last": 8.504666666666667, "tic_max": 18409.0,
                   "tic_max_index": 403, "tic_total": 8924134.0,
                   "peak_mz": 131.0, "peak_int": 10243.0, "type": "SIM"},
}


@pytest.mark.real
def test_real_yellow_bundle_keeps_both_recordings() -> None:
    bundle = _require_yellow()
    reader = ChemStationMSReader(bundle)
    try:
        spectra = list(reader.iter_spectra())
        channels = reader.metadata.extra["channels"]
    finally:
        reader.close()

    # 1307 full-scan + 1309 SIM = 2616; neither recording may be dropped.
    assert len(spectra) == 2616
    assert channels == ["data.ms", "dataSim.ms"]

    by_channel: dict[str, list[Any]] = {}
    for spec in spectra:
        by_channel.setdefault(spec.metadata.get("source_file"), []).append(spec)

    assert sorted(by_channel) == ["data.ms", "dataSim.ms"]
    for name, ref in YELLOW_REF.items():
        group = by_channel[name]
        assert len(group) == ref["n_scans"]
        assert {s.metadata["scan_type"] for s in group} == {ref["type"]}
        rts = [s.retention_time / 60.0 for s in group]
        assert np.all(np.diff(rts) >= -1e-9)  # monotonic per channel
        assert rts[0] == pytest.approx(ref["rt_min_first"], abs=1e-4)
        assert rts[-1] == pytest.approx(ref["rt_min_last"], abs=1e-4)
        nz = np.nonzero(group[0].intensity_array > 0)[0]
        assert float(group[0].mz_array[nz[0]]) == pytest.approx(
            ref["peak_mz"], abs=0.5)
        assert float(group[0].intensity_array[nz[0]]) == pytest.approx(
            ref["peak_int"], rel=0.05)


@pytest.mark.real
def test_real_yellow_filters_split_scan_and_sim() -> None:
    bundle = _require_yellow()

    reader = ChemStationMSReader(bundle, monitoring=True)
    try:
        sim = list(reader)
        assert len(sim) == 1309
        assert {s.metadata["scan_type"] for s in sim} == {"SIM"}
        assert all(s.metadata["monitoring"] is True for s in sim)
    finally:
        reader.close()

    reader = ChemStationMSReader(bundle, monitoring=False)
    try:
        scan = list(reader)
        assert len(scan) == 1307
        assert {s.metadata["scan_type"] for s in scan} == {"Scan"}
        assert all(s.metadata["monitoring"] is False for s in scan)
    finally:
        reader.close()

    reader = ChemStationMSReader(bundle, scan_types=[3])
    try:
        assert len(list(reader)) == 1309
    finally:
        reader.close()


@pytest.mark.real
def test_real_yellow_recordings_are_interleaved_not_duplicates() -> None:
    bundle = _require_yellow()
    reader = ChemStationMSReader(bundle)
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()

    scan_rt = np.array([s.retention_time / 60.0 for s in spectra
                        if s.metadata.get("source_file") == "data.ms"])
    sim_rt = np.array([s.retention_time / 60.0 for s in spectra
                      if s.metadata.get("source_file") == "dataSim.ms"])

    # The two channels cover overlapping RT windows: SIM and Scan were
    # acquired simultaneously, not duplicated copies of one trace.
    assert scan_rt.min() > sim_rt.min()
    assert sim_rt.max() > scan_rt.max()
    inside = np.mean((sim_rt >= scan_rt.min()) & (sim_rt <= scan_rt.max()))
    assert inside > 0.95
    # Peak lists differ in width: Scan is a full-range spectrum, SIM two ions.
    scan_widths = {len(s.mz_array) for s in spectra
                   if s.metadata.get("source_file") == "data.ms"}
    sim_widths = {len(s.mz_array) for s in spectra
                  if s.metadata.get("source_file") == "dataSim.ms"}
    assert sim_widths == {2}
    assert max(scan_widths) > 100


@pytest.mark.real
def test_real_yellow_matches_rainbow_oracle_per_channel() -> None:
    rb = _rainbow_oracle()
    bundle = _require_yellow()
    if rb is None:
        pytest.skip("rainbow oracle absent")

    dd = rb.read(str(bundle), hrms=False)
    oracle = {f.name: f for f in dd.datafiles}

    reader = ChemStationMSReader(bundle)
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()

    for name, ref in YELLOW_REF.items():
        of = oracle[name]
        o_data = np.asarray(of.data)
        o_rt = np.asarray(of.xlabels)
        o_y = np.asarray(of.ylabels)
        group = [s for s in spectra if s.metadata.get("source_file") == name]
        assert len(group) == o_data.shape[0] == ref["n_scans"]

        our_rt = np.array([s.retention_time / 60.0 for s in group])
        np.testing.assert_allclose(our_rt, o_rt, atol=1e-6)

        our_sum = np.array([float(s.intensity_array.sum()) for s in group])
        o_sum = o_data.sum(axis=1)
        assert int(np.argmax(our_sum)) == ref["tic_max_index"]
        np.testing.assert_allclose(our_sum.max(), ref["tic_max"], rtol=0.05)
        np.testing.assert_allclose(our_sum.sum(), ref["tic_total"], rtol=0.05)

        bad = 0
        for i, spec in enumerate(group):
            ours = nominal_bins(spec.mz_array, spec.intensity_array)
            ref_row = dict(zip(o_y.tolist(), o_data[i].tolist()))
            for k in set(ours) | set(ref_row):
                a, b = ours.get(k, 0.0), ref_row.get(k, 0.0)
                if a == 0 and b == 0:
                    continue
                if abs(a - b) / max(b, 1) > 0.05:
                    bad += 1
        assert bad == 0


# --------------------------------------------------------------------------- #
# Documented routing / metadata gaps (expected to fail until fixed)
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_open_raw_directory_reaches_chemstation_legacy_reader() -> None:
    # A bundle that carries both an AcqData/ copy and legacy .ms recordings
    # must still open through the ChemStation path when the native .ms files
    # are present; the two recordings stay reachable through one reader.
    from agilent_raw import open_raw  # noqa: WPS433

    bundle = _require_yellow()
    reader = open_raw(str(bundle))
    try:
        spectra = list(reader.iter_spectra())
        assert len(spectra) == 2616
        assert type(reader).__name__ == "ChemStationMSReader"
    finally:
        reader.close()


@pytest.mark.xfail(
    reason="ChemStation reader labels the recording source metadata "
           "'source_file'; the manifest/test selector splits on "
           "'native_file'. Standardize one key. See audit G3.",
    strict=False,
)
@pytest.mark.real
def test_source_recording_metadata_key_matches_manifest_selector() -> None:
    bundle = _require_yellow()
    reader = ChemStationMSReader(bundle)
    try:
        spectra = list(reader.iter_spectra())
    finally:
        reader.close()
    for spec in spectra:
        assert spec.metadata.get("native_file") == spec.metadata.get("source_file")
