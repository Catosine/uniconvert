# Red-team report: core API (`open_raw` / `convert`) — registry 与转换管线

第三阶段独立核心 API 红队报告。审查方与实现方分离：本报告与回归套件
`tests/test_redteam_core.py` 是本任务唯一拥有的交付物，未修改 `src/` 下任何实现。

攻击焦点是**注册表路由/别名/实例类型**与**转换管线语义**（原子写、overwrite、
partial 清理、progress、空谱、异常传播、ABF TIC 分支、格式推断、非有限值、读取器
生命周期、外部 stream 所有权、畸形路径）。二进制解码攻击面见
`docs/RED_TEAM_BINARY.md`，writer 产物正确性见 `test_redteam_writers.py` /
`test_redteam_text.py`，辅助通道解码见 `test_redteam_auxiliary.py`。

## 1. 环境与复现

- Python 3.12.11，NumPy 1.26.4，pytest 9.2.0
- 后端：`rainbow-api` 1.10.0，`openaraw` 2.0.0，`python-lzf` 0.2.6，
  `pyteomics` 5.0.2，`pymzml` 2.6.1
- 审查日期：2026-12-17（Asia/Shanghai）
- 公共入口：`agilent_raw.open_raw(path, **options)`、
  `agilent_raw.convert(input, output, output_format=None, *, reader_options, writer_options, progress)`

复现命令（仓库根）：

```bash
python -m pytest tests/test_redteam_core.py -q
```

管线测试用内存 fake reader / fake writer 替换实现，不依赖可选后端；标记 `real`
的用例只在已提交 fixture 上走真实注册表路由与端到端转换。

## 2. 语料

已提交 fixture（`tests/fixtures/`，标记 `real`）：

| Bundle | 家族 | 本套件用途 |
| --- | --- | --- |
| `copper.D` | MassHunter AcqData | 注册表识别、auto 回退/强制后端隔离 |
| `gold.D` | MassHunter AcqData | auto 回退成功路径 |
| `amber.D` | MassHunter AcqData | auto 回退 / 双后端失败聚合两条出口 |
| `orange.D` | ChemStation legacy `.MS`（`MSD1.MS`，469 谱） | 注册表识别、端到端 mzML 转换、ABF 非均匀网格拒绝、关闭后不可复用 |

## 3. 攻击清单 → 回归测试映射

