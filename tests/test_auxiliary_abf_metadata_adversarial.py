"""Adversarial red-team regressions for ABF auxiliary-channel provenance.

Scope (independent review, kept separate from the ABF implementer and from
``tests/test_auxiliary_abf_metadata_redteam.py``):

* **Branch parity**: the same provenance field set is projected on both the
  strict (no-resample) branch and the resample branch; the two code paths in
  ``write_abf`` must not drift on which reader-side metadata reaches the
  sidecar ``channels[]`` block.
* **Explicit null**: a provenance scalar the reader did not supply must appear
  as a present sidecar key with JSON ``null``. Key omission must not be used to
  encode "value unknown", so a consumer can distinguish *absent field* from
  *explicitly unknown value*.
* **JSON safety**: the sidecar must round-trip as strict JSON
  (``allow_nan=False``). Nested mappings/sequences are projected recursively;
  JSON-unsafe leaves are dropped individually and listed in
  ``dropped_metadata_keys`` instead of being swallowed wholesale. Non-finite
  floats (``NaN`` / ``Infinity``) are not valid RFC 8259 numbers: by the same
  rule they must be dropped (listed) or sanitized, never leaked verbatim.
* **Projection / dropped consistency**: every key of the input
  ``native_metadata`` must either survive in the projected ``native_metadata``
  block or be accounted for by a dropped-key path; the projected and dropped
  sets are disjoint, and no field disappears silently.
* **Source binding**: the channel-level ``metadata["source"]`` wins over the
  acquisition-level ``run_source`` fallback; a channel without its own source
  inherits ``run_source``; with neither bound, ``source`` is explicit ``null``
  and must not be invented from the channel ``id``, ``kind`` or unit.

Boundary notes:

* This file owns only adversarial regressions. It does **not** modify
  ``src/``; a provenance or serialization gap surfaces as an ordinary failing
  assertion (no ``xfail``, no skip). Status and fix requirements are recorded
  in ``docs/AUXILIARY_ABF_METADATA_ADVERSARIAL.md``.
* Synthetic channels mimic what the auxiliary rainbow reader produces; the
  metadata shape matches ``readers/auxiliary.py``. No vendor payload is decoded
  in this module.
* Provenance assertions do not depend on the optional ``pyabf`` reader.
"""
from __future__ import annotations

import json
import math
import sys
from importlib import import_module
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.models import Chromatogram, RunMetadata  # noqa: E402
from agilent_raw import registry  # noqa: E402

convert_mod = import_module("agilent_raw.convert")  # noqa: E402
from agilent_raw.writers.abf import write_abf  # noqa: E402

# Reader-side provenance scalars projected into the sidecar channel block.
# Mirrors the writer whitelist plus the wavelength family; kept as an
# independent list so a writer-side rename or omission is caught here.
PROVENANCE_KEYS = (
    "detector",
    "signal",
    "native_file",
    "method",
    "source",
    "channel_label",
    "wavelength",
    "wavelengths",
)

MODES = ("strict", "resample")


# --------------------------------------------------------------------------- #
# fixtures / helpers
# --------------------------------------------------------------------------- #


def _uniform_times(n: int, step: float) -> np.ndarray:
    return np.arange(n, dtype=np.float64) * step


def _irregular_times(n: int, step: float, seed: int) -> np.ndarray:
    """Monotonic but non-uniform source grid (random small dt jitter)."""
    rng = np.random.default_rng(seed)
    deltas = np.full(n - 1, step) + rng.uniform(-step * 0.15, step * 0.15, n - 1)
    deltas = np.clip(deltas, step * 0.5, step * 1.5)
    return np.concatenate([[0.0], np.cumsum(deltas)])


def _times_for(mode: str, index: int) -> np.ndarray:
    if mode == "resample":
        return _irregular_times(41 + index * 22, 0.10, seed=10 + index)
    return _uniform_times(30, 0.10)


