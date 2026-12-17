"""End-to-end golden tests against real Agilent vendor acquisitions.

Scope and rules
---------------
- These exercises validate the project reader (``agilent_raw``) against public
  real-sample bundles listed in ``golden_manifest.json``. Reference numbers
  (scan count, RT range, first peak, TIC) were captured from the independent
  rainbow reader on 2026-12-17 and pinned in the manifest.
- Large/external samples are **never** committed to this repository. Only the
  small regression copies under ``tests/fixtures/`` are checked in (owned by
  the integrator, see ``tests/fixtures/README.md``); other bundles are
  located through an environment variable / per-sample override, or fetched
  into an out-of-repository cache when a source URL is configured.
- When a sample is absent, an optional dependency is missing, or the project
  reader is not installed, the relevant test skips with an explicit reason.
- No spectrum or chromatogram is synthesized here to stand in for a missing
  real acquisition. Synthetic parser unit tests live elsewhere and are not
  part of this file.
- Only data files are parsed; no vendor binary is executed or downloaded for
  execution.

Environment variables
---------------------
``AGILENT_RAW_SAMPLE_ROOT``
    Directory holding the sample bundles (default: manifest's
    ``sample_root_default``).
``AGILENT_RAW_SAMPLE_<SAMPLE_ID>``
    Absolute path override for one bundle (id lowercased, ``-`` -> ``_``).
``AGILENT_RAW_SAMPLE_CACHE``
    Out-of-repository cache directory for downloaded bundles.
``AGILENT_RAW_SAMPLE_DOWNLOAD``
    Set to ``1`` to allow downloading a missing bundle from its manifest URL.
    Off by default; absent samples skip otherwise.
``AGILENT_RAW_SAMPLE_INCLUDE_ALL``
    Set to ``1`` to run bundles flagged ``default: false`` (large or
    non-primary coverage).
``AGILENT_RAW_RUN_REAL``
    Set to ``0``/``false``/``no`` to skip every real-sample test explicitly.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
import warnings
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
MANIFEST_PATH = TESTS_DIR / "golden_manifest.json"
#: Small checked-in copies for parser regression; large/external bundles stay
#: out of git and resolve through AGILENT_RAW_SAMPLE_ROOT or a per-sample env var.
COMMITTED_FIXTURE_DIR = TESTS_DIR / "fixtures"

# Make the src-layout package importable without an editable install.
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

# ---------------------------------------------------------------------------
# Manifest loading
# ---------------------------------------------------------------------------


def _load_manifest() -> dict[str, Any]:
    if not MANIFEST_PATH.exists():
        pytest.skip(f"golden manifest not found: {MANIFEST_PATH}")
    with open(MANIFEST_PATH, encoding="utf-8") as fh:
        manifest = json.load(fh)
    _validate_manifest_shape(manifest)
    return manifest


def _validate_manifest_shape(manifest: dict[str, Any]) -> None:
    assert manifest.get("schema_version") == "1.0", "unsupported manifest schema"
    samples = manifest.get("samples")
    assert isinstance(samples, list) and samples, "manifest lists no samples"
    allowed_families = {"chemstation", "masshunter_acqdata"}
    allowed_status = {"parsed", "blocked_dependency", "error", "no_ms"}
    for entry in samples:
        assert entry.get("id"), "sample id missing"
        assert entry.get("family") in allowed_families, entry["id"]
        assert entry.get("directory"), entry["id"]
        for backend in ("rainbow", "openaraw"):
            status = entry["backend_status"][backend]["status"]
            assert status in allowed_status or status in {
                "fails",
                "unsupported_format",
            }, (entry["id"], backend, status)
        for rec in entry.get("ms_recordings", []):
            ref = rec["reference"]
            assert ref["n_scans"] > 0, entry["id"]
            assert ref["rt_min_first"] is not None
            assert ref["rt_min_last"] is not None


MANIFEST = _load_manifest()


def _entry_parametrized() -> list[dict[str, Any]]:
    """Flatten manifest to one case per MS recording."""
    cases: list[dict[str, Any]] = []
    for entry in MANIFEST["samples"]:
        for rec in entry.get("ms_recordings", []):
            cases.append({"entry": entry, "recording": rec})
    return cases


CASES = _entry_parametrized()

#: Manifest bundles the public pinned downloader
#: (``scripts/download_public_samples.py``) does **not** fetch. They stay part
#: of the full suite -- never xfail/skip -- but carry the ``external`` marker so
#: the real-fixture job's ``-m "not external and not slow"`` filter deselects
#: them instead of recording backend-missing skips on a fixture-only runner.
EXTERNAL_CORPUS_IDS = frozenset({
    "yellow-chemstation-gc-ms",
    "cyan-masshunter-profile",
    "magenta-masshunter-profile",
    "silver-masshunter-icpms",
})


def _param_cases(cases: list[dict[str, Any]]) -> list[Any]:
    """Build ``pytest.param`` entries, tagging unsupplied bundles ``external``."""
    params: list[Any] = []
    for case in cases:
        param_id = f"{case['entry']['id']}:{case['recording']['name']}"
        marks = (
            [pytest.mark.external]
            if case["entry"]["id"] in EXTERNAL_CORPUS_IDS
            else []
        )
        params.append(pytest.param(case, id=param_id, marks=marks))
    return params


# ---------------------------------------------------------------------------
# Sample location, verification and optional download
# ---------------------------------------------------------------------------


def _opt_out() -> str | None:
    value = os.environ.get("AGILENT_RAW_RUN_REAL", "").strip().lower()
    if value in {"0", "false", "no", "off"}:
        return "AGILENT_RAW_RUN_REAL disables real-sample tests"
    return None


def _manifest_default_root() -> Path:
    """Resolve the manifest default sample root against the repository root.

    The manifest records a repo-relative ``sample_root_default`` (see
    ``sample_root_default_resolution``); it must not resolve against the
    caller's working directory.
    """
    default = Path(MANIFEST["sample_root_default"])
    return default if default.is_absolute() else REPO_ROOT / default


def _sample_path(entry: dict[str, Any]) -> Path:
    override_env = "AGILENT_RAW_SAMPLE_" + entry["id"].upper().replace("-", "_")
    override = os.environ.get(override_env)
    if override:
        return Path(override).expanduser()
    committed = COMMITTED_FIXTURE_DIR / entry["directory"]
    if committed.exists():
        return committed
    env_root = os.environ.get("AGILENT_RAW_SAMPLE_ROOT")
    root = Path(env_root) if env_root else _manifest_default_root()
    return root / entry["directory"]


def _cache_dir() -> Path:
    return Path(
        os.environ.get(
            "AGILENT_RAW_SAMPLE_CACHE",
            str(Path.home() / ".cache" / "agilent-raw-samples"),
        )
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_bundle(entry: dict[str, Any], path: Path) -> None:
    """Check bundled files against pinned size/sha256.

    A missing listed file means the bundle was copied incompletely -> skip.
    A hash mismatch is a hard failure: the sample under test is not the
    acquisition the reference numbers were captured from.
    """
    files = entry.get("files", {})
    missing: list[str] = []
    for rel, meta in files.items():
        candidate = path / rel
        if not candidate.exists():
            missing.append(rel)
            continue
        if "sha256" in meta:
            actual = _sha256(candidate)
            assert actual == meta["sha256"], (
                f"sha256 mismatch for {entry['id']}/{rel}: "
                f"sample may have been altered or truncated"
            )
        if "size" in meta:
            assert candidate.stat().st_size == meta["size"], (
                f"size mismatch for {entry['id']}/{rel}"
            )
    if missing:
        pytest.skip(f"bundle {entry['id']} incomplete; missing: {missing[:3]}")


def _ensure_downloaded(entry: dict[str, Any], path: Path) -> None:
    """Optional out-of-repository download. Dormant until a source URL is set."""
    if path.exists():
        return
    source = entry.get("source") or {}
    url = source.get("url")
    if not url:
        pytest.skip(
            f"sample {entry['id']} not present and no manifest source URL configured"
        )
    if os.environ.get("AGILENT_RAW_SAMPLE_DOWNLOAD") != "1":
        pytest.skip(
            f"sample {entry['id']} not present; set AGILENT_RAW_SAMPLE_DOWNLOAD=1 "
            f"to fetch into {_cache_dir()}"
        )
    cache = _cache_dir() / entry["id"]
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / Path(url).name
    urllib.request.urlretrieve(url, archive)
    if source.get("sha256"):
        assert _sha256(archive) == source["sha256"], "downloaded archive checksum failed"
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(cache)
    pytest.skip(f"downloaded {entry['id']} to {cache}; wire extraction path into test")


def _locate(entry: dict[str, Any]) -> Path:
    path = _sample_path(entry)
    if not path.exists():
        _ensure_downloaded(entry, path)
        pytest.skip(f"sample not present: {path}")
    _verify_bundle(entry, path)
    return path


def _include_default(entry: dict[str, Any]) -> None:
    if entry.get("default"):
        return
    if os.environ.get("AGILENT_RAW_SAMPLE_INCLUDE_ALL") == "1":
        return
    pytest.skip(f"{entry['id']} is non-default (large/secondary); enable with "
                f"AGILENT_RAW_SAMPLE_INCLUDE_ALL=1")


# ---------------------------------------------------------------------------
# Project reader / oracle imports
# ---------------------------------------------------------------------------


def _import_project() -> Any:
    try:
        import agilent_raw  # type: ignore
        return agilent_raw
    except ImportError as exc:
        pytest.skip(f"project reader agilent_raw not importable: {exc}")


def _exceptions(agilent_raw: Any) -> Any:
    try:
        return agilent_raw.exceptions
    except AttributeError:
        return None


def _converter(agilent_raw: Any) -> Any:
    """Resolve the converter whether exported as a function or the module.

    The integrator may expose ``agilent_raw.convert`` either as the callable
    itself or as the :mod:`agilent_raw.convert` submodule; the callable lives
    at ``module.convert`` in that case.
    """
    conv = getattr(agilent_raw, "convert", None)
    if callable(conv):
        return conv
    if conv is not None and callable(getattr(conv, "convert", None)):
        return conv.convert
    pytest.skip("agilent_raw.convert not provided by this build")


def _read_spectra(reader: Any) -> list[Any]:
    spectra: list[Any] = []
    for spectrum in reader.iter_spectra():
        spectra.append(spectrum)
    return spectra


def _peak_arrays(spectrum: Any) -> tuple[np.ndarray, np.ndarray]:
    mz = np.asarray(spectrum.mz_array, dtype=np.float64)
    inten = np.asarray(spectrum.intensity_array, dtype=np.float64)
    return mz, inten


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------


def _assert_spectrum_shape(spectrum: Any, index: int) -> tuple[np.ndarray, np.ndarray]:
    mz, inten = _peak_arrays(spectrum)
    assert mz.ndim == 1 and inten.ndim == 1, f"spectrum {index}: arrays must be 1-D"
    assert mz.size == inten.size, f"spectrum {index}: m/z and intensity length differ"
    assert np.isfinite(mz).all(), f"spectrum {index}: non-finite m/z"
    assert np.isfinite(inten).all(), f"spectrum {index}: non-finite intensity"
    # Intensity non-negativity is NOT asserted universally. Profile-mode
    # baseline residues can decode to small negative integers: silver.D
    # (Agilent 8900 ICP-MS) carries three -1.0 entries in the raw profile,
    # confirmed independently in the rainbow oracle matrix, so the value
    # comes from the acquisition rather than a reader bug. No clipping is
    # applied anywhere in this test.
    return mz, inten


def _first_nonzero(mz: np.ndarray, inten: np.ndarray) -> tuple[float, float] | None:
    nz = np.nonzero(inten > 0)[0]
    if nz.size == 0:
        return None
    i = int(nz[0])
    return float(mz[i]), float(inten[i])


def _select_spectra(
    spectra: list[Any], selector: dict[str, Any] | None
) -> list[Any]:
    """Split a mixed-mode directory stream on metadata conditions.

    Bundles such as yellow.D interleave Scan and SIM spectra in one reader
    stream; every metadata condition (``scan_type``, ``monitoring``) must
    match, so neither channel is dropped or duplicated.
    """
    if selector is None:
        return list(spectra)

    def _matches(spectrum: Any) -> bool:
        for key, expected in selector.get("all_of", {}).items():
            actual = spectrum.metadata.get(key)
            if isinstance(expected, bool):
                if bool(actual) != expected:
                    return False
            elif str(actual) != str(expected):
                return False
        return True

    return [s for s in spectra if _matches(s)]


def _assert_rt_seconds(spectra: list[Any], reference: dict[str, Any]) -> None:
    rts = []
    for i, sp in enumerate(spectra):
        rt = sp.retention_time
        assert rt is not None, f"spectrum {i}: retention_time is None"
        assert np.isfinite(rt) and rt >= 0, f"spectrum {i}: invalid retention_time {rt}"
        rts.append(float(rt))
    rts_arr = np.asarray(rts)
    assert np.all(np.diff(rts_arr) >= -1e-9), "retention times are not monotonic"
    atol = reference["tolerances"]["rt_sec_atol"]
    np.testing.assert_allclose(
        rts_arr[0], reference["rt_min_first"] * 60.0, atol=atol,
        err_msg="first retention time (seconds) outside reference")
    np.testing.assert_allclose(
        rts_arr[-1], reference["rt_min_last"] * 60.0, atol=atol,
        err_msg="last retention time (seconds) outside reference")


def _assert_against_reference(
    spectra: list[Any], reference: dict[str, Any]
) -> None:
    assert len(spectra) == reference["n_scans"], (
        f"scan count {len(spectra)} != reference {reference['n_scans']}")
    _assert_rt_seconds(spectra, reference)

    tics = []
    first_peak: tuple[float, float] | None = None
    for i, sp in enumerate(spectra):
        mz, inten = _assert_spectrum_shape(sp, i)
        tics.append(float(inten.sum()))
        if i == 0:
            first_peak = _first_nonzero(mz, inten)

    ref_peak = reference.get("first_scan_nonzero_peak")
    if ref_peak is not None and first_peak is not None:
        mz_tol = reference["tolerances"]["mz_atol_da"]
        mz_rtol = reference["tolerances"]["mz_rtol"]
        np.testing.assert_allclose(
            first_peak[0], ref_peak["mz"], atol=mz_tol, rtol=mz_rtol,
            err_msg="first scan first nonzero m/z outside reference")
        np.testing.assert_allclose(
            first_peak[1], ref_peak["intensity"],
            rtol=reference["tolerances"]["intensity_rtol"],
            err_msg="first scan first nonzero intensity outside reference")

    tics_arr = np.asarray(tics)
    ref_max_idx = reference["tic_max_scan_index"]
    np.testing.assert_allclose(
        tics_arr.max(), reference["tic_max"],
        rtol=reference["tolerances"]["intensity_rtol"],
        err_msg="max TIC outside reference")
    np.testing.assert_allclose(
        tics_arr.sum(), reference["tic_total"],
        rtol=reference["tolerances"]["intensity_rtol"],
        err_msg="total TIC outside reference")
    if 0 <= ref_max_idx < len(tics_arr):
        assert int(np.argmax(tics_arr)) == ref_max_idx, (
            "TIC-max scan index outside reference")

    _assert_negative_peaks_preserved(spectra, reference)


def _assert_negative_peaks_preserved(
    spectra: list[Any], reference: dict[str, Any]
) -> None:
    """Profile baseline negatives must survive decoding verbatim.

    silver.D carries three -1.0 profile residues (m/z 12.0, scans
    174/177/178); they are original acquisition values, not a missing-value
    code, so the reader must not clip, floor, or drop them.
    """
    for peak in reference.get("negative_peaks") or []:
        scan_index = peak["scan_index"]
        assert scan_index < len(spectra), f"negative-peak scan {scan_index} missing"
        mz, inten = _peak_arrays(spectra[scan_index])
        match = np.flatnonzero(np.isclose(mz, peak["mz"], atol=1e-6))
        assert match.size, f"negative-peak m/z {peak['mz']} absent in scan {scan_index}"
        assert inten[match[0]] == peak["intensity"], (
            f"negative peak at scan {scan_index} m/z {peak['mz']} was altered: "
            f"{inten[match[0]]} != {peak['intensity']}")


def _assert_chromatograms(
    chromatograms: list[Any], allowed_counts: list[int]
) -> None:
    for chrom in chromatograms:
        times = np.asarray(chrom.times, dtype=np.float64)
        intensities = np.asarray(chrom.intensities, dtype=np.float64)
        assert times.ndim == 1 and intensities.ndim == 1
        assert times.size == intensities.size
        assert np.isfinite(times).all() and (times >= 0).all()
        assert np.all(np.diff(times) >= -1e-9), f"{chrom.id}: times not monotonic"
        # A mixed-mode bundle emits one TIC per recording; its point count
        # tracks that recording, not the whole bundle. Other channel kinds
        # need not match a scan count one-to-one.
        if chrom.kind == "TIC":
            assert times.size in allowed_counts, (
                f"TIC points {times.size} not among expected channel counts "
                f"{allowed_counts}")


# ---------------------------------------------------------------------------
# mzML roundtrip readback (stdlib XML, no extra dependency)
# ---------------------------------------------------------------------------

_MZML_NS = "{http://psi.hupo.org/ms/mzml}"


def _read_mzml_summary(path: Path) -> list[dict[str, float | None]]:
    import xml.etree.ElementTree as ET

    tree = ET.parse(path)
    out: list[dict[str, float | None]] = []
    for spectrum in tree.iter(_MZML_NS + "spectrum"):
        rt: float | None = None
        tic: float | None = None
        for cv in spectrum.iter(_MZML_NS + "cvParam"):
            accession = cv.get("accession")
            if accession == "MS:1000016":  # scan start time
                rt = float(cv.get("value"))
                if cv.get("unitAccession") == "MS:1000040":  # minute -> second
                    rt *= 60.0
            elif accession == "MS:1000285":  # TIC
                tic = float(cv.get("value"))
        out.append({"rt": rt, "tic": tic})
    return out


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.real
@pytest.mark.parametrize("case", _param_cases(CASES))
def test_real_sample_read_and_invariants(case: dict[str, Any]) -> None:
    if _opt_out():
        pytest.skip(_opt_out())
    entry, recording = case["entry"], case["recording"]
    _include_default(entry)
    reference = recording["reference"]
    if reference.get("first_scan_nonzero_peak") is None:
        pytest.skip(f"{entry['id']}: reference unavailable "
                     f"({entry['backend_status']['rainbow']['detail']})")

    path = _locate(entry)
    agilent_raw = _import_project()
    exc = _exceptions(agilent_raw)

    try:
        # Reader handle, spectra, chromatograms and metadata are all read
        # inside the context manager; nothing touches a closed reader.
        with agilent_raw.open_raw(str(path)) as reader:
            spectra = _read_spectra(reader)
            chromatograms = list(reader.iter_chromatograms())
            metadata = reader.metadata
    except Exception as err:  # noqa: BLE001
        if exc is not None and isinstance(err, exc.DependencyError):
            pytest.skip(f"{entry['id']}: optional dependency missing: {err}")
        raise

    bundle_ref = entry.get("bundle_reference")
    if bundle_ref is not None:
        assert len(spectra) == bundle_ref["n_scans_total"], (
            f"bundle scan count {len(spectra)} != reference total "
            f"{bundle_ref['n_scans_total']}")

    subset = _select_spectra(spectra, recording.get("selector"))
    _assert_against_reference(subset, reference)

    subset_counts = [len(subset)]
    if bundle_ref is not None:
        assigned = set()
        for rec in entry["ms_recordings"]:
            rec_subset = _select_spectra(spectra, rec["selector"])
            subset_counts.append(len(rec_subset))
            assigned.update(id(s) for s in rec_subset)
        assert len(assigned) == len(spectra), (
            "some spectra are not covered by any recording selector")

    _assert_chromatograms(chromatograms, [len(spectra), *subset_counts])

    if metadata is not None and getattr(metadata, "scan_count", None) is not None:
        assert metadata.scan_count == len(spectra), "metadata.scan_count mismatch"


@pytest.mark.real
@pytest.mark.parametrize(
    "case",
    _param_cases([c for c in CASES if c["entry"].get("roundtrip")]),
)
def test_mzml_roundtrip_readback(case: dict[str, Any], tmp_path: Path) -> None:
    if _opt_out():
        pytest.skip(_opt_out())
    entry, recording = case["entry"], case["recording"]
    _include_default(entry)
    reference = recording["reference"]
    path = _locate(entry)
    agilent_raw = _import_project()

    convert = _converter(agilent_raw)

    with agilent_raw.open_raw(str(path)) as reader:
        source_spectra = _read_spectra(reader)

    out_mzml = tmp_path / f"{entry['id']}.mzML"
    result = convert(str(path), str(out_mzml), output_format="mzML")
    assert out_mzml.exists(), "mzML output was not written"
    expected_total = (entry.get("bundle_reference") or {}).get(
        "n_scans_total", len(source_spectra))
    assert getattr(result, "spectra_written", expected_total) == expected_total

    roundtrip = _read_mzml_summary(out_mzml)
    assert len(roundtrip) == len(source_spectra), (
        f"roundtrip spectrum count {len(roundtrip)} != {len(source_spectra)}")

    atol = reference["tolerances"]["rt_sec_atol"]
    rtol = reference["tolerances"]["intensity_rtol"]
    for i, (source, back) in enumerate(zip(source_spectra, roundtrip)):
        if back["rt"] is not None:
            np.testing.assert_allclose(
                back["rt"], float(source.retention_time), atol=atol,
                err_msg=f"roundtrip RT mismatch at scan {i}")
        if back["tic"] is not None:
            _, inten = _peak_arrays(source)
            np.testing.assert_allclose(
                back["tic"], float(inten.sum()), rtol=rtol,
                err_msg=f"roundtrip TIC mismatch at scan {i}")


@pytest.mark.real
def test_manifest_does_not_pinned_failing_backend_as_pass() -> None:
    """Static guard: OpenARaw failures are recorded as failures, never passed."""
    for entry in MANIFEST["samples"]:
        oa = entry["backend_status"]["openaraw"]
        if oa["status"] == "fails":
            assert oa.get("detail"), f"{entry['id']}: failing backend needs detail"
        assert not str(entry["directory"]).startswith("tests/data/"), (
            "manifest must not point at committed synthetic fixtures")


def test_sample_root_default_resolves_against_repo_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The manifest default root resolves against the repo root, not CWD.

    Regression: changing into an unrelated temporary directory must not move
    the committed-fixture lookup or the default external root. Missing bundles
    still resolve to a missing path; no location is synthesized.
    """
    monkeypatch.delenv("AGILENT_RAW_SAMPLE_ROOT", raising=False)
    amber = next(s for s in MANIFEST["samples"] if s["directory"] == "amber.D")
    override = "AGILENT_RAW_SAMPLE_" + amber["id"].upper().replace("-", "_")
    monkeypatch.delenv(override, raising=False)
    monkeypatch.chdir(tmp_path)

    assert _manifest_default_root() == COMMITTED_FIXTURE_DIR
    assert _sample_path(amber) == COMMITTED_FIXTURE_DIR / "amber.D"

    missing = {"id": "no-such-bundle", "directory": "missing.D"}
    resolved = _sample_path(missing)
    assert resolved == REPO_ROOT / "tests" / "fixtures" / "missing.D"
    assert resolved.is_absolute()
    assert not resolved.exists()