| 攻击面 | 测试 | 锁定的语义 |
| --- | --- | --- |
| 注册表类名 / 别名 / `RawReader` isinstance | `test_registry_keys_resolve_to_raw_reader_subclasses[*]`、`test_masshunter_registered_class_is_the_public_reader`、`test_auxiliary_backwards_compatible_alias_identity`、`test_open_raw_returns_raw_reader_instance`、`test_load_reader_class_unknown_key_rejected` | 三个注册键解析到 `RawReader` 具体子类；`MassHunterReader` 即注册类；`AuxiliaryAgilentReader is AgilentChromatographyReader`；`open_raw` 返回 `RawReader` 实例；未知键抛 `UnsupportedFormatError` |
| 真实 AcqData / ChemStation 自动识别 | `test_detect_real_masshunter_bundles[*]`、`test_detect_real_chemstation_bundle`、`test_detect_standalone_auxiliary_channel`、`test_open_real_chemstation_orange` | 目录形态映射到正确 reader 键；legacy `.MS` 打开出非空谱流与一条 TIC 通道 |
| 后端回退与强制隔离 | `test_real_masshunter_auto_either_opens_or_aggregates_backend_failure[*]`、`test_forced_openaraw_does_not_silently_fallback[*]`、`test_masshunter_rejects_unknown_backend_name` | `auto` 先 OpenARaw 后 rainbow；要么回退打开非空采集，要么聚合错误列出两个后端；强制后端不静默切换；未知 backend 名拒绝 |
| 检测细节：大小写、优先级、畸形路径 | `test_detect_case_insensitive_extensions`、`test_detect_case_insensitive_directory_entry`、`test_chemstation_takes_priority_over_auxiliary_channel`、`test_detect_missing_path_raises`、`test_detect_empty_file_raises`、`test_detect_empty_directory_raises`、`test_detect_unrecognised_bundle_raises`、`test_detect_unrecognised_file_extension_raises`、`test_detect_accepts_trailing_slash_and_string_path` | 扩展名/目录名大小写折叠；`data.ms` 优先于 `.ch`（`AcqData` 与 legacy/companion `.ms` 的混合优先级由 `test_registry_real_layouts.py` 锁定）；缺失路径 `AgilentRawError`，空文件/空目录 `FormatError`，未知形态 `UnsupportedFormatError` |
| convert 原子写 | `test_convert_writes_atomically_to_final_destination` | 先写 `.{name}.{pid}.partial`，成功后 `os.replace`；终态文件含 writer 载荷，无 partial 残留 |
| overwrite 保护 | `test_convert_refuses_existing_output_without_overwrite`、`test_convert_overwrite_replaces_existing_file` | 目标存在且未给 `writer_options={"overwrite": True}` → `FileExistsError`，原文件字节不动；overwrite 替换目标 |
| partial 清理 / reader 释放 | `test_partial_file_cleaned_on_writer_failure`、`test_partial_cleaned_and_reader_closed_on_empty_spectra`、`test_partial_cleaned_on_reader_iteration_failure`、`test_reader_closed_after_successful_convert` | writer 抛错、空谱、reader 迭代抛错三类失败路径：partial 删除、destination 不产生、reader 关闭；成功路径 reader 同样关闭 |
| progress 回调 | `test_progress_callback_invoked_per_spectrum_in_order` | 每谱回调一次，参数为 1-based 顺序计数 |
| 选项透传 | `test_reader_options_forwarded_to_reader`、`test_writer_options_passed_through_overwrite_popped` | `reader_options` 进 reader 构造；`writer_options` 除 `overwrite` 外原样进 writer |
| 输入/输出路径异常 | `test_convert_missing_input_raises`、`test_convert_missing_output_directory_raises` | 缺失输入 `AgilentRawError`；输出父目录不存在 `FileNotFoundError` |
| ABF TIC 分支 | `test_abf_prefers_native_chromatograms_over_derived_tic`、`test_abf_derives_tic_from_spectra_when_no_native_channel`、`test_abf_rejects_acquisition_with_neither_spectra_nor_channels`、`test_abf_writer_receives_no_spectrum_payloads`、`test_abf_derived_tic_missing_retention_time_raises_typed_error`、`test_real_orange_abf_nonuniform_native_grid_is_rejected_and_cleaned` | 原生色谱优先；无原生通道时由谱图派生 TIC；无谱无通道 `FormatError`；ABF 不接收带 `mz_array` 的谱图对象；缺 RT 抛 `FormatError`（合同异常族）并清理 partial；真实 legacy TIC 非均匀网格被拒且 partial 被清理 |
| 格式推断 | `test_format_inferred_from_suffix[*]`、`test_explicit_format_overrides_suffix`、`test_explicit_format_is_case_insensitive`、`test_unknown_format_rejected`、`test_format_neither_suffix_named_rejected`、`test_available_formats_canonical_tuple` | 后缀映射七种格式；显式格式名覆盖后缀；名/后缀大小写不敏感；未知格式与无后缀无名称均 `UnsupportedFormatError` 并列出可选格式 |
| 非有限值 | `test_spectrum_rejects_non_finite_intensity[*]`、`test_spectrum_rejects_non_finite_mz[*]`、`test_chromatogram_rejects_non_finite[*]` | NaN / ±Inf 在模型构造边界抛 `FormatError`，不进入管线 |
| 读取器生命周期 | `test_reader_context_manager_closes`、`test_explicit_close_releases_reader`、`test_auxiliary_reader_post_close_access_rejected`、`test_chemstation_reader_post_close_rejected_with_contract_error`、`test_chemstation_rejects_unsupported_option_as_classified_error` | 上下文管理器与显式 `close` 释放资源；关闭后访问抛 `FormatError`；不支持的 reader 选项抛分类后的 `UnsupportedFormatError` |
| 外部 stream 所有权 | 本套件只锁定管线边界：`convert` 只接收路径；stream "只写不关" 由 writer 套件锁定（`test_mzml_writer.py::test_caller_owned_stream_is_not_closed`、`test_abf_writer.py::test_writes_to_stream_without_closing`、`test_text_writers.py::test_caller_owned_stream_is_not_closed`） | 调用方 stream 不被 writer 关闭；本核心套件不重复调用 writer，避免与其进行中的重构耦合 |
| 端到端转换 | `test_convert_real_orange_to_mzml` | 真实 legacy 采集走 `convert` 出 mzML；`spectra_written` 与 progress 计数一致；无 partial 残留 |

## 4. 基线结果

稳定重跑（`python -m pytest tests/test_redteam_core.py -q`，2026-12-17）：

```
74 passed
```

