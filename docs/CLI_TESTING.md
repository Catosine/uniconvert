# CLI 端到端测试说明 (tests/test_cli_e2e.py)

本文件配套 `tests/test_cli_e2e.py`，记录 CLI 测试所依据的约定、fake acquisition
设计与接缝打桩方式。测试只通过 CLI 入口观察行为（退出码、stdout/stderr、文件系统
结果），不修改 `src/agilent_raw/cli.py` 或任何实现文件。

## 1. 依据与范围

契约来源：`INTERFACE_CONTRACT.md` v0.1。契约固定了库层数据模型与异常类型；CLI 表面
以 `src/agilent_raw/cli.py` 实际实现为准，测试同时校验契约要求的失败行为（缺输入、
输出保护、异常映射、流分流、不留半成品）。

覆盖的行为面：

- `--help`：用法与退出码；无子命令 / 未知 flag 的用法错误。
- `formats`：列出支持的输出格式。
- `info`：读取并展示单次采集的元数据。
- `convert`：输入 → 输出转换，格式选择、缺输入、输出已存在、`--overwrite`、
  reader / 依赖 / 格式异常的映射。
- stdout / stderr 分流与退出码。

不在本测试范围（归对应 worker 的测试负责）：writer 二进制正确性、reader 解析 vendor
格式、数值精度、并发与性能。

## 2. 实际 CLI 表面（核对自 cli.py）

包与入口：

- 源码布局：`src/agilent_raw`；测试运行时把 `src/` 加入 `sys.path`。
- 入口：`agilent_raw.cli:main(argv: Optional[Sequence[str]] = None) -> int`。
- 模块调用：`python -m agilent_raw`（`__main__.py` 转发到 `main`）。
- 子命令：`info INPUT`、`convert INPUT OUTPUT [-f/--format FMT] [--overwrite]
  [--progress] [--compression zlib|none] [--precision 32|64]
  [--sampling-rate HZ] [--reader-option K=V] [--writer-option K=V]`、`formats`。
- 没有独立的 `help` 子命令；帮助仅由 argparse `-h/--help` 提供。

格式注册表（`cli.FORMATS`）：`mzml`、`ms1`、`ms2`、`mgf`、`msp`、`csv`（谱图），
`abf`（色谱图通道导出）。`--format` 取值由 argparse `choices` 限制；省略时按输出后缀
推断，推断不出则拒绝。

## 3. 退出码与流约定（核对自 cli.py 常量）

| 退出码 | 常量 | 情形 |
| --- | --- | --- |
| 0 | `EXIT_OK` | 正常帮助 / 格式列表 / 元数据 / 转换成功 |
| 2 | `EXIT_USAGE` | argparse 用法错误：缺子命令、未知 flag、非法 `--format` 取值 |
| 3 | `EXIT_OUTPUT_EXISTS` | 输出已存在且未给 `--overwrite` |
| 4 | `EXIT_UNSUPPORTED_FORMAT` | 无法推断 / 不支持的输出格式，或 reader 报 `UnsupportedFormatError` |
| 5 | `EXIT_DEPENDENCY` | `DependencyError`（可选依赖缺失） |
| 6 | `EXIT_FORMAT_ERROR` | `FormatError`（截断、数组不一致等） |
| 7 | `EXIT_INPUT_MISSING` | 输入路径不存在 |
| 1 | `EXIT_ERROR` | 其余 `AgilentRawError` 或未归类异常 |

硬性断言：

- 任何失败路径都不得在 stdout 写入结果；诊断信息只进 stderr。
- 输入不存在时不得创建输出文件，不得留下半成品。
- 输出已存在且未给 `--overwrite` 时：拒绝覆盖，原文件内容保持不变；stderr 提示使用
  overwrite。拒绝前不得截断原文件。
- 给 `--overwrite` 时：已存在输出被替换，退出码 0。
- 域内异常（`agilent_raw.exceptions` 子类）由 `main` 捕获并按上表映射，
  未处理 traceback 不得直接穿透到进程层。