def _channel(
    times: np.ndarray,
    metadata: dict[str, Any],
    *,
    cid: str = "ADV.ch",
    kind: str = "other",
    wavelength: float | None = None,
    seed: int = 0,
) -> Chromatogram:
    rng = np.random.default_rng(seed)
    intensities = (
        60.0 * np.sin(2 * np.pi * 2.0 * times)
        + 40.0
        + rng.normal(0.0, 0.8, times.size)
    )
    return Chromatogram(
        id=cid,
        times=times,
        intensities=intensities,
        kind=kind,
        wavelength=wavelength,
        metadata=dict(metadata),
    )


def _write(
    tmp_path: Path,
    name: str,
    channels: list[Chromatogram],
    *,
    mode: str = "strict",
    **kwargs: Any,
) -> dict[str, Any]:
    if mode == "resample":
        kwargs.setdefault("resample", True)
        kwargs.setdefault("num_points", 30)
    out = tmp_path / name
    write_abf(channels, out, **kwargs)
    sidecar = Path(str(out) + ".json")
    report = json.loads(sidecar.read_text(encoding="utf-8"))
    # The on-disk sidecar must always be re-readable by a plain JSON parser.
    assert sidecar.read_text(encoding="utf-8").strip()
    return report


def _full_metadata(source: str) -> dict[str, Any]:
    return {
        "native_file": "DAD1A.ch",
        "detector": "UV",
        "signal": "DAD1 A, 254 nm",
        "method": "PURITY_HPLC.M",
        "unit": "mAU",
        "source": source,
        "wavelengths": [254.0],
        "channel_label": "254",
        "native_metadata": {
            "signal": "DAD1 A, 254 nm",
            "method": "PURITY_HPLC.M",
        },
    }


# --------------------------------------------------------------------------- #
# branch parity: strict and resample project the same provenance contract
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", MODES)
def test_both_branches_project_identical_provenance_fields(
    tmp_path: Path, mode: str
) -> None:
    """Strict and resample must carry the same provenance keys per channel."""
    channels = [
        _channel(
            _times_for(mode, 0),
            _full_metadata("brown.D"),
            cid="DAD1A.ch",
            kind="UV",
            wavelength=254.0,
            seed=1,
        ),
        _channel(
            _times_for(mode, 1),
            {
                "native_file": "ADC1A.CH",
                "detector": "ELSD",
                "signal": "ADC1 CHANNEL A",
                "method": "PURITY_HPLC.M",
                "unit": "mAU",
                "source": "orange.D",
                "wavelengths": [""],
                "channel_label": "ADC1 CH A",
                "native_metadata": {"signal": "ADC1 CHANNEL A"},
            },
            cid="ADC1A.CH",
            kind="other",
            wavelength=None,
            seed=2,
        ),
    ]
    report = _write(tmp_path, f"parity_{mode}.abf", channels, mode=mode)

    assert len(report["channels"]) == 2
    for ch, chrom in zip(report["channels"], channels):
        missing = [key for key in PROVENANCE_KEYS if key not in ch]
        assert not missing, f"{mode}: channel report omits keys {missing}"
        meta = chrom.metadata
        assert ch["detector"] == meta["detector"]
        assert ch["signal"] == meta["signal"]
        assert ch["native_file"] == meta["native_file"]
        assert ch["method"] == meta["method"]
        assert ch["source"] == meta["source"]
        assert ch["channel_label"] == meta["channel_label"]
        assert ch["wavelengths"] == meta["wavelengths"]
    uv, elsd = report["channels"]
    assert uv["wavelength"] == pytest.approx(254.0)
    assert elsd["wavelength"] is None


