"""ABF (Axon Binary Format) writer for equally sampled chromatographic channels.

Scope
-----
ABF is the Molecular Devices pCLAMP electrophysiology container. This module
writes **ABF1** files only: a fixed-length header followed by multiplexed,
16-bit integer traces. Each input :class:`~agilent_raw.models.Chromatogram`
becomes one ADC channel.

Two modes
---------
* ``resample=False`` (default, **strict**): every channel must already share
  the same strictly increasing, uniformly spaced time grid. Anything else
  raises :class:`~agilent_raw.exceptions.FormatError`; intensities are kept
  on their source grid with no interpolation. Strict means *no resampling* —
  it is not lossless: every trace is still quantized to signed int16.
* ``resample=True``: channels may sit on different grids. A common equally
  spaced target grid is built from the union of source spans, and each
  channel is linearly interpolated onto it. Both the interpolation and the
  int16 quantization are **lossy** transforms: intensities are no longer
  raw, and a sidecar JSON records the original and target grids, the
  interpolation method, per-channel coverage / clipping, and the
  quantization error. Nothing is silently altered.

What ABF cannot hold
---------------------
ABF has no representation for variable-length ``m/z``–intensity mass
spectra. A spectrum payload is rejected loudly with
:class:`~agilent_raw.exceptions.UnsupportedFormatError`; the lossless
container for spectra is mzML (``agilent_raw.writers.mzml.write_mzml``).

ABF2 is intentionally not written. Its header is section-based and variable
length; per the Molecular Devices ABF 2.0.6 user guide third-party code is
directed to the closed-source ``abffio.dll``, and the on-disk section map is
not a stable fixed-offset layout.

Format evidence (see ``docs/ABF.md`` for the full list)
--------------------------------------------------------
- ABF1 magic at offset 0 is ``b"ABF "`` (4th byte 0x20); ABF2 is ``b"ABF2"``.
  PRONOM fmt/2014: https://pronom.nationalarchives.gov.uk/fmt/2014
- ABF1 fixed header offsets: unofficial guide reverse-engineered from the
  ABF1 SDK header ``abfheadr.h``:
  https://swharden.com/pyabf/abf1-file-format/
- Read-side offset table used to cross-check this writer:
  pyabf ``abf1/headerV1.py``, https://github.com/swharden/pyabf
- ABF2 section/header description: Molecular Devices, *Axon Binary File
  (ABF) Format Version 2.0.6 User Guide*:
  https://www.moleculardevices.com/sites/default/files/en/assets/user-guide/dd/cns/axon-binary-file-format-v2-0-6.pdf
"""
from __future__ import annotations

import errno
import fcntl
import json
import math
import os
import struct
import tempfile
import time
from pathlib import Path
from typing import Any, BinaryIO, Iterable, Sequence

import numpy as np

from ..exceptions import FormatError, UnsupportedFormatError

__all__ = ["write_abf"]

# --- ABF1 layout constants -------------------------------------------------

_BLOCK_BYTES = 512
# Real ABF1 headers extend past the four blocks the minimal pyabf stub
# uses; 12 blocks (6144 B) cover every fixed-offset field the pyabf reader
# decodes (creater version fields end around offset 5806) and keep the file
# a plain zero-padded fixed header.
_HEADER_BLOCKS = 12

# Operation modes per the ABF1 SDK (nOperationMode, offset 8):
# 1 event-driven variable length, 2 oscilloscope loss-free, 3 gap-free,
# 4 oscilloscope high-speed, 5 episodic stimulation. Continuous
# chromatographic traces map to gap-free mode.
_OPERATION_MODE_GAP_FREE = 3

# nDataFormat (offset 100): 0 = 2-byte signed integer, 1 = IEEE float32.
_DATA_FORMAT_INT16 = 0

_ABF1_MAX_CHANNELS = 16  # ADC channel arrays in the header hold 0..15.

# Header field offsets (ABF1, cross-checked against swharden guide and
# pyabf abf1/headerV1.py).
_OFF_SIGNATURE = 0
_OFF_FILE_VERSION = 4
_OFF_OPERATION_MODE = 8
_OFF_ACTUAL_ACQ_LENGTH = 10
_OFF_ACTUAL_EPISODES = 16
_OFF_DATA_SECTION_PTR = 40
_OFF_DATA_FORMAT = 100
_OFF_SIMULTANEOUS_SCAN = 102
_OFF_NUM_CHANNELS = 120
_OFF_SAMPLE_INTERVAL = 122
_OFF_SAMPLES_PER_EPISODE = 138
_OFF_ADC_RANGE = 244
_OFF_ADC_RESOLUTION = 252
_OFF_PHYS_TO_LOGICAL_MAP = 378
_OFF_SAMPLING_SEQ = 410
_OFF_CHANNEL_NAME = 442
_OFF_CHANNEL_UNITS = 602
_OFF_PROG_GAIN = 730
_OFF_INSTRUMENT_SCALE = 922
_OFF_INSTRUMENT_OFFSET = 986
_OFF_SIGNAL_GAIN = 1050
_OFF_SIGNAL_OFFSET = 1114
_OFF_FILE_COMMENT_OLD = 310  # 56s legacy comment
_OFF_FILE_COMMENT_NEW = 5154  # 128s extended comment