本套件无失败用例。全量套件中现存失败均属其他 worker 的套件
（`test_docs_license.py`、`test_real_samples.py` roundtrip、`test_redteam_binary.py`
截断守卫、`test_redteam_writers.py` / `test_redteam_text.py` writer 产物），不在本
红队边界内；并行开发期间失败集合逐次波动，复核时以重跑为准。

## 5. 已记录的实现缺口（未改实现，回归锁定当前行为）

### G1 — ChemStation reader 未知选项的异常分类（已闭合）

**原始症状**：`open_raw("tests/fixtures/orange.D", backend="auto")` 把 MassHunter
专属的 `backend` 选项透传给 ChemStation reader，构造函数抛裸 `TypeError:
ChemStationMSReader.__init__() got an unexpected keyword argument 'backend'`。

**当前状态（2026-12-17 复核）**：reader 构造边界按已知选项校验，不接受的选项抛
`UnsupportedFormatError: Unsupported option(s) for ChemStationMSReader: ['backend'];
valid options are ['main_only', 'monitoring', 'scan_types', 'use_mmap']`，属
`AgilentRawError` 族，不再泄漏内置 `TypeError`。回归用例
`test_chemstation_rejects_unsupported_option_as_classified_error` 锁定该合同异常族。

### G2 — ChemStation reader 关闭后访问的异常分类（已闭合）

**原始症状**：打开 `orange.D` → `close()` → 再 `iter_spectra()`，抛裸
`ValueError: mmap closed or invalid`，不在 `AgilentRawError` 族内。

**当前状态（2026-12-17 复核）**：关闭后的读取访问抛 `FormatError: Reader has been
closed; data is no longer accessible`，属 `AgilentRawError` 族，与 auxiliary /
MassHunter reader 的关闭口径一致。回归用例
`test_chemstation_reader_post_close_rejected_with_contract_error` 锁定该合同异常族。

### G3 — 独立 `.ch/.uv` 单通道文件路由（已修复）

**原始症状**：注册表把独立 `.ch` 路由到 auxiliary reader，但该 reader 只接受 `.d`
目录，单文件打开被拒，路由承诺与 reader 能力不一致。

**修复后行为**：auxiliary reader 支持单文件目标。路径是 `.ch/.uv` 文件时，reader
通过后端打开其父 bundle，只解码匹配到的目标通道（优先按解析后的文件路径精确匹配，
后端不暴露路径时回退到文件名大小写不敏感匹配）；目标在 bundle 中缺失或匹配歧义抛
`FormatError`；非 `.ch/.uv` 的单文件抛 `UnsupportedFormatError`。检测层对 loose
`.ch/.uv` 仍返回 `auxiliary` 键，不再在路由层拒绝。

**回归**：本套件 `test_standalone_ch_routes_to_auxiliary_reader` 锁定检测路由与
loader 键（reader 源路径保留为 loose 文件本身）；reader 级父 bundle 目标选择、
缺失/歧义目标的分类错误由 `tests/test_redteam_auxiliary.py::test_standalone_ch_routes_to_auxiliary`、
`tests/test_redteam_auxiliary.py::test_non_directory_path_raises_unsupported_format`
以及 `tests/test_registry_real_layouts.py::test_standalone_ch_file_routes_to_auxiliary`、
`tests/test_registry_real_layouts.py::test_open_raw_standalone_ch_loads_auxiliary_reader`
锁定。

### G4 — ABF 派生 TIC 缺 retention time 的异常类型（已闭合）

**原始症状**：谱图流中存在 `retention_time=None` 的谱图，且 reader 无原生色谱，走
ABF 派生 TIC 分支时抛裸 `ValueError`，不在 `AgilentRawError` 族内。

**当前状态（2026-12-17 复核）**：已修为 `FormatError`（`AgilentRawError` 子类），
文案 `ABF TIC export requires every spectrum to have a retention time; spectrum
scan_id='0' is missing a retention time`；失败时 partial 被清理、destination 不产生、
reader 关闭。回归用例
`test_abf_derived_tic_missing_retention_time_raises_typed_error` 锁定该合同异常族与
清理行为，不再保留旧 `ValueError` 断言。

### G5 — OpenARaw 2.0.0 对三个提交 MassHunter fixture 均报 stride 解析失败

**实测（强制 `backend="openaraw"`）**：copper / gold / amber 全部抛 `FormatError:
Cannot open MassHunter bundle ...: parse error: Cannot determine record stride for
payload len ...`。