def test_unsupplied_corpus_cases_are_external_and_public_bundles_run() -> None:
    """Static boundary: the four bundles the public downloader does not fetch
    carry the ``external`` marker (deselected by the fixture-only job's marker
    filter); the public recording-bearing bundles stay unmarked and execute.

    These cases are never deleted, xfail-ed, or skipped here -- the marker only
    controls selection in the real-fixture job.
    """
    public_recording_ids = {"orange-chemstation-ms", "amber-masshunter-profile"}
    external_seen: set[str] = set()
    public_seen: set[str] = set()
    for param in _param_cases(CASES):
        entry_id = param.values[0]["entry"]["id"]
        marks = {mark.name for mark in param.marks}
        if entry_id in EXTERNAL_CORPUS_IDS:
            assert "external" in marks, f"{entry_id} must be deselected as external"
            external_seen.add(entry_id)
        else:
            assert "external" not in marks, f"{entry_id} must run in the fixture-only job"
            public_seen.add(entry_id)
    assert external_seen == EXTERNAL_CORPUS_IDS
    assert public_recording_ids <= public_seen


@pytest.mark.real
def test_rainbow_oracle_matches_manifest_snapshot() -> None:
    """Live cross-check: re-read present bundles with rainbow and confirm the
    pinned reference snapshot still matches. Skips when rainbow is absent or a
    bundle is not present."""
    try:
        import rainbow as rb  # type: ignore
    except ImportError as exc:
        pytest.skip(f"rainbow oracle not installed: {exc}")

    checked = 0
    for entry in MANIFEST["samples"]:
        if entry["backend_status"]["rainbow"]["status"] != "parsed":
            continue
        path = _sample_path(entry)
        if not path.exists():
            continue
        hrms = entry["family"] == "masshunter_acqdata"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            dd = rb.read(str(path), hrms=hrms)
        by_name = {f.name: f for f in dd.datafiles}
        for rec in entry["ms_recordings"]:
            ref = rec["reference"]
            df = by_name.get(rec["name"])
            assert df is not None, f"{entry['id']}: {rec['name']} missing in rainbow"
            xl = np.asarray(df.xlabels)
            assert xl.size == ref["n_scans"], f"{entry['id']}: scan count drift"
            np.testing.assert_allclose(
                float(xl[0]), ref["rt_min_first"], atol=1e-6,
                err_msg=f"{entry['id']}: first RT drift")
            np.testing.assert_allclose(
                float(xl[-1]), ref["rt_min_last"], atol=1e-6,
                err_msg=f"{entry['id']}: last RT drift")
            checked += 1
    if checked == 0:
        pytest.skip("no present rainbow-parsed sample to cross-check")
