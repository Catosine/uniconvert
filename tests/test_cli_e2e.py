"""CLI 端到端反向测试。

依据 INTERFACE_CONTRACT.md v0.1，从 CLI 外部观察行为：退出码、stdout/stderr 分流、
文件系统结果。测试不修改 src/agilent_raw/cli.py；vendor reader/writer 接缝在测试内
通过 CLI 自带的 ``_API`` 注入字典打桩，详见 docs/CLI_TESTING.md。

本文件只依赖标准库 + numpy + pytest。fake 数据类在文件内定义，避免在
integrator 数据类落地前产生连带收集错误。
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
# 入口加载
# --------------------------------------------------------------------------- #


def _load_cli():
    """加载 CLI 模块并取出 main 入口；缺失时给出具体失败信息。"""
    try:
        cli = importlib.import_module("agilent_raw.cli")
    except ImportError as exc:  # pragma: no cover - 取决于实现是否落地
        pytest.fail(
            f"CLI 入口模块缺失：{exc}；预期 src/agilent_raw/cli.py 提供 main(argv) 入口。"
        )
    main = getattr(cli, "main", None)
    if not callable(main):
        pytest.fail("agilent_raw.cli 未暴露可调用的 main(argv) 入口。")
    return cli, main


def _load_exceptions():
    try:
        return importlib.import_module("agilent_raw.exceptions")
    except ImportError as exc:  # pragma: no cover
        pytest.fail(f"异常模块缺失：{exc}；预期 agilent_raw.exceptions 提供契约异常类型。")


def _invoke(main, argv: list[str], capsys) -> tuple[int, str, str]:
    """调用 main，兼容返回 int 与 SystemExit 两种风格，捕获 stdout/stderr。"""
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
    """通过 CLI 的 ``_API`` 注入字典替换接缝。

    ``_resolve_api`` 仅在条目为 None 时才回填真实实现，因此预置条目即可在不触碰
    源码的情况下替换 open_raw / convert；异常模块始终接真实实现以保证退出码映射。
    """
    exceptions = _load_exceptions()
    monkeypatch.setitem(cli._API, "exceptions", exceptions)
    if open_raw is not None:
        monkeypatch.setitem(cli._API, "open_raw", open_raw)
    if convert is not None:
        monkeypatch.setitem(cli._API, "convert", convert)


# --------------------------------------------------------------------------- #
# 最小 fake acquisition（对齐契约数据模型，独立于 integrator 实现）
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
    """轻量命名空间，对齐 RunMetadata / ConversionResult 字段。"""

    def __init__(self, **kw: Any) -> None:
        self.__dict__.update(kw)


class FakeReader:
    """上下文管理器 + 可迭代协议，对齐契约 reader 接口。"""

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
    assert err == "", "帮助信息不应进入 stderr"
    assert out.strip(), "stdout 应有用法输出"
    assert "usage" in out.lower() or "agilent" in out.lower()


def test_no_command_exits_usage(capsys) -> None:
    _cli, main = _load_cli()
    rc, out, err = _invoke(main, [], capsys)
    assert rc == 2, "缺少子命令应按用法错误退出"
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
    assert "mzml" in low, "formats 输出应包含 mzML"
    assert any(fmt in low for fmt in ("mgf", "msp", "csv", "ms1", "ms2")), (
        "formats 输出应至少包含一个文本 writer 格式"
    )
    assert "abf" in low, "formats 输出应标注 ABF 色谱图导出"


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
    assert "Instr-X" in out, "应展示仪器名"
    assert "fake" in out.lower(), "应展示 format_name"
    assert "2" in out, "应展示 scan_count"
    assert "TIC" in out, "应展示色谱图通道"
    assert fake_acquisition.closed, "reader 应被正常关闭（上下文管理器）"


def test_info_missing_input(capsys, tmp_path: Path) -> None:
    _cli, main = _load_cli()
    ghost = tmp_path / "ghost.d"
    rc, out, err = _invoke(main, ["info", str(ghost)], capsys)
    assert rc != 0, "输入不存在时应非零退出"
    assert err.strip(), "错误应进入 stderr"
    assert out.strip() == "", "失败路径 stdout 不应有结果输出"


def test_info_empty_directory_format_error(capsys, tmp_path: Path) -> None:
    """空目录在 registry 检测阶段即判为 FormatError，无需 vendor reader。"""
    _cli, main = _load_cli()
    empty = tmp_path / "empty.d"
    empty.mkdir()
    rc, out, err = _invoke(main, ["info", str(empty)], capsys)
    assert rc == 6, f"空采集目录应映射 FormatError 退出码 6，实际 {rc}"
    assert err.strip()
    assert out.strip() == ""


def test_info_unknown_file_extension_code4(capsys, tmp_path: Path) -> None:
    """非空但后缀不被识别的文件 → UnsupportedFormatError（退出码 4）。"""
    _cli, main = _load_cli()
    unknown = tmp_path / "data.xyz"
    unknown.write_bytes(b"not-a-vendor-file")
    rc, out, err = _invoke(main, ["info", str(unknown)], capsys)
    assert rc == 4, f"未知容器应映射 UnsupportedFormatError 退出码 4，实际 {rc}"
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

    assert rc == 4, f"UnsupportedFormatError 应映射退出码 4，实际 {rc}"
    assert err.strip(), "错误应进入 stderr"
    assert out.strip() == "", "失败路径 stdout 不应有结果"


def test_info_reader_dependency_error_maps_to_code5(
    monkeypatch, capsys, input_dir: Path
) -> None:
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(path: str | Path, **options: Any) -> Any:
        raise exc_mod.DependencyError("missing optional dependency: vendor SDK")

    _inject_api(monkeypatch, cli, open_raw=_raise)

    rc, out, err = _invoke(main, ["info", str(input_dir)], capsys)

    assert rc == 5, f"DependencyError 应映射退出码 5，实际 {rc}"
    assert err.strip(), "stderr 应指明依赖问题"
    assert out.strip() == ""


# --------------------------------------------------------------------------- #
# convert：参数校验 / 缺输入 / 输出保护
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

    assert rc == 2, "未知 --format 取值应由 argparse 按用法错误拒绝（退出码 2）"
    assert err.strip(), "错误应进入 stderr"
    assert not out.exists(), "格式非法时不应创建输出文件"


def test_convert_malformed_reader_option(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    """``--reader-option`` 缺 `=` 应由 argparse 拒绝（退出码 2）。"""
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, convert=_fake_convert())
    out = tmp_path / "out.mzml"

    rc, _out_txt, err = _invoke(
        main,
        ["convert", str(input_dir), str(out), "--reader-option", "badopt"],
        capsys,
    )

    assert rc == 2, f"malformed KEY=VALUE 应为用法错误退出码 2，实际 {rc}"
    assert err.strip()
    assert not out.exists()


def test_convert_missing_input(monkeypatch, capsys, tmp_path: Path) -> None:
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, convert=_fake_convert())
    ghost = tmp_path / "ghost.d"
    out = tmp_path / "out.mzml"

    rc, out_txt, err = _invoke(main, ["convert", str(ghost), str(out)], capsys)

    assert rc != 0, "输入不存在时应非零退出"
    assert err.strip(), "错误应进入 stderr"
    assert out_txt.strip() == "", "失败路径 stdout 应保持干净"
    assert not out.exists(), "输入不存在时不应创建输出文件"


def test_convert_uninferable_format_rejected(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    """后缀无法推断格式且未给 --format：应拒绝，且不创建输出。"""
    cli, main = _load_cli()
    _inject_api(monkeypatch, cli, convert=_fake_convert())
    out = tmp_path / "out.xyz"

    rc, out_txt, err = _invoke(main, ["convert", str(input_dir), str(out)], capsys)

    assert rc == 4, f"无法推断格式应映射退出码 4，实际 {rc}"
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

    assert rc == 3, f"输出已存在应映射退出码 3，实际 {rc}"
    assert "overwrite" in err.lower(), "stderr 应提示 overwrite 选项"
    assert out.read_bytes() == b"original-marker", "拒绝覆盖时原文件内容不得被改动"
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
    assert out.read_bytes() == b"converted", "--overwrite 应替换已存在的输出"
    assert "out.mzml" in out_txt or str(out) in out_txt, "stdout 应报告写入结果"


# --------------------------------------------------------------------------- #
# convert 路径异常映射（reader 在 convert 内部打开，异常由 convert 抛出）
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

    assert rc == 4, f"UnsupportedFormatError 应映射退出码 4，实际 {rc}"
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

    assert rc == 5, f"DependencyError 应映射退出码 5，实际 {rc}"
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

    assert rc == 6, f"FormatError 应映射退出码 6，实际 {rc}"
    assert err.strip()
    assert out_txt.strip() == ""
    assert not out.exists()


def test_domain_error_not_leaked_as_traceback(
    monkeypatch, capsys, input_dir: Path, tmp_path: Path
) -> None:
    """域内异常应被 CLI 捕获并转为退出码；未处理穿透表现为测试 error 而非干净退出。"""
    cli, main = _load_cli()
    exc_mod = _load_exceptions()

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise exc_mod.AgilentRawError("generic domain failure")

    _inject_api(monkeypatch, cli, convert=_raise)
    out = tmp_path / "out.mzml"

    try:
        rc = main(["convert", str(input_dir), str(out), "--format", "mzml"])
    except SystemExit as exc:
        rc = exc.code
    except Exception as exc:  # 未捕获穿透：记录具体类型与消息
        pytest.fail(f"CLI 未捕获域内异常 {type(exc).__name__}: {exc}")

    if rc is None:
        rc = 0
    captured = capsys.readouterr()
    assert int(rc) != 0, "AgilentRawError 子类应映射为非零退出码"
    assert captured.err.strip()
    assert not out.exists()


# --------------------------------------------------------------------------- #
# 子进程入口冒烟
# --------------------------------------------------------------------------- #


def test_module_entry_help_subprocess() -> None:
    """验证包入口可通过 ``python -m agilent_raw`` 启动（__main__.py 接线）。"""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "agilent_raw", "--help"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        f"模块入口启动失败：rc={proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    assert proc.stdout.strip() or proc.stderr.strip()
