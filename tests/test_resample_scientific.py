"""Independent second red-team: ABF resample and convert sidecar pairing.

Scope (this file only; src/, notebooks and other tests are not modified)
---------------------------------------------------------------------------
Attack surface:

* **Strict default** — without ``resample=True`` the writer must reject any
  non-uniform, shifted, mismatched, single-point, non-monotonic, empty or
  non-finite trace. Interpolation may only happen when resampling is explicit.
* **Resample mode** — a common equally spaced target grid is built from the
  union of source spans; ``sampling_rate`` and ``num_points`` must agree when
  both are given; per-channel coverage (``edge_hold``) and oversampling are
  flagged in the sidecar; clipped int16 samples are recorded.
* **Sidecar provenance** — both strict and resampled exports are marked
  lossy/non-raw because of signed-int16 quantization; resampled exports
  additionally carry the linear interpolation marker. The ABF1 header
  comment carries the mode marker.
* **Convert pipeline** — through :func:`agilent_raw.convert` the final ABF and
  its sidecar JSON land as a pair; failures leave neither a staged main file,
  nor a staged sidecar, nor a promoted-but-orphaned report.
* **Readback** — pyabf reads the written traces back; quantization deviation
  is bounded by a small number of int16 steps.

Provenance records
-------------------
The sidecar report and the ABF header comment reference the final sidecar
file that sits beside the final ABF; through ``convert`` the pipeline hands
the writer the final sidecar path, so no staged ``.partial.json`` name leaks
into the committed record. A caller-supplied explicit ``sidecar`` option is
honored as-is.

Bootstrap: this file adds ``src/`` to ``sys.path`` itself, like the other
writer tests.
"""
from __future__ import annotations

import json
import struct
import sys
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.exceptions import FormatError  # noqa: E402
from agilent_raw.models import (  # noqa: E402
    Chromatogram,
    RunMetadata,
    Spectrum,
)
from agilent_raw import registry  # noqa: E402

convert_mod = import_module("agilent_raw.convert")  # noqa: E402
from agilent_raw.writers import abf as abf_writer  # noqa: E402
from agilent_raw.writers.abf import write_abf  # noqa: E402

# ABF1 fixed-header offsets (mirrored from src/agilent_raw/writers/abf.py).
_OFF_NUM_CHANNELS = 120
_OFF_SAMPLES_PER_EPISODE = 138
_OFF_FILE_COMMENT_NEW = 5154
_HEADER_BYTES = abf_writer._HEADER_BLOCKS * abf_writer._BLOCK_BYTES

# Quantization: ADC range 10 V, signed 16-bit resolution 32768.
_ADC_RANGE = 10.0
_ADC_RESOLUTION = 32768


# --------------------------------------------------------------------------- #
# Fixtures and helpers
# --------------------------------------------------------------------------- #


def _times(n: int, dt: float = 0.01, start: float = 0.0) -> np.ndarray:
    return start + np.arange(n, dtype=np.float64) * dt


def _chrom(
    cid: str,
    times: np.ndarray,
    scale: float = 100.0,
    kind: str = "TIC",
    seed: int = 0,
    metadata: dict[str, Any] | None = None,
) -> Chromatogram:
    rng = np.random.default_rng(seed)
    phase = 2 * np.pi * 3 * times
    intensities = scale * np.sin(phase) + scale * 0.5
    intensities = intensities + rng.normal(0, scale * 0.01, times.size)
    return Chromatogram(
        id=cid,
        times=np.asarray(times, dtype=np.float64),
        intensities=intensities,
        kind=kind,
        metadata=metadata or {},
    )


def _raw_channel(
    cid: str,
    times: np.ndarray,
    intensities: np.ndarray,
    kind: str = "TIC",
) -> SimpleNamespace:
    """Bypass the model constructor to reach writer-level validation."""
    return SimpleNamespace(
        id=cid,
        times=np.asarray(times, dtype=np.float64),
        intensities=np.asarray(intensities, dtype=np.float64),
        kind=kind,
        metadata={},
    )


