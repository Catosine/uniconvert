"""Red-team regressions for the Agilent auxiliary (UV/CH/FLD/FID) reader.

Scope (independent review, kept separate from the implementer's
``tests/test_auxiliary.py``):

* Public contract: :class:`~agilent_raw.base.RawReader` shape, the legacy
  :class:`AgilentChromatographyReader` / ``AuxiliaryAgilentReader`` alias, eager
  backend open in the constructor, close semantics, and the iterable/spectrum
  protocol.
* Scientific semantics on real channels: multi-wavelength DAD cubes emit one
  trace per wavelength with the time axis in **seconds** (rainbow reports
  minutes); FLD keeps Ex/Em in metadata and leaves the scalar wavelength
  unset; FID/ELSD/CAD/RID keep the vendor detector label; MS files are never
  decoded here and no m/z spectrum is synthesized for a chromatographic trace.
* Failure modes: missing optional backend, non-directory input, standalone
  ``.ch`` targeting (missing/ambiguous target, unreadable file), non-finite
  signal, time/row/column axis mismatches,
  non-1D axes, backend decode failures, and a backend that returns no data
  directory.
* Real checked-in / public bundles are compared point-by-point against the
  independent rainbow reader: retention time, intensity, dtype, finiteness
  and wavelength. Samples are not committed to this repository; a missing
  bundle or a missing backend skips the test. No spectrum or chromatogram is
  synthesized to stand in for a missing acquisition.

Real-sample layout evidence (rainbow-api 1.10.0, verified 2026-12-17):

* DataFile object model:
  https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datafile.DataFile.html
* DataDirectory object model:
  https://rainbow-api.readthedocs.io/en/latest/api/rainbow.datadirectory.DataDirectory.html
* ChemStation ``.ch`` detector/ylabel resolution:
  https://rainbow-api.readthedocs.io/en/latest/api/rainbow.agilent.chemstation.html
* rainbow source: https://github.com/evanyeyeye/rainbow
* Optional backend: https://pypi.org/project/rainbow-api/

Known red-team gaps are recorded in ``docs/RED_TEAM_AUXILIARY.md``. This file
owns only regressions; it must not modify ``src/``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.exceptions import (  # noqa: E402
    AgilentRawError,
    DependencyError,
    FormatError,
    UnsupportedFormatError,
)
from agilent_raw.models import Chromatogram  # noqa: E402
from agilent_raw.readers import auxiliary as aux  # noqa: E402

# ---------------------------------------------------------------------------
# Sample resolution
# ---------------------------------------------------------------------------

SAMPLE_ROOT = Path(
    os.environ.get(
        "AGILENT_RAW_SAMPLE_ROOT",
        "/tmp/agilent-rainbow-verify/tests/inputs",
    )
)
REPO_FIXTURES = ROOT / "tests" / "fixtures"


def _rainbow_available() -> bool:
    try:
        import rainbow  # noqa: F401
    except ImportError:
        return False
    return True


def _require_sample(name: str) -> Path:
    path = SAMPLE_ROOT / name
    if not path.is_dir():
        pytest.skip(f"sample bundle absent: {path}")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")
    return path


# ---------------------------------------------------------------------------
# Fakes mimicking the rainbow DataDirectory / DataFile object graph
# ---------------------------------------------------------------------------


class FakeDataFile:
    """Stand-in for ``rainbow.datafile.DataFile``.

    ``ylabels`` may carry a non-numeric label the way rainbow does for a
    channel with no wavelength (FID, ELSD, CAD, bare analog input): rainbow
    returns ``np.array([''])`` in that case, not a numeric array.
    """

    def __init__(
        self,
        name: str,
        detector: str | None,
        xlabels: list[float],
        ylabels: list[Any],
        data: list[list[float]],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.detector = detector
        self.xlabels = np.asarray(xlabels, dtype=np.float64)
        self.ylabels = np.asarray(ylabels, dtype=object)
        self.data = np.asarray(data, dtype=np.float64)
        self.metadata = dict(metadata or {})


class FakeDataDirectory:
    def __init__(
        self, datafiles: list[FakeDataFile], metadata: dict[str, Any] | None = None
    ) -> None:
        self.datafiles = datafiles
        self.metadata = dict(metadata or {})
        self.name = "sample.d"
        self.path = "/tmp/sample.d"


def make_reader(
    datafiles: list[FakeDataFile],
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> aux.AgilentChromatographyReader:
    datadir = FakeDataDirectory(datafiles, metadata)
    return aux.AgilentChromatographyReader(
        "/tmp/sample.d", backend=lambda _path: datadir, **kwargs
    )


# ---------------------------------------------------------------------------
# Public contract
# ---------------------------------------------------------------------------


def test_reader_concrete_raw_reader_subclass() -> None:
    assert issubclass(aux.AgilentChromatographyReader, RawReader)
    reader = make_reader([])
    assert isinstance(reader, RawReader)
    reader.close()


def test_backwards_compatible_alias_is_identical() -> None:
    # The initial public name must keep resolving to the same class.
    assert aux.AuxiliaryAgilentReader is aux.AgilentChromatographyReader


def test_run_metadata_contract_fields() -> None:
    df = FakeDataFile(
        "DAD1.ch", "UV", [0.0], [280.0], [[1.0]],
        metadata={"unit": "mAU", "signal": "DAD1, Sig=280,10 Ref=off"},
    )
    reader = make_reader(
        [df],
        metadata={
            "vendor": "Agilent",
            "instrument": "Infinity LC",
            "date": "17-Jun-06, 15:40:38",
            "technique": "LC",
        },
    )
    meta = reader.metadata

    assert meta.source == Path("/tmp/sample.d")
    assert meta.format_name == "agilent-d-auxiliary"
    assert meta.instrument == "Infinity LC"
    assert meta.acquisition_time == "17-Jun-06, 15:40:38"
    # Auxiliary acquisitions expose no scan series; scan_count stays unset
    # rather than being synthesized from chromatographic points.
    assert meta.scan_count is None
    assert meta.extra["detectors"] == ["UV"]
    assert meta.extra["backend"] == "rainbow-api"
    assert meta.extra["backend_version"] == "injected-fake-backend"
    assert meta.extra["evidence"]["pypi"].startswith("https://pypi.org/")
    reader.close()


def test_context_manager_opens_and_closes() -> None:
    df = FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {})
    with make_reader([df]) as reader:
        assert reader is reader.__enter__()
        assert list(reader.iter_chromatograms())
    assert reader._closed is True


def test_reads_after_close_fail_loudly() -> None:
    df = FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {})
    reader = make_reader([df])
    reader.close()

    with pytest.raises(FormatError, match="closed"):
        _ = reader.metadata
    with pytest.raises(FormatError, match="closed"):
        list(reader.iter_spectra())
    with pytest.raises(FormatError, match="closed"):
        list(reader.iter_chromatograms())


def test_close_is_idempotent() -> None:
    reader = make_reader([])
    reader.close()
    reader.close()  # second release must not raise


def test_backend_is_opened_eagerly_in_constructor() -> None:
    # A failing backend must surface when the reader is constructed, not on
    # the first chromatogram/spectrum iteration.
    def failing_backend(_path: str) -> Any:
        raise ValueError("unsupported .ch version 199")

    with pytest.raises(FormatError, match="version 199"):
        aux.AgilentChromatographyReader("/tmp/sample.d", backend=failing_backend)


def test_iter_spectra_empty_and_iterable_alias_emit_no_spectrum() -> None:
    # Even with real UV/FLD/FID traces present, the auxiliary reader never
    # fabricates mass spectra or m/z arrays.
    files = [
        FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {}),
        FakeDataFile("FLD1A.ch", "FLD", [0.0], [350.0], [[2.0]], {}),
        FakeDataFile("FID1A.ch", "FID", [0.0], [0.0], [[3.0]], {}),
    ]
    reader = make_reader(files)

    assert list(reader.iter_spectra()) == []
    # ``__iter__`` aliases iter_spectra per the RawReader contract.
    assert list(reader) == []

    chroms = list(reader.iter_chromatograms())
    assert len(chroms) == 3
    for chrom in chroms:
        assert not hasattr(chrom, "mz_array")
    reader.close()


# ---------------------------------------------------------------------------
# Channel mapping semantics (in-memory fakes)
# ---------------------------------------------------------------------------


def test_uv_single_channel_times_in_seconds_and_intensities_match_native() -> None:
    df = FakeDataFile(
        "DAD1B.ch", "UV",
        xlabels=[0.0, 0.1, 0.2],  # minutes, rainbow convention
        ylabels=[280.0],
        data=[[1.0], [2.0], [3.0]],
        metadata={"signal": "DAD B, Sig=280,10 Ref=off", "unit": "mAU"},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))

    assert isinstance(chrom, Chromatogram)
    assert chrom.kind == "UV"
    assert chrom.wavelength == pytest.approx(280.0)
    assert chrom.times.dtype == np.float64
    assert chrom.intensities.dtype == np.float64
    # minutes -> seconds
    assert chrom.times == pytest.approx([0.0, 6.0, 12.0])
    assert chrom.intensities == pytest.approx([1.0, 2.0, 3.0])
    assert chrom.metadata["time_unit"] == "seconds"
    assert chrom.metadata["native_time_unit"] == "minutes"
    assert chrom.metadata["unit"] == "mAU"
    assert chrom.metadata["signal"] == "DAD B, Sig=280,10 Ref=off"
    reader.close()


def test_uv_cube_emits_one_chromatogram_per_wavelength_in_order() -> None:
    df = FakeDataFile(
        "DAD1A.uv", "UV",
        xlabels=[0.0, 0.1],
        ylabels=[254.0, 280.0, 320.0],
        data=[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader([df])
    chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 3
    assert [c.wavelength for c in chroms] == pytest.approx([254.0, 280.0, 320.0])
    assert [c.id for c in chroms] == ["DAD1A.uv:254", "DAD1A.uv:280", "DAD1A.uv:320"]
    # Column j of the native grid lands on the j-th wavelength trace.
    assert chroms[0].intensities == pytest.approx([1.0, 4.0])
    assert chroms[1].intensities == pytest.approx([2.0, 5.0])
    assert chroms[2].intensities == pytest.approx([3.0, 6.0])
    assert chroms[0].metadata["wavelengths"] == [254.0, 280.0, 320.0]
    reader.close()


def test_fld_keeps_ex_em_in_metadata_and_leaves_scalar_wavelength_unset() -> None:
    df = FakeDataFile(
        "FLD1A.ch", "FLD",
        xlabels=[0.0, 0.5],
        ylabels=[350.0],  # emission on the y axis
        data=[[10.0], [20.0]],
        metadata={
            "signal": "FLD1A, Ex=280, Em=350",
            "excitation_wavelength": 280.0,
            "emission_wavelength": 350.0,
            "unit": "RFU",
        },
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))

    assert chrom.kind == "FLD"
    # Fluorescence is a two-axis measurement (Ex/Em); the single scalar
    # `wavelength` field must not be populated from either axis by guesswork.
    assert chrom.wavelength is None
    assert chrom.metadata["excitation_wavelength"] == 280.0
    assert chrom.metadata["emission_wavelength"] == 350.0
    assert chrom.metadata["unit"] == "RFU"
    reader.close()


def test_fid_channel_maps_to_fid_without_wavelength() -> None:
    df = FakeDataFile(
        "ADC1A.CH", "FID",
        xlabels=[0.0, 1.0],
        ylabels=[0.0],
        data=[[0.1], [0.9]],
        metadata={"unit": "pA", "signal": "Front Signal"},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))

    assert chrom.kind == "FID"
    assert chrom.wavelength is None
    assert chrom.metadata["detector"] == "FID"
    assert chrom.metadata["unit"] == "pA"
    reader.close()


@pytest.mark.parametrize("detector", ["CAD", "ELSD", "RID"])
def test_non_specific_detectors_map_to_other_with_label_preserved(detector: str) -> None:
    df = FakeDataFile(
        f"{detector}1.ch", detector,
        xlabels=[0.0, 1.0],
        ylabels=[0.0],
        data=[[1.0], [2.0]],
        metadata={"unit": "a.u."},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))

    assert chrom.kind == "other"
    assert chrom.metadata["detector"] == detector
    reader.close()


def test_detector_allowlist_is_case_insensitive() -> None:
    fid = FakeDataFile("FID1.ch", "FID", [0.0], [0.0], [[1.0]], {"unit": "pA"})
    uv = FakeDataFile("DAD1.ch", "uv", [0.0], [280.0], [[1.0]], {"unit": "mAU"})
    reader = make_reader([fid, uv], detectors={"fid"})

    chroms = list(reader.iter_chromatograms())
    assert len(chroms) == 1
    assert chroms[0].kind == "FID"
    reader.close()


def test_unstated_detector_skipped_by_default_and_included_on_opt_in() -> None:
    anon = FakeDataFile("ANA1.ch", None, [0.0], [0.0], [[1.0]], {"unit": "mV"})

    reader = make_reader([anon])
    assert list(reader.iter_chromatograms()) == []

    opted = make_reader([anon], include_unstated=True)
    chroms = list(opted.iter_chromatograms())
    assert len(chroms) == 1
    assert chroms[0].kind == "other"
    assert chroms[0].metadata["detector"] is None
    assert chroms[0].metadata["unit"] == "mV"
    reader.close()
    opted.close()


def test_ms_datafiles_are_skipped_auxiliary_channels_are_not() -> None:
    ms = FakeDataFile(
        "MASSMS1.ms", "MS", [0.0, 0.1], [100.0, 200.0],
        [[1.0, 2.0], [3.0, 4.0]],
    )
    uv = FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {"unit": "mAU"})
    reader = make_reader([ms, uv])

    chroms = list(reader.iter_chromatograms())
    assert len(chroms) == 1
    assert chroms[0].kind == "UV"
    assert list(reader.iter_spectra()) == []
    reader.close()


# ---------------------------------------------------------------------------
# Failure modes: loud, classified, never silent empty acquisitions
# ---------------------------------------------------------------------------


def test_missing_backend_raises_classified_dependency_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Existing directory so the path check passes before the backend import.
    monkeypatch.setitem(sys.modules, "rainbow", None)
    with pytest.raises(DependencyError) as exc_info:
        aux.AgilentChromatographyReader(tmp_path)

    err = exc_info.value
    # DependencyError doubles as an ImportError per the exception contract.
    assert isinstance(err, ImportError)
    assert isinstance(err, AgilentRawError)
    assert "rainbow-api" in str(err)
    assert "pypi.org" in str(err)


def test_non_directory_path_raises_unsupported_format(tmp_path: Path) -> None:
    file_path = tmp_path / "loose.d"
    file_path.write_text("x")
    with pytest.raises(UnsupportedFormatError):
        aux.AgilentChromatographyReader(file_path)


def test_standalone_ch_routes_to_auxiliary() -> None:
    # A standalone ``.ch`` routes to the auxiliary reader, which opens the
    # parent bundle through the backend and decodes only the target channel.
    # Missing/ambiguous targets and unreadable files still raise classified
    # reader errors (FormatError, AgilentRawError family).
    from agilent_raw import open_raw, registry

    loose = REPO_FIXTURES / "orange.D" / "ADC1A.CH"
    if not loose.is_file():
        pytest.skip(f"standalone channel absent: {loose}")

    assert registry.detect_reader(loose) == "auxiliary"

    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    with open_raw(loose) as reader:
        assert reader.metadata.source == loose
        chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 1
    assert chroms[0].metadata["native_file"] == "ADC1A.CH"


def test_non_finite_signal_is_rejected() -> None:
    df = FakeDataFile(
        "DAD1.ch", "UV", [0.0, 0.1], [280.0], [[1.0], [np.inf]], {}
    )
    reader = make_reader([df])
    with pytest.raises(FormatError, match="non-finite"):
        list(reader.iter_chromatograms())
    reader.close()


def test_time_row_length_mismatch_is_rejected() -> None:
    df = FakeDataFile(
        "DAD1.ch", "UV",
        [0.0, 0.1, 0.2],  # 3 retention times
        [280.0],
        [[1.0], [2.0]],  # 2 signal rows
        {},
    )
    reader = make_reader([df])
    with pytest.raises(FormatError, match="retention times"):
        list(reader.iter_chromatograms())
    reader.close()


def test_yaxis_column_mismatch_is_rejected() -> None:
    df = FakeDataFile(
        "DAD1.uv", "UV",
        [0.0, 0.1],
        [254.0, 280.0],  # 2 y labels
        [[1.0], [2.0]],  # 1 signal column
        {},
    )
    reader = make_reader([df])
    with pytest.raises(FormatError, match="y-labels"):
        list(reader.iter_chromatograms())
    reader.close()


def test_retention_time_axis_must_be_one_dimensional() -> None:
    df = FakeDataFile(
        "DAD1.ch", "UV", [[0.0, 0.1]], [280.0], [[1.0, 2.0]], {}
    )
    reader = make_reader([df])
    with pytest.raises(FormatError, match="1D"):
        list(reader.iter_chromatograms())
    reader.close()


def test_backend_decode_failure_is_wrapped_as_format_error() -> None:
    def failing_backend(_path: str) -> Any:
        raise RuntimeError("corrupt chunk table")

    with pytest.raises(FormatError, match="corrupt chunk table"):
        aux.AgilentChromatographyReader("/tmp/sample.d", backend=failing_backend)


def test_backend_returning_no_datadir_is_format_error() -> None:
    with pytest.raises(FormatError, match="no data directory"):
        aux.AgilentChromatographyReader("/tmp/sample.d", backend=lambda _p: None)


def test_datafiles_missing_attribute_yields_empty_iterator_not_error() -> None:
    class BareDirectory:
        metadata: dict[str, Any] = {}

    reader = aux.AgilentChromatographyReader(
        "/tmp/sample.d", backend=lambda _p: BareDirectory()
    )
    assert list(reader.iter_chromatograms()) == []
    assert list(reader.iter_spectra()) == []
    reader.close()


# ---------------------------------------------------------------------------
# RED-TEAM GAP G1 — non-numeric (empty) y-label on non-optical channels
# ---------------------------------------------------------------------------


def test_regression_non_numeric_empty_ylabel_channel_decodes() -> None:
    # RED-TEAM GAP (see docs/RED_TEAM_AUXILIARY.md, finding G1): rainbow
    # emits a single empty-string y-label for FID / ELSD / CAD / RID / bare
    # analog channels (`np.array([''])`). The reader coerces y-labels to
    # float64 and crashes with a bare `ValueError: could not convert string
    # to float: ''` before the channel is classified. Observed on real
    # orange.D/ADC1A.CH (ELSD) and yellow.D/FID1A.ch (FID).
    #
    # Expected contract: a non-optical channel has no wavelength; its empty
    # label must be tolerated, the trace emitted with `wavelength=None` and
    # the vendor detector label preserved in metadata. A classified
    # AgilentRawError is acceptable for a genuinely unreadable file; a bare
    # ValueError leaking outside the exception hierarchy is not.
    df = FakeDataFile(
        "FID1A.ch", "FID",
        xlabels=[0.0, 1.0],
        ylabels=[""],
        data=[[0.1], [0.9]],
        metadata={"unit": "pA", "signal": "Front Signal"},
    )
    reader = make_reader([df])
    chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 1
    chrom = chroms[0]
    assert chrom.kind == "FID"
    assert chrom.wavelength is None
    assert chrom.metadata["detector"] == "FID"
    assert chrom.metadata["unit"] == "pA"
    reader.close()


# ---------------------------------------------------------------------------
# Real bundles: point-by-point agreement with the independent rainbow reader
# ---------------------------------------------------------------------------


def _compare_reader_to_native(
    reader: aux.AgilentChromatographyReader, datadir: Any
) -> None:
    native_aux = [f for f in datadir.datafiles if f.detector != "MS"]
    expected_columns = sum(f.data.shape[1] for f in native_aux)

    chroms = list(reader.iter_chromatograms())
    assert len(chroms) == expected_columns

    by_file: dict[str, list[Chromatogram]] = {}
    for chrom in chroms:
        by_file.setdefault(chrom.metadata["native_file"], []).append(chrom)

    for native in native_aux:
        cols = by_file.get(native.name, [])
        assert len(cols) == native.data.shape[1], native.name

        native_times = np.asarray(native.xlabels, dtype=np.float64) * 60.0
        native_labels = np.asarray(native.ylabels, dtype=object)
        for j, chrom in enumerate(cols):
            native_intensity = np.asarray(native.data[:, j], dtype=np.float64)

            assert chrom.times.dtype == np.float64, native.name
            assert chrom.intensities.dtype == np.float64, native.name
            assert chrom.times.shape == native_times.shape, native.name
            assert chrom.intensities.shape == native_intensity.shape, native.name
            # Retention time: minutes (rainbow) -> seconds (contract), the
            # same arithmetic on the same float64 axis, so equality is exact.
            assert np.array_equal(chrom.times, native_times), native.name
            assert np.allclose(
                chrom.intensities, native_intensity, rtol=1e-12, atol=1e-12
            ), native.name
            assert np.all(np.isfinite(chrom.times)), native.name
            assert np.all(np.isfinite(chrom.intensities)), native.name

            if native.detector == "UV":
                assert chrom.wavelength == pytest.approx(float(native_labels[j]))
            else:
                assert chrom.wavelength is None

    # Auxiliary acquisitions never expose spectra through this reader.
    assert list(reader.iter_spectra()) == []


@pytest.mark.real
def test_brown_d_matches_rainbow_native() -> None:
    path = _require_sample("brown.D")
    import rainbow as rb

    datadir = rb.read(str(path))
    reader = aux.AgilentChromatographyReader(str(path))
    try:
        _compare_reader_to_native(reader, datadir)
        assert reader.metadata.extra["detectors"] == ["UV"]
    finally:
        reader.close()


@pytest.mark.real
def test_pink_d_matches_rainbow_native() -> None:
    path = _require_sample("pink.D")
    import rainbow as rb

    datadir = rb.read(str(path))
    reader = aux.AgilentChromatographyReader(str(path))
    try:
        _compare_reader_to_native(reader, datadir)
        assert reader.metadata.extra["detectors"] == ["UV"]
    finally:
        reader.close()


@pytest.mark.real
def test_repo_orange_fixture_elds_channel_regression() -> None:
    # RED-TEAM GAP G1 (checked-in copy): tests/fixtures/orange.D/ADC1A.CH is
    # an ELSD trace with an empty y-label. The MS file beside it must be
    # skipped; the auxiliary channel must still decode.
    path = REPO_FIXTURES / "orange.D"
    if not path.is_dir():
        pytest.skip(f"fixture bundle absent: {path}")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    import rainbow as rb

    datadir = rb.read(str(path))
    native_aux = [f for f in datadir.datafiles if f.detector != "MS"]
    assert [f.name for f in native_aux] == ["ADC1A.CH"]

    reader = aux.AgilentChromatographyReader(str(path))
    try:
        _compare_reader_to_native(reader, datadir)
        chrom = next(iter(reader.iter_chromatograms()))
        assert chrom.metadata["detector"] == "ELSD"
        assert chrom.kind == "other"
        assert chrom.metadata["signal"] == "ADC1 CHANNEL A"
    finally:
        reader.close()


@pytest.mark.real
@pytest.mark.external
def test_public_yellow_fid_channel_regression() -> None:
    # RED-TEAM GAP G1 (public large bundle): yellow.D/FID1A.ch is a GC-FID
    # trace in pA with an empty y-label; the two ``.ms`` files are MS and must
    # be skipped. Bundles mixing MS and auxiliary channels are routed to the
    # MS reader by the registry, so the auxiliary reader is opened directly
    # here to isolate its contract.
    path = _require_sample("yellow.D")
    import rainbow as rb

    datadir = rb.read(str(path))
    native_aux = [f for f in datadir.datafiles if f.detector != "MS"]
    assert [f.name for f in native_aux] == ["FID1A.ch"]

    reader = aux.AgilentChromatographyReader(str(path))
    try:
        _compare_reader_to_native(reader, datadir)
        chrom = next(iter(reader.iter_chromatograms()))
        assert chrom.kind == "FID"
        assert chrom.metadata["unit"] == "pA"
        assert chrom.metadata["signal"] == "Front Signal"
    finally:
        reader.close()
