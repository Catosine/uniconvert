"""High-level, streaming format conversion."""
from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

import numpy as np
from filelock import FileLock

from .exceptions import OperationCancelledError
from .models import Chromatogram, ConversionResult, Spectrum

_FORMATS = {
    ".mzml": ("mzml", "uniconvert.writers.mzml", "write_mzml"),
    ".ms1": ("ms1", "uniconvert.writers.text", "write_ms1"),
    ".ms2": ("ms2", "uniconvert.writers.text", "write_ms2"),
    ".mgf": ("mgf", "uniconvert.writers.text", "write_mgf"),
    ".msp": ("msp", "uniconvert.writers.text", "write_msp"),
    ".csv": ("csv", "uniconvert.writers.text", "write_csv"),
    ".abf": ("abf", "uniconvert.writers.abf", "write_abf"),
}


def available_formats() -> tuple[str, ...]:
    """Return canonical output format names supported by this installation."""
    return tuple(name for name, _, _ in _FORMATS.values())


def _resolve_format(output: Path, output_format: str | None):
    from .exceptions import UnsupportedFormatError

    key = (output_format or output.suffix).lower().lstrip(".")
    for extension, value in _FORMATS.items():
        if key == extension.lstrip(".") or key == value[0]:
            return value
    raise UnsupportedFormatError(
        f"Unknown output format {output_format or output.suffix!r}; "
        f"choose one of: {', '.join(available_formats())}"
    )


def _load_writer(module_name: str, function_name: str) -> Callable[..., int]:
    from importlib import import_module

    return getattr(import_module(module_name), function_name)


def _staged_sibling(destination: Path, suffix: str) -> Path:
    """Create a unique hidden sibling staged next to ``destination``.

    ``tempfile.mkstemp`` places the file in the destination's directory so the
    final ``os.replace`` stays on one filesystem, and the random suffix keeps
    the name unique within that directory. Concurrent callers in the same
    process (threads) therefore do not collide on a PID-only name, and a PID
    reuse across processes cannot clash either. The empty placeholder is
    removed before returning: the staged path must not exist until the writer
    actually produces it, so a writer that lands no file is still detected.
    """
    fd, staged_name = tempfile.mkstemp(
        dir=str(destination.parent),
        prefix=f".{destination.name}.",
        suffix=suffix,
    )
    os.close(fd)
    os.unlink(staged_name)
    return Path(staged_name)


_PROMOTE_LOCK_TIMEOUT_SECONDS = 5.0
_PROMOTE_LOCK_RETRY_SECONDS = 0.01


def _promote_lock_path(destination: Path) -> Path:
    return destination.parent / f".{destination.name}.promote.lock"


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _check_cancelled(should_cancel: Callable[[], bool] | None) -> None:
    """Poll the caller's cancellation predicate and raise if it fired.

    Checked only at Python-level boundaries (spectrum edges, before/after ABF
    materialization, before promotion). A single native decode block in flight
    cannot be interrupted; cancellation takes effect at the next boundary.
    """
    if should_cancel is not None and should_cancel():
        raise OperationCancelledError(
            "Conversion cancelled at the caller's request."
        )


def _acquire_promote_lock(lock_path: Path) -> tuple[Path, FileLock]:
    """Acquire an exclusive advisory lock; return ``(path, lock)`` handle.

    The stable lock sibling is created on first use and kept on disk after
    release. ``filelock`` serializes both threads (in-process mutex) and
    processes (native file lock: ``flock`` on POSIX, ``msvcrt`` on Windows),
    and the OS releases the lock automatically if the holder crashes, so there
    is no stale-file deletion, owner token, or read-back race between release
    and a new holder. Acquisition polls until the ``time.monotonic()``
    deadline; waiting longer raises :class:`TimeoutError`.
    """
    lock = FileLock(
        str(lock_path),
        timeout=_PROMOTE_LOCK_TIMEOUT_SECONDS,
        mode=0o644,
    )
    lock.acquire(poll_interval=_PROMOTE_LOCK_RETRY_SECONDS)
    return lock_path, lock


def _release_promote_lock(handle: tuple[Path, FileLock]) -> None:
    """Release the lock; the lock file itself is retained."""
    _lock_path, lock = handle
    lock.release()