# --------------------------------------------------------------------------- #
# explicit null: missing scalars stay present as JSON null
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", MODES)
def test_missing_provenance_scalars_are_explicit_null(
    tmp_path: Path, mode: str
) -> None:
    """A reader that supplied no provenance must still emit null-valued keys.

    Omitting the key entirely would let a consumer confuse "field not carried"
    with "value unknown"; the contract is explicit ``null`` for every scalar
    in the whitelist, on both writer branches.
    """
    channel = _channel(_times_for(mode, 0), {}, cid="BARE.ch", kind="other")
    report = _write(tmp_path, f"null_{mode}.abf", [channel], mode=mode)
    ch = report["channels"][0]

    for key in PROVENANCE_KEYS:
        assert key in ch, f"{mode}: missing provenance key {key} was omitted"
        assert ch[key] is None, f"{mode}: {key} must serialize as null"


# --------------------------------------------------------------------------- #
# JSON safety: strict round-trip, nested projection, dropped manifest
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", MODES)
def test_sidecar_roundtrips_strict_json_with_finite_nested_metadata(
    tmp_path: Path, mode: str
) -> None:
    """Finite nested vendor metadata survives recursively and stays strict JSON."""
    native: dict[str, Any] = {
        "signal": "DAD1 A, 254 nm",
        "nested": {"method": "PURITY.M", "axes": [1.0, 2.5, 4.0]},
        "tuple_leaf": ("a", "b"),
        "count": 7,
        "flag": True,
        "wavelength_numeric": np.float64(254.0),
        "peaks": np.array([1.0, 2.0, 3.0]),
        "ref": Path("/data/brown.D"),
    }
    channel = _channel(
        _times_for(mode, 0),
        {"native_metadata": native, "source": "brown.D"},
        cid="NEST.ch",
        kind="UV",
        wavelength=254.0,
    )
    report = _write(tmp_path, f"nested_{mode}.abf", [channel], mode=mode)
    ch = report["channels"][0]

    # RFC 8259 strict: no NaN/Infinity escape hatch.
    json.dumps(report, allow_nan=False)

    projected = ch["native_metadata"]
    assert projected["signal"] == "DAD1 A, 254 nm"
    assert projected["nested"] == {"method": "PURITY.M", "axes": [1.0, 2.5, 4.0]}
    assert projected["tuple_leaf"] == ["a", "b"]
    assert projected["count"] == 7
    assert projected["flag"] is True
    assert projected["wavelength_numeric"] == pytest.approx(254.0)
    assert projected["peaks"] == [1.0, 2.0, 3.0]
    assert projected["ref"] == "/data/brown.D"
    # Numpy scalars/arrays must be reduced to plain Python JSON types.
    assert isinstance(projected["wavelength_numeric"], float)
    assert isinstance(projected["peaks"], list)


@pytest.mark.parametrize("mode", MODES)
def test_unsupported_native_objects_are_dropped_with_paths(
    tmp_path: Path, mode: str
) -> None:
    """JSON-unsafe leaves are dropped individually and listed by path.

    A ``set`` and a ``bytes`` blob cannot be serialized; the writer must list
    their paths in ``dropped_metadata_keys`` rather than stringifying the whole
    nested block or swallowing it silently.
    """
    native: dict[str, Any] = {
        "signal": "DAD1 A, 254 nm",
        "opts": {"set_leaf": {1, 2, 3}},
        "blob": b"\x01\x02\x03",
    }
    channel = _channel(
        _times_for(mode, 0),
        {"native_metadata": native},
        cid="DROP.ch",
    )
    report = _write(tmp_path, f"drop_{mode}.abf", [channel], mode=mode)
    ch = report["channels"][0]

    json.dumps(report, allow_nan=False)
    dropped = ch.get("dropped_metadata_keys") or []
    projected = ch.get("native_metadata") or {}

    assert any("set_leaf" in entry for entry in dropped), dropped
    assert any("blob" in entry for entry in dropped), dropped
    # The unsafe leaves must not survive in the projected block.
    assert "blob" not in projected
    assert "set_leaf" not in projected.get("opts", {})
    # Safe siblings stay.
    assert projected["signal"] == "DAD1 A, 254 nm"


