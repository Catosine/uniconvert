"""Focused tests for the auxiliary Agilent chromatogram reader.

The optional ``rainbow-api`` backend is replaced by in-memory fakes, so these
tests do not require rainbow or any vendor binary. The missing-dependency
path is covered separately with the real import machinery.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.readers import auxiliary as aux  # noqa: E402


# ---------------------------------------------------------------------------
# Fakes mimicking the rainbow DataDirectory / DataFile object graph
# ---------------------------------------------------------------------------


class FakeDataFile:
    def __init__(self, name, detector, xlabels, ylabels, data, metadata=None):
        self.name = name
        self.detector = detector
        self.xlabels = np.asarray(xlabels, dtype=float)
        self.ylabels = np.asarray(ylabels, dtype=float)
        self.data = np.asarray(data, dtype=float)
        self.metadata = dict(metadata or {})


class FakeDataDirectory:
    def __init__(self, datafiles, metadata=None):
        self.datafiles = datafiles
        self.metadata = dict(metadata or {})
        self.name = "sample.d"
        self.path = "/tmp/sample.d"
        self.by_name = {f.name: f for f in datafiles}


def make_reader(datafiles, metadata=None, **kwargs):
    dd = FakeDataDirectory(datafiles, metadata)
    return aux.AgilentChromatographyReader(
        "/tmp/sample.d", backend=lambda _path: dd, **kwargs
    )


def make_spectrum(scan_id, index, rt, mz, intensity):
    return aux.Spectrum(
        scan_id=scan_id,
        index=index,
        retention_time=rt,
        mz_array=np.asarray(mz, dtype=float),
        intensity_array=np.asarray(intensity, dtype=float),
    )


# ---------------------------------------------------------------------------
# Channel mapping
# ---------------------------------------------------------------------------


def test_uv_ch_single_wavelength_maps_to_uv_chromatogram():
    df = FakeDataFile(
        "DAD1B.ch",
        "UV",
        xlabels=[0.0, 0.1, 0.2],  # minutes, per rainbow convention
        ylabels=[280.0],
        data=[[1.0], [2.0], [3.0]],
        metadata={
            "signal": "DAD1B, Sig=280.0,4.0 Ref=off",
            "unit": "mAU",
            "method": "gradient.M",
        },
    )
    reader = make_reader([df])
    chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 1
    chrom = chroms[0]
    assert chrom.id == "DAD1B.ch"
    assert chrom.kind == "UV"
    assert chrom.wavelength == pytest.approx(280.0)
    # rainbow minutes -> contract seconds
    assert chrom.times.dtype == np.float64
    assert chrom.times == pytest.approx([0.0, 6.0, 12.0])
    assert chrom.intensities == pytest.approx([1.0, 2.0, 3.0])
    assert chrom.metadata["unit"] == "mAU"
    assert chrom.metadata["native_file"] == "DAD1B.ch"
    assert chrom.metadata["native_time_unit"] == "minutes"
    assert chrom.metadata["time_unit"] == "seconds"
    assert chrom.metadata["signal"] == "DAD1B, Sig=280.0,4.0 Ref=off"


def test_dad_uv_cube_emits_one_chromatogram_per_wavelength():
    df = FakeDataFile(
        "DAD1A.uv",
        "UV",
        xlabels=[0.0, 0.1],
        ylabels=[254.0, 280.0, 320.0],
        data=[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader([df])
    chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 3
    assert [c.wavelength for c in chroms] == pytest.approx([254.0, 280.0, 320.0])
    assert [c.id for c in chroms] == [
        "DAD1A.uv:254",
        "DAD1A.uv:280",
        "DAD1A.uv:320",
    ]
    assert chroms[1].intensities == pytest.approx([2.0, 5.0])
    assert chroms[0].metadata["wavelengths"] == [254.0, 280.0, 320.0]


def test_fld_channel_keeps_ex_em_in_metadata_without_scalar_wavelength():
    df = FakeDataFile(
        "FLD1A.ch",
        "FLD",
        xlabels=[0.0, 0.5],
        ylabels=[350.0],
        data=[[10.0], [20.0]],
        metadata={
            "signal": "FLD1A, Ex=280, Em=350",
            "excitation_wavelength": 280.0,
            "emission_wavelength": 350.0,
            "unit": "RFU",
        },
    )
    reader = make_reader([df])
    chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 1
    chrom = chroms[0]
    assert chrom.kind == "FLD"
    assert chrom.wavelength is None
    assert chrom.metadata["excitation_wavelength"] == 280.0
    assert chrom.metadata["emission_wavelength"] == 350.0


def test_fid_channel_maps_to_fid():
    df = FakeDataFile(
        "ADC1A.CH",
        "FID",
        xlabels=[0.0, 1.0],
        ylabels=[0.0],
        data=[[0.1], [0.9]],
        metadata={"unit": "pA"},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))
    assert chrom.kind == "FID"
    assert chrom.wavelength is None
    assert chrom.metadata["detector"] == "FID"


@pytest.mark.parametrize("detector", ["CAD", "ELSD", "RID"])
def test_non_specific_detectors_map_to_other_with_label_preserved(detector):
    df = FakeDataFile(
        f"{detector}1.ch",
        detector,
        xlabels=[0.0, 1.0],
        ylabels=[0.0],
        data=[[1.0], [2.0]],
        metadata={"unit": "a.u."},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))
    assert chrom.kind == "other"
    assert chrom.metadata["detector"] == detector


def test_detector_allowlist_filters_channels():
    fid = FakeDataFile("FID1.ch", "FID", [0.0], [0.0], [[1.0]], {"unit": "pA"})
    uv = FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {"unit": "mAU"})
    reader = make_reader([fid, uv], detectors={"FID"})
    chroms = list(reader.iter_chromatograms())
    assert len(chroms) == 1
    assert chroms[0].kind == "FID"


def test_unstated_detector_skipped_by_default_and_included_opt_in():
    anon = FakeDataFile("ANA1.ch", None, [0.0], [0.0], [[1.0]], {})
    reader = make_reader([anon])
    assert list(reader.iter_chromatograms()) == []

    reader_opt = make_reader([anon], include_unstated=True)
    chroms = list(reader_opt.iter_chromatograms())
    assert len(chroms) == 1
    assert chroms[0].kind == "other"
    assert chroms[0].metadata["detector"] is None


# ---------------------------------------------------------------------------
# MS exclusion / no fabricated m/z
# ---------------------------------------------------------------------------


def test_ms_files_are_skipped_and_spectra_iterator_is_empty():
    ms = FakeDataFile(
        "MASSMS1.ms", "MS", [0.0, 0.1], [100.0, 200.0], [[1.0, 2.0], [3.0, 4.0]]
    )
    uv = FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {"unit": "mAU"})
    reader = make_reader([ms, uv])

    chroms = list(reader.iter_chromatograms())
    assert len(chroms) == 1
    assert chroms[0].kind == "UV"

    # Auxiliary reader never synthesizes spectra or m/z arrays.
    assert list(reader.iter_spectra()) == []
    assert list(reader) == []


# ---------------------------------------------------------------------------
# Metadata / lifecycle
# ---------------------------------------------------------------------------


def test_run_metadata_maps_native_fields_and_records_evidence():
    df = FakeDataFile(
        "DAD1.ch",
        "UV",
        [0.0],
        [280.0],
        [[1.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader(
        [df],
        metadata={
            "vendor": "Agilent",
            "instrument": "Asterix ChemStation",
            "date": "27-Feb-18, 10:11:50",
            "technique": "LC",
        },
    )
    meta = reader.metadata

    assert meta.source == Path("/tmp/sample.d")
    assert meta.format_name == "agilent-d-auxiliary"
    assert meta.instrument == "Asterix ChemStation"
    assert meta.acquisition_time == "27-Feb-18, 10:11:50"
    assert meta.scan_count is None
    assert meta.extra["detectors"] == ["UV"]
    assert meta.extra["vendor"] == "Agilent"
    assert meta.extra["evidence"]["pypi"].startswith("https://pypi.org/")
    assert meta.extra["evidence"]["repository"] == "https://github.com/evanyeyeye/rainbow"


def test_context_manager_opens_and_closes():
    df = FakeDataFile("DAD1.ch", "UV", [0.0], [280.0], [[1.0]], {})
    with make_reader([df]) as reader:
        assert list(reader.iter_chromatograms())
    # After close, every read access reports the closed reader loudly.
    with pytest.raises(aux.FormatError, match="closed"):
        list(reader.iter_chromatograms())
    with pytest.raises(aux.FormatError, match="closed"):
        _ = reader.metadata
    with pytest.raises(aux.FormatError, match="closed"):
        list(reader.iter_spectra())


# ---------------------------------------------------------------------------
# Failure modes: loud, not silent
# ---------------------------------------------------------------------------


def test_missing_rainbow_backend_raises_dependency_error(tmp_path, monkeypatch):
    # Ensure the optional backend cannot be imported. Eager construction
    # surfaces the missing dependency instead of returning an empty reader.
    monkeypatch.setitem(sys.modules, "rainbow", None)
    with pytest.raises(aux.DependencyError) as exc_info:
        aux.AgilentChromatographyReader(tmp_path)
    message = str(exc_info.value)
    assert "rainbow-api" in message
    assert "pypi.org" in message


def test_non_directory_path_raises_unsupported_format(tmp_path):
    file_path = tmp_path / "not-a-dir.d"
    file_path.write_text("x")
    with pytest.raises(aux.UnsupportedFormatError):
        aux.AgilentChromatographyReader(file_path)


def test_inconsistent_array_lengths_raise_format_error():
    df = FakeDataFile(
        "DAD1.ch",
        "UV",
        [0.0, 0.1, 0.2],  # 3 times
        [280.0],
        [[1.0], [2.0]],  # 2 rows
        {},
    )
    reader = make_reader([df])
    with pytest.raises(aux.FormatError, match="retention times"):
        list(reader.iter_chromatograms())


def test_backend_decode_failure_is_reported_not_silent():
    def failing_backend(_path):
        raise ValueError("unsupported .ch version 199")

    with pytest.raises(aux.FormatError, match="version 199"):
        aux.AgilentChromatographyReader(
            "/tmp/sample.d", backend=failing_backend
        )


def test_bundle_without_auxiliary_channels_yields_empty_iterator():
    # MS-only bundles are handled by the main MS reader; the auxiliary reader
    # legitimately yields no chromatograms instead of failing loudly.
    reader = make_reader([])
    assert list(reader.iter_chromatograms()) == []


# ---------------------------------------------------------------------------
# TIC / BPC from spectra (reused by ABF export / converters)
# ---------------------------------------------------------------------------


def _two_spectra():
    return [
        make_spectrum("scan=0", 0, 0.0, [100.0, 200.0], [1.0, 2.0]),
        make_spectrum("scan=1", 1, 0.5, [150.0], [5.0]),
    ]


def test_tic_from_spectra_sums_intensities_per_scan():
    chrom = aux.tic_from_spectra(_two_spectra())
    assert chrom.kind == "TIC"
    assert chrom.times == pytest.approx([0.0, 0.5])
    assert chrom.intensities == pytest.approx([3.0, 5.0])
    assert chrom.wavelength is None
    assert chrom.metadata["scan_ids"] == ["scan=0", "scan=1"]
    assert chrom.metadata["time_unit"] == "seconds"


def test_bpc_from_spectra_takes_max_intensity_per_scan():
    chrom = aux.bpc_from_spectra(_two_spectra())
    assert chrom.kind == "BPC"
    assert chrom.intensities == pytest.approx([2.0, 5.0])


def test_ion_chromatogram_rejects_mismatched_arrays():
    # Bypass the validated Spectrum model so the helper's own length check
    # (used by callers that hand in spectrum-like objects) is exercised.
    bad = [
        SimpleNamespace(
            scan_id="scan=0",
            index=0,
            retention_time=0.0,
            mz_array=np.array([100.0, 200.0]),
            intensity_array=np.array([1.0]),
        )
    ]
    with pytest.raises(aux.FormatError, match="length"):
        aux.tic_from_spectra(bad)


def test_ion_chromatogram_rejects_missing_retention_time():
    bad = [make_spectrum("scan=0", 0, None, [100.0], [1.0])]
    with pytest.raises(aux.FormatError, match="retention time"):
        aux.bpc_from_spectra(bad)


def test_ion_chromatogram_rejects_empty_input():
    with pytest.raises(aux.FormatError, match="no spectra"):
        aux.tic_from_spectra([])


def test_ion_chromatogram_handles_empty_peak_list_with_zero_intensity():
    spectra = [make_spectrum("scan=0", 0, 0.0, [], [])]
    chrom = aux.tic_from_spectra(spectra)
    assert chrom.intensities == pytest.approx([0.0])