## 4. 最小 fake acquisition

测试内构造（不依赖 integrator 的数据类，避免实现缺失时连带崩溃）：

- `FakeSpectrum`：字段对齐契约 `Spectrum`：`scan_id`、`index`、`retention_time`
  （秒）、`mz_array` / `intensity_array`（float64 ndarray，等长）、`ms_level`、
  `polarity`、`precursor_mz`、`precursor_charge`、`metadata`。
- `FakeChromatogram`：`id`、`times`、`intensities`、`kind="TIC"`、`metadata`。
- `FakeReader`：实现上下文管理器（`__enter__`/`__exit__`/`close`）与可迭代协议
  （`__iter__` 别名 `iter_spectra`），暴露 `metadata`、`iter_spectra()`、
  `iter_chromatograms()`。元数据字段对齐 `RunMetadata`：`source`、`format_name`、
  `instrument`、`acquisition_time`、`scan_count`、`extra`。

fake 采集包含 2 条 MS1/MS2 谱图与 1 条 TIC 色谱图，仅用于驱动 CLI 编排路径。

## 5. 接缝打桩策略

CLI 通过模块内 `_API` 字典缓存 `open_raw` / `convert` / `exceptions`，
`_resolve_api()` 仅在条目为 `None` 时回填真实实现。测试用 `monkeypatch.setitem`
预置 `_API` 条目即可替换接缝，不改动 CLI 源码：

- `_API["open_raw"]`：仅 `info` 命令直接调用；注入 fake 工厂或抛异常的替换函数。
- `_API["convert"]`：`convert` 命令的全部读取与写入都在该函数内完成；reader 异常
  在 convert 路径上由 fake `convert` 抛出。
- `_API["exceptions"]`：始终接真实 `agilent_raw.exceptions`，保证退出码类型映射
  走真实继承关系。

fake `convert` 写出占位输出并返回对齐 `ConversionResult` 字段的对象（`input_path`、
`output_path`、`output_format`、`spectra_written`、`chromatograms_written`、
`elapsed_seconds`）。writer 本身的正确性归 writer 测试负责，不在此处覆盖。

## 6. 测试清单

- `test_help_flag_exit0`：`--help` → 0，stdout 含用法，stderr 空。
- `test_no_command_exits_usage`：无子命令 → 2，stderr。
- `test_unknown_flag_usage_error`：未知 flag → 2，stderr。
- `test_formats_lists_supported_formats`：`formats` → 0，stdout 含 `mzml`、
  至少一个文本格式与 `abf`。
- `test_info_prints_metadata`：fake reader 下 `info` → 0，stdout 含仪器名、格式名、
  扫描数、TIC 通道；reader 被正常关闭。
- `test_info_missing_input`：输入不存在 → 7，stderr，stdout 空。
- `test_info_empty_directory_format_error`：空目录 → 6（registry 检测阶段 FormatError）。
- `test_info_unknown_file_extension_code4`：非空未知后缀文件 → 4。
- `test_convert_malformed_reader_option`：`--reader-option` 缺 `=` → 2，无输出。
- `test_info_reader_unsupported_format_maps_to_code4`：`open_raw` 抛
  `UnsupportedFormatError` → 4。
- `test_info_reader_dependency_error_maps_to_code5`：`open_raw` 抛
  `DependencyError` → 5。
- `test_convert_unknown_format_rejected`：`--format bogus-fmt` → 2（argparse），
  输出文件未创建。
- `test_convert_missing_input`：输入不存在 → 非零（7），stderr，无输出文件。
- `test_convert_uninferable_format_rejected`：后缀无法推断且未给 `--format` → 4，
  无输出文件。
- `test_output_exists_refused_without_overwrite`：预置输出文件；无 `--overwrite` →
  3，stderr 提及 overwrite，原内容不变。
