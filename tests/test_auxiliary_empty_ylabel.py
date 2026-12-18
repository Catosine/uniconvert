"""Regression tests for non-optical channels carrying an empty y-axis label.

Rainbow resolves the y-axis label per channel. For FID / ELSD / CAD / RID and
bare analog traces there is no wavelength, so rainbow returns a string array
``np.array([''])`` instead of a numeric axis. The reader must tolerate that
empty label: the trace is emitted with ``wavelength=None`` and the vendor
detector label / signal string are preserved in metadata. An empty label is
not a parse error.

Contracts pinned here:

* Non-optical channels with an empty y-label decode; wavelength stays ``None``;
  detector, signal and unit are kept from vendor metadata.
* Optical (UV) channels still report a numeric wavelength; a non-empty label
  that does not parse as a number, or an empty label on a UV channel, fails
  with a classified :class:`FormatError` (``UniConvertError`` family) rather
  than a bare ``ValueError``.
* Real checked-in ``orange.D`` ELSD channel and the public ``yellow.D`` FID
  channel are decoded against the rainbow backend when present.

The optional backend is replaced by in-memory fakes for the unit-level cases;
fakes expose y-labels with object dtype the way rainbow does for label-less
channels.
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

from uniconvert.exceptions import UniConvertError, FormatError  # noqa: E402
from uniconvert.readers import auxiliary as aux  # noqa: E402

REPO_FIXTURES = ROOT / "tests" / "fixtures"
_SAMPLE_ROOT = os.environ.get("AGILENT_RAW_SAMPLE_ROOT")


# ---------------------------------------------------------------------------
# Fakes mimicking the rainbow DataDirectory / DataFile object graph
# ---------------------------------------------------------------------------


class FakeDataFile:
    """Stand-in for ``rainbow.datafile.DataFile``.

    ``ylabels`` keep object dtype so an empty vendor string survives the way
    rainbow reports it for label-less non-optical channels.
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


def _rainbow_available() -> bool:
    try:
        import rainbow  # noqa: F401
    except ImportError:
        return False
    return True


# ---------------------------------------------------------------------------
# Non-optical channels: empty y-label is tolerated, no wavelength invented
# ---------------------------------------------------------------------------


def test_fid_empty_ylabel_decodes_without_wavelength_and_keeps_vendor_labels() -> None:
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
    assert chrom.metadata["signal"] == "Front Signal"
    reader.close()


@pytest.mark.parametrize("detector", ["CAD", "ELSD", "RID"])
def test_non_specific_detectors_empty_ylabel_map_to_other(detector: str) -> None:
    df = FakeDataFile(
        f"{detector}1.ch", detector,
        xlabels=[0.0, 1.0],
        ylabels=[""],
        data=[[1.0], [2.0]],
        metadata={"unit": "a.u.", "signal": f"{detector} channel A"},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))

    assert chrom.kind == "other"
    assert chrom.wavelength is None
    assert chrom.metadata["detector"] == detector
    assert chrom.metadata["signal"] == f"{detector} channel A"
    reader.close()


def test_unstated_detector_empty_ylabel_tolerated_on_opt_in() -> None:
    anon = FakeDataFile(
        "ANA1.ch", None,
        xlabels=[0.0],
        ylabels=[""],
        data=[[1.0]],
        metadata={"unit": "mV"},
    )
    reader = make_reader([anon], include_unstated=True)
    chrom = next(iter(reader.iter_chromatograms()))

    assert chrom.kind == "other"
    assert chrom.wavelength is None
    assert chrom.metadata["detector"] is None
    reader.close()


def test_empty_ylabel_alongside_numeric_uv_channel_does_not_abort_bundle() -> None:
    # The empty label on the non-optical trace must not abort the bundle: the
    # UV trace still decodes with its wavelength intact.
    files = [
        FakeDataFile(
            "FID1A.ch", "FID", [0.0, 1.0], [""], [[0.1], [0.9]],
            {"unit": "pA", "signal": "Front Signal"},
        ),
        FakeDataFile(
            "DAD1.ch", "UV", [0.0, 1.0], [280.0], [[1.0], [2.0]],
            {"unit": "mAU"},
        ),
    ]
    reader = make_reader(files)
    chroms = list(reader.iter_chromatograms())

    assert len(chroms) == 2
    fid, uv = chroms
    assert fid.wavelength is None and fid.kind == "FID"
    assert uv.wavelength == pytest.approx(280.0) and uv.kind == "UV"
    reader.close()