@pytest.mark.parametrize("mode", MODES)
def test_projected_and_dropped_keys_partition_input_native_metadata(
    tmp_path: Path, mode: str
) -> None:
    """Every input native_metadata key is either projected or listed dropped.

    No top-level vendor field may disappear without an accounting entry, and the
    projected and dropped sets must not overlap.
    """
    native: dict[str, Any] = {
        "signal": "DAD1 A, 254 nm",
        "method": "PURITY.M",
        "blob": b"raw-bytes",
        "opts": {"set_leaf": {"x"}},
    }
    channel = _channel(
        _times_for(mode, 0),
        {"native_metadata": native},
        cid="PART.ch",
    )
    report = _write(tmp_path, f"part_{mode}.abf", [channel], mode=mode)
    ch = report["channels"][0]

    projected = ch.get("native_metadata") or {}
    dropped = ch.get("dropped_metadata_keys") or []
    accounted_projected = set(projected.keys())
    accounted_dropped = {entry.split(".")[0].split("[")[0] for entry in dropped}

    for key in native:
        assert (
            key in accounted_projected or key in accounted_dropped
        ), f"native_metadata key {key!r} vanished without projection or drop entry"
    assert accounted_projected.isdisjoint(accounted_dropped)


def test_non_dict_native_metadata_is_recorded_as_dropped(tmp_path: Path) -> None:
    """A non-dict ``native_metadata`` is recorded, not coerced silently."""
    channel = _channel(
        _uniform_times(30, 0.10),
        {"native_metadata": "not-a-dict"},
        cid="NONDICT.ch",
    )
    report = _write(tmp_path, "nondict.abf", [channel])
    ch = report["channels"][0]

    json.dumps(report, allow_nan=False)
    assert "native_metadata" not in ch
    assert ch.get("dropped_metadata_keys") == ["native_metadata"]


def test_absent_native_metadata_emits_neither_block(tmp_path: Path) -> None:
    """No native metadata supplied: neither a projected block nor a manifest."""
    channel = _channel(_uniform_times(30, 0.10), {}, cid="PLAIN.ch")
    report = _write(tmp_path, "plain.abf", [channel])
    ch = report["channels"][0]

    assert "native_metadata" not in ch
    assert "dropped_metadata_keys" not in ch


# --------------------------------------------------------------------------- #
# GAP (adversarial): non-finite numbers must not leak into the sidecar JSON
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", MODES)
def test_non_finite_native_metadata_values_are_sanitized_or_dropped(
    tmp_path: Path, mode: str
) -> None:
    """NaN/Inf vendor metadata must be dropped (listed) or nulled, not leaked.

    ``NaN`` and ``Infinity`` are not valid RFC 8259 numbers. The writer already
    drops JSON-unsafe object leaves with a manifest; non-finite floats fall
    under the same rule. The sidecar must re-serialize under ``allow_nan=False``
    and must not carry bare ``NaN`` / ``Infinity`` tokens.
    """
    native: dict[str, Any] = {
        "signal": "DAD1 A, 254 nm",
        "bad_nan": float("nan"),
        "bad_inf": float("inf"),
    }
    channel = _channel(
        _times_for(mode, 0),
        {"native_metadata": native},
        cid="NONFIN.ch",
    )
    report = _write(tmp_path, f"nonfin_{mode}.abf", [channel], mode=mode)
    ch = report["channels"][0]

    projected = ch.get("native_metadata") or {}
    dropped = ch.get("dropped_metadata_keys") or []
    for bad in ("bad_nan", "bad_inf"):
        assert bad in projected or any(bad in entry for entry in dropped), (
            f"non-finite field {bad!r} was neither projected sanitized nor "
            f"listed in dropped_metadata_keys: dropped={dropped}"
        )

    # Strict JSON round-trip: raises if a NaN/Inf survives anywhere.
    json.dumps(report, allow_nan=False)

    raw = Path(str(tmp_path / f"nonfin_{mode}.abf") + ".json").read_text(
        encoding="utf-8"
    )
    assert "NaN" not in raw
    assert "Infinity" not in raw


