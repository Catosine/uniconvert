"""Unit tests for ``uniconvert.cli``.

The integrator's reader/convert/exceptions modules are not present yet, so
every public API call is replaced with an in-memory fake injected through
``cli._API``. These tests exercise argument parsing, option forwarding,
output guards, format inference, ABF labeling and exit-code mapping only; no
real binary decoding is involved.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import uniconvert.cli as cli  # noqa: E402


@pytest.fixture()
def fake_api(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    class FakeUniConvertError(Exception):
        pass

    class UnsupportedFormatError(FakeUniConvertError):
        pass

    class FormatError(FakeUniConvertError):
        pass

    class DependencyError(FakeUniConvertError):
        pass

    class FakeReader:
        def __init__(self, path: str, **options: object) -> None:
            self.path = path
            self.options = options
            self.metadata = SimpleNamespace(
                source=Path(path),
                format_name="MassHunter .d",
                instrument="G6550A",
                acquisition_time="2026-01-01 10:00:00",
                scan_count=42,
                extra={"method": "test-method"},
            )
            self._chroms = [SimpleNamespace(kind="TIC"), SimpleNamespace(kind="UV")]
            self.closed = False

        def __enter__(self) -> "FakeReader":
            return self

        def __exit__(self, *_exc: object) -> bool:
            self.close()
            return False

        def iter_chromatograms(self):
            return iter(self._chroms)

        def close(self) -> None:
            self.closed = True

    state: dict[str, object] = {
        "open_calls": [],
        "convert_calls": [],
        "readers": [],
        "error": None,
        "exceptions": types.SimpleNamespace(
            UniConvertError=FakeUniConvertError,
            UnsupportedFormatError=UnsupportedFormatError,
            FormatError=FormatError,
            DependencyError=DependencyError,
        ),
    }

    def fake_open_raw(path: str, **options: object) -> FakeReader:
        error = state["error"]
        if isinstance(error, (FileNotFoundError, NotADirectoryError)):
            raise error
        reader = FakeReader(path, **options)
        state["open_calls"].append((path, options))
        state["readers"].append(reader)
        return reader

    def fake_convert(
        input_path: str,
        output_path: str,
        output_format: str | None = None,
        *,
        reader_options: dict[str, object] | None = None,
        writer_options: dict[str, object] | None = None,
        progress: object = None,
    ) -> SimpleNamespace:
        error = state["error"]
        if error is not None:
            raise error
        record = {
            "input_path": input_path,
            "output_path": output_path,
            "output_format": output_format,
            "reader_options": reader_options,
            "writer_options": writer_options,
            "progress": progress,
        }
        state["convert_calls"].append(record)
        return SimpleNamespace(
            input_path=input_path,
            output_path=output_path,
            output_format=output_format,
            spectra_written=10,
            chromatograms_written=2,
            elapsed_seconds=0.5,
        )

    monkeypatch.setattr(
        cli,
        "_API",
        {
            "open_raw": fake_open_raw,
            "convert": fake_convert,
            "exceptions": state["exceptions"],
        },
    )
    return state


def _make_input(tmp_path: Path) -> Path:
    bundle = tmp_path / "sample.d"
    bundle.mkdir()
    return bundle


def test_formats_lists_every_output_format(fake_api: dict[str, object], capsys: pytest.CaptureFixture) -> None:
    code = cli.main(["formats"])
    assert code == cli.EXIT_OK
    out = capsys.readouterr().out
    for fmt in ("mzml", "ms1", "ms2", "mgf", "msp", "csv", "abf"):
        assert fmt in out
    # ABF is described as a chromatogram/TIC export, not a spectrum container.
    assert "TIC" in out
    abf_line = next(line for line in out.splitlines() if "abf" in line)
    assert "chromatographic" in abf_line.lower()


def test_abf_is_labeled_chromatogram_only(fake_api: dict[str, object]) -> None:
    assert cli.FORMATS["abf"]["kind"] == "chromatogram"
    assert cli.FORMATS["mzml"]["kind"] == "spectra"


def test_info_prints_metadata_and_closes_reader(
    fake_api: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    bundle = _make_input(tmp_path)
    code = cli.main(["info", str(bundle)])
    assert code == cli.EXIT_OK

    out = capsys.readouterr().out
    assert "G6550A" in out
    assert "42" in out
    assert "TIC" in out and "UV" in out
    assert "test-method" in out

    assert fake_api["open_calls"] == [(str(bundle), {})]
    readers = fake_api["readers"]
    assert len(readers) == 1
    assert readers[0].closed is True


def test_info_forwards_reader_options(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    code = cli.main(["info", str(bundle), "--centroid", "--hrms"])
    assert code == cli.EXIT_OK
    assert fake_api["open_calls"] == [(str(bundle), {"centroid": True, "hrms": True})]


def test_info_missing_input_returns_input_missing(
    fake_api: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    missing = tmp_path / "nope.d"
    code = cli.main(["info", str(missing)])
    assert code == cli.EXIT_INPUT_MISSING
    assert fake_api["open_calls"] == []
    assert "does not exist" in capsys.readouterr().err


def test_convert_forwards_reader_and_writer_options(
    fake_api: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mzML"
    code = cli.main(
        [
            "convert",
            str(bundle),
            str(output),
            "--format",
            "mzml",
            "--compression",
            "zlib",
            "--precision",
            "32",
            "--centroid",
            "--hrms",
            "--overwrite",
            "--progress",
        ]
    )
    assert code == cli.EXIT_OK

    record = fake_api["convert_calls"][0]
    assert record["output_format"] == "mzml"
    assert record["reader_options"] == {"centroid": True, "hrms": True}
    assert record["writer_options"] == {
        "compression": "zlib",
        "precision": 32,
        "overwrite": True,
    }
    assert callable(record["progress"])

    record["progress"](1, 10, "scan")  # type: ignore[union-attr]
    captured = capsys.readouterr()
    assert "1/10" in captured.err
    assert "10" in captured.out and "2" in captured.out


def test_convert_infers_format_from_output_suffix(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mgf"
    code = cli.main(["convert", str(bundle), str(output)])
    assert code == cli.EXIT_OK
    assert fake_api["convert_calls"][0]["output_format"] == "mgf"


def test_convert_abf_passes_sampling_rate(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "channels.abf"
    code = cli.main(
        [
            "convert",
            str(bundle),
            str(output),
            "--format",
            "abf",
            "--sampling-rate",
            "10.0",
        ]
    )
    assert code == cli.EXIT_OK
    record = fake_api["convert_calls"][0]
    assert record["output_format"] == "abf"
    assert record["writer_options"] == {"sampling_rate": 10.0}


def test_key_value_options_are_coerced_and_forwarded(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.csv"
    code = cli.main(
        [
            "convert",
            str(bundle),
            str(output),
            "--reader-option",
            "instrument=G6550A",
            "--reader-option",
            "charge=2",
            "--reader-option",
            "enabled=true",
            "--writer-option",
            "delimiter=tab",
            "--writer-option",
            "decimal=3.14",
        ]
    )
    assert code == cli.EXIT_OK
    record = fake_api["convert_calls"][0]
    assert record["reader_options"] == {
        "instrument": "G6550A",
        "charge": 2,
        "enabled": True,
    }
    assert record["writer_options"] == {"delimiter": "tab", "decimal": 3.14}


def test_output_exists_without_overwrite_returns_exits_code(
    fake_api: dict[str, object], tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mzML"
    output.write_text("existing")
    code = cli.main(["convert", str(bundle), str(output)])
    assert code == cli.EXIT_OUTPUT_EXISTS
    assert fake_api["convert_calls"] == []
    assert "--overwrite" in capsys.readouterr().err


def test_overwrite_replaces_existing_output(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mzML"
    output.write_text("existing")
    code = cli.main(["convert", str(bundle), str(output), "--overwrite"])
    assert code == cli.EXIT_OK
    assert len(fake_api["convert_calls"]) == 1
    assert fake_api["convert_calls"][0]["writer_options"] == {"overwrite": True}


def test_unknown_output_suffix_returns_unsupported_format(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.xyz"
    code = cli.main(["convert", str(bundle), str(output)])
    assert code == cli.EXIT_UNSUPPORTED_FORMAT
    assert fake_api["convert_calls"] == []


def test_missing_input_returns_input_missing(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    output = tmp_path / "run.mzML"
    code = cli.main(["convert", str(tmp_path / "nope.d"), str(output)])
    assert code == cli.EXIT_INPUT_MISSING
    assert fake_api["convert_calls"] == []


@pytest.mark.parametrize(
    "exc_name, exit_code",
    [
        ("UnsupportedFormatError", cli.EXIT_UNSUPPORTED_FORMAT),
        ("DependencyError", cli.EXIT_DEPENDENCY),
        ("FormatError", cli.EXIT_FORMAT_ERROR),
        ("UniConvertError", cli.EXIT_ERROR),
    ],
)
def test_contract_exceptions_map_to_distinct_exit_codes(
    fake_api: dict[str, object],
    tmp_path: Path,
    exc_name: str,
    exit_code: int,
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mzML"
    exc_cls = getattr(fake_api["exceptions"], exc_name)
    fake_api["error"] = exc_cls(f"{exc_name} boom")
    code = cli.main(["convert", str(bundle), str(output), "--overwrite"])
    assert code == exit_code


def test_os_file_errors_map_to_input_missing(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mzML"
    fake_api["error"] = FileNotFoundError("bundle vanished")
    code = cli.main(["convert", str(bundle), str(output), "--overwrite"])
    assert code == cli.EXIT_INPUT_MISSING


def test_file_exists_error_maps_to_output_exists(
    fake_api: dict[str, object], tmp_path: Path
) -> None:
    bundle = _make_input(tmp_path)
    output = tmp_path / "run.mzML"
    fake_api["error"] = FileExistsError("output exists")
    code = cli.main(["convert", str(bundle), str(output)])
    assert code == cli.EXIT_OUTPUT_EXISTS


def test_abf_resampling_options_are_explicitly_forwarded() -> None:
    args = cli.build_parser().parse_args([
        "convert", "input.D", "out.abf", "--resample",
        "--sampling-rate", "20", "--num-points", "200",
    ])
    assert cli._writer_options(args) == {
        "sampling_rate": 20.0,
        "resample": True,
        "num_points": 200,
    }


def test_abf_resampling_is_off_by_default() -> None:
    args = cli.build_parser().parse_args(["convert", "input.D", "out.abf"])
    assert "resample" not in cli._writer_options(args)
    assert "num_points" not in cli._writer_options(args)