_ADC_RANGE = 10.0
_ADC_RESOLUTION = 32768  # 2**15, signed 16-bit

# Default physical units per chromatogram kind. A channel may override via
# ``metadata["unit"]``. ABF units fields are 8 ASCII bytes.
_KIND_UNITS: dict[str, str] = {
    "TIC": "counts",
    "BPC": "counts",
    "XIC": "counts",
    "UV": "mAU",
    "FLD": "counts",
    "FID": "pA",
    "other": "counts",
}

# Uniform-grid tolerances
_TIME_REL_TOL = 1e-3
_DT_ABS_TOL = 1e-6


def _ascii_fixed(text: str, width: int) -> bytes:
    """Encode ``text`` as ASCII padded to ``width`` bytes, truncated safely."""
    encoded = str(text).encode("ascii", errors="replace")[:width]
    return encoded.ljust(width, b" ")


def _channel_unit(chrom: Any) -> str:
    metadata = getattr(chrom, "metadata", None) or {}
    unit = metadata.get("unit") if isinstance(metadata, dict) else None
    if unit:
        return str(unit)
    return _KIND_UNITS.get(str(getattr(chrom, "kind", "other")), "counts")


# Reader-side provenance scalars projected into the sidecar ``channels[]``
# block. A missing value is serialized as explicit ``null``; nothing is
# invented from the channel kind or detector defaults.
_PROVENANCE_SCALAR_KEYS = (
    "detector",
    "signal",
    "native_file",
    "method",
    "source",
    "channel_label",
)


def _finite_scalar(item: Any) -> bool:
    """True when a plain/numpy scalar is a finite number; non-finite → False."""
    if isinstance(item, bool):
        return True
    if isinstance(item, (int, float)):
        return math.isfinite(item)
    if isinstance(item, np.generic) and np.issubdtype(item.dtype, np.floating):
        try:
            return math.isfinite(item.item())
        except (TypeError, ValueError):
            return False
    return True


def _json_scalar(value: Any) -> Any:
    """Reduce a scalar to a JSON-safe form; ``None`` stays ``None``."""
    if value is None:
        return None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, np.generic):
        item = value.item()
        return item if _finite_scalar(item) else None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value
    return str(value)


def _project_json_safe(value: Any) -> tuple[Any, list[str]]:
    """Project a value to JSON-safe form.

    Returns ``(safe_value, dropped_key_paths)``. Mapping/sequence children
    that are not JSON-serializable or carry non-finite (NaN/Inf) leaves are
    dropped individually and their paths listed, instead of silently swallowing
    the whole nested structure. Non-finite numbers are not valid RFC 8259
    numbers and must never reach the sidecar under ``allow_nan=False``.
    """
    dropped: list[str] = []
    if isinstance(value, dict):
        projected: dict[str, Any] = {}
        for key, child in value.items():
            safe, sub = _project_json_safe(child)
            if sub:
                dropped.extend(f"{key}.{path}" for path in sub)
            else:
                projected[str(key)] = safe
        return projected, dropped
    if isinstance(value, (list, tuple)):
        projected_list: list[Any] = []
        for index, child in enumerate(value):
            safe, sub = _project_json_safe(child)
            if sub:
                dropped.append(f"[{index}]")
            else:
                projected_list.append(safe)
        return projected_list, dropped
    if isinstance(value, np.ndarray):
        return _project_json_safe(value.tolist())
    if isinstance(value, Path):
        return str(value), dropped
    if isinstance(value, bool):
        return value, dropped
    if isinstance(value, int):
        return value, dropped
    if isinstance(value, np.generic):
        item = value.item()
        if not _finite_scalar(item):
            return None, ["<non-finite>"]
        return item, dropped
    if isinstance(value, float):
        if not math.isfinite(value):
            return None, ["<non-finite>"]
        return value, dropped
    if value is None or isinstance(value, str):
        return value, dropped
    return None, ["<unsupported>"]


def _project_native_metadata(native: Any) -> dict[str, Any]:
    """Project the vendor ``native_metadata`` dict or record dropped keys."""
    report: dict[str, Any] = {}
    if not isinstance(native, dict):
        if native is not None:
            report["dropped_metadata_keys"] = ["native_metadata"]
        return report
    safe, dropped = _project_json_safe(native)
    if safe:
        report["native_metadata"] = safe
    if dropped:
        report["dropped_metadata_keys"] = sorted(set(dropped))
    return report