@pytest.mark.parametrize("mode", MODES)
def test_non_finite_wavelengths_are_sanitized_or_dropped(
    tmp_path: Path, mode: str
) -> None:
    """A non-finite entry in the ``wavelengths`` axis list must not leak either."""
    metadata = {"wavelengths": [254.0, float("nan")]}
    channel = _channel(
        _times_for(mode, 0),
        metadata,
        cid="WAVNAN.ch",
        kind="UV",
        wavelength=254.0,
    )
    report = _write(tmp_path, f"wavnan_{mode}.abf", [channel], mode=mode)
    ch = report["channels"][0]

    # Either the offending list entry is dropped (wavelengths_dropped) or the
    # list was sanitized; in no case may a non-finite number reach the sidecar.
    json.dumps(report, allow_nan=False)
    wavelengths = ch.get("wavelengths") or []
    for value in wavelengths:
        assert value is None or math.isfinite(value), f"non-finite wavelength: {value!r}"


# --------------------------------------------------------------------------- #
# source binding: channel source > run_source fallback > explicit null
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", MODES)
def test_channel_source_overrides_run_source(tmp_path: Path, mode: str) -> None:
    """Per-channel ``metadata["source"]`` wins over the acquisition-level fallback."""
    channel = _channel(
        _times_for(mode, 0),
        {"source": "channel.D"},
        cid="SRC.ch",
    )
    report = _write(
        tmp_path, f"src_override_{mode}.abf", [channel],
        mode=mode, run_source="run-level.D",
    )
    assert report["channels"][0]["source"] == "channel.D"


@pytest.mark.parametrize("fallback", ["run-level.D", Path("/data/run-level.D")])
def test_run_source_fills_missing_channel_source(
    tmp_path: Path, fallback: str | Path
) -> None:
    """A channel without its own source inherits the stringified run source."""
    channel = _channel(_uniform_times(30, 0.10), {}, cid="FALL.ch")
    report = _write(tmp_path, "fallback.abf", [channel], run_source=fallback)
    expected = str(fallback)
    assert report["channels"][0]["source"] == expected


def test_neither_source_is_explicit_null_not_derived_from_id_or_kind(
    tmp_path: Path,
) -> None:
    """No channel source and no fallback: explicit null, no invented identifier.

    The source must not be back-filled from the ABF channel ``id``, the detector
    ``kind``, or the unit, because those describe the trace, not the acquisition
    bundle.
    """
    channel = _channel(
        _uniform_times(30, 0.10),
        {},
        cid="DAD1A.ch",
        kind="UV",
        wavelength=254.0,
    )
    report = _write(tmp_path, "nosrc.abf", [channel])
    ch = report["channels"][0]

    assert "source" in ch
    assert ch["source"] is None
    assert ch["source"] != "DAD1A.ch"
    assert ch["source"] != "UV"


def test_writer_does_not_mutate_reader_side_metadata(tmp_path: Path) -> None:
    """Projection must not rewrite the reader-owned metadata mapping in place."""
    native: dict[str, Any] = {
        "signal": "DAD1 A, 254 nm",
        "set_leaf": {1, 2},
        "blob": b"\x01",
    }
    metadata = {"native_metadata": native, "source": "brown.D"}
    channel = _channel(_uniform_times(30, 0.10), metadata, cid="IMMUT.ch")

    _write(tmp_path, "immut.abf", [channel])

    after = channel.metadata
    assert after["native_metadata"] is native
    assert after["native_metadata"]["set_leaf"] == {1, 2}
    assert after["native_metadata"]["blob"] == b"\x01"
    assert after["source"] == "brown.D"


# --------------------------------------------------------------------------- #
# convert pipeline: acquisition-level source wiring into write_abf
# --------------------------------------------------------------------------- #