# ---------------------------------------------------------------------------
# Optical channels: numeric wavelengths still coerced strictly
# ---------------------------------------------------------------------------


def test_uv_numeric_ylabel_still_parses_to_wavelength() -> None:
    df = FakeDataFile(
        "DAD1B.ch", "UV",
        xlabels=[0.0, 0.1],
        ylabels=[280.0],
        data=[[1.0], [2.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader([df])
    chrom = next(iter(reader.iter_chromatograms()))

    assert chrom.kind == "UV"
    assert chrom.wavelength == pytest.approx(280.0)
    assert chrom.metadata["wavelengths"] == [280.0]
    reader.close()


def test_uv_cube_keeps_numeric_ylabel_order() -> None:
    df = FakeDataFile(
        "DAD1A.uv", "UV",
        xlabels=[0.0, 0.1],
        ylabels=[254.0, 280.0, 320.0],
        data=[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader([df])
    chroms = list(reader.iter_chromatograms())

    assert [c.wavelength for c in chroms] == pytest.approx([254.0, 280.0, 320.0])
    assert chroms[0].metadata["wavelengths"] == [254.0, 280.0, 320.0]
    reader.close()


# ---------------------------------------------------------------------------
# Illegal labels: classified errors, never a bare ValueError
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("detector", ["UV", "FID"])
def test_nonempty_unparseable_ylabel_raises_classified_format_error(
    detector: str,
) -> None:
    # A non-empty label that is not a number is a corrupt/inconsistent axis.
    # The failure must stay inside the UniConvertError family; a bare
    # ``ValueError: could not convert string to float`` leaking out is a
    # regression even on a non-optical channel.
    df = FakeDataFile(
        "CH1.ch", detector,
        xlabels=[0.0],
        ylabels=["Ref=off"],
        data=[[1.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader([df])
    with pytest.raises(UniConvertError) as exc_info:
        list(reader.iter_chromatograms())
    assert isinstance(exc_info.value, FormatError)
    assert not isinstance(exc_info.value, ValueError)
    reader.close()


def test_uv_empty_ylabel_is_a_classified_format_error() -> None:
    # An optical channel must carry a wavelength; an empty label on UV cannot
    # be tolerated and fails as a classified FormatError.
    df = FakeDataFile(
        "DAD1.ch", "UV",
        xlabels=[0.0],
        ylabels=[""],
        data=[[1.0]],
        metadata={"unit": "mAU"},
    )
    reader = make_reader([df])
    with pytest.raises(FormatError, match="wavelength"):
        list(reader.iter_chromatograms())
    reader.close()


# ---------------------------------------------------------------------------
# Real acquisitions (skipped when the bundle or backend is absent)
# ---------------------------------------------------------------------------


@pytest.mark.real
def test_repo_orange_fixture_elds_empty_ylabel_decodes() -> None:
    path = REPO_FIXTURES / "orange.D"
    if not path.is_dir():
        pytest.skip(f"fixture bundle absent: {path}")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    reader = aux.AgilentChromatographyReader(str(path))
    try:
        chroms = list(reader.iter_chromatograms())
        assert len(chroms) == 1
        chrom = chroms[0]
        assert chrom.metadata["detector"] == "ELSD"
        assert chrom.kind == "other"
        assert chrom.wavelength is None
        assert chrom.metadata["signal"] == "ADC1 CHANNEL A"
        assert chrom.metadata["unit"] == "mAU"
    finally:
        reader.close()


@pytest.mark.real
@pytest.mark.external
def test_public_yellow_fid_empty_ylabel_decodes() -> None:
    if not _SAMPLE_ROOT:
        pytest.skip("external yellow.D bundle not configured: set AGILENT_RAW_SAMPLE_ROOT")
    path = Path(_SAMPLE_ROOT) / "yellow.D"
    if not path.is_dir():
        pytest.skip(f"sample bundle absent: {path}")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    reader = aux.AgilentChromatographyReader(str(path))
    try:
        chroms = list(reader.iter_chromatograms())
        assert len(chroms) == 1
        chrom = chroms[0]
        assert chrom.kind == "FID"
        assert chrom.wavelength is None
        assert chrom.metadata["detector"] == "FID"
        assert chrom.metadata["unit"] == "pA"
        assert chrom.metadata["signal"] == "Front Signal"
    finally:
        reader.close()
