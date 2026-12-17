"""Focused tests for the ABF1 chromatographic writer.

Checks: ABF1 magic, on-disk layout, sample-rate / channel-name / unit
mapping, optional pyABF roundtrip, and the rejection paths for spectra and
invalid grids. Run with ``pytest tests/test_abf_writer.py`` from the repo
root; the test bootstraps ``src/`` onto ``sys.path`` itself.
"""
from __future__ import annotations

import io
import json
import struct
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from typing import Any

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agilent_raw.exceptions import FormatError, UnsupportedFormatError
from agilent_raw.models import Chromatogram, Spectrum
from agilent_raw.writers import abf as abf_writer
from agilent_raw.writers.abf import write_abf

# ABF1 header offsets mirrored from agilent_raw.writers.abf.
_OFF_SIGNATURE = 0
_OFF_ACTUAL_ACQ_LENGTH = 10
_OFF_NUM_CHANNELS = 120
_OFF_SAMPLE_INTERVAL = 122
_OFF_CHANNEL_NAME = 442
_OFF_CHANNEL_UNITS = 602
_OFF_FILE_COMMENT_NEW = 5154
_BLOCK_BYTES = 512
_HEADER_BLOCKS = 12


def _channel(
    cid: str,
    kind: str,
    n: int = 120,
    dt: float = 0.01,
    scale: float = 100.0,
    unit: str | None = None,
    seed: int = 0,
) -> Chromatogram:
    times = np.arange(n, dtype=np.float64) * dt
    rng = np.random.default_rng(seed)
    intensities = scale * np.sin(2 * np.pi * 3 * times) + scale * 0.5
    intensities = intensities + rng.normal(0, scale * 0.01, n)
    metadata = {"unit": unit} if unit else {}
    return Chromatogram(
        id=cid,
        times=times,
        intensities=intensities,
        kind=kind,
        metadata=metadata,
    )


def _read_header_field(raw: bytes, fmt: str, offset: int):
    # ABF1 is a little-endian container; pin the byte order explicitly.
    if fmt[0] not in "<>!=":
        fmt = "<" + fmt
    return struct.unpack(fmt, raw[offset:offset + struct.calcsize(fmt)])[0]


def test_writes_abf1_magic_and_layout(tmp_path: Path) -> None:
    channels = [_channel("TIC", "TIC"), _channel("UV254", "UV", seed=1)]
    out = tmp_path / "trace.abf"

    count = write_abf(channels, out)

    assert count == 2
    raw = out.read_bytes()
    # ABF1 magic is "ABF " (4th byte 0x20), not "ABF2".
    assert raw[0:3] == b"ABF"
    assert raw[3] == 0x20
    assert raw[3:4] != b"2"

    n_points = channels[0].times.shape[0]
    aggregate = 2 * n_points
    assert _read_header_field(raw, "i", _OFF_ACTUAL_ACQ_LENGTH) == aggregate
    assert _read_header_field(raw, "h", _OFF_NUM_CHANNELS) == 2

    data_bytes = aggregate * 2  # int16
    data_blocks = int(np.ceil(data_bytes / _BLOCK_BYTES))
    assert len(raw) == (_HEADER_BLOCKS + data_blocks) * _BLOCK_BYTES


def test_channel_names_units_and_sample_rate(tmp_path: Path) -> None:
    tic = _channel("TIC", "TIC", unit="counts")
    uv = _channel("UV254", "UV", unit="mAU")
    out = tmp_path / "named.abf"

    write_abf([tic, uv], out, sampling_rate=100.0)
    raw = out.read_bytes()

    names = [
        _read_header_field(raw, "10s", _OFF_CHANNEL_NAME + ch * 10).decode().strip()
        for ch in range(2)
    ]
    units = [
        _read_header_field(raw, "8s", _OFF_CHANNEL_UNITS + ch * 8).decode().strip()
        for ch in range(2)
    ]
    assert names == ["TIC", "UV254"]
    assert units == ["counts", "mAU"]

    interval_us = _read_header_field(raw, "f", _OFF_SAMPLE_INTERVAL)
    # Stored interval is per-channel period scaled by channel count.
    sample_rate = 1e6 / interval_us / 2
    assert sample_rate == pytest.approx(100.0, rel=1e-3)