class _PipelineReader(RawReader):
    """Reader double for the convert pipeline, holding a ``RunMetadata``."""

    def __init__(
        self,
        source: Path,
        chroms: list[Chromatogram],
        metadata: RunMetadata,
    ) -> None:
        self._source = Path(source)
        self._chroms = list(chroms)
        self._metadata = metadata
        self.closed = False
        self.options: dict[str, Any] = {}

    @property
    def metadata(self) -> RunMetadata:
        return self._metadata

    def iter_spectra(self) -> Iterator[Any]:
        return iter(())

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        yield from self._chroms

    def close(self) -> None:
        self.closed = True


class _RecordingWriter:
    """Writer double recording the args the convert pipeline hands downstream."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self, chromatograms: Any, output: Any, **kwargs: Any
    ) -> int:
        # The pipeline promotes whatever the writer leaves at the staged path;
        # a recording double must still materialize a placeholder so the
        # post-writer "no staged file" guard does not fire.
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"")
        self.calls.append(
            {
                "chromatograms": list(chromatograms),
                "output": output,
                "kwargs": dict(kwargs),
            }
        )
        return len(self.calls[-1]["chromatograms"])


def _install_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    reader: _PipelineReader,
    writer: Any,
) -> None:
    def factory(path: Any, **kw: Any) -> _PipelineReader:
        reader.options = kw
        return reader

    monkeypatch.setattr(registry, "open_raw", factory)
    monkeypatch.setattr(convert_mod, "_load_writer", lambda module, func: writer)


def _run_metadata(source: Path) -> RunMetadata:
    return RunMetadata(
        source=source,
        format_name="fake",
        instrument=None,
        acquisition_time=None,
        scan_count=None,
        extra={"vendor": "agilent", "bundle": "brown.D"},
    )


def _sidecar_report(destination: Path) -> dict[str, Any]:
    return json.loads(Path(str(destination) + ".json").read_text(encoding="utf-8"))


def test_convert_forwards_reader_metadata_source_as_run_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """convert must hand ``reader.metadata.source`` to write_abf as ``run_source``.

    The acquisition-level bundle path travels from the reader record into the
    ABF writer options; a recording writer double observes the keyword rather
    than relying on the on-disk sidecar.
    """
    bundle = Path("/data/bundle.D")
    metadata = _run_metadata(bundle)
    chrom = _channel(_uniform_times(30, 0.10), {}, cid="PIPE.ch")
    reader = _PipelineReader(bundle, [chrom], metadata)
    writer = _RecordingWriter()
    _install_pipeline(monkeypatch, reader, writer)

    destination = tmp_path / "pipe.abf"
    convert_mod.convert("bundle.D", destination, output_format="abf")

    assert reader.closed
    assert len(writer.calls) == 1
    kwargs = writer.calls[0]["kwargs"]
    assert "run_source" in kwargs
    assert kwargs["run_source"] == str(bundle)
    assert isinstance(kwargs["run_source"], str)


@pytest.mark.parametrize("mode", MODES)
def test_convert_keeps_channel_source_priority_over_run_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """convert must not overwrite a channel-level source with the run source.

    The per-channel ``metadata["source"]`` stays authoritative end-to-end; the
    reader-level bundle only fills channels that carry no own source. Checked on
    both the strict and resample branches through the real writer.
    """
    bundle = Path("/data/bundle.D")
    metadata = _run_metadata(bundle)
    if mode == "resample":
        ch_a = _channel(
            _irregular_times(30, 0.10, seed=3),
            {"source": "channelA.D"},
            cid="A.ch",
            seed=1,
        )
        ch_b = _channel(
            _irregular_times(25, 0.12, seed=4), {}, cid="B.ch", seed=2
        )
        writer_options: dict[str, Any] = {"resample": True, "num_points": 30}
    else:
        grid = _uniform_times(30, 0.10)
        ch_a = _channel(grid, {"source": "channelA.D"}, cid="A.ch", seed=1)
        ch_b = _channel(grid, {}, cid="B.ch", seed=2)
        writer_options = {}

    reader = _PipelineReader(bundle, [ch_a, ch_b], metadata)
    _install_pipeline(monkeypatch, reader, write_abf)
    destination = tmp_path / f"conv_{mode}.abf"

    convert_mod.convert(
        "bundle.D",
        destination,
        output_format="abf",
        writer_options=writer_options,
    )

    report = _sidecar_report(destination)
    sources = [ch["source"] for ch in report["channels"]]
    assert sources == ["channelA.D", str(bundle)], (
        f"channel source priority not preserved through convert: {sources}"
    )


def test_convert_stringifies_path_metadata_source_for_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``Path`` reader source reaches the sidecar as a plain string."""
    bundle = Path("/data/bundle.D")
    metadata = _run_metadata(bundle)
    chrom = _channel(_uniform_times(30, 0.10), {}, cid="PATH.ch")
    reader = _PipelineReader(bundle, [chrom], metadata)
    _install_pipeline(monkeypatch, reader, write_abf)

    destination = tmp_path / "path.abf"
    convert_mod.convert("bundle.D", destination, output_format="abf")

    report = _sidecar_report(destination)
    channel_source = report["channels"][0]["source"]
    assert channel_source == str(bundle)
    assert isinstance(channel_source, str)