def _channel_provenance(chrom: Any, run_source: str | None) -> dict[str, Any]:
    """Reader-side provenance fields for one sidecar channel report."""
    meta = getattr(chrom, "metadata", None) or {}
    report: dict[str, Any] = {}
    for key in _PROVENANCE_SCALAR_KEYS:
        value = meta.get(key)
        if value is None and key == "source" and run_source is not None:
            value = run_source
        report[key] = _json_scalar(value)
    report["wavelength"] = _json_scalar(getattr(chrom, "wavelength", None))
    wavelengths = meta.get("wavelengths")
    if wavelengths is None:
        report["wavelengths"] = None
    else:
        safe, dropped = _project_json_safe(wavelengths)
        report["wavelengths"] = safe
        if dropped:
            report["wavelengths_dropped"] = dropped
    report.update(_project_native_metadata(meta.get("native_metadata")))
    return report


def _validate_spectrum_payload(chrom: Any) -> None:
    """Reject mass-spectrum objects before they reach the ABF writer."""
    if hasattr(chrom, "mz_array"):
        raise UnsupportedFormatError(
            "ABF is not an m/z spectrum container: variable-length "
            "m/z-intensity spectra cannot be stored losslessly in ABF. "
            "Export mzML instead (agilent_raw.writers.mzml.write_mzml)."
        )


def _validate_channel(chrom: Any, index: int) -> tuple[np.ndarray, np.ndarray]:
    times = getattr(chrom, "times", None)
    intensities = getattr(chrom, "intensities", None)
    if times is None or intensities is None:
        raise FormatError(
            f"ABF channel {index} lacks times/intensities; expected a "
            "Chromatogram, got "
            f"{type(chrom).__name__ if chrom is not None else None}."
        )
    times = np.asarray(times, dtype=np.float64)
    intensities = np.asarray(intensities, dtype=np.float64)
    if times.ndim != 1 or intensities.ndim != 1:
        raise FormatError(f"ABF channel {index} arrays must be 1-D.")
    if times.shape != intensities.shape:
        raise FormatError(
            f"ABF channel {index}: times length {times.shape[0]} does not "
            f"match intensities length {intensities.shape[0]}."
        )
    if times.size == 0:
        raise FormatError(f"ABF channel {index} is empty; no silent empty acquisitions.")
    if not np.all(np.isfinite(intensities)):
        raise FormatError(
            f"ABF channel {index} contains non-finite (NaN/Inf) intensities; "
            "the ABF writer neither fills nor interpolates missing values."
        )
    if not np.all(np.isfinite(times)):
        raise FormatError(f"ABF channel {index} contains non-finite retention times.")
    return times, intensities


def _check_monotonic(times: np.ndarray, label: str) -> None:
    if times.size < 2:
        raise FormatError(
            f"ABF channel {label} has a single point; a trace needs at least "
            "two samples to define a time grid."
        )
    deltas = np.diff(times)
    if np.any(deltas <= 0):
        raise FormatError(
            f"ABF channel {label} retention times are not strictly "
            "increasing; duplicates or out-of-order times cannot be sampled."
        )


def _uniform_grid(times: np.ndarray, label: str) -> tuple[float, float]:
    """Return (median dt, first time) for an equally spaced channel.

    Raises FormatError when the grid is not uniform.
    """
    if times.size < 2:
        raise FormatError(
            f"ABF channel {label} has a single point; a trace needs at least "
            "two samples to define a time grid."
        )
    deltas = np.diff(times)
    dt = float(np.median(deltas))
    if dt <= 0:
        raise FormatError(f"ABF channel {label} retention times are not strictly increasing.")
    spread = float(np.max(np.abs(deltas - dt)))
    if spread > max(_DT_ABS_TOL, _TIME_REL_TOL * dt):
        raise FormatError(
            f"ABF channel {label} time grid is not equally spaced "
            f"(max dt deviation {spread:.3g} s vs median dt {dt:.3g} s); "
            "ABF1 traces require a uniform sample interval."
        )
    return dt, float(times[0])


def _instrument_scale(peak: float) -> float:
    """Pick the ABF instrument scale factor so the peak fits signed int16.

    Mirrors the scaling used by the pyabf ABF1 writer: the stored integer
    is ``physical * (resolution / range * scaleFactor)``; the reader
    multiplies back by ``range / (resolution * scaleFactor * gains)``.
    """
    resolution_over_range = _ADC_RESOLUTION / _ADC_RANGE
    scale_factor = 100.0
    if peak == 0:
        return scale_factor
    for _ in range(10):
        value_scale = resolution_over_range * scale_factor
        if peak <= 32767.0 / value_scale:
            break
        scale_factor /= 10.0
    return scale_factor