def _metadata_mapping(metadata: Any) -> dict[str, Any]:
    """Project reader run metadata onto the mapping text writers consume.

    Text writers read ``instrument`` / ``instrument_type`` and
    ``creation_date`` / ``acquisition_time`` from a plain mapping; the
    contract object exposes them as attributes. A missing instrument stays
    ``None`` and the writer omits its header line rather than guessing.
    """
    if metadata is None:
        return {}
    if isinstance(metadata, Mapping):
        return {k: v for k, v in metadata.items() if v is not None}
    mapping = {
        "instrument": getattr(metadata, "instrument", None),
        "creation_date": getattr(metadata, "acquisition_time", None),
    }
    return {k: v for k, v in mapping.items() if v is not None}


def _tic_from_spectra(spectra: Iterable[Spectrum]) -> Iterator[Chromatogram]:
    from .exceptions import FormatError

    times: list[float] = []
    intensities: list[float] = []
    for spectrum in spectra:
        if spectrum.retention_time is None:
            raise FormatError(
                "ABF TIC export requires every spectrum to have a retention time; "
                f"spectrum scan_id={spectrum.scan_id!r} is missing its retention time"
            )
        times.append(float(spectrum.retention_time))
        intensities.append(float(np.sum(spectrum.intensity_array, dtype=np.float64)))
    if times:
        yield Chromatogram(
            id="TIC",
            times=np.asarray(times, dtype=np.float64),
            intensities=np.asarray(intensities, dtype=np.float64),
            kind="TIC",
            metadata={"derived_from": "sum of each mass spectrum"},
        )


