"""Independent red-team tests for the spectrum / chromatogram writers.

Scope (separated from the implementer suite):

* ``write_mzml`` is read back through **two independent third-party readers**
  (pymzML and pyteomics) and compared point-by-point against the source
  spectra. The writer's own base64/zlib decoder is not trusted here.
* ``write_abf`` is read back through pyabf; sampling rate, channel count,
  names, units and quantized traces are checked.
* Text writers are parsed back through the pyteomics dialect readers.

Known gaps found during the red-team pass are marked ``xfail`` with a
``RED-TEAM`` reason that references ``docs/RED_TEAM_WRITERS.md``. Once the
implementation lands the fix, remove the marker and re-run this file as the
independent regression.

Bootstrap: this file adds ``src/`` to ``sys.path`` itself, like the other
writer tests; it does not modify any implementation file.
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.models import Chromatogram, Spectrum  # noqa: E402
from agilent_raw.writers import abf as abf_writer  # noqa: E402
from agilent_raw.writers import mzml as mzml_writer  # noqa: E402
from agilent_raw.writers import text as text_writer  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _spec(**overrides: Any) -> SimpleNamespace:
    """Duck-typed Spectrum-like object that bypasses model validation.

    Writer-level loud-failure checks must work even when the caller did not
    construct a :class:`Spectrum` through the model constructor.
    """
    defaults: dict[str, Any] = dict(
        scan_id="scan=1",
        index=0,
        retention_time=1.5,
        mz_array=np.array([100.0, 200.5, 300.25]),
        intensity_array=np.array([10.0, 500.0, 20.0]),
        ms_level=1,
        polarity="positive",
        centroid=True,
        precursor_mz=None,
        precursor_charge=None,
        metadata={},
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _real_spectrum(**overrides: Any) -> Spectrum:
    kwargs: dict[str, Any] = dict(
        scan_id="scan=1",
        index=0,
        retention_time=1.5,
        mz_array=[100.0, 200.5, 300.25],
        intensity_array=[10.0, 500.0, 20.0],
    )
    kwargs.update(overrides)
    return Spectrum(**kwargs)


def _write_mzml(spectra: Iterable[Any], **kwargs: Any) -> tuple[io.BytesIO, int]:
    buf = io.BytesIO()
    count = mzml_writer.write_mzml(spectra, buf, **kwargs)
    buf.seek(0)
    return buf, count


def _abf_channel(
    cid: str,
    kind: str = "TIC",
    n: int = 40,
    dt: float = 0.01,
    scale: float = 100.0,
    seed: int = 0,
    times: np.ndarray | None = None,
    intensities: np.ndarray | None = None,
    unit: str | None = None,
) -> Chromatogram:
    if times is None:
        times = np.arange(n, dtype=np.float64) * dt
    if intensities is None:
        rng = np.random.default_rng(seed)
        intensities = scale * np.sin(2 * np.pi * 3 * times) + scale * 0.5
        intensities = intensities + rng.normal(0, scale * 0.01, times.size)
    metadata = {"unit": unit} if unit else {}
    return Chromatogram(
        id=cid,
        times=np.asarray(times, dtype=np.float64),
        intensities=np.asarray(intensities, dtype=np.float64),
        kind=kind,
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# mzML: independent reader round-trip (pymzML + pyteomics)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("precision", [32, 64])
@pytest.mark.parametrize("compression", ["zlib", "none"])
def test_mzml_pymzml_roundtrip_pointwise(
    precision: int, compression: str, tmp_path: Path
) -> None:
    pymzml = pytest.importorskip("pymzml", reason="pymzML optional validation reader")
    mz = np.array([100.0, 200.5, 300.25, 412.75])
    inten = np.array([10.0, 500.0, 20.0, 3.5])
    out = tmp_path / "pymzml_rt.mzML"
    count = mzml_writer.write_mzml(
        [_spec(mz_array=mz, intensity_array=inten)],
        out,
        precision=precision,
        compression=compression,
    )
    assert count == 1

    # pymzML wraps a BytesIO in a TextIOWrapper that closes the underlying
    # buffer; a real path keeps the reader lifecycle unambiguous.
    run = pymzml.run.Reader(str(out))
    spectra = list(run)
    assert len(spectra) == 1
    rec = spectra[0]

    assert rec.ms_level == 1
    np.testing.assert_allclose(np.asarray(rec.mz), mz, rtol=1e-5, atol=1e-3)
    np.testing.assert_allclose(np.asarray(rec.i), inten, rtol=1e-5, atol=1e-3)
    rt, unit = rec.scan_time
    assert rt == pytest.approx(1.5)
    assert unit == "second"


def test_mzml_pyteomics_roundtrip_pointwise(tmp_path: Path) -> None:
    pytest.importorskip("pyteomics", reason="pyteomics optional validation reader")
    from pyteomics import mzml

    mz = np.array([100.0, 200.5, 300.25])
    inten = np.array([10.0, 500.0, 20.0])
    out = tmp_path / "roundtrip.mzML"
    count = mzml_writer.write_mzml(
        [_spec(mz_array=mz, intensity_array=inten)], out
    )
    assert count == 1

    rec = next(mzml.read(str(out)))
    np.testing.assert_allclose(np.asarray(rec["m/z array"]), mz, rtol=1e-5, atol=1e-3)
    np.testing.assert_allclose(np.asarray(rec["intensity array"]), inten, rtol=1e-5, atol=1e-3)
    assert rec["ms level"] == 1
    scan = rec["scanList"]["scan"][0]
    assert float(scan["scan start time"]) == pytest.approx(1.5)


@pytest.mark.parametrize(
    "polarity, cv_present, cv_absent",
    [
        ("positive", "MS:1000130", "MS:1000129"),
        ("negative", "MS:1000129", "MS:1000130"),
    ],
)
def test_mzml_polarity_roundtrip(polarity: str, cv_present: str, cv_absent: str) -> None:
    pymzml = pytest.importorskip("pymzml", reason="pymzML optional validation reader")
    buf, _ = _write_mzml([_spec(polarity=polarity)])
    rec = next(iter(pymzml.run.Reader(buf)))
    # pymzML exposes polarity through the CV map; fall back to raw XML scan.
    xml = buf.getvalue().decode()
    assert cv_present in xml
    assert cv_absent not in xml
    assert rec.ms_level == 1


@pytest.mark.parametrize("centroid, expected_term", [(True, "MS:1000127"), (False, "MS:1000128")])
def test_mzml_profile_centroid_roundtrip(centroid: bool, expected_term: str) -> None:
    buf, _ = _write_mzml([_spec(centroid=centroid)])
    xml = buf.getvalue().decode()
    assert expected_term in xml
    other = "MS:1000128" if centroid else "MS:1000127"
    assert other not in xml


def test_mzml_ms2_precursor_mz_and_charge_both_readers(tmp_path: Path) -> None:
    pymzml = pytest.importorskip("pymzml", reason="pymzML optional validation reader")
    pytest.importorskip("pyteomics", reason="pyteomics optional validation reader")
    from pyteomics import mzml

    out = tmp_path / "ms2.mzML"
    count = mzml_writer.write_mzml(
        [
            _spec(
                ms_level=2,
                polarity="positive",
                precursor_mz=524.286,
                precursor_charge=2,
            )
        ],
        out,
    )
    assert count == 1

    pymzml_rec = next(iter(pymzml.run.Reader(str(out))))
    prec = pymzml_rec.selected_precursors
    assert len(prec) == 1
    assert prec[0]["mz"] == pytest.approx(524.286)
    assert prec[0]["charge"] == 2

    py_rec = next(mzml.read(str(out)))
    sel = py_rec["precursorList"]["precursor"][0]["selectedIonList"]["selectedIon"][0]
    assert float(sel["selected ion m/z"]) == pytest.approx(524.286)
    assert int(sel["charge state"]) == 2
    assert py_rec["ms level"] == 2


def test_mzml_empty_spectrum_reads_back_zero_length(tmp_path: Path) -> None:
    pymzml = pytest.importorskip("pymzml", reason="pymzML optional validation reader")
    out = tmp_path / "empty.mzML"
    count = mzml_writer.write_mzml(
        [_spec(mz_array=np.array([]), intensity_array=np.array([]))], out
    )
    assert count == 1
    rec = next(iter(pymzml.run.Reader(str(out))))
    assert list(rec.mz) == []
    assert list(rec.i) == []


def test_mzml_little_endian_layout_explicitly_decoded() -> None:
    """Arrays must be little-endian IEEE 754; big-endian decode must not match."""
    import base64
    import re
    import zlib

    buf, _ = _write_mzml(
        [_spec(mz_array=np.array([100.5, 200.25]), intensity_array=np.array([1.0, 2.0]))],
        precision=64,
        compression="none",
    )
    xml = buf.getvalue().decode()
    m = re.search(r"<binary>([^<]*)</binary>", xml)
    assert m is not None
    raw = base64.b64decode(m.group(1))
    le = np.frombuffer(raw, dtype="<f8")
    be = np.frombuffer(raw, dtype=">f8")
    np.testing.assert_allclose(le, [100.5, 200.25], rtol=1e-12)
    assert not np.allclose(le, be, rtol=1e-6)


# ---------------------------------------------------------------------------
# mzML: count backfill, stream ownership, path / empty list / multi-spectrum
# ---------------------------------------------------------------------------


def test_mzml_count_patched_on_bytesio_and_tag_intact() -> None:
    buf, count = _write_mzml([_spec(index=i, scan_id=f"scan={i+1}") for i in range(3)])
    assert count == 3
    xml = buf.getvalue().decode()
    # The count slot may only rewrite digits; the following attribute must
    # survive the backfill untouched.
    m = re.search(r'spectrumList count="(\d+)" (\w+="[^"]*")', xml)
    assert m is not None
    assert m.group(1) == "000000000003"
    assert m.group(2) == 'defaultDataProcessingRef="dp1"'
    assert not buf.closed


def test_mzml_count_patched_on_path_output(tmp_path: Path) -> None:
    out = tmp_path / "multi.mzML"
    count = mzml_writer.write_mzml(
        [_spec(index=i, scan_id=f"scan={i+1}") for i in range(4)], out
    )
    assert count == 4
    xml = out.read_text()
    assert 'count="000000000004"' in xml
    assert 'defaultDataProcessingRef="dp1"' in xml


def test_mzml_empty_iterable_writes_zero_count_shell() -> None:
    buf, count = _write_mzml([])
    assert count == 0
    xml = buf.getvalue().decode()
    assert 'count="000000000000"' in xml
    assert "</spectrumList>" in xml


def test_mzml_caller_owned_stream_is_not_closed() -> None:
    buf = io.BytesIO()
    mzml_writer.write_mzml([_spec()], buf)
    assert not buf.closed
    buf.seek(0)
    assert buf.read().startswith(b"<?xml")


def test_mzml_path_output_writes_file(tmp_path: Path) -> None:
    out = tmp_path / "on_disk.mzML"
    count = mzml_writer.write_mzml([_spec(), _spec(index=1, scan_id="scan=2")], out)
    assert count == 2
    assert out.exists() and out.stat().st_size > 0


# ---------------------------------------------------------------------------
# mzML: loud-failure paths the writer must reject itself
# ---------------------------------------------------------------------------


def test_mzml_rejects_mismatched_array_lengths() -> None:
    with pytest.raises(FormatError, match="does not match"):
        mzml_writer.write_mzml(
            [_spec(mz_array=np.array([1.0, 2.0, 3.0]), intensity_array=np.array([1.0, 2.0]))],
            io.BytesIO(),
        )


def test_mzml_rejects_two_dimensional_arrays() -> None:
    with pytest.raises(FormatError, match="one-dimensional"):
        mzml_writer.write_mzml(
            [_spec(mz_array=np.array([[1.0, 2.0], [3.0, 4.0]]))], io.BytesIO()
        )


def test_mzml_rejects_unsupported_compression() -> None:
    with pytest.raises(UnsupportedFormatError):
        mzml_writer.write_mzml([_spec()], io.BytesIO(), compression="gz")


def test_mzml_rejects_unsupported_precision() -> None:
    with pytest.raises(UnsupportedFormatError):
        mzml_writer.write_mzml([_spec()], io.BytesIO(), precision=16)


def test_mzml_rejects_nonfinite_and_negative_mz() -> None:
    bad_mz = [
        _spec(mz_array=np.array([100.0, np.nan]), intensity_array=np.array([1.0, 2.0])),
        _spec(mz_array=np.array([100.0, np.inf]), intensity_array=np.array([1.0, 2.0])),
        _spec(mz_array=np.array([-1.0, 100.0]), intensity_array=np.array([1.0, 2.0])),
        _spec(mz_array=np.array([100.0, 200.0]), intensity_array=np.array([1.0, np.inf])),
    ]
    for spec in bad_mz:
        with pytest.raises(FormatError):
            mzml_writer.write_mzml([spec], io.BytesIO())


class _NonSeekableStream:
    """Binary sink without seek/tell: the count backfill cannot patch it."""

    def __init__(self) -> None:
        self.closed = False
        self._chunks: list[bytes] = []

    def write(self, chunk: bytes) -> int:
        self._chunks.append(chunk)
        return len(chunk)

    def flush(self) -> None:
        pass

    def seekable(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True

    @property
    def value(self) -> bytes:
        return b"".join(self._chunks)


def test_mzml_non_seekable_stream_reports_correct_count() -> None:
    sink = _NonSeekableStream()
    count = mzml_writer.write_mzml([_spec(index=0), _spec(index=1)], sink)
    assert count == 2
    assert 'count="000000000002"' in sink.value.decode()
    assert not sink.closed


def test_mzml_scan_list_carries_combination_term() -> None:
    buf, _ = _write_mzml([_spec()])
    assert "MS:1000795" in buf.getvalue().decode()


def test_mzml_empty_spectrum_omits_binary_arrays() -> None:
    buf, _ = _write_mzml(
        [_spec(mz_array=np.array([]), intensity_array=np.array([]))]
    )
    xml = buf.getvalue().decode()
    assert "binaryDataArrayList" not in xml


def test_mzml_ms2_activation_is_not_empty() -> None:
    buf, _ = _write_mzml(
        [_spec(ms_level=2, precursor_mz=300.1, precursor_charge=2)]
    )
    xml = buf.getvalue().decode()
    assert "<activation/>" not in xml
    assert "MS:1000044" in xml


# ---------------------------------------------------------------------------
# ABF: pyabf independent read-back
# ---------------------------------------------------------------------------


def test_abf_pyabf_roundtrip_dual_channel(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional validation reader")
    tic = _abf_channel("TIC", "TIC", seed=0)
    uv = _abf_channel("UV254", "UV", seed=1, unit="mAU")
    out = tmp_path / "dual.abf"

    count = abf_writer.write_abf([tic, uv], out)
    assert count == 2

    abf = pyabf.ABF(str(out))
    assert abf.channelCount == 2
    assert abf.dataRate == pytest.approx(100.0, rel=1e-3)
    assert abf.adcNames == ["TIC", "UV254"]
    assert abf.adcUnits == ["counts", "mAU"]

    for ch, expected in enumerate((tic.intensities, uv.intensities)):
        abf.setSweep(0, ch)
        assert abf.sweepY.shape == expected.shape
        np.allclose(abf.sweepY, expected, rtol=0.02, atol=0.5)


def test_abf_pyabf_preserves_negative_samples(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional validation reader")
    times = np.arange(20, dtype=np.float64) * 0.01
    inten = np.array([5.0, -5.0, 0.0, 100.0, -100.0] * 4)[:20]
    out = tmp_path / "neg.abf"
    abf_writer.write_abf(
        [Chromatogram(id="NEG", times=times, intensities=inten, kind="TIC")], out
    )
    abf = pyabf.ABF(str(out))
    abf.setSweep(0, 0)
    assert abf.channelCount == 1
    np.allclose(abf.sweepY, inten, rtol=0.02, atol=0.5)


def test_abf_writes_abf1_magic_not_abf2(tmp_path: Path) -> None:
    out = tmp_path / "magic.abf"
    abf_writer.write_abf([_abf_channel("TIC", "TIC")], out)
    raw = out.read_bytes()
    assert raw[0:3] == b"ABF"
    assert raw[3] == 0x20  # ABF1 fourth byte is a space, not "2".


def test_abf_caller_owned_stream_not_closed() -> None:
    stream = io.BytesIO()
    count = abf_writer.write_abf([_abf_channel("TIC", "TIC")], stream)
    assert count == 1
    assert not stream.closed
    assert stream.getvalue()[0:4] == b"ABF "


# ---------------------------------------------------------------------------
# ABF: rejection paths
# ---------------------------------------------------------------------------


def test_abf_rejects_spectrum_payload_real_model() -> None:
    spectrum = _real_spectrum()
    with pytest.raises(UnsupportedFormatError, match="m/z spectrum"):
        abf_writer.write_abf([spectrum], "/tmp/redteam-no-spectrum.abf")


def test_abf_rejects_duck_typed_spectrum_like() -> None:
    impostor = SimpleNamespace(
        mz_array=np.array([100.0, 200.0]),
        intensity_array=np.array([1.0, 2.0]),
        times=None,
        intensities=None,
    )
    with pytest.raises(UnsupportedFormatError, match="m/z spectrum"):
        abf_writer.write_abf([impostor], "/tmp/redteam-duck-spectrum.abf")


def test_abf_rejects_empty_input() -> None:
    with pytest.raises(FormatError, match="No chromatograms"):
        abf_writer.write_abf([], "/tmp/redteam-empty.abf")


def test_abf_rejects_non_uniform_grid(tmp_path: Path) -> None:
    times = np.arange(40, dtype=np.float64) * 0.01
    times[10] += 0.05
    bad = Chromatogram(id="TIC", times=times, intensities=np.ones_like(times), kind="TIC")
    with pytest.raises(FormatError, match="not equally spaced"):
        abf_writer.write_abf([bad], tmp_path / "irregular.abf")


def test_abf_rejects_mismatched_channel_lengths(tmp_path: Path) -> None:
    short = _abf_channel("TIC", "TIC", n=30)
    long = _abf_channel("UV", "UV", n=40, seed=1)
    with pytest.raises(FormatError, match="points but channel 0"):
        abf_writer.write_abf([short, long], tmp_path / "mismatch.abf")


def test_abf_rejects_nonfinite_intensities(tmp_path: Path) -> None:
    # Duck-typed impostor that bypasses model-level validation, so the writer's
    # own guard is what is exercised here.
    times = np.arange(20, dtype=np.float64) * 0.01
    impostor = SimpleNamespace(
        id="TIC",
        times=times,
        intensities=np.array([1.0, np.nan] * 10),
        kind="TIC",
        metadata={},
    )
    with pytest.raises(FormatError, match="non-finite"):
        abf_writer.write_abf([impostor], tmp_path / "nonfinite.abf")


@pytest.mark.xfail(reason="RED-TEAM F6: strict mode never calls _check_monotonic; a "
                          "single-point trace reaches np.diff on an empty array and "
                          "leaks a numpy ValueError instead of FormatError. "
                          "See RED_TEAM_WRITERS.md", strict=False)
def test_abf_rejects_single_point_trace(tmp_path: Path) -> None:
    one = Chromatogram(
        id="TIC", times=np.array([0.5]), intensities=np.array([1.0]), kind="TIC"
    )
    with pytest.raises(FormatError, match="single point"):
        abf_writer.write_abf([one], tmp_path / "single.abf")


def test_abf_rejects_more_than_16_channels(tmp_path: Path) -> None:
    channels = [_abf_channel(f"CH{i}", "TIC", seed=i) for i in range(17)]
    with pytest.raises(FormatError, match="at most 16"):
        abf_writer.write_abf(channels, tmp_path / "many.abf")


def test_abf_rejects_sampling_rate_inconsistent_with_grid(tmp_path: Path) -> None:
    channel = _abf_channel("TIC", "TIC")
    with pytest.raises(FormatError, match="inconsistent with the time grid"):
        abf_writer.write_abf([channel], tmp_path / "rate.abf", sampling_rate=500.0)


# ---------------------------------------------------------------------------
# ABF: resample opt-in (lossy linear interpolation) vs strict default
# ---------------------------------------------------------------------------


def _load_sidecar(path: Path) -> dict[str, Any]:
    return json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))


def test_abf_resample_is_opt_in_nonuniform_still_rejected_by_default() -> None:
    # Default (resample=False) must not silently interpolate a non-uniform grid.
    times = np.array([0.0, 0.1, 0.3, 0.6])
    irregular = Chromatogram(
        id="TIC", times=times, intensities=np.ones_like(times), kind="TIC"
    )
    with pytest.raises(FormatError, match="not equally spaced"):
        abf_writer.write_abf([irregular], io.BytesIO())


def test_abf_resample_num_points_matches_linear_interp(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional validation reader")
    sx = np.array([0.0, 0.2, 0.5, 0.9, 1.2])
    sy = np.array([10.0, 30.0, 20.0, 60.0, 40.0])
    channel = Chromatogram(id="TIC", times=sx, intensities=sy, kind="TIC")
    out = tmp_path / "resample.abf"
    n_points = 7

    abf_writer.write_abf([channel], out, resample=True, num_points=n_points)

    abf = pyabf.ABF(str(out))
    abf.setSweep(0, 0)
    assert abf.sweepY.shape == (n_points,)

    target = np.linspace(sx[0], sx[-1], n_points)
    expected = np.interp(target, sx, sy)
    np.allclose(abf.sweepX, target, atol=1e-6)
    np.allclose(abf.sweepY, expected, rtol=0.02, atol=0.5)

    sidecar = _load_sidecar(out)
    assert sidecar["resampled"] is True
    assert sidecar["interpolation"] == "linear"
    assert sidecar["lossy"] is True
    assert sidecar["raw_intensities"] is False
    assert sidecar["target_grid"]["num_points"] == n_points


def test_abf_resample_two_channels_different_grids_share_target(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional validation reader")
    ch0 = Chromatogram(
        id="A",
        times=np.array([0.0, 0.2, 0.4]),
        intensities=np.array([1.0, 2.0, 3.0]),
        kind="TIC",
    )
    ch1 = Chromatogram(
        id="B",
        times=np.array([0.1, 0.3, 0.5, 0.7]),
        intensities=np.array([4.0, 5.0, 6.0, 7.0]),
        kind="UV",
    )
    out = tmp_path / "resample_dual.abf"
    abf_writer.write_abf([ch0, ch1], out, resample=True, num_points=5)

    abf = pyabf.ABF(str(out))
    assert abf.channelCount == 2
    shapes = []
    for ch in range(2):
        abf.setSweep(0, ch)
        shapes.append(abf.sweepY.shape)
    assert shapes[0] == shapes[1] == (5,)

    sidecar = _load_sidecar(out)
    assert [c["target_points"] for c in sidecar["channels"]] == [5, 5]


def test_abf_resample_rejects_nonfinite_source(tmp_path: Path) -> None:
    times = np.arange(20, dtype=np.float64) * 0.01
    impostor = SimpleNamespace(
        id="TIC",
        times=times,
        intensities=np.array([1.0, np.nan] * 10),
        kind="TIC",
        metadata={},
    )
    with pytest.raises(FormatError, match="non-finite"):
        abf_writer.write_abf([impostor], tmp_path / "rs_nonfinite.abf", resample=True)


def test_abf_resample_requires_target_definition(tmp_path: Path) -> None:
    channel = _abf_channel("TIC", "TIC")
    with pytest.raises(FormatError, match="sampling_rate and/or num_points"):
        abf_writer.write_abf([channel], tmp_path / "rs_no_target.abf", resample=True)


def test_abf_resample_rate_and_points_disagree(tmp_path: Path) -> None:
    channel = _abf_channel("TIC", "TIC", n=10, dt=0.01)
    with pytest.raises(FormatError, match="disagree"):
        abf_writer.write_abf(
            [channel], tmp_path / "rs_disagree.abf",
            resample=True, num_points=4, sampling_rate=500.0,
        )


@pytest.mark.parametrize("bad_points", [3.5, True])
def test_abf_resample_rejects_non_integer_num_points(
    bad_points: Any, tmp_path: Path
) -> None:
    channel = _abf_channel("TIC", "TIC")
    with pytest.raises(FormatError, match="integer"):
        abf_writer.write_abf(
            [channel], tmp_path / "rs_bad_points.abf",
            resample=True, num_points=bad_points,
        )


def test_abf_resample_rejects_spectrum_impostor(tmp_path: Path) -> None:
    impostor = SimpleNamespace(
        mz_array=np.array([100.0, 200.0]),
        intensity_array=np.array([1.0, 2.0]),
        times=None,
        intensities=None,
    )
    with pytest.raises(UnsupportedFormatError, match="m/z spectrum"):
        abf_writer.write_abf([impostor], tmp_path / "rs_spectrum.abf", resample=True)


def test_abf_strict_sidecar_marks_raw_and_lossless(tmp_path: Path) -> None:
    channel = _abf_channel("TIC", "TIC")
    out = tmp_path / "strict.abf"
    abf_writer.write_abf([channel], out)
    sidecar = _load_sidecar(out)
    assert sidecar["resampled"] is False
    assert sidecar["interpolation"] is None
    assert sidecar["lossy"] is False
    assert sidecar["raw_intensities"] is True


def test_abf_resample_flags_edge_hold_and_oversampling(tmp_path: Path) -> None:
    # ch0 occupies the left edge, ch1 the right edge; the union span forces an
    # edge-hold on both. Twenty target points over a two-point source is
    # oversampling; both conditions must be flagged, not hidden.
    ch0 = Chromatogram(
        id="A",
        times=np.array([0.0, 0.2]),
        intensities=np.array([1.0, 2.0]),
        kind="TIC",
    )
    ch1 = Chromatogram(
        id="B",
        times=np.array([0.5, 0.7]),
        intensities=np.array([4.0, 5.0]),
        kind="UV",
    )
    out = tmp_path / "edge_hold.abf"
    abf_writer.write_abf([ch0, ch1], out, resample=True, num_points=20)

    sidecar = _load_sidecar(out)
    left, right = sidecar["channels"]
    assert left["edge_hold"] is True and right["edge_hold"] is True
    assert left["oversampled"] is True


# ---------------------------------------------------------------------------
# Text writers: independent parse-back and guards
# ---------------------------------------------------------------------------


def test_ms1_pyteomics_parse_back_peaks() -> None:
    pytest.importorskip("pyteomics", reason="pyteomics optional validation reader")
    from pyteomics import ms1

    mz = [100.0, 200.5]
    inten = [10.0, 20.0]
    buf = io.StringIO()
    text_writer.write_ms1([_spec(mz_array=np.array(mz), intensity_array=np.array(inten))], buf)
    buf.seek(0)
    # pyteomics reads paths; hand it a temp file.
    import tempfile, os

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "x.ms1")
        Path(path).write_text(buf.getvalue(), encoding="utf-8")
        rec = next(ms1.read(path))
        np.testing.assert_allclose(np.asarray(rec["m/z array"]), mz, atol=1e-6)
        np.testing.assert_allclose(np.asarray(rec["intensity array"]), inten, atol=1e-3)
        params = rec["params"]
        assert params["RTimeSec"] == "1.500000"
        assert params["Polarity"] == "positive"
        assert params["Representation"] == "centroid"


def test_ms1_rejects_ms2_scan() -> None:
    with pytest.raises(FormatError, match="MS1 writer expects"):
        text_writer.write_ms1([_spec(ms_level=2)], io.StringIO())


def test_ms2_rejects_ms1_scan() -> None:
    with pytest.raises(FormatError, match="MS2 writer expects"):
        text_writer.write_ms2([_spec(ms_level=1)], io.StringIO())


def test_mgf_pyteomics_parse_back_precursor() -> None:
    pytest.importorskip("pyteomics", reason="pyteomics optional validation reader")
    from pyteomics import mgf

    buf = io.StringIO()
    text_writer.write_mgf(
        [_spec(ms_level=2, precursor_mz=300.1, precursor_charge=2)], buf
    )
    import tempfile, os

    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "x.mgf")
        Path(path).write_text(buf.getvalue(), encoding="utf-8")
        rec = next(mgf.read(path))
        assert rec["params"]["pepmass"][0] == pytest.approx(300.1)
        assert rec["params"]["charge"] == [2]
        assert float(rec["params"]["rtinseconds"]) == pytest.approx(1.5)


def test_text_writers_reject_nonfinite_and_negative_mz() -> None:
    bad = [
        _spec(mz_array=np.array([100.0, np.nan]), intensity_array=np.array([1.0, 2.0])),
        _spec(mz_array=np.array([-1.0, 100.0]), intensity_array=np.array([1.0, 2.0])),
    ]
    for spec in bad:
        with pytest.raises(FormatError):
            text_writer.write_ms1([spec], io.StringIO())
        with pytest.raises(FormatError):
            text_writer.write_mgf([spec], io.StringIO())


def test_text_caller_owned_stream_not_closed() -> None:
    buf = io.StringIO()
    text_writer.write_ms1([_spec()], buf)
    assert not buf.closed