def _resolve_target_grid(
    times_list: Sequence[np.ndarray],
    sampling_rate: float | None,
    num_points: int | None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Build the common equally spaced target grid for resample mode.

    The target span is the union of the source spans. The grid is defined
    by ``num_points`` (linspace) and/or ``sampling_rate`` (step); if both
    are given they must agree.
    """
    start = float(min(times[0] for times in times_list))
    end = float(max(times[-1] for times in times_list))
    if end - start <= 0:
        raise FormatError("Resample target span is not positive.")

    if num_points is not None:
        if isinstance(num_points, bool) or not isinstance(num_points, int):
            raise FormatError("num_points must be an integer.")
        if num_points < 2:
            raise FormatError("num_points must be >= 2.")
        target = np.linspace(start, end, num_points, dtype=np.float64)
        if sampling_rate is not None:
            implied_rate = (num_points - 1) / (end - start)
            rate = float(sampling_rate)
            if abs(implied_rate - rate) > max(1e-2, _TIME_REL_TOL * rate):
                raise FormatError(
                    f"sampling_rate {rate} Hz and num_points {num_points} "
                    f"imply {implied_rate:.3g} Hz on this span; they disagree."
                )
    elif sampling_rate is not None:
        rate = float(sampling_rate)
        if rate <= 0:
            raise FormatError(f"sampling_rate must be positive, got {rate}.")
        step = 1.0 / rate
        target = np.arange(start, end + step * 0.5, step, dtype=np.float64)
        if target[-1] < end - _DT_ABS_TOL:
            target = np.append(target, end)
        num_points = int(target.size)
    else:
        raise FormatError(
            "resample=True requires sampling_rate and/or num_points to "
            "define the common target grid."
        )

    target_dt = float(target[1] - target[0]) if target.size > 1 else 0.0
    meta: dict[str, Any] = {
        "t_start": start,
        "t_end": end,
        "num_points": int(target.size),
        "delta_t": target_dt,
        "sample_rate_hz": float((target.size - 1) / (end - start)),
    }
    return target, meta


def _resample_channel(
    source_x: np.ndarray,
    source_y: np.ndarray,
    target_x: np.ndarray,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Linearly interpolate one channel onto the target grid.

    Samples outside the source span are held at the source endpoint
    (edge-hold, NumPy ``interp`` default); this is flagged in the channel
    metadata rather than hidden.
    """
    source_dt = float(np.median(np.diff(source_x)))
    edge_hold = bool(
        source_x[0] > target_x[0] + _DT_ABS_TOL
        or source_x[-1] < target_x[-1] - _DT_ABS_TOL
    )
    oversampled = bool(target_x[1] - target_x[0] < source_dt - _DT_ABS_TOL)
    interpolated = np.interp(target_x, source_x, source_y)
    if not np.all(np.isfinite(interpolated)):
        raise FormatError("Interpolation produced non-finite values; check source grid.")
    meta = {
        "source_points": int(source_x.size),
        "source_start": float(source_x[0]),
        "source_end": float(source_x[-1]),
        "source_dt_median": source_dt,
        "target_points": int(target_x.size),
        "edge_hold": edge_hold,
        "oversampled": oversampled,
    }
    return interpolated, meta


def _build_header(
    channels: Sequence[Any],
    intensities_list: Sequence[np.ndarray],
    sample_rate_hz: float,
    comment: str,
) -> bytearray:
    channel_count = len(channels)
    point_count = intensities_list[0].shape[0]
    aggregate_points = channel_count * point_count

    if not (1 <= channel_count <= _ABF1_MAX_CHANNELS):
        raise FormatError(f"invalid channel count: {channel_count}")
    if point_count < 1:
        raise FormatError("channel has no samples")
    if not math.isfinite(sample_rate_hz) or sample_rate_hz <= 0:
        raise FormatError(f"invalid sample rate: {sample_rate_hz}")

    header = bytearray(_HEADER_BLOCKS * _BLOCK_BYTES)

    # Comment fields carry the lossy/non-raw marker and the sidecar pointer
    # so a standalone ABF cannot be mistaken for a raw-intensity export.
    struct.pack_into(
        "<56s", header, _OFF_FILE_COMMENT_OLD, _ascii_fixed(comment, 56)
    )
    struct.pack_into(
        "<128s", header, _OFF_FILE_COMMENT_NEW, _ascii_fixed(comment, 128)
    )

    struct.pack_into("<4s", header, _OFF_SIGNATURE, b"ABF ")
    struct.pack_into("<f", header, _OFF_FILE_VERSION, 1.65)
    struct.pack_into("<h", header, 36, 1)  # nFileType: 1 = ABF file
    struct.pack_into("<h", header, _OFF_OPERATION_MODE, _OPERATION_MODE_GAP_FREE)
    struct.pack_into("<i", header, _OFF_ACTUAL_ACQ_LENGTH, aggregate_points)
    struct.pack_into("<i", header, _OFF_ACTUAL_EPISODES, 1)
    struct.pack_into("<i", header, _OFF_DATA_SECTION_PTR, _HEADER_BLOCKS)
    struct.pack_into("<h", header, _OFF_DATA_FORMAT, _DATA_FORMAT_INT16)
    struct.pack_into("<h", header, _OFF_SIMULTANEOUS_SCAN, 0)  # multiplexed
    struct.pack_into("<h", header, _OFF_NUM_CHANNELS, channel_count)
    # Per-channel sample interval in microseconds. The ABF1/ABF2 notes and
    # the pyabf reader divide the aggregate clock by the channel count, so
    # the stored interval is scaled by ``channel_count``.
    struct.pack_into(
        "<f", header, _OFF_SAMPLE_INTERVAL, 1e6 / (sample_rate_hz * channel_count)
    )
    struct.pack_into("<i", header, _OFF_SAMPLES_PER_EPISODE, point_count)
    struct.pack_into("<f", header, _OFF_ADC_RANGE, _ADC_RANGE)
    struct.pack_into("<i", header, _OFF_ADC_RESOLUTION, _ADC_RESOLUTION)

    for phys in range(_ABF1_MAX_CHANNELS):
        logical = phys if phys < channel_count else -1
        struct.pack_into("<h", header, _OFF_PHYS_TO_LOGICAL_MAP + phys * 2, logical)
        struct.pack_into("<h", header, _OFF_SAMPLING_SEQ + phys * 2, logical)

    for ch, chrom in enumerate(channels):
        name = str(getattr(chrom, "id", f"CH{ch}"))
        unit = _channel_unit(chrom)
        struct.pack_into(
            "<10s", header, _OFF_CHANNEL_NAME + ch * 10, _ascii_fixed(name, 10)
        )
        struct.pack_into(
            "<8s", header, _OFF_CHANNEL_UNITS + ch * 8, _ascii_fixed(unit, 8)
        )
        struct.pack_into("<f", header, _OFF_PROG_GAIN + ch * 4, 1.0)
        struct.pack_into("<f", header, _OFF_SIGNAL_GAIN + ch * 4, 1.0)
        struct.pack_into("<f", header, _OFF_INSTRUMENT_OFFSET + ch * 4, 0.0)
        struct.pack_into("<f", header, _OFF_SIGNAL_OFFSET + ch * 4, 0.0)

        peak = float(np.max(np.abs(intensities_list[ch])))
        scale_factor = _instrument_scale(peak)
        struct.pack_into(
            "<f", header, _OFF_INSTRUMENT_SCALE + ch * 4, scale_factor
        )

    return header


def _encode_data(
    intensities_list: Sequence[np.ndarray],
    scale_factors: Sequence[float],
) -> tuple[bytearray, list[dict[str, Any]]]:
    """Quantize traces to signed int16 and collect per-channel stats.

    Returns the packed buffer plus, per channel, the clipped-sample count,
    the maximum absolute quantization error in physical units, and the count
    of samples that round to integer zero (near-zero collapse). Both strict
    and resample paths go through this quantization step, so no ABF written
    here is a raw-intensity lossless export.
    """
    channel_count = len(intensities_list)
    point_count = intensities_list[0].shape[0]
    if channel_count < 1 or point_count < 1:
        raise FormatError("cannot encode an empty ABF trace")
    total = channel_count * point_count
    data_blocks = int(math.ceil(total * 2 / _BLOCK_BYTES))
    buffer = bytearray((data_blocks + _HEADER_BLOCKS) * _BLOCK_BYTES)
    data_offset = _HEADER_BLOCKS * _BLOCK_BYTES

    resolution_over_range = _ADC_RESOLUTION / _ADC_RANGE
    channel_stats: list[dict[str, Any]] = []
    for ch in range(channel_count):
        value_scale = resolution_over_range * scale_factors[ch]
        clipped = 0
        near_zero = 0
        max_abs_error = 0.0
        for point in range(point_count):
            physical = float(intensities_list[ch][point])
            scaled = physical * value_scale
            rounded = int(round(scaled))
            if rounded < -32768 or rounded > 32767:
                clipped += 1
            stored = max(-32768, min(32767, rounded))
            reconstructed = stored / value_scale
            error = abs(physical - reconstructed)
            if error > max_abs_error:
                max_abs_error = float(error)
            if rounded == 0:
                near_zero += 1
            position = data_offset + (point * channel_count + ch) * 2
            struct.pack_into("<h", buffer, position, stored)
        channel_stats.append(
            {
                "clipped_samples": clipped,
                "max_abs_quantization_error": max_abs_error,
                "near_zero_rounding_count": near_zero,
            }
        )
    return buffer, channel_stats


def _write_sidecar(sidecar_path: Path, report: dict[str, Any]) -> None:
    sidecar_path.parent.mkdir(parents=True, exist_ok=True)
    with open(sidecar_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


# Bounds for the same-directory pair lock. The lock serializes only the two
# ``os.replace`` calls that commit main + sidecar; staging stays unlocked.
_PAIR_LOCK_TIMEOUT_SECONDS = 5.0
_PAIR_LOCK_RETRY_SECONDS = 0.01


def _pair_lock_path(destination: Path) -> Path:
    return destination.parent / f".{destination.name}.pair.lock"


def _acquire_pair_lock(lock_path: Path) -> tuple[Path, int]:
    """Acquire an exclusive advisory ``flock``; return ``(path, fd)`` handle.

    The stable lock sibling is created with ``O_CREAT`` and kept on disk after
    release. The kernel releases the lock if the holder crashes, so no stale
    deletion, owner token, or release/read-back race is involved. The
    non-blocking attempt retries until the ``time.monotonic()`` deadline.
    ``flock`` is a POSIX Unix primitive; this package targets Linux/macOS.
    """
    deadline = time.monotonic() + _PAIR_LOCK_TIMEOUT_SECONDS
    retryable = {errno.EAGAIN, errno.EACCES, getattr(errno, "EWOULDBLOCK", errno.EAGAIN)}
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lock_path, fd
            except OSError as exc:
                if exc.errno not in retryable:
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"timed out after {_PAIR_LOCK_TIMEOUT_SECONDS}s waiting "
                        f"for the ABF pair lock {lock_path.name}"
                    ) from None
                time.sleep(_PAIR_LOCK_RETRY_SECONDS)
    except BaseException:
        os.close(fd)
        raise


def _release_pair_lock(handle: tuple[Path, int]) -> None:
    """Unlock and close the handle; the lock file itself is retained."""
    _lock_path, fd = handle
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _staged_sibling(destination: Path, label: str) -> Path:
    """Create a unique hidden sibling staged next to ``destination``.

    ``tempfile.mkstemp`` keeps the file in the destination directory so the
    paired ``os.replace`` calls stay on one filesystem, and the random suffix
    makes the name unique within the directory: concurrent threads or
    processes writing the same target do not collide on a PID-only name. The
    descriptor is closed before the bytes are written through the path.
    """
    fd, staged_name = tempfile.mkstemp(
        dir=str(destination.parent),
        prefix=f".{destination.name}.{label}.",
        suffix="",
    )
    os.close(fd)
    return Path(staged_name)


def _atomic_write_pair(
    main_bytes: bytes,
    destination: Path,
    sidecar_bytes: bytes | None,
    sidecar_path: Path | None,
    *,
    overwrite: bool = False,
    lock_target: Path | None = None,
) -> None:
    """Commit the main ABF and its sidecar JSON as a paired transaction.

    Both files are written to hidden temporary siblings first. The sidecar
    is renamed into place before the main file; if the main rename fails the
    sidecar is rolled back. Any failure removes every temporary file left
    behind, so neither an orphan main file nor an orphan sidecar survives a
    failed export.

    When ``overwrite`` is false, an existing main file or sidecar is refused
    under the pair lock instead of being replaced.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    main_tmp = _staged_sibling(destination, "tmp")
    side_tmp: Path | None = None
    if sidecar_path is not None:
        sidecar_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            side_tmp = _staged_sibling(sidecar_path, "tmp")
        except BaseException:
            _safe_unlink(main_tmp)
            raise

    main_committed = False
    side_committed = False
    lock_path = _pair_lock_path(lock_target or destination)
    lock_handle: tuple[Path, int] | None = None
    try:
        main_tmp.write_bytes(main_bytes)
        if side_tmp is not None and sidecar_bytes is not None:
            side_tmp.write_bytes(sidecar_bytes)
        # Serialize the paired commit: without this, two concurrent exports
        # can interleave their sidecar/main renames and leave a main file
        # paired with the other run's sidecar.
        lock_handle = _acquire_pair_lock(lock_path)
        if not overwrite:
            if destination.exists():
                raise FileExistsError(
                    f"Output exists (use overwrite=True): {destination}"
                )
            if sidecar_path is not None and sidecar_path.exists():
                raise FileExistsError(
                    f"Sidecar exists (use overwrite=True): {sidecar_path}"
                )
        if side_tmp is not None:
            os.replace(side_tmp, sidecar_path)
            side_committed = True
        os.replace(main_tmp, destination)
        main_committed = True
    except BaseException:
        if not main_committed:
            _safe_unlink(main_tmp)
        if side_tmp is not None and not side_committed:
            _safe_unlink(side_tmp)
        if side_committed and not main_committed:
            _safe_unlink(sidecar_path)
        raise
    finally:
        if lock_handle is not None:
            _release_pair_lock(lock_handle)


def write_abf(
    chromatograms: Iterable[Any],
    output: str | Path | BinaryIO,
    *,
    sampling_rate: float | None = None,
    resample: bool = False,
    num_points: int | None = None,
    sidecar: str | Path | None = None,
    overwrite: bool = False,
    run_source: str | Path | None = None,
    lock_target: Path | None = None,
) -> int:
    """Export chromatographic channels to an ABF1 file.

    Parameters
    ----------
    chromatograms:
        Iterable of :class:`~agilent_raw.models.Chromatogram`-like objects.
    output:
        Destination path (``str``/``Path``) or an open binary stream. A
        caller-owned stream is written to but never closed.
    sampling_rate:
        Per-channel sample rate in Hz. In strict mode it must agree with
        the source grid; in resample mode it defines the target step
        (used together with or instead of ``num_points``).
    resample:
        ``False`` (default) rejects any channel whose grid differs from
        the shared strict grid. ``True`` linearly interpolates every
        channel onto a common target grid. Both modes are lossy: traces
        are quantized to signed int16, and resample mode additionally
        interpolates; the sidecar metadata records which.
    num_points:
        Resample-only: number of samples on the common target grid.
    sidecar:
        Optional explicit sidecar JSON path. For a path ``output`` the
        default sidecar is ``<output>.json``. No sidecar is written for a
        stream output unless ``sidecar`` names a path.
    overwrite:
        Refuse an existing main file or sidecar when false (the default);
        only replace committed targets when true. Stream outputs bypass the
        path gate.
    run_source:
        Acquisition-level source identifier used as the fallback when a
        channel does not carry its own ``source`` metadata. Missing values
        stay ``null``; no source name is invented.

    Returns
    -------
    int
        Number of chromatographic channels written.

    Raises
    ------
    UnsupportedFormatError
        A spectrum (``mz_array``-bearing) object is passed; ABF cannot hold
        lossless mass spectra.
    FormatError
        Empty input, mismatched array lengths, non-finite values,
        non-uniform/non-monotonic grids, single-point traces, more than 16
        channels, channels on incompatible grids, or an underspecified /
        inconsistent resample target.
    """
    collected: list[Any] = list(chromatograms)
    if not collected:
        raise FormatError("No chromatograms supplied for ABF export.")

    for chrom in collected:
        _validate_spectrum_payload(chrom)

    if len(collected) > _ABF1_MAX_CHANNELS:
        raise FormatError(
            f"ABF1 supports at most {_ABF1_MAX_CHANNELS} ADC channels; "
            f"received {len(collected)}."
        )

    times_list: list[np.ndarray] = []
    intensities_list: list[np.ndarray] = []
    for index, chrom in enumerate(collected):
        times, intensities = _validate_channel(chrom, index)
        times_list.append(times)
        intensities_list.append(intensities)

    channel_reports: list[dict[str, Any]] = []
    target_grid: dict[str, Any]
    run_source_str = str(run_source) if run_source is not None else None

    if resample:
        for ch, times in enumerate(times_list):
            _check_monotonic(times, str(getattr(collected[ch], "id", ch)))
        target_x, target_grid = _resolve_target_grid(
            times_list, sampling_rate, num_points
        )
        output_intensities: list[np.ndarray] = []
        for ch, chrom in enumerate(collected):
            resampled, meta = _resample_channel(
                times_list[ch], intensities_list[ch], target_x
            )
            output_intensities.append(resampled)
            meta["id"] = str(getattr(chrom, "id", f"CH{ch}"))
            meta["kind"] = str(getattr(chrom, "kind", "other"))
            meta["unit"] = _channel_unit(chrom)
            meta.update(_channel_provenance(chrom, run_source_str))
            channel_reports.append(meta)
        sample_rate_hz = target_grid["sample_rate_hz"]
    else:
        # Strict mode: every channel already shares one uniform grid.
        grids: list[tuple[float, float]] = []
        for ch, times in enumerate(times_list):
            label = str(getattr(collected[ch], "id", ch))
            grids.append(_uniform_grid(times, label))

        point_count = times_list[0].shape[0]
        reference_times = times_list[0]
        for ch, times in enumerate(times_list[1:], start=1):
            if times.shape[0] != point_count:
                raise FormatError(
                    f"ABF channel {ch} has {times.shape[0]} points but "
                    f"channel 0 has {point_count}; multiplexed ABF1 channels "
                    "share one grid (pass resample=True to interpolate)."
                )
            if not np.allclose(
                times, reference_times, atol=_DT_ABS_TOL, rtol=_TIME_REL_TOL
            ):
                raise FormatError(
                    f"ABF channel {ch} retention times differ from channel "
                    "0; all channels must share the same time grid "
                    "(pass resample=True to interpolate)."
                )

        dt = grids[0][0]
        derived_rate = 1.0 / dt
        if sampling_rate is None:
            sample_rate_hz = derived_rate
        else:
            sample_rate_hz = float(sampling_rate)
            if sample_rate_hz <= 0:
                raise FormatError(
                    f"sampling_rate must be positive, got {sample_rate_hz}."
                )
            rate_tol = max(1e-2, _TIME_REL_TOL * derived_rate)
            if abs(sample_rate_hz - derived_rate) > rate_tol:
                raise FormatError(
                    f"sampling_rate {sample_rate_hz} Hz is inconsistent "
                    f"with the time grid ({derived_rate:.3g} Hz); adjust "
                    "the grid or the override."
                )

        target_grid = {
            "t_start": float(reference_times[0]),
            "t_end": float(reference_times[-1]),
            "num_points": int(point_count),
            "delta_t": dt,
            "sample_rate_hz": derived_rate,
        }
        output_intensities = intensities_list
        for ch, chrom in enumerate(collected):
            source_dt = float(np.median(np.diff(times_list[ch])))
            report: dict[str, Any] = {
                "id": str(getattr(chrom, "id", f"CH{ch}")),
                "kind": str(getattr(chrom, "kind", "other")),
                "unit": _channel_unit(chrom),
                "source_points": int(times_list[ch].size),
                "source_start": float(times_list[ch][0]),
                "source_end": float(times_list[ch][-1]),
                "source_dt_median": source_dt,
                "target_points": int(point_count),
                "edge_hold": False,
                "oversampled": False,
            }
            report.update(_channel_provenance(chrom, run_source_str))
            channel_reports.append(report)

    # Resolve destination / sidecar paths before building the header so the
    # embedded comment can carry the sidecar file name.
    is_stream = hasattr(output, "write")
    if is_stream:
        destination: Path | None = None
        sidecar_path = Path(sidecar) if sidecar is not None else None
    else:
        destination = Path(output)
        sidecar_path = (
            Path(sidecar)
            if sidecar is not None
            else Path(str(destination) + ".json")
        )

    sidecar_name = sidecar_path.name if sidecar_path is not None else ""
    if resample:
        comment = (
            "agilent-raw: resampled linear interpolation; int16 quantized; "
            f"lossy, not raw; sidecar={sidecar_name}"
        )
    else:
        comment = (
            "agilent-raw: int16 quantized; lossy, not raw; no resampling; "
            f"sidecar={sidecar_name}"
        )

    header = _build_header(
        collected, output_intensities, sample_rate_hz, comment
    )

    scale_factors = [
        _instrument_scale(float(np.max(np.abs(intensities))))
        for intensities in output_intensities
    ]
    buffer, channel_stats = _encode_data(output_intensities, scale_factors)
    buffer[: len(header)] = header

    # Per-channel quantization stats attach to the channel report alongside
    # its provenance fields. ``clipped_samples`` is also mirrored into the
    # ``scaling`` block for backward compatibility.
    for report, stats in zip(channel_reports, channel_stats):
        report.update(stats)

    report: dict[str, Any] = {
        "format_name": "ABF1",
        "writer": "agilent_raw.writers.abf",
        "resampled": bool(resample),
        "interpolation": "linear" if resample else None,
        # Signed-int16 quantization applies in both modes: strict means no
        # resampling, not lossless. No export through this writer preserves
        # raw intensities.
        "lossy": True,
        "raw_intensities": False,
        "quantization": {
            "format": "signed 16-bit integer (int16)",
            "description": (
                "Each channel is scaled to fit the signed int16 range, "
                "rounded to the nearest integer, and clipped to ±32767. "
                "Strict (no-resample) traces are still quantized, so this "
                "ABF is not a raw-intensity, lossless container. Per-channel "
                "max absolute quantization error and near-zero collapse are "
                "reported in channels[]."
            ),
        },
        "sidecar": sidecar_name or None,
        "target_grid": target_grid,
        "channels": channel_reports,
        "scaling": {
            "adc_range": _ADC_RANGE,
            "adc_resolution": _ADC_RESOLUTION,
            "instrument_scale_factor": list(scale_factors),
            "clipped_samples": [s["clipped_samples"] for s in channel_stats],
        },
    }
    sidecar_text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"

    if is_stream:
        output.write(bytes(buffer))  # type: ignore[union-attr]
        if sidecar_path is not None:
            if not overwrite and sidecar_path.exists():
                raise FileExistsError(
                    f"Sidecar exists (use overwrite=True): {sidecar_path}"
                )
            _write_sidecar(sidecar_path, report)
    else:
        _atomic_write_pair(
            bytes(buffer),
            destination,
            sidecar_text.encode("utf-8"),
            sidecar_path,
            overwrite=overwrite,
            lock_target=lock_target,
        )

    return len(collected)
