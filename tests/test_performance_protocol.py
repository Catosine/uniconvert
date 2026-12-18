"""Unit tests for the performance comparison protocol harness.

The external executables (UniConvert CLI, MSConvert) are replaced by a
scripted runner: no real conversion, no heavy benchmark, no subprocess spawned.
These tests cover argument forwarding, honest cache labels, product
inspection, correctness gating, the no-comparison rule, and the
outside-repository write guard.
"""

from __future__ import annotations

import json
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
SRC_DIR = REPO_ROOT / "src"
for _path in (str(TOOLS_DIR), str(SRC_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import compare_performance as cp  # noqa: E402


# ---------------------------------------------------------------------------
# Fakes and helpers
# ---------------------------------------------------------------------------


class ScriptedRunner:
    """Replace :class:`cp.SubprocessRunner` with a handler per argv list."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[list[str]] = []

    def run(
        self,
        argv: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> cp.RunResult:
        self.calls.append(list(argv))
        return self.handler(list(argv))


def _result(
    return_code: int | None,
    stdout: str = "",
    stderr: str = "",
    elapsed: float = 0.1,
    error: str | None = None,
) -> cp.RunResult:
    return cp.RunResult(
        return_code=return_code,
        stdout=stdout,
        stderr=stderr,
        elapsed_seconds=elapsed,
        error=error,
    )


def _mzml(spectrum_lengths: list[int]) -> str:
    blocks = "".join(
        f'<spectrum index="{i}" id="scan={i}" defaultArrayLength="{n}"/>'
        for i, n in enumerate(spectrum_lengths)
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">'
        f"<run><spectrumList count=\"{len(spectrum_lengths)}\">{blocks}"
        "</spectrumList></run></mzML>"
    )


def _args(**overrides) -> Namespace:
    defaults = dict(
        inputs=[],
        msconvert=None,
        msconvert_args=[],
        rounds=2,
        mode="read-write",
        precision=64,
        compression="zlib",
        concurrency=1,
        cache_label="warm-page-cache",
        drop_caches=False,
        output=None,
        workdir=None,
        timeout=30.0,
    )
    defaults.update(overrides)
    return Namespace(**defaults)


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def test_parser_defaults() -> None:
    args = cp.build_parser().parse_args(["sample.d"])
    assert args.rounds == cp.DEFAULT_ROUNDS
    assert args.mode == "read-write"
    assert args.precision == 64
    assert args.compression == "zlib"
    assert args.concurrency == cp.DEFAULT_CONCURRENCY
    assert args.cache_label == "warm-page-cache"
    assert args.msconvert is None
    assert args.output is None


def test_parser_forwards_protocol_options() -> None:
    args = cp.build_parser().parse_args([
        "a.d", "b.d",
        "--msconvert", "/opt/msconvert",
        "--rounds", "5",
        "--mode", "both",
        "--precision", "32",
        "--compression", "none",
        "--concurrency", "4",
        "--cache-label", "cold-process",
        "--msconvert-args", "--filter", "peakPicking",
    ])
    assert args.inputs == ["a.d", "b.d"]
    assert args.msconvert == "/opt/msconvert"
    assert args.rounds == 5
    assert args.mode == "both"
    assert args.precision == 32
    assert args.compression == "none"
    assert args.concurrency == 4
    assert args.cache_label == "cold-process"
    assert args.msconvert_args == ["--filter", "peakPicking"]


# ---------------------------------------------------------------------------
# MSConvert availability probe
# ---------------------------------------------------------------------------


def test_probe_missing_path_is_no_comparison() -> None:
    runner = ScriptedRunner(lambda _argv: _result(0))
    outcome = cp.probe_msconvert(None, runner, 30.0)
    assert outcome["available"] is False
    assert outcome["reason"] == "msconvert path not provided"
    assert runner.calls == []


def test_probe_nonexistent_path_unavailable(tmp_path: Path) -> None:
    runner = ScriptedRunner(lambda _argv: pytest.fail("should not launch"))
    outcome = cp.probe_msconvert(str(tmp_path / "nope"), runner, 30.0)
    assert outcome["available"] is False
    assert "does not exist" in outcome["reason"]


def test_probe_launch_error_unavailable(tmp_path: Path) -> None:
    binary = tmp_path / "msconvert"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    runner = ScriptedRunner(
        lambda _argv: _result(None, error="OSError: cannot execute binary file")
    )
    outcome = cp.probe_msconvert(str(binary), runner, 30.0)
    assert outcome["available"] is False
    assert "probe failed to launch" in outcome["reason"]


def test_probe_launched_binary_available(tmp_path: Path) -> None:
    binary = tmp_path / "msconvert"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    runner = ScriptedRunner(
        lambda _argv: _result(0, stdout="msconvert version 3.0.0")
    )
    outcome = cp.probe_msconvert(str(binary), runner, 30.0)
    assert outcome["available"] is True
    assert outcome["version"] == "3.0.0"


# ---------------------------------------------------------------------------
# Cache labels
# ---------------------------------------------------------------------------


def test_resolve_label_no_drop_caches_keeps_label() -> None:
    label, record = cp.resolve_cache_label("warm-page-cache", drop_caches=False)
    assert label == "warm-page-cache"
    assert record["requested"] is False
    assert record["succeeded"] is False


def test_cold_page_cache_downgrades_when_drop_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cp,
        "_try_drop_caches",
        lambda: {"requested": True, "succeeded": False,
                 "method": None, "detail": "not writable"},
    )
    label, record = cp.resolve_cache_label("cold-page-cache", drop_caches=True)
    assert label == "cold-process"  # never a fake cold-page-cache
    assert record["succeeded"] is False
    assert "not writable" in record["detail"]


def test_cold_page_cache_kept_when_drop_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cp,
        "_try_drop_caches",
        lambda: {"requested": True, "succeeded": True,
                 "method": "echo 3 > /proc/sys/vm/drop_caches", "detail": None},
    )
    label, record = cp.resolve_cache_label("cold-page-cache", drop_caches=True)
    assert label == "cold-page-cache"
    assert record["succeeded"] is True


# ---------------------------------------------------------------------------
# mzML product inspection
# ---------------------------------------------------------------------------


def test_inspect_missing_product() -> None:
    result = cp.inspect_mzml(Path("/tmp/does-not-exist-perf-check.mzML"))
    assert result["product_exists"] is False
    assert result["well_formed"] is None


def test_inspect_valid_mzml_counts_spectra_and_points(tmp_path: Path) -> None:
    product = tmp_path / "run.mzML"
    product.write_text(_mzml([3, 5, 0]), encoding="utf-8")
    result = cp.inspect_mzml(product)
    assert result["product_exists"] is True
    assert result["well_formed"] is True
    assert result["spectra_in_product"] == 3
    assert result["points_in_product"] == 8
    assert result["product_bytes"] == product.stat().st_size


def test_inspect_illformed_mzml_marked(tmp_path: Path) -> None:
    product = tmp_path / "broken.mzML"
    product.write_text("<not-xml>", encoding="utf-8")
    result = cp.inspect_mzml(product)
    assert result["product_exists"] is True
    assert result["well_formed"] is False
    assert result["parse_error"] is not None


def test_median_helper() -> None:
    assert cp._median([3.0, 1.0, 2.0]) == 2.0
    assert cp._median([]) is None


# ---------------------------------------------------------------------------
# Round-level correctness gating
# ---------------------------------------------------------------------------


def test_readonly_round_valid_on_json_counts() -> None:
    runner = ScriptedRunner(
        lambda _argv: _result(0, stdout='{"spectra": 4, "points": 128}')
    )
    record = cp._run_readonly_uniconvert(
        Path("sample.d"), round_index=0, runner=runner, timeout=30.0
    )
    assert record.valid is True
    assert record.spectra == 4
    assert record.points == 128
    assert record.correctness["spectra_match"] is True
    assert record.output_bytes is None


def test_readonly_round_invalid_on_bad_stdout() -> None:
    runner = ScriptedRunner(lambda _argv: _result(0, stdout="not-json"))
    record = cp._run_readonly_uniconvert(
        Path("sample.d"), round_index=0, runner=runner, timeout=30.0
    )
    assert record.valid is False
    assert record.spectra is None


def test_convert_round_valid_when_product_matches_source(tmp_path: Path) -> None:
    destination = tmp_path / "run.mzML"
    destination.write_text(_mzml([4, 4]), encoding="utf-8")
    runner = ScriptedRunner(lambda _argv: _result(0, elapsed=0.2))
    record = cp._run_convert_uniconvert(
        Path("sample.d"), destination, round_index=0,
        precision=64, compression="zlib", source_spectra=2,
        runner=runner, timeout=30.0,
    )
    assert record.valid is True
    assert record.spectra == 2
    assert record.points == 8
    assert record.correctness["spectra_match"] is True
    assert record.output_bytes == destination.stat().st_size


def test_convert_round_invalid_on_spectrum_mismatch(tmp_path: Path) -> None:
    # Product carries 1 spectrum; source inventory said 2.
    destination = tmp_path / "run.mzML"
    destination.write_text(_mzml([4]), encoding="utf-8")
    runner = ScriptedRunner(lambda _argv: _result(0, elapsed=0.2))
    record = cp._run_convert_uniconvert(
        Path("sample.d"), destination, round_index=0,
        precision=64, compression="zlib", source_spectra=2,
        runner=runner, timeout=30.0,
    )
    assert record.valid is False
    assert record.correctness["spectra_match"] is False


def test_convert_round_invalid_on_nonzero_exit(tmp_path: Path) -> None:
    destination = tmp_path / "run.mzML"
    runner = ScriptedRunner(lambda _argv: _result(1, stderr="boom"))
    record = cp._run_convert_uniconvert(
        Path("sample.d"), destination, round_index=0,
        precision=64, compression="zlib", source_spectra=2,
        runner=runner, timeout=30.0,
    )
    assert record.valid is False
    assert record.correctness["return_code"] == 1


def test_readonly_argv_positions_source_after_script() -> None:
    argv = cp.uniconvert_readonly_argv(Path("sample.d"))
    assert argv[1] == "-c"
    assert argv[3] == "sample.d"
    assert "--" not in argv


def test_msconvert_argv_carries_protocol_flags() -> None:
    argv = cp.msconvert_argv(
        "/opt/msconvert", Path("sample.d"), Path("/tmp/out"),
        precision=32, compression="none", concurrency=4,
        extra_args=["--filter", "peakPicking"],
    )
    assert argv[0] == "/opt/msconvert"
    assert "--mzML" in argv
    assert "--32" in argv
    assert "--nocompress" in argv
    assert "--threads" in argv and "4" in argv
    assert ["--filter", "peakPicking"] == argv[-2:]


# ---------------------------------------------------------------------------
# Repository write guard
# ---------------------------------------------------------------------------


def test_guard_rejects_repo_path() -> None:
    with pytest.raises(SystemExit):
        cp._assert_outside_repo(REPO_ROOT / "artifacts" / "x.json", "report")


def test_guard_accepts_tmp_path(tmp_path: Path) -> None:
    cp._assert_outside_repo(tmp_path / "x.json", "report")  # does not raise


# ---------------------------------------------------------------------------
# Orchestration: no-comparison and compared reports
# ---------------------------------------------------------------------------


def _ok_handler(product_lengths: list[int], msconvert: bool = False):
    def handler(argv: list[str]) -> cp.RunResult:
        if "-c" in argv:  # read-only inventory / round
            return _result(0, stdout='{"spectra": 4, "points": 12}', elapsed=0.05)
        if msconvert and Path(argv[0]).name == "msconvert" and len(argv) == 1:
            return _result(0, stdout="msconvert version 3.0.0")  # probe only
        if msconvert and Path(argv[0]).name == "msconvert":
            outdir = Path(argv[argv.index("-o") + 1])
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / "sample.mzML").write_text(
                _mzml(product_lengths), encoding="utf-8"
            )
            return _result(0, elapsed=0.2)
        destination = Path(argv[argv.index("convert") + 2])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(_mzml(product_lengths), encoding="utf-8")
        return _result(0, elapsed=0.1)
    return handler


def test_report_no_comparison_without_msconvert(tmp_path: Path) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    runner = ScriptedRunner(_ok_handler([3, 3, 3, 3]))
    report = cp._build_report(_args(inputs=[str(source)]), runner)

    assert report["comparison"]["status"] == "no-comparison"
    assert report["comparison"]["ratios"] is None
    assert report["tools"]["msconvert"]["available"] is False
    # UniConvert baseline still measured.
    uc = report["inputs"][0]["read_write"]["uniconvert"]
    assert uc["valid_rounds"] == 2
    assert uc["spectra"] == 4
    assert "faster" not in json.dumps(report).lower()


def test_report_no_comparison_when_msconvert_path_unavailable(tmp_path: Path) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    runner = ScriptedRunner(
        lambda argv: _result(None, error="OSError: not executable")
        if Path(argv[0]).name == "msconvert"
        else _result(0, stdout='{"spectra": 4, "points": 12}')
    )
    report = cp._build_report(
        _args(inputs=[str(source)], msconvert="/fake/msconvert"), runner
    )
    assert report["comparison"]["status"] == "no-comparison"
    assert report["tools"]["msconvert"]["available"] is False


def test_report_ratios_only_when_both_valid(tmp_path: Path) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    binary = tmp_path / "msconvert"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    runner = ScriptedRunner(_ok_handler([3, 3, 3, 3], msconvert=True))
    report = cp._build_report(
        _args(inputs=[str(source)], msconvert=str(binary), rounds=2),
        runner,
    )
    assert report["tools"]["msconvert"]["available"] is True
    assert report["comparison"]["status"] == "compared"
    per_input = report["inputs"][0]["comparison"]
    assert per_input["status"] == "compared"
    ratios = per_input["ratios"]
    assert ratios is not None
    assert "elapsed_msconvert_over_uniconvert" in ratios
    assert "spectra_per_second_uniconvert_over_msconvert" in ratios


def test_report_no_comparison_when_msconvert_rounds_invalid(tmp_path: Path) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    binary = tmp_path / "msconvert"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)

    def handler(argv: list[str]) -> cp.RunResult:
        if "-c" in argv:
            return _result(0, stdout='{"spectra": 4, "points": 12}')
        if Path(argv[0]).name == "msconvert" and len(argv) == 1:
            return _result(0, stdout="msconvert usage probe")  # launchable probe
        if Path(argv[0]).name == "msconvert":
            return _result(1, stderr="conversion failed")
        destination = Path(argv[argv.index("convert") + 2])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(_mzml([3, 3, 3, 3]), encoding="utf-8")
        return _result(0, elapsed=0.1)

    runner = ScriptedRunner(handler)
    report = cp._build_report(
        _args(inputs=[str(source)], msconvert=str(binary)), runner
    )
    assert report["comparison"]["status"] == "no-comparison"
    assert report["inputs"][0]["read_write"]["msconvert"]["valid_rounds"] == 0


def test_missing_input_recorded_without_rounds(tmp_path: Path) -> None:
    runner = ScriptedRunner(lambda _argv: pytest.fail("no run expected"))
    report = cp._build_report(
        _args(inputs=[str(tmp_path / "absent.d")]), runner
    )
    assert report["inputs"][0]["error"] == "input does not exist"
    assert report["inputs"][0]["read_write"]["uniconvert"] is None


def test_per_input_results_are_kept_separately(tmp_path: Path) -> None:
    sources = []
    for name in ("a.d", "b.d"):
        bundle = tmp_path / name
        bundle.mkdir()
        sources.append(str(bundle))
    runner = ScriptedRunner(_ok_handler([3, 3, 3, 3]))
    report = cp._build_report(_args(inputs=sources), runner)
    assert len(report["inputs"]) == 2
    for entry in report["inputs"]:
        summary = entry["read_write"]["uniconvert"]
        assert summary is not None
        assert summary["valid_rounds"] == 2
        assert entry["comparison"]["status"] == "no-comparison"


def test_protocol_records_environment_and_cache_label(tmp_path: Path) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    runner = ScriptedRunner(_ok_handler([3, 3, 3, 3]))
    report = cp._build_report(
        _args(inputs=[str(source)], precision=32, compression="none",
              concurrency=4, cache_label="cold-process"),
        runner,
    )
    proto = report["protocol"]
    assert proto["output_format"] == "mzml"
    assert proto["precision"] == 32
    assert proto["compression"] == "none"
    assert proto["concurrency"] == 4
    assert proto["cache_label"] == "cold-process"
    assert report["environment"]["python_version"]


# ---------------------------------------------------------------------------
# CLI entry: default no report file
# ---------------------------------------------------------------------------


def test_main_default_writes_no_report(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    before = set(tmp_path.iterdir())

    rc = cp.main([str(source), "--workdir", str(tmp_path / "scratch")])
    assert rc == 0
    after = set(tmp_path.iterdir())
    # No JSON report left behind by default; scratch is cleaned up.
    assert not any(path.suffix == ".json" for path in after - before)
    out = capsys.readouterr().out
    assert "comparison: no-comparison" in out


def test_main_writes_report_only_to_requested_path(tmp_path: Path) -> None:
    source = tmp_path / "sample.d"
    source.mkdir()
    report_path = tmp_path / "perf.json"
    rc = cp.main([
        str(source), "--output", str(report_path),
        "--workdir", str(tmp_path / "scratch"),
    ])
    assert rc == 0
    assert report_path.exists()
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["schema"] == cp.SCHEMA