- `test_output_overwrite_flag_replaces`：预置输出文件；带 `--overwrite` → 0，
  输出被替换，stdout 报告写入结果。
- `test_convert_unsupported_format_maps_to_code4`：fake `convert` 抛
  `UnsupportedFormatError` → 4，无输出。
- `test_convert_dependency_error_maps_to_code5`：fake `convert` 抛
  `DependencyError` → 5，无输出。
- `test_convert_format_error_maps_to_code6`：fake `convert` 抛 `FormatError` → 6，
  无输出。
- `test_domain_error_not_leaked_as_traceback`：`AgilentRawError` 基类 → 非零退出，
  stderr，无输出；若异常穿透到测试层则按未捕获失败记录。
- `test_module_entry_help_subprocess`：子进程 `python -m agilent_raw --help` → 0，
  验证包入口 / `__main__.py` 接线。

## 7. 运行方式

```bash
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
PYTHONPATH=src pytest tests/test_cli_e2e.py -v
```

## 8. 备注

- `DependencyError` 同时继承 `ImportError`；`_exit_code_for` 按
  UnsupportedFormat → Dependency → FormatError → 基类 的顺序判定，测试覆盖了前三个
  具体子类与基类兜底。
- convert 的双重输出保护：CLI 在调用 `convert` 前检查一次，库层 `convert` 内部
  （`writer_options={'overwrite': True}`）另有一道 `FileExistsError` 防护；本测试
  只覆盖 CLI 层。

## 9. 独立审计观察（基于真实 fixture 的端到端复测）

以下为 CLI 测试之外，用 `tests/fixtures/` 真实采集复测时记录的观察；涉及 reader /
writer 分层的问题归对应 worker，CLI 层行为本身已由本套测试锁定。

已验证通过（真实路径，非打桩）：

- `amber.D`（rainbow 后端，500 谱图）与 `orange.D`（ChemStation reader，469 谱图，
  TIC 通道）`info` 正常；`convert` 到 mzML/MGF/CSV 退出码 0，写出谱图数与摘要一致。
- `--overwrite` 真实替换已存在输出（2.14 MB → 2.75 MB），拒绝路径下原文件不变。
- `--progress` 进度行全部进 stderr（469 行），结果摘要进 stdout；失败路径无
  `.partial` 残留。
- 空目录 → 6（FormatError）；未知后缀文件 → 4；malformed `KEY=VALUE` → 2；
  ABF 非等间距网格 → 6，均无输出文件残留。

待跟进（非 CLI 层阻断）：

1. **异常类型在 reader 聚合处丢失**：`MassHunterReader` auto 回退把各后端的
   `FormatError`（stride 解析失败）与 `DependencyError`（缺 python-lzf / rainbow
   模块）拼成一条通用 `AgilentRawError`（"All MassHunter backends failed ..."）。
   CLI `_exit_code_for` 只能按最终类型映射，于是本应 6 / 5 的情形落到兜底 1。
   实测 `copper.D`、`gold.D` 缺 `python-lzf` 时 `info`/`convert` 退出码 1，
   而非依赖缺失对应的 5。建议回退聚合时保留首个原始异常的类型，或在聚合异常上
   携带 `primary_exc` 供 CLI 归类。
2. **输出父目录不存在的退出码语义**：`convert` 抛 `FileNotFoundError`（输出目录
   缺失），CLI 归入 `EXIT_INPUT_MISSING=7`；这是输出侧路径错误，建议单列退出码或
   至少在文案上区分输入/输出路径。低 severity。
3. `copper.D`、`gold.D` 当前被可选依赖 `python-lzf` 阻断；环境补齐
   `rainbow-api[hrms]` 后应复测这两个 fixture 的全格式转换。
4. 全量测试中 `test_auxiliary.py`、`test_text_writers.py` 的失败属 reader / writer
   层，与本 CLI 测试文件无关；CLI 两套测试（`test_cli.py` + `test_cli_e2e.py`）
   共 40 项全部通过。