def convert(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    output_format: str | None = None,
    *,
    reader_options: dict[str, Any] | None = None,
    writer_options: dict[str, Any] | None = None,
    progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> ConversionResult:
    """Convert an Agilent acquisition without retaining all spectra in memory.

    The destination is written atomically. Existing files are not overwritten unless
    ``writer_options={'overwrite': True}`` is supplied. ABF receives native
    chromatograms when available, otherwise a derived TIC; it never receives m/z
    spectra because ABF has no lossless mass-spectrum representation.

    ``should_cancel`` is an optional zero-argument predicate polled at spectrum
    boundaries, before/after ABF materialization, and before the final
    promotion. When it returns true the pipeline raises
    :class:`~uniconvert.exceptions.OperationCancelledError`; the staged
    partial and any committed sidecar are rolled back by the standard cleanup.
    """
    from .exceptions import FormatError
    from .registry import open_raw

    started = time.perf_counter()
    source = Path(input_path)
    destination = Path(output_path)
    _, module_name, function_name = _resolve_format(destination, output_format)
    canonical = _resolve_format(destination, output_format)[0]
    options = dict(writer_options or {})
    overwrite = bool(options.pop("overwrite", False))
    if destination.exists() and not overwrite:
        raise FileExistsError(f"Output exists (use overwrite=True): {destination}")
    if not destination.parent.is_dir():
        raise FileNotFoundError(f"Output directory does not exist: {destination.parent}")

    temporary = _staged_sibling(destination, ".partial")
    # ABF pairs a report JSON beside the main file. The pipeline hands the
    # writer the *final* sidecar path so the report ``sidecar`` field and the
    # ABF header comment name the file that sits beside the final ABF, not the
    # staged partial. Any sidecar already committed is rolled back if the
    # main file cannot be promoted. A caller-supplied explicit ``sidecar``
    # option is passed through untouched.
    sidecar_final: Path | None = None
    sidecar_injected = False
    if canonical == "abf":
        sidecar_final = Path(str(destination) + ".json")
    if sidecar_final is not None and sidecar_final.exists() and not overwrite:
        raise FileExistsError(f"Sidecar exists (use overwrite=True): {sidecar_final}")

    def _rollback_sidecar() -> None:
        if sidecar_injected and sidecar_final is not None and not destination.exists():
            try:
                sidecar_final.unlink()
            except FileNotFoundError:
                pass

    spectra_written = 0
    chromatograms_written = 0
    promote_lock = _promote_lock_path(destination)
    lock_handle: tuple[Path, FileLock] | None = None

    def _recheck_targets_locked() -> None:
        if destination.exists() and not overwrite:
            raise FileExistsError(
                f"Output exists (use overwrite=True): {destination}"
            )
        if (
            sidecar_final is not None
            and sidecar_final.exists()
            and not overwrite
        ):
            raise FileExistsError(
                f"Sidecar exists (use overwrite=True): {sidecar_final}"
            )

    try:
        with open_raw(source, **dict(reader_options or {})) as reader:
            writer = _load_writer(module_name, function_name)
            if canonical == "abf":
                # Materialize channels without holding the lock; only the sidecar
                # + main pair commit needs mutual exclusion.
                _check_cancelled(should_cancel)
                chromatograms = list(reader.iter_chromatograms())
                if not chromatograms:
                    _check_cancelled(should_cancel)

                    def _tic_spectra():
                        for spectrum in reader.iter_spectra():
                            _check_cancelled(should_cancel)
                            yield spectrum

                    chromatograms = list(_tic_from_spectra(_tic_spectra()))
                if not chromatograms:
                    raise FormatError("No chromatograms or spectra available for ABF export")
                # Re-poll after materialization: the channel list and derived TIC
                # sweep may have taken a while, and cancellation must land
                # before the pair write commits anything.
                _check_cancelled(should_cancel)
                # The sidecar is committed inside the writer, so the lock is
                # held across the ABF pair write: otherwise a concurrent peer
                # could commit its sidecar ahead of this run's main file.
                lock_handle = _acquire_promote_lock(promote_lock)
                _recheck_targets_locked()
                abf_options = dict(options)
                abf_options["overwrite"] = overwrite
                run_source = getattr(reader.metadata, "source", None)
                abf_options["run_source"] = str(run_source) if run_source is not None else None
                # Anchor the pair lock to the stable final target: the staged
                # partial name carries a random suffix and must not leave a
                # per-run lock sibling behind.
                abf_options["lock_target"] = destination
                if sidecar_final is not None and "sidecar" not in abf_options:
                    abf_options["sidecar"] = sidecar_final
                    sidecar_injected = True
                _check_cancelled(should_cancel)
                chromatograms_written = writer(chromatograms, temporary, **abf_options)
            else:
                def counted() -> Iterator[Spectrum]:
                    nonlocal spectra_written
                    for spectrum in reader.iter_spectra():
                        _check_cancelled(should_cancel)
                        level = int(getattr(spectrum, "ms_level", 1))
                        # The unified MS1/MS2 dialects are level-specific. A
                        # real MS/MS acquisition interleaves both levels, so
                        # select the requested stream here while keeping the
                        # direct writer APIs strict about their inputs.
                        if canonical == "ms1" and level != 1:
                            continue
                        if canonical == "ms2" and level < 2:
                            continue
                        spectra_written += 1
                        if progress is not None:
                            progress(spectra_written)
                        yield spectrum

                if canonical == "mzml":
                    common: dict[str, Any] = {
                        "source": source, "metadata": reader.metadata,
                    }
                else:
                    # Text writers take a metadata mapping (instrument,
                    # acquisition time); an absent instrument is left None so
                    # the writer omits the header line instead of guessing.
                    common = {"metadata": _metadata_mapping(reader.metadata)}
                common.update(options)
                writer(counted(), temporary, **common)
                if spectra_written == 0:
                    if canonical == "ms1":
                        raise FormatError(
                            "Acquisition contains no MS1 full-scan spectra "
                            "(ms_level == 1) for MS1 export"
                        )
                    if canonical == "ms2":
                        raise FormatError(
                            "Acquisition contains no MS/MS spectra "
                            "(ms_level >= 2) for MS2 export"
                        )
                    raise FormatError("Acquisition contains no mass spectra")
                # Serialize the check-then-promote decision across threads and
                # processes. The entry gate alone is check-then-act: concurrent
                # creators can both pass it, so the destination is re-tested
                # under the same-directory mutex before the staged file is
                # committed. Staging stays unlocked so peers stage in parallel.
                lock_handle = _acquire_promote_lock(promote_lock)
                _recheck_targets_locked()
        _check_cancelled(should_cancel)
        if not temporary.exists():
            _rollback_sidecar()
            raise FormatError(
                f"Writer {module_name}.{function_name} returned without producing "
                f"the staged file {temporary}; the output cannot be promoted to "
                f"{destination}"
            )
        try:
            os.replace(temporary, destination)
        except FileNotFoundError as exc:
            _rollback_sidecar()
            raise FormatError(
                f"Writer {module_name}.{function_name} left no staged file at "
                f"{temporary}; cannot promote to {destination}: {exc}"
            ) from exc
        except BaseException:
            _rollback_sidecar()
            raise
    except BaseException:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        _rollback_sidecar()
        raise
    finally:
        if lock_handle is not None:
            _release_promote_lock(lock_handle)
    return ConversionResult(
        input_path=source,
        output_path=destination,
        output_format=canonical,
        spectra_written=spectra_written,
        chromatograms_written=chromatograms_written,
        elapsed_seconds=time.perf_counter() - started,
    )
