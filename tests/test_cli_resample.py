"""CLI coverage for explicitly lossy ABF resampling options."""
from agilent_raw.cli import build_parser, _writer_options


def test_abf_resampling_options_are_explicitly_forwarded():
    args = build_parser().parse_args([
        "convert", "input.D", "out.abf", "--resample",
        "--sampling-rate", "20", "--num-points", "200",
    ])
    assert _writer_options(args) == {
        "sampling_rate": 20.0,
        "resample": True,
        "num_points": 200,
    }


def test_abf_resampling_is_off_by_default():
    args = build_parser().parse_args(["convert", "input.D", "out.abf"])
    assert "resample" not in _writer_options(args)
    assert "num_points" not in _writer_options(args)