def _report(out: Path) -> dict[str, Any]:
    return json.loads(Path(str(out) + ".json").read_text(encoding="utf-8"))


def _comment(raw: bytes) -> str:
    return (
        raw[_OFF_FILE_COMMENT_NEW:_OFF_FILE_COMMENT_NEW + 128]
        .split(b"\x00")[0]
        .decode("ascii", errors="replace")
        .strip()
    )


def _header(raw: bytes, fmt: str, offset: int) -> Any:
    if fmt[0] not in "<>!=":
        fmt = "<" + fmt
    return struct.unpack(fmt, raw[offset:offset + struct.calcsize(fmt)])[0]


def _partials(directory: Path) -> list[Path]:
    return [p for p in directory.glob(".*.partial*")]


class _FakeReader(RawReader):
    """Reader double for the convert pipeline, recording lifecycle."""

    def __init__(
        self,
        source: Any,
        *,
        chroms: list[Chromatogram] | None = None,
        spectra: list[Spectrum] | None = None,
        **options: Any,
    ) -> None:
        self.source = Path(source)
        self._chroms = list(chroms or [])
        self._spectra = list(spectra or [])
        self.closed = False
        self.options = options

    @property
    def metadata(self) -> RunMetadata:
        return RunMetadata(
            source=self.source,
            format_name="fake",
            instrument=None,
            acquisition_time=None,
            scan_count=len(self._spectra),
            extra={},
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        yield from self._spectra

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        yield from self._chroms

    def close(self) -> None:
        self.closed = True


def _install_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    *,
    chroms: list[Chromatogram] | None = None,
    spectra: list[Spectrum] | None = None,
    writer: Any = write_abf,
) -> _FakeReader:
    reader = _FakeReader("fake.d", chroms=chroms, spectra=spectra)

    def factory(path: Any, **kw: Any) -> _FakeReader:
        reader.options = kw
        return reader

    monkeypatch.setattr(registry, "open_raw", factory)
    monkeypatch.setattr(convert_mod, "_load_writer", lambda m, f: writer)
    return reader


def _spec(index: int, rt: float | None = None) -> Spectrum:
    return Spectrum(
        scan_id=str(index),
        index=index,
        retention_time=1.0 + index if rt is None else rt,
        mz_array=[100.0, 200.0],
        intensity_array=[10.0, 20.0],
    )


# --------------------------------------------------------------------------- #
# A. Strict default: reject anything that is not one shared uniform grid
# --------------------------------------------------------------------------- #


def test_strict_rejects_non_uniform_grid(tmp_path: Path) -> None:
    times = _times(40, 0.01)
    times[20] += 0.002  # monotonic, but no longer equally spaced
    with pytest.raises(FormatError, match="not equally spaced"):
        write_abf([_chrom("TIC", times)], tmp_path / "irregular.abf")


def test_strict_rejects_two_channels_on_different_grids(tmp_path: Path) -> None:
    a = _chrom("TIC", _times(40, 0.01))
    b = _chrom("UV", _times(80, 0.005), seed=1, kind="UV")
    with pytest.raises(FormatError, match="share one grid|differ from channel 0"):
        write_abf([a, b], tmp_path / "mixed.abf")


def test_strict_rejects_shifted_same_length_grid(tmp_path: Path) -> None:
    a = _chrom("TIC", _times(40, 0.01))
    b = _chrom("UV", _times(40, 0.01, start=0.001), seed=1, kind="UV")
    with pytest.raises(FormatError, match="differ from channel 0"):
        write_abf([a, b], tmp_path / "shifted.abf")


def test_strict_rejects_mismatched_channel_lengths(tmp_path: Path) -> None:
    a = _chrom("TIC", _times(30, 0.01))
    b = _chrom("UV", _times(40, 0.01), seed=1, kind="UV")
    with pytest.raises(FormatError, match="points but channel 0"):
        write_abf([a, b], tmp_path / "lengths.abf")


