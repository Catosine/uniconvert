"""Loose auxiliary suffix regressions for the registry and auxiliary reader.

Scope
-----

The B1 boundary audit recorded that the registry routed loose
``.cg`` / ``.sp`` / ``.cd`` / ``.sd`` files to the auxiliary reader while the
reader only accepted ``.ch`` / ``.uv``. rainbow 1.10.0 classifies the MassHunter
DAD family as paired descriptor/data files:

* ``.cg`` (0x0201) — chromatogram signal data;
* ``.sp`` (0x0203) — spectra cube data;
* ``.cd`` (0x0200) — descriptor indexing the matching ``.cg``;
* ``.sd`` (0x0202) — descriptor indexing the matching ``.sp``.

Only the data files are exposed as rainbow ``DataFile`` entries. This suite
covers the capability split:

* Supported loose channels (``.ch`` / ``.uv`` / ``.cg`` / ``.sp``) route to
  the auxiliary reader; a nested ``AcqData/`` target resolves to the nearest
  ``.d`` bundle ancestor, and only the requested target channel is decoded.
* Descriptor companions (``.cd`` / ``.sd``) raise the same
  :class:`UnsupportedFormatError` from both the registry direct probe and the
  reader constructor. They are not blind-read, and no channel or spectrum is
  fabricated from them.

Synthetic cases use an in-memory fake backend; real bronze bundle cases skip
when the sample or rainbow-api is absent. No vendor binary is executed.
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

from agilent_raw import open_raw, registry  # noqa: E402
from agilent_raw.exceptions import UnsupportedFormatError  # noqa: E402
from agilent_raw.readers import auxiliary as aux  # noqa: E402

REPO_FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE_ROOT = Path(
    os.environ.get(
        "AGILENT_RAW_SAMPLE_ROOT",
        "/tmp/agilent-rainbow-verify/tests/inputs",
    )
)


def _rainbow_available() -> bool:
    try:
        import rainbow  # noqa: F401
    except ImportError:
        return False
    return True


def _locate_bundle(name: str) -> Path | None:
    candidates = [
        REPO_FIXTURES / name,
        SAMPLE_ROOT / name,
        ROOT.parent / "artifacts" / "samples" / name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


# --------------------------------------------------------------------------- #
# Fakes mimicking the rainbow DataDirectory / DataFile object graph
# --------------------------------------------------------------------------- #


class FakeDataFile:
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


def _nested_target(tmp_path: Path, name: str) -> Path:
    bundle = tmp_path / "sample.d"
    acqdata = bundle / "AcqData"
    acqdata.mkdir(parents=True)
    target = acqdata / name
    target.write_bytes(b"channel-payload")
    return target


# --------------------------------------------------------------------------- #
# Supported loose channel suffixes: routing, bundle ancestor, target isolation
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("suffix", [".cg", ".sp", ".CG", ".SP"])
def test_supported_loose_channel_routes_to_auxiliary(tmp_path: Path, suffix: str) -> None:
    target = _nested_target(tmp_path, f"DAD1{suffix}")
    assert registry.detect_reader(target) == "auxiliary"


def test_loose_cg_resolves_to_nearest_bundle_ancestor_and_reads_target_only(
    tmp_path: Path,
) -> None:
    target = _nested_target(tmp_path, "DAD1B.cg")
    target_df = FakeDataFile(
        "DAD1B.cg", "UV", [0.0, 0.1], [210.0], [[1.0], [2.0]],
        metadata={"unit": "mAU", "signal": "DAD B, Sig=210,4 Ref=off"},
    )
    other_df = FakeDataFile(
        "DAD1.sp", "UV", [0.0], [190.0], [[3.0]], {"unit": "mAU"}
    )

    captured: dict[str, str] = {}

    def backend(bundle_path: str) -> FakeDataDirectory:
        captured["bundle"] = bundle_path
        return FakeDataDirectory([target_df, other_df])

    reader = aux.AgilentChromatographyReader(target, backend=backend)
    try:
        # The nested AcqData folder is handed to the nearest .d bundle, not
        # the inner AcqData directory rainbow cannot read directly.
        assert captured["bundle"] == str(tmp_path / "sample.d")
        assert reader.metadata.source == target
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()

    assert [c.metadata["native_file"] for c in chroms] == ["DAD1B.cg"]
    assert chroms[0].kind == "UV"
    assert chroms[0].wavelength == pytest.approx(210.0)


def test_loose_cg_matches_per_signal_derived_names(tmp_path: Path) -> None:
    # MassHunter DAD: the on-disk DAD1.cg holds one block per signal; rainbow
    # exposes them as derived DAD1A.cg / DAD1B.cg. The loose disk file must
    # match all its per-signal derived names, not only an exact name.
    target = _nested_target(tmp_path, "DAD1.cg")
    derived = [
        FakeDataFile("DAD1A.cg", "UV", [0.0], [254.0], [[1.0]], {"unit": "mAU"}),
        FakeDataFile("DAD1B.cg", "UV", [0.0], [210.0], [[2.0]], {"unit": "mAU"}),
    ]
    other = FakeDataFile("DAD1.sp", "UV", [0.0], [190.0], [[3.0]], {"unit": "mAU"})

    reader = aux.AgilentChromatographyReader(
        target, backend=lambda _b: FakeDataDirectory(derived + [other])
    )
    try:
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()

    names = [c.metadata["native_file"] for c in chroms]
    assert sorted(names) == ["DAD1A.cg", "DAD1B.cg"]


def test_loose_sp_cube_expands_one_trace_per_wavelength(tmp_path: Path) -> None:
    target = _nested_target(tmp_path, "DAD1.sp")
    cube = FakeDataFile(
        "DAD1.sp", "UV", [0.0, 0.1], [190.0, 192.0],
        [[1.0, 2.0], [3.0, 4.0]], {"unit": "mAU"},
    )

    reader = aux.AgilentChromatographyReader(
        target, backend=lambda _b: FakeDataDirectory([cube])
    )
    try:
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()

    assert len(chroms) == 2
    assert [c.metadata["native_file"] for c in chroms] == ["DAD1.sp"] * 2
    assert [c.wavelength for c in chroms] == pytest.approx([190.0, 192.0])


# --------------------------------------------------------------------------- #
# Descriptor companions: registry probe and reader raise the same error class
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("suffix", [".cd", ".sd", ".CD", ".SD"])
def test_descriptor_loose_file_rejected_by_registry_probe(tmp_path: Path, suffix: str) -> None:
    target = _nested_target(tmp_path, f"DAD1{suffix}")
    with pytest.raises(UnsupportedFormatError) as exc_info:
        registry.detect_reader(target)
    assert "descriptor" in str(exc_info.value).lower()


@pytest.mark.parametrize("suffix", [".cd", ".sd"])
def test_descriptor_loose_file_rejected_by_reader_constructor(tmp_path: Path, suffix: str) -> None:
    target = _nested_target(tmp_path, f"DAD1{suffix}")
    # Rejection happens before any backend call; a fake backend that would
    # blow up if reached proves the reader never opens the bundle for it.
    def forbidden_backend(_path: str) -> Any:
        raise AssertionError("descriptor companion must not reach the backend")

    with pytest.raises(UnsupportedFormatError) as exc_info:
        aux.AgilentChromatographyReader(target, backend=forbidden_backend)
    assert "descriptor" in str(exc_info.value).lower()


def test_descriptor_names_do_not_leak_as_channels_in_bundle_reader() -> None:
    # A descriptor-named file that the backend (hypothetically) listed with
    # no stated detector is skipped by default, same as any unstated trace;
    # it is never decoded as an auxiliary channel.
    descriptor = FakeDataFile("DAD1.cd", None, [0.0], [0.0], [[1.0]], {})
    channel = FakeDataFile("DAD1B.cg", "UV", [0.0], [210.0], [[1.0]], {})

    reader = aux.AgilentChromatographyReader(
        "/tmp/sample.d", backend=lambda _b: FakeDataDirectory([descriptor, channel])
    )
    try:
        chroms = list(reader.iter_chromatograms())
    finally:
        reader.close()

    assert [c.metadata["native_file"] for c in chroms] == ["DAD1B.cg"]


# --------------------------------------------------------------------------- #
# Real bronze bundle: capability evidence against the independent rainbow oracle
# --------------------------------------------------------------------------- #


@pytest.mark.real
def test_real_bronze_loose_cg_opens_only_target_file_signals() -> None:
    bundle = _locate_bundle("bronze.D")
    if bundle is None:
        pytest.skip("bronze.D sample bundle absent")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    target = bundle / "AcqData" / "DAD1.cg"
    if not target.is_file():
        pytest.skip(f"loose channel absent: {target}")

    assert registry.detect_reader(target) == "auxiliary"
    with open_raw(target) as reader:
        assert reader.metadata.source == target
        chroms = list(reader.iter_chromatograms())
        assert list(reader.iter_spectra()) == []

    # The single on-disk .cg serves five per-signal derived channels; no
    # .sp cube or descriptor companion leaks into this target.
    assert len(chroms) == 5
    assert all(c.metadata["native_file"].lower().endswith(".cg") for c in chroms)
    assert all(c.kind == "UV" for c in chroms)
    assert all(np.all(np.isfinite(c.times)) for c in chroms)
    assert all(np.all(np.isfinite(c.intensities)) for c in chroms)


@pytest.mark.real
def test_real_bronze_loose_sp_cube_target_decodes() -> None:
    bundle = _locate_bundle("bronze.D")
    if bundle is None:
        pytest.skip("bronze.D sample bundle absent")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    target = bundle / "AcqData" / "DAD1.sp"
    if not target.is_file():
        pytest.skip(f"loose channel absent: {target}")

    with open_raw(target) as reader:
        chroms = list(reader.iter_chromatograms())

    # The DAD spectral cube carries one trace per wavelength column.
    assert len(chroms) == 181
    assert all(c.metadata["native_file"].lower().endswith(".sp") for c in chroms)


@pytest.mark.real
@pytest.mark.parametrize("name", ["DAD1.cd", "DAD1.sd"])
def test_real_bronze_descriptor_companions_are_rejected(name: str) -> None:
    bundle = _locate_bundle("bronze.D")
    if bundle is None:
        pytest.skip("bronze.D sample bundle absent")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    target = bundle / "AcqData" / name
    if not target.is_file():
        pytest.skip(f"descriptor absent: {target}")

    with pytest.raises(UnsupportedFormatError):
        open_raw(target)


@pytest.mark.real
def test_real_bronze_bundle_routing_still_separates_data_from_descriptors() -> None:
    bundle = _locate_bundle("bronze.D")
    if bundle is None:
        pytest.skip("bronze.D sample bundle absent")
    if not _rainbow_available():
        pytest.skip("rainbow-api backend not installed")

    assert registry.detect_reader(bundle) == "auxiliary"
    with open_raw(bundle) as reader:
        chroms = list(reader.iter_chromatograms())

    cg = [c for c in chroms if c.metadata["native_file"].lower().endswith(".cg")]
    sp = [c for c in chroms if c.metadata["native_file"].lower().endswith(".sp")]
    # Descriptor companions never appear as decoded channels.
    assert not any(
        c.metadata["native_file"].lower().endswith((".cd", ".sd")) for c in chroms
    )
    assert len(cg) == 5
    assert len(sp) == 181
    assert len(chroms) == len(cg) + len(sp)