def test_convert_does_not_mutate_reader_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader-owned metadata record survives the pipeline untouched.

    convert only reads ``metadata.source``; it must not rewrite the record,
    add keys to ``extra``, or hand the live ``Path`` object to the writer.
    """
    bundle = Path("/data/bundle.D")
    metadata = _run_metadata(bundle)
    extra_before = dict(metadata.extra)
    source_before = metadata.source

    chrom = _channel(_uniform_times(30, 0.10), {}, cid="IMMUT-PIPE.ch")
    reader = _PipelineReader(bundle, [chrom], metadata)
    writer = _RecordingWriter()
    _install_pipeline(monkeypatch, reader, writer)

    convert_mod.convert("bundle.D", tmp_path / "immut.abf", output_format="abf")

    assert reader.metadata.source is source_before
    assert reader.metadata.extra == extra_before
    run_source = writer.calls[0]["kwargs"]["run_source"]
    assert run_source == str(bundle)
    assert run_source is not bundle  # plain string copy, not the live Path


def test_convert_degrades_to_null_when_metadata_has_no_source_attr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reader record without a ``source`` attribute yields ``run_source=None``.

    convert uses ``getattr(metadata, "source", None)``; a missing attribute must
    not raise and must not invent a bundle identifier.
    """

    class _MetadataWithoutSource:
        instrument = None
        acquisition_time = None
        extra: dict[str, Any] = {}

    chrom = _channel(_uniform_times(30, 0.10), {}, cid="NOSRC-ATTR.ch")
    reader = _PipelineReader(Path("unused.D"), [chrom], _MetadataWithoutSource())  # type: ignore[arg-type]
    writer = _RecordingWriter()
    _install_pipeline(monkeypatch, reader, writer)

    convert_mod.convert("bundle.D", tmp_path / "nosrc.abf", output_format="abf")

    assert writer.calls[0]["kwargs"]["run_source"] is None


def test_top_level_report_records_source_only_per_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observation lock: the report root carries no acquisition-level source.

    Current contract: the bundle identity survives only on each channel block
    (own source, else run-source fallback). The top-level report has no ``source``
    field; this test records that boundary so a later owner addition is a
    deliberate change, not a silent drift.
    """
    bundle = Path("/data/bundle.D")
    metadata = _run_metadata(bundle)
    chrom = _channel(
        _uniform_times(30, 0.10), {"source": "channelA.D"}, cid="TOP.ch"
    )
    reader = _PipelineReader(bundle, [chrom], metadata)
    _install_pipeline(monkeypatch, reader, write_abf)

    destination = tmp_path / "top.abf"
    convert_mod.convert("bundle.D", destination, output_format="abf")

    report = _sidecar_report(destination)
    assert "source" not in report
    assert report["channels"][0]["source"] == "channelA.D"

