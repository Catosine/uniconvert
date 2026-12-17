"""High-level, streaming format conversion."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

import numpy as np

from .models import Chromatogram, ConversionResult, Spectrum

_FORMATS = {
    ".mzml": ("mzml", "agilent_raw.writers.mzml", "write_mzml"),
    ".ms1": ("ms1", "agilent_raw.writers.text", "write_ms1"),
    ".ms2": ("ms2", "agilent_raw.writers.text", "write_ms2"),
    ".mgf": ("mgf", "agilent_raw.writers.text", "write_mgf"),
    ".msp": ("msp", "agilent_raw.writers.text", "write_msp"),
    ".csv": ("csv", "agilent_raw.writers.text", "write_csv"),
    ".abf": ("abf", "agilent_raw.writers.abf", "write_abf"),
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
) -> ConversionResult:
    """Convert an Agilent acquisition without retaining all spectra in memory.

    The destination is written atomically. Existing files are not overwritten unless
    ``writer_options={'overwrite': True}`` is supplied. ABF receives native
    chromatograms when available, otherwise a derived TIC; it never receives m/z
    spectra because ABF has no lossless mass-spectrum representation.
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

    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.partial")
    # The ABF writer pairs a report JSON beside the main file; stage it next
    # to the partial so the main ABF and sidecar promote as one pair.
    sidecar_staged: Path | None = None
    sidecar_final: Path | None = None
    if canonical == "abf":
        sidecar_staged = Path(str(temporary) + ".json")
        sidecar_final = Path(str(destination) + ".json")
    if temporary.exists():
        temporary.unlink()
    if sidecar_staged is not None and sidecar_staged.exists():
        sidecar_staged.unlink()
    spectra_written = 0
    chromatograms_written = 0
    try:
        with open_raw(source, **dict(reader_options or {})) as reader:
            writer = _load_writer(module_name, function_name)
            if canonical == "abf":
                chromatograms = list(reader.iter_chromatograms())
                if not chromatograms:
                    chromatograms = list(_tic_from_spectra(reader.iter_spectra()))
                if not chromatograms:
                    raise FormatError("No chromatograms or spectra available for ABF export")
                abf_options = dict(options)
                if sidecar_staged is not None and "sidecar" not in abf_options:
                    abf_options["sidecar"] = sidecar_staged
                chromatograms_written = writer(chromatograms, temporary, **abf_options)
            else:
                def counted() -> Iterator[Spectrum]:
                    nonlocal spectra_written
                    for spectrum in reader.iter_spectra():
                        spectra_written += 1
                        if progress is not None:
                            progress(spectra_written)
                        yield spectrum

                common: dict[str, Any] = {}
                if canonical == "mzml":
                    common = {"source": source, "metadata": reader.metadata}
                common.update(options)
                writer(counted(), temporary, **common)
                if spectra_written == 0:
                    raise FormatError("Acquisition contains no mass spectra")
        if not temporary.exists():
            raise FormatError(
                f"Writer {module_name}.{function_name} returned without producing "
                f"the staged file {temporary}; the output cannot be promoted to "
                f"{destination}"
            )
        # Promote the sidecar first, then the main file. If the main rename
        # fails after the sidecar has landed, roll the sidecar back so no
        # orphan report survives a failed export.
        paired_sidecar = (
            sidecar_staged
            if sidecar_staged is not None and "sidecar" not in options
            else None
        )
        sidecar_committed = False
        try:
            if paired_sidecar is not None and paired_sidecar.exists():
                os.replace(paired_sidecar, sidecar_final)
                sidecar_committed = True
            try:
                os.replace(temporary, destination)
            except FileNotFoundError as exc:
                raise FormatError(
                    f"Writer {module_name}.{function_name} left no staged file at "
                    f"{temporary}; cannot promote to {destination}: {exc}"
                ) from exc
        except BaseException:
            if sidecar_committed:
                try:
                    sidecar_final.unlink()
                except FileNotFoundError:
                    pass
            raise
    except BaseException:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        if sidecar_staged is not None:
            try:
                sidecar_staged.unlink()
            except FileNotFoundError:
                pass
        raise
    return ConversionResult(
        input_path=source,
        output_path=destination,
        output_format=canonical,
        spectra_written=spectra_written,
        chromatograms_written=chromatograms_written,
        elapsed_seconds=time.perf_counter() - started,
    )