def test_strict_rejects_single_point_trace(tmp_path: Path) -> None:
    one = _raw_channel("TIC", np.array([0.5]), np.array([1.0]))
    with pytest.raises(FormatError, match="single point"):
        write_abf([one], tmp_path / "single.abf")


@pytest.mark.parametrize("mode", ["strict", "resample"])
def test_rejects_duplicated_and_descending_times(
    tmp_path: Path, mode: str
) -> None:
    duplicate = _raw_channel(
        "TIC", np.array([0.0, 0.01, 0.01, 0.03]), np.ones(4)
    )
    descending = _raw_channel(
        "TIC", np.array([0.03, 0.02, 0.01, 0.0]), np.ones(4)
    )
    kwargs: dict[str, Any] = {}
    if mode == "resample":
        kwargs.update(resample=True, num_points=10)
    for channel in (duplicate, descending):
        with pytest.raises(FormatError, match="strictly increasing|equally spaced"):
            write_abf([channel], tmp_path / f"{mode}-order.abf", **kwargs)


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
@pytest.mark.parametrize("field", ["intensities", "times"])
def test_rejects_non_finite_values(
    tmp_path: Path, value: float, field: str
) -> None:
    times = _times(10, 0.1)
    intensities = np.ones(10)
    if field == "intensities":
        intensities[3] = value
    else:
        times[3] = value
    channel = _raw_channel("TIC", times, intensities)
    with pytest.raises(FormatError, match="non-finite"):
        write_abf([channel], tmp_path / "nonfinite.abf")


def test_strict_sidecar_marks_quantized_lossy_non_raw_and_header_comment(
    tmp_path: Path,
) -> None:
    channel = _chrom("TIC", _times(40, 0.01))
    out = tmp_path / "strict.abf"
    write_abf([channel], out)

    report = _report(out)
    assert report["resampled"] is False
    # Strict means no resampling; int16 quantization still makes it lossy
    # and non-raw in this mode too.
    assert report["lossy"] is True
    assert report["raw_intensities"] is False
    assert report["interpolation"] is None
    assert report["quantization"]["format"] == "signed 16-bit integer (int16)"
    ch = report["channels"][0]
    assert "max_abs_quantization_error" in ch
    assert "near_zero_rounding_count" in ch

    comment = _comment(out.read_bytes())
    assert "int16 quantized" in comment
    assert "lossy" in comment
    assert "not raw" in comment
    assert "no resampling" in comment
    assert "resampled" not in comment


# --------------------------------------------------------------------------- #
# B. Resample: common grid, target specification, coverage and clipping
# --------------------------------------------------------------------------- #


def test_resample_aligns_different_grids_to_common_target(
    tmp_path: Path,
) -> None:
    t0 = _times(50, 0.02)
    t1 = _times(100, 0.01)
    channels = [
        _chrom("TIC", t0),
        _chrom("UV", t1, seed=1, kind="UV"),
    ]
    out = tmp_path / "res.abf"

    write_abf(channels, out, resample=True, num_points=101)

    report = _report(out)
    assert report["resampled"] is True
    assert report["lossy"] is True
    assert report["raw_intensities"] is False
    assert report["interpolation"] == "linear"

    grid = report["target_grid"]
    assert grid["num_points"] == 101
    assert grid["t_start"] == pytest.approx(0.0)
    assert grid["t_end"] == pytest.approx(t1[-1])
    assert [c["source_points"] for c in report["channels"]] == [50, 100]
    assert [c["target_points"] for c in report["channels"]] == [101, 101]


