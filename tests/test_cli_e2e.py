"""CLI end-to-end behavior tests.

Per INTERFACE_CONTRACT.md v0.1, behavior is observed from outside the CLI:
exit code, stdout/stderr split, and filesystem results. These tests do not
modify src/uniconvert/cli.py; reader/writer seams are stubbed in-test via the
CLI's own ``_API`` injection dict.

This file depends only on the standard library + numpy + pytest. The fake
data classes are defined inline to avoid cascading collection errors before
the integrator data classes land.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


# --------------------------------------------------------------------------- #
# Entry loading
# --------------------------------------------------------------------------- #


def _load_cli():
    """Load the CLI module and retrieve the main entry; report a concrete failure if missing."""
    try:
        cli = importlib.import_module("uniconvert.cli")
    except ImportError as exc:  # pragma: no cover - depends on whether the implementation lands
        pytest.fail(
            f"CLI entry module missing: {exc}; expected src/uniconvert/cli.py to provide a main(argv) entry."
        )
    main = getattr(cli, "main", None)
    if not callable(main):
        pytest.fail("uniconvert.cli does not expose a callable main(argv) entry.")
    return cli, main


def _load_exceptions():
    try:
        return importlib.import_module("uniconvert.exceptions")
    except ImportError as exc:  # pragma: no cover
        pytest.fail(f"Exceptions module missing: {exc}; expected uniconvert.exceptions to provide contract exception types.")


def _invoke(main, argv: list[str], capsys) -> tuple[int, str, str]:
    """Invoke main, supporting both int return and SystemExit styles, and capture stdout/stderr."""
    try:
        rc = main(list(argv))
    except SystemExit as exc:
        rc = exc.code
    if rc is None:
        rc = 0
    captured = capsys.readouterr()
    return int(rc), captured.out, captured.err


def _inject_api(
    monkeypatch,
    cli,
    *,
    open_raw: Any = None,
    convert: Any = None,
) -> None:
    """Replace seams by injecting entries into the CLI's ``_API`` dict.

    ``_resolve_api`` only backfills real implementations when an entry is None,
    so presetting entries replaces open_raw / convert without touching source.
    The exceptions module is always bound to the real implementation to keep
    exit-code mapping intact.
    """
    exceptions = _load_exceptions()
    monkeypatch.setitem(cli._API, "exceptions", exceptions)
    if open_raw is not None:
        monkeypatch.setitem(cli._API, "open_raw", open_raw)
    if convert is not None:
        monkeypatch.setitem(cli._API, "convert", convert)


# --------------------------------------------------------------------------- #
# Minimal fake acquisition (aligned with the contract data model, independent of the integrator implementation)
# --------------------------------------------------------------------------- #


class FakeSpectrum:
    def __init__(
        self,
        scan_id: str,
        index: int,
        retention_time: float | None,
        mz_array: np.ndarray,
        intensity_array: np.ndarray,
        ms_level: int = 1,
        polarity: str = "unknown",
        precursor_mz: float | None = None,
        precursor_charge: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.scan_id = scan_id
        self.index = index
        self.retention_time = retention_time
        self.mz_array = np.asarray(mz_array, dtype=np.float64)
        self.intensity_array = np.asarray(intensity_array, dtype=np.float64)
        self.ms_level = ms_level
        self.polarity = polarity
        self.precursor_mz = precursor_mz
        self.precursor_charge = precursor_charge
        self.metadata = dict(metadata or {})


class FakeChromatogram:
    def __init__(
        self,
        id: str,
        times: np.ndarray,
        intensities: np.ndarray,
        kind: str = "other",
        wavelength: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.id = id
        self.times = np.asarray(times, dtype=np.float64)
        self.intensities = np.asarray(intensities, dtype=np.float64)
        self.kind = kind
        self.wavelength = wavelength
        self.metadata = dict(metadata or {})


class _NS:
    """Lightweight namespace aligned with RunMetadata / ConversionResult fields."""

    def __init__(self, **kw: Any) -> None:
        self.__dict__.update(kw)


class FakeReader:
    """Context manager + iterable protocol, aligned with the contract reader interface."""

    def __init__(
        self,
        spectra: list[FakeSpectrum],
        chromatograms: list[FakeChromatogram],
        metadata: _NS,
    ) -> None:
        self._spectra = spectra
        self._chromatograms = chromatograms
        self.metadata = metadata
        self.closed = False

    def __enter__(self) -> "FakeReader":
        return self

    def __exit__(self, *exc: Any) -> bool:
        self.close()
        return False

    def close(self) -> None:
        self.closed = True

    def iter_spectra(self) -> Iterator[FakeSpectrum]:
        return iter(self._spectra)

    def __iter__(self) -> Iterator[FakeSpectrum]:
        return self.iter_spectra()

    def iter_chromatograms(self) -> Iterator[FakeChromatogram]:
        return iter(self._chromatograms)


@pytest.fixture
def fake_acquisition() -> FakeReader:
    spectra = [
        FakeSpectrum(
            "scan1", 0, 10.0,
            np.array([100.0, 200.0]), np.array([1.0, 2.0]),
            ms_level=1, polarity="positive",
        ),
        FakeSpectrum(
            "scan2", 1, 12.5,
            np.array([150.0, 300.0]), np.array([3.0, 4.0]),
            ms_level=2, polarity="positive",
            precursor_mz=200.0, precursor_charge=2,
        ),
    ]
    chromatograms = [
        FakeChromatogram(
            "tic", np.array([10.0, 12.5]), np.array([3.0, 7.0]), kind="TIC",
        ),
    ]
    metadata = _NS(
        source=Path("fake.d"),
        format_name="fake",
        instrument="Instr-X",
        acquisition_time="2026-01-01T00:00:00",
        scan_count=2,
        extra={"note": "fake acquisition"},
    )
    return FakeReader(spectra, chromatograms, metadata)


@pytest.fixture
def input_dir(tmp_path: Path) -> Path:
    d = tmp_path / "sample.d"
    d.mkdir()
    (d / "dummy.bin").write_bytes(b"\x00" * 16)
    return d


def _fake_open_factory(reader: FakeReader):
    def _fake_open(path: str | Path, **options: Any) -> FakeReader:
        return reader

    return _fake_open


def _fake_convert(output_marker: bytes = b"converted"):
    def _fake_convert(
        input_path: str | Path,
        output_path: str | Path,
        output_format: str | None = None,
        *,
        reader_options: dict[str, Any] | None = None,
        writer_options: dict[str, Any] | None = None,
        progress: Any = None,
    ) -> _NS:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(output_marker)
        return _NS(
            input_path=Path(input_path),
            output_path=out,
            output_format=output_format,
            spectra_written=2,
            chromatograms_written=1,
            elapsed_seconds=0.01,
        )

    return _fake_convert


# --------------------------------------------------------------------------- #
# help / formats
# --------------------------------------------------------------------------- #


def test_help_flag_exit0(capsys) -> None:
    _cli, main = _load_cli()
    rc, out, err = _invoke(main, ["--help"], capsys)
    assert rc == 0, f"stderr={err!r}"
    assert err == "", "help text should not go to stderr"
    assert out.strip(), "stdout should contain usage output"
    assert "usage" in out.lower() or "agilent" in out.lower()


def test_no_command_exits_usage(capsys) -> None:
    _cli, main = _load_cli()
    rc, out, err = _invoke(main, [], capsys)
    assert rc == 2, "missing subcommand should exit with a usage error"
    assert err.strip()


def test_unknown_flag_usage_error(capsys) -> None:
    _cli, main = _load_cli()
    rc, _out, err = _invoke(main, ["--no-such-flag"], capsys)
    assert rc == 2
    assert err.strip()


def test_formats_lists_supported_formats(capsys) -> None:
    _cli, main = _load_cli()
    rc, out, err = _invoke(main, ["formats"], capsys)
    assert rc == 0, f"stderr={err!r}"
    assert err == ""
    low = out.lower()
    assert "mzml" in low, "formats output should contain mzML"
    assert any(fmt in low for fmt in ("mgf", "msp", "csv", "ms1", "ms2")), (
        "formats output should list at least one text writer format"
    )
    assert "abf" in low, "formats output should list ABF chromatogram export"


# --------------------------------------------------------------------------- #
# info
# --------------------------------------------------------------------------- #


def test_info_prints_metadata(
    monkeypatch, capsys, fake_acquisition: FakeReader, input_dir: Path
) -> None:
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, open_raw=_fake_open_factory(fake_acquisition))

    rc, out, err = _invoke(main, ["info", str(input_dir)], capsys)

    assert rc == 0, f"stderr={err!r}"
    assert err == ""
    assert "Instr-X" in out, "should display instrument name"
    assert "fake" in out.lower(), "should display format_name"
    assert "2" in out, "should display scan_count"
    assert "TIC" in out, "should display chromatogram channel"
    assert fake_acquisition.closed, "reader should be closed properly (context manager)"


def test_info_missing_input(capsys, tmp_path: Path) -> None:
    _cli, main = _load_cli()
    ghost = tmp_path / "ghost.d"
    rc, out, err = _invoke(main, ["info", str(ghost)], capsys)
    assert rc != 0, "should exit non-zero when input does not exist"
    assert err.strip(), "error should go to stderr"
    assert out.strip() == "", "failed path should produce no stdout output"


def test_info_empty_directory_format_error(capsys, tmp_path: Path) -> None:
    """An empty directory is detected as FormatError at the registry stage, without a vendor reader."""
    _cli, main = _load_cli()
    empty = tmp_path / "empty.d"
    empty.mkdir()
    rc, out, err = _invoke(main, ["info", str(empty)], capsys)
    assert rc == 6, f"empty acquisition dir should map to FormatError exit code 6, got {rc}"
    assert err.strip()
    assert out.strip() == ""


def test_info_unknown_file_extension_code4(capsys, tmp_path: Path) -> None:
    """A non-empty file with an unrecognized extension -> UnsupportedFormatError (exit code 4)."""
    _cli, main = _load_cli()
    unknown = tmp_path / "data.xyz"
    unknown.write_bytes(b"not-a-vendor-file")
    rc, out, err = _invoke(main, ["info", str(unknown)], capsys)
    assert rc == 4, f"unknown container should map to UnsupportedFormatError exit code 4, got {rc}"
    assert err.strip()
    assert out.strip() == ""


def test_info_reader_unsupported_format_maps_to_code4(
    monkeypatch, capsys, input_dir: Path
) -> None:
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(path: str | Path, **options: Any) -> Any:
        raise exc_mod.UnsupportedFormatError("cannot read this vendor variant")

    _inject_api(monkeypatch, cli, open_raw=_raise)

    rc, out, err = _invoke(main, ["info", str(input_dir)], capsys)

    assert rc == 4, f"UnsupportedFormatError should map to exit code 4, got {rc}"
    assert err.strip(), "error should go to stderr"
    assert out.strip() == "", "failed path should produce no stdout output"


def test_info_reader_dependency_error_maps_to_code5(
    monkeypatch, capsys, input_dir: Path
) -> None:
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(path: str | Path, **options: Any) -> Any:
        raise exc_mod.DependencyError("missing optional dependency: vendor SDK")

    _inject_api(monkeypatch, cli, open_raw=_raise)

    rc, out, err = _invoke(main, ["info", str(input_dir)], capsys)

    assert rc == 5, f"DependencyError should map to exit code 5, got {rc}"
    assert err.strip(), "stderr should indicate the dependency problem"
    assert out.strip() == ""


# --------------------------------------------------------------------------- #
# convert: argument validation / missing input / output protection
# --------------------------------------------------------------------------- #


def test_convert_unknown_format_rejected(
    monkeypatch, capsys, fake_acquisition: FakeReader, input_dir: Path, tmp_path: Path
) -> None:
    cli, main = _load_cli()
    _inject_api(
        monkeypatch,
        cli,
        open_raw=_fake_open_factory(fake_acquisition),
        convert=_fake_convert(),
    )
    out = tmp_path / "out.mzml"

    rc, _out_txt, err = _invoke(
        main, ["convert", str(input_dir), str(out), "--format", "bogus-fmt"], capsys
    )

    assert rc == 2, "unknown --format value should be rejected by argparse as a usage error (exit code 2)"
    assert err.strip(), "error should go to stderr"
    assert not out.exists(), "invalid format should not create the output file"


def test_convert_malformed_reader_option(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    """A ``--reader-option`` missing `=` should be rejected by argparse (exit code 2)."""
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, convert=_fake_convert())
    out = tmp_path / "out.mzml"

    rc, _out_txt, err = _invoke(
        main,
        ["convert", str(input_dir), str(out), "--reader-option", "badopt"],
        capsys,
    )

    assert rc == 2, f"malformed KEY=VALUE should exit with usage code 2, got {rc}"
    assert err.strip()
    assert not out.exists()


def test_convert_missing_input(monkeypatch, capsys, tmp_path: Path) -> None:
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, convert=_fake_convert())
    ghost = tmp_path / "ghost.d"
    out = tmp_path / "out.mzml"

    rc, out_txt, err = _invoke(main, ["convert", str(ghost), str(out)], capsys)

    assert rc != 0, "should exit non-zero when input does not exist"
    assert err.strip(), "error should go to stderr"
    assert out_txt.strip() == "", "failed path should keep stdout clean"
    assert not out.exists(), "missing input should not create the output file"


def test_convert_uninferable_format_rejected(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    """Format cannot be inferred from the extension and no --format given: reject without creating output."""
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, convert=_fake_convert())
    out = tmp_path / "out.xyz"

    rc, out_txt, err = _invoke(main, ["convert", str(input_dir), str(out)], capsys)

    assert rc == 4, f"uninferable format should map to exit code 4, got {rc}"
    assert err.strip()
    assert out_txt.strip() == ""
    assert not out.exists()


def test_output_exists_refused_without_overwrite(
    monkeypatch, capsys, fake_acquisition: FakeReader, input_dir: Path, tmp_path: Path
) -> None:
    cli, main = _load_cli()
    _inject_api(
        monkeypatch,
        cli,
        open_raw=_fake_open_factory(fake_acquisition),
        convert=_fake_convert(),
    )
    out = tmp_path / "out.mzml"
    out.write_bytes(b"original-marker")

    rc, out_txt, err = _invoke(main, ["convert", str(input_dir), str(out)], capsys)

    assert rc == 3, f"existing output should map to exit code 3, got {rc}"
    assert "overwrite" in err.lower(), "stderr should mention the overwrite option"
    assert out.read_bytes() == b"original-marker", "original file content must not be changed when overwrite is refused"
    assert out_txt.strip() == ""


def test_output_overwrite_flag_replaces(
    monkeypatch, capsys, fake_acquisition: FakeReader, input_dir: Path, tmp_path: Path
) -> None:
    cli, main = _load_cli()
    _inject_api(
        monkeypatch,
        cli,
        open_raw=_fake_open_factory(fake_acquisition),
        convert=_fake_convert(),
    )
    out = tmp_path / "out.mzml"
    out.write_bytes(b"original-marker")

    rc, out_txt, err = _invoke(
        main, ["convert", str(input_dir), str(out), "--overwrite"], capsys
    )

    assert rc == 0, f"stderr={err!r}"
    assert out.read_bytes() == b"converted", "--overwrite should replace the existing output"
    assert "out.mzml" in out_txt or str(out) in out_txt, "stdout should report the written result"


# --------------------------------------------------------------------------- #
# convert path exception mapping (the reader is opened inside convert; exceptions are raised by convert)
# --------------------------------------------------------------------------- #


def test_convert_unsupported_format_maps_to_code4(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc_mod.UnsupportedFormatError("container shape not recognised")

    _inject_api(monkeypatch, cli, convert=_raise)
    out = tmp_path / "out.mzml"

    rc, out_txt, err = _invoke(
        main, ["convert", str(input_dir), str(out), "--format", "mzml"], capsys
    )

    assert rc == 4, f"UnsupportedFormatError should map to exit code 4, got {rc}"
    assert err.strip()
    assert out_txt.strip() == ""
    assert not out.exists()


def test_convert_dependency_error_maps_to_code5(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc_mod.DependencyError("missing optional dependency: vendor SDK")

    _inject_api(monkeypatch, cli, convert=_raise)
    out = tmp_path / "out.mzml"

    rc, out_txt, err = _invoke(
        main, ["convert", str(input_dir), str(out), "--format", "mzml"], capsys
    )

    assert rc == 5, f"DependencyError should map to exit code 5, got {rc}"
    assert err.strip()
    assert out_txt.strip() == ""
    assert not out.exists()


def test_convert_format_error_maps_to_code6(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc_mod.FormatError("truncated acquisition")

    _inject_api(monkeypatch, cli, convert=_raise)
    out = tmp_path / "out.mzml"

    rc, out_txt, err = _invoke(
        main, ["convert", str(input_dir), str(out), "--format", "mzml"], capsys
    )

    assert rc == 6, f"FormatError should map to exit code 6, got {rc}"
    assert err.strip()
    assert out_txt.strip() == ""
    assert not out.exists()


def test_domain_error_not_leaked_as_traceback(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    """Domain exceptions should be caught by the CLI and turned into exit codes; an unhandled leak surfaces as a test error rather than a clean exit."""
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc_mod.UniConvertError("generic domain failure")

    _inject_api(monkeypatch, cli, convert=_raise)
    out = tmp_path / "out.mzml"

    try:
        rc = main(["convert", str(input_dir), str(out), "--format", "mzml"])
    except SystemExit as exc:
        rc = exc.code
    except Exception as exc:  # uncaught leak: record the concrete type and message
        pytest.fail(f"CLI did not catch domain exception {type(exc).__name__}: {exc}")

    if rc is None:
        rc = 0
    captured = capsys.readouterr()
    assert int(rc) != 0, "UniConvertError subclass should map to a non-zero exit code"
    assert captured.err.strip()
    assert not out.exists()


# --------------------------------------------------------------------------- #
# Subprocess entry smoke test
# --------------------------------------------------------------------------- #


def test_module_entry_help_subprocess() -> None:
    """Verify the package entry launches via ``python -m uniconvert`` (__main__.py wiring)."""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "uniconvert", "--help"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        f"module entry launch failed: rc={proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    assert proc.stdout.strip() or proc.stderr.strip()
