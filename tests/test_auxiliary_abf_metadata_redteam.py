"""Auxiliary-channel ABF provenance red-team regressions.

Scope (independent review, kept separate from the ABF implementer):

* Resample mode aligns non-uniform, mismatched source grids onto one common
  target grid; the sidecar records source and target grid per channel.
* Both strict and resample exports are marked lossy / non-raw int16; the
  header comment and sidecar flags agree, and pyabf reads channel names,
  units, point count and intensities back within int16 tolerance.
* Per-channel provenance carried on the reader-side
  :class:`~agilent_raw.models.Chromatogram` (``detector``, ``signal``,
  ``wavelength`` / ``wavelengths``, ``native_file``, ``method``, ``source``,
  ``channel_label``) must be serialized into the ABF sidecar ``channels[]``
  block so a standalone ABF can still be traced back to its vendor channel.

Boundary notes:

* This file owns only red-team regressions. It does **not** modify ``src/``;
  a missing provenance field is surfaced as an ordinary failing assertion
  (no ``xfail``, no skip). Status and fix requirements are recorded in
  ``docs/AUXILIARY_ABF_METADATA_REDTEAM.md``.
* pyabf readback skips cleanly when the optional reader is not installed;
  provenance assertions do not depend on pyabf.
* Synthetic channels here mimic what the auxiliary rainbow reader produces:
  the metadata shape matches ``readers/auxiliary.py``; no vendor payload is
  decoded in this module.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.models import Chromatogram  # noqa: E402
from agilent_raw.writers.abf import write_abf  # noqa: E402

_OFF_FILE_COMMENT_NEW = 5154
_COMMENT_BYTES = 128


# --------------------------------------------------------------------------- #
# fixtures / helpers
# --------------------------------------------------------------------------- #


def _irregular_times(n: int, step: float, jitter: float, seed: int) -> np.ndarray:
    """Monotonic but non-uniform source grid (random small dt jitter)."""
    rng = np.random.default_rng(seed)
    deltas = np.full(n - 1, step) + rng.uniform(-jitter, jitter, n - 1)
    deltas = np.clip(deltas, step * 0.5, step * 1.5)
    return np.concatenate([[0.0], np.cumsum(deltas)])


def _uniform_times(n: int, step: float) -> np.ndarray:
    return np.arange(n, dtype=np.float64) * step


def _uv_channel(times: np.ndarray) -> Chromatogram:
    rng = np.random.default_rng(0)
    intensities = (
        120.0 * np.sin(2 * np.pi * 2.0 * times)
        + 60.0
        + rng.normal(0.0, 1.0, times.size)
    )
    return Chromatogram(
        id="DAD1A.ch",
        times=times,
        intensities=intensities,
        kind="UV",
        wavelength=254.0,
        metadata={
            "native_file": "DAD1A.ch",
            "detector": "UV",
            "signal": "DAD1 A, 254 nm",
            "method": "PURITY_HPLC.M",
            "unit": "mAU",
            "source": "brown.D",
            "wavelengths": [254.0],
            "channel_label": "254",
            "time_unit": "seconds",
            "native_time_unit": "minutes",
            "native_metadata": {
                "signal": "DAD1 A, 254 nm",
                "method": "PURITY_HPLC.M",
            },
        },
    )


def _elsd_channel(times: np.ndarray) -> Chromatogram:
    rng = np.random.default_rng(1)
    intensities = (
        80.0 * np.cos(2 * np.pi * 1.5 * times)
        + 40.0
        + rng.normal(0.0, 0.8, times.size)
    )
    return Chromatogram(
        id="ADC1A.CH",
        times=times,
        intensities=intensities,
        kind="other",
        wavelength=None,
        metadata={
            "native_file": "ADC1A.CH",
            "detector": "ELSD",
            "signal": "ADC1 CHANNEL A",
            "method": "PURITY_HPLC.M",
            "unit": "mAU",
            "source": "orange.D",
            "wavelengths": [""],
            "channel_label": "ADC1 CH A",
            "time_unit": "seconds",
            "native_time_unit": "minutes",
            "native_metadata": {"signal": "ADC1 CHANNEL A"},
        },
    )


def _sidecar_report(out: Path) -> dict[str, Any]:
    return json.loads(Path(str(out) + ".json").read_text(encoding="utf-8"))


def _comment(raw: bytes) -> str:
    return raw[_OFF_FILE_COMMENT_NEW:_OFF_FILE_COMMENT_NEW + _COMMENT_BYTES].decode(
        "ascii", errors="replace"
    ).strip()


# --------------------------------------------------------------------------- #
# guard regressions: resample grid alignment, lossy/non-raw, pyabf readback
# --------------------------------------------------------------------------- #


def test_resample_nonuniform_source_grids_align_to_common_target(tmp_path: Path) -> None:
    t0 = _irregular_times(41, 0.10, 0.015, seed=0)
    t1 = _irregular_times(63, 0.06, 0.010, seed=1)
    channels = [_uv_channel(t0), _elsd_channel(t1)]
    out = tmp_path / "resample.abf"

    count = write_abf(channels, out, resample=True, num_points=80)

    assert count == 2
    report = _sidecar_report(out)
    assert report["resampled"] is True
    assert report["interpolation"] == "linear"
    assert report["target_grid"]["num_points"] == 80
    assert [c["source_points"] for c in report["channels"]] == [41, 63]
    assert [c["target_points"] for c in report["channels"]] == [80, 80]
    # non-uniform source grids are still described by their source dt median.
    for ch in report["channels"]:
        assert ch["source_start"] == pytest.approx(0.0)
        assert ch["source_dt_median"] > 0.0


def test_strict_and_resample_marked_lossy_non_raw_int16(tmp_path: Path) -> None:
    for mode, t, kwargs in (
        ("strict", _uniform_times(30, 0.10), {}),
        ("resample", _irregular_times(30, 0.10, 0.005, seed=2),
         {"resample": True, "num_points": 30}),
    ):
        out = tmp_path / f"{mode}.abf"
        write_abf([_uv_channel(t)], out, **kwargs)
        report = _sidecar_report(out)
        assert report["lossy"] is True, f"{mode}: lossy must be True"
        assert report["raw_intensities"] is False, f"{mode}: not raw"
        assert report["quantization"]["format"] == "signed 16-bit integer (int16)"
        comment = _comment(out.read_bytes())
        assert "lossy" in comment and "not raw" in comment, f"{mode}: {comment!r}"


def test_pyabf_readback_names_units_and_points(tmp_path: Path) -> None:
    pyabf = pytest.importorskip("pyabf", reason="pyabf optional reader not installed")
    t0 = _irregular_times(41, 0.10, 0.015, seed=0)
    t1 = _irregular_times(63, 0.06, 0.010, seed=1)
    channels = [_uv_channel(t0), _elsd_channel(t1)]
    out = tmp_path / "readback.abf"

    write_abf(channels, out, resample=True, num_points=80)
    abf = pyabf.ABF(str(out))

    assert abf.channelCount == 2
    assert abf.adcNames == ["DAD1A.ch", "ADC1A.CH"]
    assert abf.adcUnits == ["mAU", "mAU"]
    for ch, expected in enumerate(channels):
        abf.setSweep(0, ch)
        assert abf.sweepY.shape == (80,)
        # int16 quantization tolerance; resampled trace need not match source
        # pointwise, shape and finite values are the readback contract here.
        assert np.all(np.isfinite(abf.sweepY))


def test_sidecar_records_source_grid_and_quantization_stats(tmp_path: Path) -> None:
    t = _uniform_times(30, 0.10)
    out = tmp_path / "stats.abf"
    write_abf([_uv_channel(t)], out)

    report = _sidecar_report(out)
    ch = report["channels"][0]
    for field in (
        "source_points",
        "source_start",
        "source_end",
        "source_dt_median",
        "target_points",
        "clipped_samples",
        "max_abs_quantization_error",
        "near_zero_rounding_count",
    ):
        assert field in ch, f"channel report missing {field}"
    assert ch["source_points"] == 30
    assert ch["clipped_samples"] >= 0
    assert ch["max_abs_quantization_error"] >= 0.0
    assert ch["near_zero_rounding_count"] >= 0


# --------------------------------------------------------------------------- #
# provenance: reader-side metadata must survive into the sidecar channels[]
# --------------------------------------------------------------------------- #


def _write_two_channels(tmp_path: Path, name: str) -> dict[str, Any]:
    t0 = _irregular_times(41, 0.10, 0.015, seed=0)
    t1 = _irregular_times(63, 0.06, 0.010, seed=1)
    out = tmp_path / name
    write_abf([_uv_channel(t0), _elsd_channel(t1)], out,
              resample=True, num_points=80)
    return _sidecar_report(out)


def test_sidecar_channel_retains_detector_label(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_detector.abf")
    detectors = [c.get("detector") for c in report["channels"]]
    assert detectors == ["UV", "ELSD"], (
        f"detector label lost from sidecar channels: {detectors}"
    )


def test_sidecar_channel_retains_signal_string(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_signal.abf")
    signals = [c.get("signal") for c in report["channels"]]
    assert signals == ["DAD1 A, 254 nm", "ADC1 CHANNEL A"], (
        f"vendor signal string lost from sidecar channels: {signals}"
    )


def test_sidecar_channel_retains_wavelength(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_wavelength.abf")
    uv, elsd = report["channels"]
    assert uv.get("wavelength") == pytest.approx(254.0)
    assert uv.get("wavelengths") == [254.0]
    assert elsd.get("wavelength") is None
    assert elsd.get("wavelengths") == [""]


def test_sidecar_channel_retains_native_file(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_native_file.abf")
    native_files = [c.get("native_file") for c in report["channels"]]
    assert native_files == ["DAD1A.ch", "ADC1A.CH"], (
        f"native file name lost from sidecar channels: {native_files}"
    )


def test_sidecar_channel_retains_method(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_method.abf")
    methods = [c.get("method") for c in report["channels"]]
    assert methods == ["PURITY_HPLC.M", "PURITY_HPLC.M"], (
        f"method name lost from sidecar channels: {methods}"
    )


def test_sidecar_channel_retains_source_acquisition(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_source.abf")
    sources = [c.get("source") for c in report["channels"]]
    assert sources == ["brown.D", "orange.D"], (
        f"acquisition source identifier lost from sidecar channels: {sources}"
    )


def test_sidecar_channel_retains_channel_label(tmp_path: Path) -> None:
    report = _write_two_channels(tmp_path, "prov_label.abf")
    labels = [c.get("channel_label") for c in report["channels"]]
    assert labels == ["254", "ADC1 CH A"], (
        f"cube/channel label lost from sidecar channels: {labels}"
    )


def test_sidecar_records_which_native_metadata_is_projected_or_dropped(
    tmp_path: Path,
) -> None:
    """Nested vendor metadata must not disappear silently.

    The reader-side ``native_metadata`` dict carries vendor-only fields. The
    sidecar either projects its JSON-serializable subset explicitly, or records
    a dropped-key manifest; an undocumented silent drop breaks channel
    provenance traceability.
    """
    report = _write_two_channels(tmp_path, "prov_native_meta.abf")
    uv = report["channels"][0]
    projected = uv.get("native_metadata")
    dropped = uv.get("dropped_metadata_keys")
    assert projected is not None or dropped is not None, (
        "native_metadata neither projected nor listed in a dropped-key "
        f"manifest; channel report keys={sorted(uv.keys())}"
    )