def test_resample_values_match_independent_linear_interpolation(
    tmp_path: Path,
) -> None:
    rng = np.random.default_rng(7)
    t0 = np.linspace(0.0, 1.0, 37)
    t1 = np.linspace(0.05, 0.95, 61)
    y0 = rng.normal(50.0, 10.0, t0.size)
    y1 = rng.normal(80.0, 20.0, t1.size)
    channels = [
        _raw_channel("TIC", t0, y0),
        _raw_channel("UV", t1, y1, kind="UV"),
    ]
    out = tmp_path / "interp.abf"
    write_abf(channels, out, resample=True, num_points=101)

    report = _report(out)
    target = np.linspace(
        report["target_grid"]["t_start"],
        report["target_grid"]["t_end"],
        report["target_grid"]["num_points"],
    )
    expected = [np.interp(target, t0, y0), np.interp(target, t1, y1)]

    raw = out.read_bytes()
    point_count = _header(raw, "i", _OFF_SAMPLES_PER_EPISODE)
    channel_count = _header(raw, "h", _OFF_NUM_CHANNELS)
    assert point_count == 101
    scale_factors = report["scaling"]["instrument_scale_factor"]
    for ch, exp in enumerate(expected):
        # Multiplexed layout: offset + (point * channel_count + channel) * 2.
        decoded = np.array([
            struct.unpack_from(
                "<h",
                raw,
                _HEADER_BYTES + (p * channel_count + ch) * 2,
            )[0]
            for p in range(point_count)
        ])
        value_scale = _ADC_RESOLUTION / _ADC_RANGE * scale_factors[ch]
        physical = decoded / value_scale
        assert np.allclose(physical, exp, rtol=0.02, atol=0.5)


def test_resample_rate_only_grid_covers_full_span(tmp_path: Path) -> None:
    times = _times(21, 0.05)  # 20 Hz source, 0 .. 1.0 s
    channel = _chrom("TIC", times)
    out = tmp_path / "rate.abf"

    write_abf([channel], out, resample=True, sampling_rate=100.0)

    report = _report(out)
    grid = report["target_grid"]
    assert grid["sample_rate_hz"] == pytest.approx(100.0, rel=1e-3)
    assert grid["t_start"] == pytest.approx(0.0)
    assert grid["t_end"] == pytest.approx(1.0, abs=1e-6)
    assert grid["num_points"] >= 2


def test_resample_rate_and_points_agree(tmp_path: Path) -> None:
    times = np.linspace(0.0, 1.0, 100)
    out = tmp_path / "both.abf"
    write_abf(
        [_chrom("TIC", times)],
        out,
        resample=True,
        num_points=101,
        sampling_rate=100.0,
    )
    assert _report(out)["target_grid"]["num_points"] == 101


def test_resample_rate_and_points_disagree_rejected(tmp_path: Path) -> None:
    times = _times(100, 0.01)
    with pytest.raises(FormatError, match="disagree"):
        write_abf(
            [_chrom("TIC", times)],
            tmp_path / "disagree.abf",
            resample=True,
            num_points=51,
            sampling_rate=100.0,
        )


def test_resample_requires_target_specification(tmp_path: Path) -> None:
    channel = _chrom("TIC", _times(20, 0.05))
    with pytest.raises(FormatError, match="requires sampling_rate"):
        write_abf([channel], tmp_path / "nospec.abf", resample=True)


@pytest.mark.parametrize("rate", [0.0, -5.0])
def test_resample_rejects_non_positive_rate(tmp_path: Path, rate: float) -> None:
    channel = _chrom("TIC", _times(20, 0.05))
    with pytest.raises(FormatError, match="positive"):
        write_abf(
            [channel], tmp_path / "rate.abf", resample=True, sampling_rate=rate
        )


@pytest.mark.parametrize("points", [1, 0, -3, 3.5, True])
def test_resample_rejects_invalid_num_points(
    tmp_path: Path, points: Any
) -> None:
    channel = _chrom("TIC", _times(20, 0.05))
    with pytest.raises(FormatError):
        write_abf(
            [channel],
            tmp_path / "points.abf",
            resample=True,
            num_points=points,  # type: ignore[arg-type]
        )