def test_pyabf_roundtrip(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader not installed")
    tic = _channel("TIC", "TIC", scale=100.0)
    uv = _channel("UV254", "UV", scale=200.0, seed=1)
    out = tmp_path / "roundtrip.abf"

    write_abf([tic, uv], out)
    abf = pyabf.ABF(str(out))

    assert abf.channelCount == 2
    assert abf.dataRate == pytest.approx(100.0, rel=1e-3)
    assert abf.adcNames == ["TIC", "UV254"]
    assert abf.adcUnits == ["counts", "mAU"]

    for ch, expected in enumerate((tic.intensities, uv.intensities)):
        abf.setSweep(0, ch)
        # int16 quantization: allow one LSB-scale tolerance per channel.
        assert abf.sweepY.shape == expected.shape
        assert np.allclose(abf.sweepY, expected, rtol=0.02, atol=0.5)


def test_writes_to_stream_without_closing() -> None:
    stream = io.BytesIO()
    count = write_abf([_channel("TIC", "TIC")], stream)

    assert count == 1
    assert not stream.closed
    payload = stream.getvalue()
    assert payload[0:4] == b"ABF "


def test_rejects_spectrum_payload() -> None:
    spectrum = Spectrum(
        scan_id="scan1",
        index=0,
        retention_time=1.0,
        mz_array=np.array([100.0, 200.0]),
        intensity_array=np.array([10.0, 20.0]),
    )

    with pytest.raises(UnsupportedFormatError, match="m/z spectrum"):
        write_abf([spectrum], "/tmp/should-not-exist.abf")
    with pytest.raises(UnsupportedFormatError, match="mzML"):
        write_abf([spectrum], "/tmp/should-not-exist.abf")


def test_rejects_empty_input() -> None:
    with pytest.raises(FormatError, match="No chromatograms"):
        write_abf([], "/tmp/empty.abf")


def test_rejects_unequal_channel_lengths(tmp_path: Path) -> None:
    short = _channel("TIC", "TIC", n=80)
    long = _channel("UV254", "UV", n=120, seed=1)
    with pytest.raises(FormatError, match="points but channel 0"):
        write_abf([short, long], tmp_path / "mismatch.abf")


def test_rejects_non_uniform_grid(tmp_path: Path) -> None:
    times = np.arange(120, dtype=np.float64) * 0.01
    times[40] += 0.001  # break equal spacing while staying monotonic
    bad = Chromatogram(
        id="TIC", times=times, intensities=np.ones_like(times), kind="TIC"
    )
    with pytest.raises(FormatError, match="not equally spaced"):
        write_abf([bad], tmp_path / "irregular.abf")


def test_rejects_sampling_rate_inconsistent_with_grid(tmp_path: Path) -> None:
    channel = _channel("TIC", "TIC")  # 100 Hz grid
    with pytest.raises(FormatError, match="inconsistent with the time grid"):
        write_abf([channel], tmp_path / "rate.abf", sampling_rate=500.0)


def test_rejects_too_many_channels(tmp_path: Path) -> None:
    channels = [_channel(f"CH{i}", "TIC", seed=i) for i in range(17)]
    with pytest.raises(FormatError, match="at most 16"):
        write_abf(channels, tmp_path / "many.abf")


def test_kind_default_unit_mapping(tmp_path: Path) -> None:
    channels = [
        _channel("TIC", "TIC"),
        _channel("BPC", "BPC", seed=1),
        _channel("FLD", "FLD", seed=2),
    ]
    out = tmp_path / "units.abf"
    write_abf(channels, out)
    raw = out.read_bytes()
    units = [
        _read_header_field(raw, "8s", _OFF_CHANNEL_UNITS + ch * 8).decode().strip()
        for ch in range(3)
    ]
    assert units == ["counts", "counts", "counts"]


# --------------------------------------------------------------------------- #
# Resample mode
# --------------------------------------------------------------------------- #


def _sidecar_report(out: Path) -> dict[str, Any]:
    return json.loads(Path(str(out) + ".json").read_text(encoding="utf-8"))


def _channel_on_grid(
    cid: str,
    kind: str,
    times: np.ndarray,
    scale: float = 100.0,
    seed: int = 0,
) -> Chromatogram:
    rng = np.random.default_rng(seed)
    intensities = scale * np.sin(2 * np.pi * 3 * times) + scale * 0.5
    intensities = intensities + rng.normal(0, scale * 0.01, times.size)
    return Chromatogram(id=cid, times=times, intensities=intensities, kind=kind)


def test_resample_aligns_different_grids_and_writes_sidecar(tmp_path: Path) -> None:
    t0 = np.arange(50, dtype=np.float64) * 0.02
    t1 = np.arange(100, dtype=np.float64) * 0.01
    channels = [
        _channel_on_grid("TIC", "TIC", t0, seed=0),
        _channel_on_grid("UV254", "UV", t1, seed=1),
    ]
    out = tmp_path / "res.abf"

    count = write_abf(channels, out, resample=True, num_points=101)

    assert count == 2
    report = _sidecar_report(out)
    assert report["resampled"] is True
    assert report["interpolation"] == "linear"
    assert report["lossy"] is True
    assert report["raw_intensities"] is False
    assert report["quantization"]["format"] == "signed 16-bit integer (int16)"
    assert report["target_grid"]["num_points"] == 101
    assert report["target_grid"]["t_start"] == pytest.approx(0.0)
    assert report["target_grid"]["t_end"] == pytest.approx(0.99)
    assert [c["source_points"] for c in report["channels"]] == [50, 100]
    assert [c["target_points"] for c in report["channels"]] == [101, 101]
    for ch in report["channels"]:
        assert ch["max_abs_quantization_error"] >= 0.0
        assert ch["near_zero_rounding_count"] >= 0

    raw = out.read_bytes()
    assert _read_header_field(raw, "i", _OFF_ACTUAL_ACQ_LENGTH) == 2 * 101
    assert _read_header_field(raw, "h", _OFF_NUM_CHANNELS) == 2


def test_resample_by_sampling_rate_marks_oversampled(tmp_path: Path) -> None:
    times = np.arange(21, dtype=np.float64) * 0.05  # 20 Hz source, span 1.0 s
    channel = _channel_on_grid("TIC", "TIC", times)
    out = tmp_path / "rate.abf"

    write_abf([channel], out, resample=True, sampling_rate=100.0)

    report = _sidecar_report(out)
    assert report["target_grid"]["sample_rate_hz"] == pytest.approx(100.0, rel=1e-3)
    assert report["channels"][0]["oversampled"] is True
    assert report["channels"][0]["source_points"] == 21


def test_resample_both_parameters_consistent(tmp_path: Path) -> None:
    times = np.linspace(0.0, 1.0, 100, dtype=np.float64)
    channel = _channel_on_grid("TIC", "TIC", times)
    out = tmp_path / "both.abf"

    write_abf([channel], out, resample=True, num_points=101, sampling_rate=100.0)
    report = _sidecar_report(out)
    assert report["target_grid"]["num_points"] == 101


def test_resample_rejects_rate_points_disagreement(tmp_path: Path) -> None:
    times = np.arange(100, dtype=np.float64) * 0.01
    channel = _channel_on_grid("TIC", "TIC", times)
    with pytest.raises(FormatError, match="disagree"):
        write_abf(
            [channel],
            tmp_path / "disagree.abf",
            resample=True,
            num_points=51,
            sampling_rate=100.0,
        )


def test_resample_requires_target_specification(tmp_path: Path) -> None:
    channel = _channel_on_grid("TIC", "TIC", np.arange(20) * 0.05)
    with pytest.raises(FormatError, match="requires sampling_rate"):
        write_abf([channel], tmp_path / "nospec.abf", resample=True)


def test_resample_rejects_non_finite_source(tmp_path: Path) -> None:
    times = np.arange(10, dtype=np.float64) * 0.1
    intensities = np.ones(10)
    intensities[3] = np.nan
    bad = types.SimpleNamespace(
        id="TIC", times=times, intensities=intensities, kind="TIC", metadata={}
    )
    with pytest.raises(FormatError, match="non-finite"):
        write_abf([bad], tmp_path / "nan.abf", resample=True, num_points=20)


def test_resample_rejects_single_point(tmp_path: Path) -> None:
    bad = types.SimpleNamespace(
        id="TIC",
        times=np.array([0.5]),
        intensities=np.array([1.0]),
        kind="TIC",
        metadata={},
    )
    with pytest.raises(FormatError, match="single point"):
        write_abf([bad], tmp_path / "single.abf", resample=True, num_points=10)


def test_strict_rejects_single_point_trace(tmp_path: Path) -> None:
    one = Chromatogram(
        id="TIC",
        times=np.array([0.5]),
        intensities=np.array([1.0]),
        kind="TIC",
    )
    with pytest.raises(FormatError, match="single point"):
        write_abf([one], tmp_path / "single_strict.abf")


def test_resample_edge_hold_is_flagged(tmp_path: Path) -> None:
    wide = _channel_on_grid("TIC", "TIC", np.linspace(0.0, 1.0, 100))
    short_times = np.arange(16, dtype=np.float64) * 0.05 + 0.2  # 0.20..0.95
    short = _channel_on_grid("UV254", "UV", short_times, seed=1)
    out = tmp_path / "edge.abf"

    write_abf([wide, short], out, resample=True, num_points=101)
    report = _sidecar_report(out)
    assert report["channels"][1]["edge_hold"] is True
    assert report["channels"][1]["source_start"] == pytest.approx(0.2)
    assert report["channels"][1]["source_end"] == pytest.approx(0.95)


def test_strict_sidecar_marks_quantized_lossy_non_raw(tmp_path: Path) -> None:
    channel = _channel_on_grid("TIC", "TIC", np.arange(40) * 0.01)
    out = tmp_path / "strict.abf"

    write_abf([channel], out)
    report = _sidecar_report(out)
    # Strict = no resampling, but int16 quantization still applies, so the
    # trace is lossy and not raw in either mode.
    assert report["resampled"] is False
    assert report["lossy"] is True
    assert report["raw_intensities"] is False
    assert report["interpolation"] is None
    assert report["quantization"]["format"] == "signed 16-bit integer (int16)"

    ch = report["channels"][0]
    assert "max_abs_quantization_error" in ch
    assert "near_zero_rounding_count" in ch
    assert ch["clipped_samples"] == 0
    # Non-clipped quantization error stays within half an LSB.
    scale = report["scaling"]["instrument_scale_factor"][0]
    lsb = 10.0 / (32768.0 * scale)
    assert ch["max_abs_quantization_error"] <= 0.5 * lsb + 1e-12
    assert report["scaling"]["clipped_samples"][0] == 0


def test_near_zero_collapse_is_reported_per_channel(tmp_path: Path) -> None:
    times = np.arange(10, dtype=np.float64) * 0.1
    tiny = Chromatogram(
        id="TIC",
        times=times,
        intensities=np.full(10, 1e-7),
        kind="TIC",
    )
    out = tmp_path / "tiny.abf"
    write_abf([tiny], out)

    report = _sidecar_report(out)
    ch = report["channels"][0]
    # Every sub-LSB sample rounds to integer zero; reconstruction is zero,
    # so the quantization error equals the original tiny physical value.
    assert ch["near_zero_rounding_count"] == 10
    assert ch["max_abs_quantization_error"] == pytest.approx(1e-7, rel=1e-6)
    assert report["lossy"] is True
    assert report["raw_intensities"] is False


def test_strict_rejects_shifted_same_length_grid(tmp_path: Path) -> None:
    t_a = np.arange(40, dtype=np.float64) * 0.01
    t_b = t_a + 0.001
    channels = [
        _channel_on_grid("TIC", "TIC", t_a),
        _channel_on_grid("UV254", "UV", t_b, seed=1),
    ]
    with pytest.raises(FormatError, match="differ from channel 0"):
        write_abf(channels, tmp_path / "shifted.abf")


def test_resample_pyabf_roundtrip(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader not installed")
    t0 = np.linspace(0.0, 1.0, 50)
    t1 = np.linspace(0.0, 1.0, 100)
    channels = [
        _channel_on_grid("TIC", "TIC", t0, scale=100.0),
        _channel_on_grid("UV254", "UV", t1, scale=200.0, seed=1),
    ]
    out = tmp_path / "res_roundtrip.abf"
    write_abf(channels, out, resample=True, num_points=101)

    abf = pyabf.ABF(str(out))
    assert abf.channelCount == 2
    assert abf.dataRate == pytest.approx(100.0, rel=1e-3)
    for ch in range(2):
        abf.setSweep(0, ch)
        assert abf.sweepY.shape == (101,)
        assert np.all(np.isfinite(abf.sweepY))


def test_extreme_range_records_clipping(tmp_path: Path) -> None:
    times = np.arange(20, dtype=np.float64) * 0.05
    huge = Chromatogram(
        id="BIG", times=times, intensities=np.full(times.size, 1e12), kind="TIC"
    )
    out = tmp_path / "huge.abf"
    write_abf([huge], out, resample=True, num_points=20)

    report = _sidecar_report(out)
    assert report["scaling"]["clipped_samples"][0] > 0
    assert report["channels"][0]["clipped_samples"] > 0


def test_header_fields_are_little_endian(tmp_path: Path) -> None:
    channel = _channel_on_grid("TIC", "TIC", np.arange(40) * 0.01)
    out = tmp_path / "endian.abf"
    write_abf([channel], out)
    raw = out.read_bytes()

    # int16 channel count = 1 -> LE bytes 01 00 (not 00 01).
    assert raw[_OFF_NUM_CHANNELS:_OFF_NUM_CHANNELS + 2] == b"\x01\x00"
    # int32 aggregate length = 40 -> LE bytes 28 00 00 00.
    assert raw[_OFF_ACTUAL_ACQ_LENGTH:_OFF_ACTUAL_ACQ_LENGTH + 4] == (40).to_bytes(
        4, "little"
    )


def _read_comment(raw: bytes, offset: int, width: int = 128) -> str:
    return (
        raw[offset:offset + width]
        .split(b"\x00")[0]
        .decode("ascii", errors="replace")
        .strip()
    )


def test_resample_commits_paired_main_and_sidecar(tmp_path: Path) -> None:
    t0 = np.linspace(0.0, 1.0, 50)
    t1 = np.linspace(0.0, 1.0, 100)
    channels = [
        _channel_on_grid("TIC", "TIC", t0),
        _channel_on_grid("UV254", "UV", t1, seed=1),
    ]
    out = tmp_path / "paired.abf"
    write_abf(channels, out, resample=True, num_points=101)

    sidecar = Path(str(out) + ".json")
    assert out.is_file()
    assert sidecar.is_file()

    report = _sidecar_report(out)
    assert report["sidecar"] == sidecar.name
    comment = _read_comment(out.read_bytes(), _OFF_FILE_COMMENT_NEW)
    assert "lossy" in comment
    assert "not raw" in comment
    assert "int16 quantized" in comment
    assert sidecar.name in comment

    leftovers = [p.name for p in tmp_path.iterdir() if ".tmp." in p.name]
    assert leftovers == []


def test_strict_header_marks_quantized_lossy_non_raw(tmp_path: Path) -> None:
    channel = _channel_on_grid("TIC", "TIC", np.arange(40) * 0.01)
    out = tmp_path / "strict_comment.abf"
    write_abf([channel], out)

    comment = _read_comment(out.read_bytes(), _OFF_FILE_COMMENT_NEW)
    assert "int16 quantized" in comment
    assert "lossy" in comment
    assert "not raw" in comment
    assert "no resampling" in comment
    report = _sidecar_report(out)
    assert report["raw_intensities"] is False
    assert report["lossy"] is True
    assert report["sidecar"] is not None
    assert report["sidecar"] in comment


def test_failed_main_commit_rolls_back_sidecar_and_temps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t0 = np.linspace(0.0, 1.0, 50)
    t1 = np.linspace(0.0, 1.0, 100)
    channels = [
        _channel_on_grid("TIC", "TIC", t0),
        _channel_on_grid("UV254", "UV", t1, seed=1),
    ]
    out = tmp_path / "rollback.abf"
    sidecar = Path(str(out) + ".json")

    real_replace = abf_writer.os.replace

    def fake_replace(src: Any, dst: Any) -> Any:
        if Path(dst) == out:
            raise OSError("simulated main commit failure")
        return real_replace(src, dst)

    monkeypatch.setattr(abf_writer.os, "replace", fake_replace)

    with pytest.raises(OSError, match="simulated main commit failure"):
        write_abf(channels, out, resample=True, num_points=101)

    assert not out.exists()
    assert not sidecar.exists()
    leftovers = [p.name for p in tmp_path.iterdir() if ".tmp." in p.name]
    assert leftovers == []