**`auto` 路径**：OpenARaw 拒绝后回退 rainbow；本环境多数回退可打开
（gold 3 谱、copper 3 谱、amber 500 谱），rainbow 对截断/profile fixture 的解码结果
可能受并行开发中间态影响（见下条观察项）。双后端都失败时，`auto` 抛聚合
`AgilentRawError`，消息分别列出 `openaraw:` 与 `rainbow:` 原因，不返回空采集。回归
用例对"回退打开"与"聚合失败"两条出口都接受，不把某一 fixture 钉死成固定结果。

**观察项**：会话早期曾瞬时出现 rainbow 委派报
`MSScan.bin record region does not tile 3 scans` / `Bad MSProfile.bin magic
0x0000`，稳定重跑后消失；属并行开发中间态，实现定稿后应重跑确认（同
`RED_TEAM_BINARY.md` O2）。

**锁定的不变量**：强制后端不允许静默切换；聚合错误必须分别列出各后端原因；回退
产物非空。见 `test_forced_openaraw_does_not_silently_fallback[*]` 与
`test_real_masshunter_auto_either_opens_or_aggregates_backend_failure[*]`。

### G6 — legacy ChemStation TIC 时间网格非均匀，ABF 导出被拒（writer 守卫生效）

**实测**：`convert(orange.D, x.abf)` 抛 `FormatError: ABF channel TIC time grid is
not equally spaced (max dt deviation 0.001 s vs median dt 0.379 s)`；管线删除
partial、不产生 destination。

这不是管线缺陷：ABF1 要求等间隔采样，legacy TIC 不等间隔，writer 守卫正确拒绝。
记录为真实 fixture 上的已知限制：不等间隔的 legacy 色谱不能无损进 ABF1；需要等
间隔通道时应先重采样（本管线未提供）。

### G7 — 管线假设 writer 一定创建暂存文件（观察项）

**现状**：`convert` 把暂存路径交给 writer，成功后 `os.replace(temporary,
destination)`。若 writer 消费了谱图却没有在暂存路径落地文件，`os.replace` 会抛未
包装的 `FileNotFoundError`。真实 writer 都会写路径，该路径仅在 writer 契约被破坏
时触发。

**建议修法**：`replace` 前校验暂存文件存在；缺失时抛 `FormatError` /
`AgilentRawError` 并带 writer 与路径上下文，而不是裸露 `FileNotFoundError`。

## 6. 已锁定通过的管线语义摘要

- **原子写**：暂存 `.{name}.{pid}.partial`，成功后原子改名；终态无 partial 残留。
- **overwrite**：未显式 `overwrite=True` 时拒绝覆盖且不动原文件；显式开启后替换。
- **失败清理**：writer 异常 / 空谱 / reader 迭代异常三条路径都清理 partial、不留
  destination、关闭 reader。
- **progress**：按迭代顺序 1-based 计数回调。
- **选项**：`reader_options` → reader；`writer_options` → writer，`overwrite` 只作
  管线控制项、不下发 writer。
- **ABF**：原生色谱优先；无原生通道才由谱图派生 TIC；无谱无通道拒绝；ABF 不接收
  m/z 谱图对象。
- **格式推断**：后缀优先，显式 `output_format` 覆盖；大小写不敏感；未知/缺失推断
  拒绝并列出七种可选格式。
- **非有限值**：模型构造边界拒绝 NaN/Inf（m/z、强度、色谱时间、强度）。
- **生命周期**：上下文管理器与显式 `close`；关闭后 auxiliary 访问抛 `FormatError`。
- **stream 所有权**：`convert` 管线只接收路径；writer 不关闭调用方 stream 的契约由 writer 套件锁定（见上表）。
- **畸形路径**：缺失输入、空文件/目录、未知容器/扩展名、输出目录缺失均有对应合同
  异常；尾随斜杠与字符串路径被接受。

## 7. 限制与边界

- `convert` 管线只接受文件系统路径，不接受 stream；stream 所有权测试在 writer 层。
- 端到端转换只在 `orange.D → mzML` 上跑通；MassHunter 端到端转换受 G5 后端能力
  约束，未在本套件固化数值逐点比对（那是 manifest oracle 与 writer 回读套件的职责）。
- 外部大 fixture 由 `tests/golden_manifest.json` 与环境变量解析；本套件不下载、不
  执行任何厂商 DLL/EXE。
- 本报告不改 `src/`；G1、G2、G3、G4 已闭合，G5/G6/G7 为环境与观察项；回归用例随本文件保留。
