"""Command-line interface for ``agilent-raw``.

Subcommands
-----------
``agilent-raw info INPUT``
    Open an acquisition through :func:`agilent_raw.open_raw` and print its
    metadata (instrument, acquisition time, scan count, chromatogram channels).

``agilent-raw convert INPUT OUTPUT [--format FMT] [options]``
    Convert an acquisition through :func:`agilent_raw.convert`. The CLI only
    builds reader/writer option dictionaries and forwards them; all decoding
    and writing lives in the integrator's reader/writer modules.

``agilent-raw formats``
    List the output formats the writers support.

Exit codes follow the contract's loud-failure rule: every failure mode has a
distinct non-zero code instead of a bare stack trace.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable, Optional, Sequence, TextIO

__all__ = ["main", "build_parser", "FORMATS", "infer_format"]

# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2  # argparse default for bad usage
EXIT_OUTPUT_EXISTS = 3
EXIT_UNSUPPORTED_FORMAT = 4
EXIT_DEPENDENCY = 5
EXIT_FORMAT_ERROR = 6
EXIT_INPUT_MISSING = 7

# ---------------------------------------------------------------------------
# Format registry
#
# ``kind`` records what a writer consumes:
#   * ``spectra``      -- m/z peak lists (MS1/MS2 spectra)
#   * ``chromatogram`` -- time/intensity channels only. ABF is *not* an m/z
#     spectrum container; a lossless spectrum-to-ABF conversion must be
#     rejected by the writer. The CLI labels ABF explicitly as a
#     chromatogram/TIC export.
# ---------------------------------------------------------------------------
FORMATS: dict[str, dict[str, Any]] = {
    "mzml": {
        "kind": "spectra",
        "description": "MzML spectrum archive with PSI-MS CV terms",
        "extensions": (".mzml",),
    },
    "ms1": {
        "kind": "spectra",
        "description": "Plain-text MS1 peak table",
        "extensions": (".ms1",),
    },
    "ms2": {
        "kind": "spectra",
        "description": "Plain-text MS2 peak table",
        "extensions": (".ms2",),
    },
    "mgf": {
        "kind": "spectra",
        "description": "Mascot Generic Format peak list",
        "extensions": (".mgf",),
    },
    "msp": {
        "kind": "spectra",
        "description": "NIST MSP spectrum library",
        "extensions": (".msp",),
    },
    "csv": {
        "kind": "spectra",
        "description": "CSV peak table",
        "extensions": (".csv",),
    },
    "abf": {
        "kind": "chromatogram",
        "description": (
            "Chromatographic channel export (TIC/BPC/UV/FLD/FID/XIC); "
            "spectra are not convertible to ABF"
        ),
        "extensions": (".abf",),
    },
}


def infer_format(output_path: Path) -> Optional[str]:
    """Map an output file suffix to a registry format id; ``None`` if unknown."""
    suffix = output_path.suffix.lower()
    for format_id, meta in FORMATS.items():
        if suffix in meta["extensions"]:
            return format_id
    return None


# ---------------------------------------------------------------------------
# Public API resolution
#
# The reader/convert/exceptions modules are owned by the integrator and may
# not exist yet while this CLI is developed. Imports are resolved lazily so
# the CLI module stays importable on its own; unit tests inject fakes through
# ``_API`` instead of touching parallel source files.
# ---------------------------------------------------------------------------
_API: dict[str, Any] = {"open_raw": None, "convert": None, "exceptions": None}


def _resolve_api() -> tuple[Callable[..., Any], Callable[..., Any], Any]:
    if _API["open_raw"] is None:
        from agilent_raw import convert, open_raw  # noqa: F401  (lazy)
        from agilent_raw import exceptions  # noqa: F401  (lazy)

        _API["open_raw"] = open_raw
        _API["convert"] = convert
        _API["exceptions"] = exceptions
    return _API["open_raw"], _API["convert"], _API["exceptions"]


# ---------------------------------------------------------------------------
# Option parsing helpers
# ---------------------------------------------------------------------------
def _coerce_scalar(raw: str) -> Any:
    """Light coercion for ``KEY=VALUE`` passthrough options."""
    value = raw.strip()
    lowered = value.lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value


def _kv_pair(item: str) -> tuple[str, Any]:
    """argparse type callback for a repeated ``KEY=VALUE`` option."""
    if "=" not in item:
        raise argparse.ArgumentTypeError(f"expected KEY=VALUE, got '{item}'")
    key, raw_value = item.split("=", 1)
    key = key.strip()
    if not key:
        raise argparse.ArgumentTypeError(f"empty option key in '{item}'")
    return key, _coerce_scalar(raw_value)


def _merge_pairs(pairs: Sequence[tuple[str, Any]]) -> dict[str, Any]:
    return {key: value for key, value in pairs}


def _reader_options(args: argparse.Namespace) -> dict[str, Any]:
    options: dict[str, Any] = {}
    if getattr(args, "centroid", False):
        options["centroid"] = True
    if getattr(args, "hrms", False):
        options["hrms"] = True
    options.update(_merge_pairs(getattr(args, "reader_option", []) or []))
    return options


def _writer_options(args: argparse.Namespace) -> dict[str, Any]:
    options: dict[str, Any] = {}
    if getattr(args, "compression", None) is not None:
        options["compression"] = args.compression
    if getattr(args, "precision", None) is not None:
        options["precision"] = args.precision
    if getattr(args, "sampling_rate", None) is not None:
        options["sampling_rate"] = args.sampling_rate
    if getattr(args, "resample", False):
        options["resample"] = True
    if getattr(args, "num_points", None) is not None:
        options["num_points"] = args.num_points
    options.update(_merge_pairs(getattr(args, "writer_option", []) or []))
    return options


def _make_progress(enabled: bool, stream: TextIO) -> Optional[Callable[..., None]]:
    if not enabled:
        return None

    def _callback(current: Any, total: Any = None, message: Any = None, **_extra: Any) -> None:
        if total is not None:
            line = f"[progress] {current}/{total}"
        else:
            line = f"[progress] {current}"
        if message:
            line += f": {message}"
        print(line, file=stream, flush=True)

    return _callback


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
def _add_reader_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--centroid",
        action="store_true",
        help="read centroided spectra only (where the reader supports it)",
    )
    parser.add_argument(
        "--hrms",
        action="store_true",
        help="hint a high-resolution MS acquisition (where the reader supports it)",
    )
    parser.add_argument(
        "--reader-option",
        action="append",
        default=[],
        type=_kv_pair,
        metavar="KEY=VALUE",
        help="extra reader option; may be repeated",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agilent-raw",
        description="Inspect and convert Agilent/MassHunter raw acquisitions.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    info_parser = subparsers.add_parser(
        "info", help="inspect an acquisition and print metadata"
    )
    info_parser.add_argument("input", metavar="INPUT", help="raw file or .d directory")
    _add_reader_arguments(info_parser)

    convert_parser = subparsers.add_parser(
        "convert", help="convert an acquisition to another format"
    )
    convert_parser.add_argument("input", metavar="INPUT", help="raw file or .d directory")
    convert_parser.add_argument("output", metavar="OUTPUT", help="output file path")
    convert_parser.add_argument(
        "-f",
        "--format",
        choices=sorted(FORMATS),
        metavar="FMT",
        help="output format; inferred from the output suffix when omitted",
    )
    convert_parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing output file",
    )
    convert_parser.add_argument(
        "--progress",
        action="store_true",
        help="print conversion progress to stderr",
    )
    # Writer options. Compression/precision apply to mzML; sampling-rate to
    # ABF. Unsupported combinations are validated by the integrator's writer.
    convert_parser.add_argument(
        "--compression",
        choices=["zlib", "none"],
        help="mzML binary compression (zlib or none)",
    )
    convert_parser.add_argument(
        "--precision",
        type=int,
        choices=[32, 64],
        help="mzML binary precision in bits (32 or 64)",
    )
    convert_parser.add_argument(
        "--sampling-rate",
        type=float,
        metavar="HZ",
        help="ABF chromatogram sampling rate in Hz",
    )
    convert_parser.add_argument(
        "--resample",
        action="store_true",
        help="explicitly allow lossy linear interpolation onto a uniform ABF time grid",
    )
    convert_parser.add_argument(
        "--num-points",
        type=int,
        metavar="N",
        help="number of uniformly spaced ABF samples (requires --resample)",
    )
    convert_parser.add_argument(
        "--writer-option",
        action="append",
        default=[],
        type=_kv_pair,
        metavar="KEY=VALUE",
        help="extra writer option; may be repeated",
    )
    _add_reader_arguments(convert_parser)

    subparsers.add_parser("formats", help="list supported output formats")

    return parser


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------
def cmd_formats(_args: argparse.Namespace, out: TextIO) -> int:
    out.write("Supported output formats:\n")
    for format_id in sorted(FORMATS):
        meta = FORMATS[format_id]
        out.write(f"  {format_id:<7} [{meta['kind']:<14}] {meta['description']}\n")
    return EXIT_OK


def cmd_info(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    open_raw, _convert, _exceptions = _resolve_api()
    input_path = Path(args.input)
    if not input_path.exists():
        err.write(f"error: input '{args.input}' does not exist\n")
        return EXIT_INPUT_MISSING

    reader_options = _reader_options(args)
    with open_raw(str(input_path), **reader_options) as reader:
        metadata = reader.metadata
        out.write(f"source: {metadata.source}\n")
        out.write(f"format: {metadata.format_name}\n")
        out.write(f"instrument: {metadata.instrument or 'unknown'}\n")
        out.write(
            f"acquisition time: {metadata.acquisition_time or 'unknown'}\n"
        )
        scan_count = metadata.scan_count
        out.write(
            f"scan count: {scan_count if scan_count is not None else 'unknown'}\n"
        )

        iter_spectra = getattr(reader, "iter_spectra", None)
        if callable(iter_spectra):
            ms_levels: dict[int, int] = {}
            precursor_scans = 0
            isolation_scans = 0
            collision_scans = 0
            for spectrum in iter_spectra():
                level = getattr(spectrum, "ms_level", 1)
                ms_levels[level] = ms_levels.get(level, 0) + 1
                if getattr(spectrum, "precursor_mz", None) is not None:
                    precursor_scans += 1
                spectrum_metadata = getattr(spectrum, "metadata", None) or {}
                precursor_metadata = spectrum_metadata.get("precursor") or {}
                if (
                    getattr(spectrum, "isolation_target_mz", None) is not None
                    or precursor_metadata.get("isolation_target_mz") is not None
                    or precursor_metadata.get("isolation_width") is not None
                ):
                    isolation_scans += 1
                if (
                    getattr(spectrum, "collision_energy", None) is not None
                    or spectrum_metadata.get("collision_energy") is not None
                    or precursor_metadata.get("collision_energy") is not None
                ):
                    collision_scans += 1
            distribution = ", ".join(
                f"MS{level}={count}" for level, count in sorted(ms_levels.items())
            )
            out.write(f"ms levels: {distribution or 'none'}\n")
            out.write(f"precursor-bearing scans: {precursor_scans}\n")
            out.write(f"isolation-window scans: {isolation_scans}\n")
            out.write(f"collision-energy scans: {collision_scans}\n")
        else:
            out.write("ms levels / precursor summary: unavailable\n")

        channels = list(reader.iter_chromatograms())
        if channels:
            kinds = ", ".join(sorted({ch.kind for ch in channels}))
            out.write(
                f"chromatogram channels: {len(channels)} ({kinds})\n"
            )
        else:
            out.write("chromatogram channels: none\n")

        extra = getattr(metadata, "extra", None) or {}
        for key, value in sorted(extra.items()):
            out.write(f"  {key}: {value}\n")
    return EXIT_OK


def cmd_convert(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    _open_raw, convert, _exceptions = _resolve_api()

    input_path = Path(args.input)
    output_path = Path(args.output)

    if not input_path.exists():
        err.write(f"error: input '{args.input}' does not exist\n")
        return EXIT_INPUT_MISSING

    output_format = args.format or infer_format(output_path)
    if output_format is None:
        err.write(
            f"error: cannot infer output format from '{output_path.name}'; "
            "pass --format\n"
        )
        return EXIT_UNSUPPORTED_FORMAT
    if output_format not in FORMATS:
        err.write(f"error: unsupported output format '{output_format}'\n")
        return EXIT_UNSUPPORTED_FORMAT

    if output_path.exists() and not args.overwrite:
        err.write(
            f"error: output '{output_path}' already exists; "
            "use --overwrite to replace it\n"
        )
        return EXIT_OUTPUT_EXISTS

    reader_options = _reader_options(args)
    writer_options = _writer_options(args)
    # The integrator's convert() honours an ``overwrite`` flag carried in the
    # writer options; forward it so an existing destination may be replaced.
    if args.overwrite:
        writer_options["overwrite"] = True
    progress = _make_progress(args.progress, err)

    result = convert(
        str(input_path),
        str(output_path),
        output_format=output_format,
        reader_options=reader_options or None,
        writer_options=writer_options or None,
        progress=progress,
    )

    if result is not None:
        out.write(
            f"wrote {result.spectra_written} spectrum(s), "
            f"{result.chromatograms_written} chromatogram(s) "
            f"to {result.output_path}\n"
        )
        if getattr(result, "elapsed_seconds", None) is not None:
            out.write(f"elapsed: {result.elapsed_seconds:.3f}s\n")
    return EXIT_OK


# ---------------------------------------------------------------------------
# Error mapping and entry point
# ---------------------------------------------------------------------------
def _exit_code_for(exc: Exception, exceptions: Any) -> int:
    def _cls(name: str) -> Any:
        return getattr(exceptions, name, None)

    unsupported = _cls("UnsupportedFormatError")
    dependency = _cls("DependencyError")
    format_error = _cls("FormatError")
    base_error = _cls("AgilentRawError")

    if unsupported is not None and isinstance(exc, unsupported):
        return EXIT_UNSUPPORTED_FORMAT
    if dependency is not None and isinstance(exc, dependency):
        return EXIT_DEPENDENCY
    if format_error is not None and isinstance(exc, format_error):
        return EXIT_FORMAT_ERROR
    if base_error is not None and isinstance(exc, base_error):
        return EXIT_ERROR
    if isinstance(exc, FileExistsError):
        return EXIT_OUTPUT_EXISTS
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        return EXIT_INPUT_MISSING
    return EXIT_ERROR


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "info":
            return cmd_info(args, sys.stdout, sys.stderr)
        if args.command == "convert":
            return cmd_convert(args, sys.stdout, sys.stderr)
        if args.command == "formats":
            return cmd_formats(args, sys.stdout)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 -- mapped to explicit codes below
        try:
            _open_raw, _convert, exceptions = _resolve_api()
            code = _exit_code_for(exc, exceptions)
        except Exception:  # pragma: no cover -- API itself unavailable
            code = EXIT_ERROR
        print(f"error: {exc}", file=sys.stderr)
        return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