def test_oversampling_flag_set_when_target_step_is_smaller(
    tmp_path: Path,
) -> None:
    coarse = _times(21, 0.05)  # 20 Hz
    channel = _chrom("TIC", coarse)
    out = tmp_path / "oversample.abf"
    write_abf([channel], out, resample=True, sampling_rate=100.0)
    assert _report(out)["channels"][0]["oversampled"] is True

    out2 = tmp_path / "decimate.abf"
    write_abf([channel], out2, resample=True, sampling_rate=10.0)
    assert _report(out2)["channels"][0]["oversampled"] is False


def test_channels_on_different_spans_flag_edge_hold(tmp_path: Path) -> None:
    wide = _chrom("TIC", np.linspace(0.0, 1.0, 100))
    short_times = np.arange(16, dtype=np.float64) * 0.05 + 0.2  # 0.20..0.95
    short = _chrom("UV", short_times, seed=1, kind="UV")
    out = tmp_path / "span.abf"

    write_abf([wide, short], out, resample=True, num_points=101)

    report = _report(out)
    grid = report["target_grid"]
    assert grid["t_start"] == pytest.approx(0.0)
    assert grid["t_end"] == pytest.approx(1.0)
    assert report["channels"][0]["edge_hold"] is False
    assert report["channels"][1]["edge_hold"] is True
    assert report["channels"][1]["source_start"] == pytest.approx(0.2)
    assert report["channels"][1]["source_end"] == pytest.approx(0.95)


def test_extreme_intensities_are_clipped_and_recorded(tmp_path: Path) -> None:
    times = _times(20, 0.05)
    huge = _raw_channel("BIG", times, np.full(times.size, 1e12))
    tiny = _raw_channel("NEG", times, np.full(times.size, -1e12), kind="FID")
    out = tmp_path / "huge.abf"
    write_abf([huge, tiny], out, resample=True, num_points=20)

    report = _report(out)
    clipped = report["scaling"]["clipped_samples"]
    assert clipped[0] == times.size
    assert clipped[1] == times.size


def test_all_zero_channel_needs_no_clipping(tmp_path: Path) -> None:
    times = _times(20, 0.05)
    zero = _raw_channel("ZERO", times, np.zeros(times.size))
    out = tmp_path / "zero.abf"
    write_abf([zero], out)
    report = _report(out)
    assert report["scaling"]["clipped_samples"] == [0]


def test_resample_header_carries_lossy_marker_and_sidecar_name(
    tmp_path: Path,
) -> None:
    channels = [
        _chrom("TIC", _times(50, 0.02)),
        _chrom("UV", _times(100, 0.01), seed=1, kind="UV"),
    ]
    out = tmp_path / "marked.abf"
    write_abf(channels, out, resample=True, num_points=101)

    raw = out.read_bytes()
    assert raw[0:3] == b"ABF"
    assert raw[3] == 0x20  # ABF1, not ABF2
    comment = _comment(raw)
    assert "lossy" in comment
    assert "not raw" in comment
    assert out.name + ".json" in comment


# --------------------------------------------------------------------------- #
# C. Convert pipeline: paired commit, failure cleanup, derived TIC
# --------------------------------------------------------------------------- #


def test_convert_resample_pairs_final_abf_and_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroms = [
        _chrom("TIC", _times(50, 0.02)),
        _chrom("UV", _times(100, 0.01), seed=1, kind="UV"),
    ]
    reader = _install_pipeline(monkeypatch, chroms=chroms)
    destination = tmp_path / "run.abf"

    result = convert_mod.convert(
        "fake.d",
        destination,
        output_format="abf",
        writer_options={"resample": True, "num_points": 101},
    )

    assert reader.closed
    assert destination.exists()
    sidecar = Path(str(destination) + ".json")
    assert sidecar.exists(), "final ABF must ship beside its sidecar JSON"
    assert result.chromatograms_written == 2
    assert _partials(tmp_path) == []

    report = _report(destination)
    assert report["resampled"] is True
    assert report["lossy"] is True
    assert report["target_grid"]["num_points"] == 101


