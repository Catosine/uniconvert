"""High-level, streaming format conversion."""
from __future__ import annotations

import os
import time
from collections.abc import Mapping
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
    if temporary.exists():
        temporary.unlink()

    def _rollback_sidecar() -> None:
        if sidecar_injected and sidecar_final is not None and not destination.exists():
            try:
                sidecar_final.unlink()
            except FileNotFoundError:
                pass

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
                if sidecar_final is not None and "sidecar" not in abf_options:
                    abf_options["sidecar"] = sidecar_final
                    sidecar_injected = True
                chromatograms_written = writer(chromatograms, temporary, **abf_options)
            else:
                def counted() -> Iterator[Spectrum]:
                    nonlocal spectra_written
                    for spectrum in reader.iter_spectra():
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
                    raise FormatError("Acquisition contains no mass spectra")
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
    return ConversionResult(
        input_path=source,
        output_path=destination,
        output_format=canonical,
        spectra_written=spectra_written,
        chromatograms_written=chromatograms_written,
        elapsed_seconds=time.perf_counter() - started,
    )