def test_convert_strict_pairs_final_abf_and_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroms = [_chrom("TIC", _times(40, 0.01))]
    reader = _install_pipeline(monkeypatch, chroms=chroms)
    destination = tmp_path / "strict.abf"

    convert_mod.convert("fake.d", destination, output_format="abf")

    assert reader.closed
    assert destination.exists()
    assert Path(str(destination) + ".json").exists()
    assert _partials(tmp_path) == []
    report = _report(destination)
    assert report["raw_intensities"] is False
    assert report["lossy"] is True
    assert report["quantization"]["format"] == "signed 16-bit integer (int16)"


def test_convert_rejects_non_uniform_without_resample_and_leaves_no_orphans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = _times(40, 0.01)
    times[20] += 0.002
    chroms = [_chrom("TIC", times)]
    reader = _install_pipeline(monkeypatch, chroms=chroms)
    destination = tmp_path / "run.abf"

    with pytest.raises(FormatError, match="not equally spaced"):
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert reader.closed
    assert not destination.exists()
    assert not Path(str(destination) + ".json").exists()
    assert _partials(tmp_path) == []


def test_convert_main_commit_failure_rolls_back_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroms = [_chrom("TIC", _times(40, 0.01))]
    _install_pipeline(monkeypatch, chroms=chroms)
    real_replace = convert_mod.os.replace

    def flaky_replace(src: Any, dst: Any) -> Any:
        if str(dst).endswith(".abf") and ".partial" not in str(dst):
            raise OSError("simulated main commit failure")
        return real_replace(src, dst)

    monkeypatch.setattr(convert_mod.os, "replace", flaky_replace)
    destination = tmp_path / "rollback.abf"

    with pytest.raises(OSError, match="main commit failure"):
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert not destination.exists()
    assert not Path(str(destination) + ".json").exists()
    assert _partials(tmp_path) == []


def test_convert_writer_failure_cleans_staged_main_and_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroms = [_chrom("TIC", _times(40, 0.01))]
    reader = _install_pipeline(monkeypatch, chroms=chroms)

    def boom_writer(items: Any, output: Any, **options: Any) -> int:
        Path(output).write_bytes(b"staged-main")
        raise RuntimeError("boom mid-write")

    monkeypatch.setattr(convert_mod, "_load_writer", lambda m, f: boom_writer)
    destination = tmp_path / "boom.abf"

    with pytest.raises(RuntimeError, match="boom"):
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert reader.closed
    assert not destination.exists()
    assert _partials(tmp_path) == []


def test_convert_derived_tic_pairs_output_when_no_native_chromatogram(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spectra = [_spec(i, rt=float(i) * 0.1) for i in range(20)]
    reader = _install_pipeline(monkeypatch, spectra=spectra)
    destination = tmp_path / "tic.abf"

    convert_mod.convert("fake.d", destination, output_format="abf")

    assert reader.closed
    assert destination.exists()
    sidecar = Path(str(destination) + ".json")
    assert sidecar.exists()
    report = _report(destination)
    assert report["channels"][0]["id"] == "TIC"
    assert report["channels"][0]["source_points"] == 20
    assert _partials(tmp_path) == []


def test_convert_explicit_sidecar_option_is_honored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroms = [_chrom("TIC", _times(40, 0.01))]
    _install_pipeline(monkeypatch, chroms=chroms)
    destination = tmp_path / "explicit.abf"
    explicit = tmp_path / "reports" / "trace.json"

    convert_mod.convert(
        "fake.d",
        destination,
        output_format="abf",
        writer_options={"sidecar": explicit},
    )

    assert destination.exists()
    assert explicit.exists()
    assert not Path(str(destination) + ".json").exists()
    assert _partials(tmp_path) == []


def test_convert_promoted_sidecar_names_final_file_not_staged_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroms = [
        _chrom("TIC", _times(50, 0.02)),
        _chrom("UV", _times(100, 0.01), seed=1, kind="UV"),
    ]
    _install_pipeline(monkeypatch, chroms=chroms)
    destination = tmp_path / "trace.abf"

    convert_mod.convert(
        "fake.d",
        destination,
        output_format="abf",
        writer_options={"resample": True, "num_points": 101},
    )

    sidecar = Path(str(destination) + ".json")
    report = _report(destination)
    # The record must point at the sidecar that actually sits beside the ABF.
    assert report["sidecar"] == sidecar.name
    comment = _comment(destination.read_bytes())
    assert f"sidecar={sidecar.name}" in comment


# --------------------------------------------------------------------------- #
# D. pyabf readback: quantization deviation stays within a few int16 steps
# --------------------------------------------------------------------------- #


def _quantization_step(scale_factor: float) -> float:
    return _ADC_RANGE / (_ADC_RESOLUTION * scale_factor)


def test_pyabf_strict_roundtrip_error_is_bounded(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader absent")
    channel = _chrom("TIC", _times(40, 0.01), scale=100.0)
    out = tmp_path / "strict_rt.abf"
    write_abf([channel], out)

    abf = pyabf.ABF(str(out))
    abf.setSweep(0, 0)
    expected = channel.intensities
    assert abf.sweepY.shape == expected.shape

    report = _report(out)
    step = _quantization_step(report["scaling"]["instrument_scale_factor"][0])
    diff = np.abs(abf.sweepY - expected)
    assert float(np.max(diff)) <= 3.0 * step, (
        f"strict readback deviates {float(np.max(diff)):.3g} > 3 steps "
        f"({step:.3g})"
    )


def test_pyabf_resample_roundtrip_matches_interpolation_within_bounds(
    tmp_path: Path,
) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader absent")
    t0 = np.linspace(0.0, 1.0, 37)
    t1 = np.linspace(0.05, 0.95, 61)
    rng = np.random.default_rng(11)
    y0 = rng.normal(50.0, 10.0, t0.size)
    y1 = rng.normal(80.0, 20.0, t1.size)
    channels = [_raw_channel("TIC", t0, y0), _raw_channel("UV", t1, y1, kind="UV")]
    out = tmp_path / "res_rt.abf"
    write_abf(channels, out, resample=True, num_points=101)

    report = _report(out)
    target = np.linspace(
        report["target_grid"]["t_start"],
        report["target_grid"]["t_end"],
        report["target_grid"]["num_points"],
    )
    expected = [np.interp(target, t0, y0), np.interp(target, t1, y1)]

    abf = pyabf.ABF(str(out))
    assert abf.channelCount == 2
    assert abf.sweepPointCount == 101
    for ch in range(2):
        abf.setSweep(0, ch)
        step = _quantization_step(report["scaling"]["instrument_scale_factor"][ch])
        diff = np.abs(abf.sweepY - expected[ch])
        assert np.allclose(abf.sweepY, expected[ch], rtol=0.02, atol=0.5)
        assert float(np.max(diff)) <= 3.0 * step


def test_pyabf_reads_convert_produced_abf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader absent")
    chroms = [
        _chrom("TIC", _times(50, 0.02)),
        _chrom("UV", _times(100, 0.01), seed=1, kind="UV"),
    ]
    _install_pipeline(monkeypatch, chroms=chroms)
    destination = tmp_path / "via_convert.abf"

    convert_mod.convert(
        "fake.d",
        destination,
        output_format="abf",
        writer_options={"resample": True, "num_points": 101},
    )

    report = _report(destination)
    abf = pyabf.ABF(str(destination))
    assert abf.channelCount == 2
    assert abf.sweepPointCount == report["target_grid"]["num_points"]
    for ch in range(2):
        abf.setSweep(0, ch)
        assert np.all(np.isfinite(abf.sweepY))
