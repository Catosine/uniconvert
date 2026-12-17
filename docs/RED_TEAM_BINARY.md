# Red-team report: ChemStation / MassHunter binary readers

第二阶段独立二进制红队报告。审查方与实现方分离：本报告与回归套件
`tests/test_redteam_binary.py` 是本任务唯一拥有的交付物，未修改 `src/` 下任何实现。
第一阶段（格式互操作逆向，含 offset/struct 表与来源 URL）见
`../artifacts/reverse_engineering.md`（会话工作区根：`<workspace-artifact>`）。

## 1. 环境与复现

- Python 3.12，NumPy 1.26.4，pytest 9.2.0
- 后端：`rainbow-api` 1.10.0（commit `64d45b034f74b3f004f6419ca54057178a37a2f2`），`openaraw` 2.0.0，`python-lzf` 0.2.6
- 审查日期：2026-12-17（Asia/Shanghai）
- 读者：`MassHunterReader`（注册键 `masshunter_openaraw`）、`ChemStationMSReader`（`chemstation_ms`）、`AgilentChromatographyReader`（`auxiliary`）

复现命令（仓库根）：

```bash
# 本红队套件
python -m pytest tests/test_redteam_binary.py -q

# 全量时需忽略另一名 worker 尚在编辑、存在语法错误的 writer 测试
python -m pytest tests/ -q -m "not external and not slow" \
  --ignore=tests/test_redteam_writers.py
```

## 2. 语料

已提交 fixture（`tests/fixtures/`，可直接跑，标记 `real`）：

| Bundle | 家族 | 内容 |
| --- | --- | --- |
| `copper.D` | MassHunter AcqData | `MSScan.bin`（tag 0x0101）、`MSPeak.bin`（0x0103，4 扫描 / 40 峰）、`MSProfile.bin`（0x0102，3 扫描 / 74963 点） |
| `gold.D` | MassHunter AcqData | `MSPeak.bin` 等，3 谱 |
| `amber.D` | MassHunter AcqData | `MSProfile.bin` 等，500 谱 |
| `orange.D` | ChemStation legacy `.MS` | `MSD1.MS`，469 谱；另有 ELSD `.ch` |

外部、未入库 fixture（由 `tests/golden_manifest.json` 与环境变量
`AGILENT_RAW_SAMPLE_ROOT` / `AGILENT_RAW_SAMPLE_<ID>` 解析，本地未提交）：

| ID | 家族 | 红队用途 |
| --- | --- | --- |
| `yellow-chemstation-gc-ms` | ChemStation Scan + SIM | `data.ms` 1307 Scan、`dataSim.ms` 1309 SIM（合计 2616），多通道保留与过滤元数据 |
| `silver-masshunter-icpms` | MassHunter | 1861 谱；scan 174/177/178 各 1 个 m/z 12、intensity −1 的负强度证据 |
| `green-chemstation-multi-ms` | ChemStation | MSD1–4 多通道 |
| `cyan/magenta-masshunter-profile` | MassHunter profile | 压缩 profile 通道 |

## 3. 攻击清单 → 回归测试映射

| 攻击面 | 测试 | 期望 |
| --- | --- | --- |
| Registry 类名/实例类型 | `test_registry_entry_points_declare_known_reader_classes`、`test_load_masshunter_reader_class_is_raw_reader_subclass`、`test_load_chemstation_reader_class_is_raw_reader_subclass`、`test_load_auxiliary_reader_class_is_raw_reader_subclass` | 注册键解析到 `RawReader` 具体子类；`open_raw` 返回 `RawReader` 实例 |
| 容器自动检测 | `test_detect_real_masshunter_bundles[*]`、`test_detect_real_chemstation_bundle`、`test_detect_rejects_empty_file_and_directory_and_unknown`、`test_detect_missing_path_raises` | 目录/文件/空目录/未知形态显式判定；缺失路径抛 `AgilentRawError` |
| 最小真实 AcqData 打开 | `test_open_real_masshunter_bundle_yields_spectra[*]`、`test_open_real_chemstation_bundle_yields_spectra` | 提交 fixture 可迭代出非空谱图；禁止静默空采集 |
| OpenARaw 失败 → rainbow 降级 | `test_auto_falls_back_to_rainbow_when_openaraw_fails`（fake 注入）、`test_real_copper_auto_path_falls_back_to_rainbow_backend` | `auto` 下 OpenARaw 拒绝时回退 rainbow；错误聚合 |
| 强制后端不回退 | `test_forced_openaraw_rejects_unsupported_stride_fixtures`、`test_forced_openaraw_does_not_silently_fallback`、`test_forced_rainbow_backend_uses_rainbow` | 显式 `backend=` 不允许静默切换；双后端失败抛聚合 `AgilentRawError` |
| 未知后端 | `test_unknown_backend_option_rejected` | 拒绝未知 backend 选项 |
| 谱图不变量（per-scan m/z 轴、形状、有限值、顺序、RT 单位） | `test_metadata_scan_count_matches_iteration`、`test_spectra_preserve_acquisition_order`、`test_reader_context_manager_and_iterable_protocol` | m/z 与强度等长 1-D；有限值；采集顺序不回退；RT 为秒；上下文 + 可迭代协议 |
| 小端 / 大端字节级检查 | `test_masshunter_bin_tags_are_little_endian[*]`、`test_masshunter_msscan_global_header_size_field`、`test_legacy_ms_magic_is_big_endian_and_type_string`、`test_legacy_ms_header_offsets_are_big_endian` | MassHunter tag 为 LE；legacy `.ms` magic/header 为 BE |
| Magic 校验 | `test_bad_magic_tag_is_rejected` | 篡改 LE tag 后必须显式失败 |
| Footer / stride / 截断 | `test_truncated_msscan_bin_raises_promptly`、`test_truncated_mspeak_bin_raises`、`test_missing_msscan_index_file_rejected` | 截断索引/缺失索引文件 promptly 抛错，不得部分解码 |
| 非有限值 / 长度不符 / 非 1-D / 负 m/z | `test_adapter_rejects_nonfinite_backend_spectrum`、`test_adapter_rejects_mismatched_array_lengths`、`test_adapter_rejects_non_one_dimensional_array`、`test_adapter_rejects_negative_mz` | 适配器边界在进模型前拒绝 |
| 超大 length 防资源耗尽 | `test_oversized_declared_point_count_does_not_allocate` | 畸形声明点数不得触发大分配；5 s 内拒绝 |
| SIM/多通道保留 | `test_default_bundle_retains_scan_and_sim_channels`、`test_sim_scan_type_and_monitoring_metadata_preserved`、`test_explicit_monitoring_filter_keeps_only_requested_type`、`test_real_orange_scan_type_metadata_present_on_every_scan` | 默认不丢 SIM；过滤由显式选项执行并记录元数据 |
| 负强度保真 | `test_negative_intensity_preserved_not_clipped_or_dropped`、`test_model_accepts_negative_intensity_but_not_nonfinite` | −1 原样保留，不 clip、不丢扫描；仅拒绝 NaN/Inf |
| 后端 oracle | `test_orange_scan_count_and_first_peak_match_rainbow_oracle` | 扫描数与首峰强度与 rainbow 解析一致 |

## 4. 二进制守卫要点（测试断言依据）

两套家族不可混用；细节与多来源核查见第一阶段报告。

### MassHunter `AcqData/*.bin`（全小端 LE）

| 偏移 | 类型 | 含义 | 观察值 |
| --- | --- | --- | --- |
| `0x00` | LE u16 tag | 文件类型：`0x0101` MSScan、`0x0102` MSProfile、`0x0103` MSPeak、`0x0104` MSMassCal | fixture 实测一致 |
| `0x58` | LE u32 | global header size | fixture = `0xE4`（228） |

- 峰点记录为 8/12/16 字节族；profile 压缩为 LZF 或 RLE，**不是 zlib**（第一阶段已纠正）。
- 证据：
  - rainbow `masshunter.py`：https://raw.githubusercontent.com/evanyeyeye/rainbow/main/rainbow/agilent/masshunter.py
  - OpenReadout layout：https://raw.githubusercontent.com/openreadout/openreadout/main/crates/openreadout-agilent-ms/src/layout.rs
  - OpenARaw MSScan 格式：https://sigilweaver.app/openaraw/docs/format/msscan

### Legacy ChemStation `.ms`（主体大端 BE，无压缩）

| 偏移 | 类型 | 含义 |
| --- | --- | --- |
| `0x00` | BE u32 magic | `0x01320000` |
| `0x04` | 长度前缀串 | 文件类型 |
| `0x104` | BE u32 | footer 偏移（字单位，×2−2） |
| `0x10A` | BE u16 | 头长度（字单位，×2−2 = body 起点） |
| `0x116` | BE u32 | LC 段计数 |
| `0x142` | LE u16 | GC 段计数 |
| 段头 18 B | BE u16 长度 / BE u32 时间 ms / byte9 扫描类型 / BE u16 对数 |
| 每对 4 B | BE u16 m/z raw（/20）；BE u16 强度（高 2 位 8 幂、低 14 位尾数） |
| trailer 10 B | 末 4 B BE u32 TIC |

- 扫描类型码：`1` = Scan，`3` = SIM/monitoring。
- 证据：
  - rainbow `chemstation.py`：https://raw.githubusercontent.com/evanyeyeye/rainbow/main/rainbow/agilent/chemstation.py
  - OpenReadout chem header/decode：https://raw.githubusercontent.com/openreadout/openreadout/main/crates/openreadout-agilent-ms/src/chem_header.rs

## 5. 基线结果

稳定重跑（`python -m pytest tests/test_redteam_binary.py -q`）：

```
47 collected in 1.31s
46 passed, 1 failed in 2.73s
```

失败用例：`test_truncated_mspeak_bin_raises`（发现 G2，未闭合）。

历史基线（会话早期快照）曾为 38 passed / 2 failed（G1、G2）；其后实现方
补齐了 magic/tag 校验，G1 已闭合。

### G1 — 非法 magic/tag 未校验（已闭合）

**原始症状**：把 copper `MSScan.bin` 前 4 字节改为 `FF FF 00 00`，rainbow 委派仍解码出谱图，未校验 LE tag。
**当前状态**：`test_bad_magic_tag_is_rejected` 通过，篡改 tag 后显式抛 `FormatError / UnsupportedFormatError / AgilentRawError`。

### G2 — 截断 MSPeak.bin 被静默跳过（未闭合，阻塞回归）

**复现**：复制 copper bundle，把 `MSPeak.bin` 截到 20 字节后 `open_raw` 并迭代。
**实测（2026-12-17）**：未抛任何 `FormatError`/`AgilentRawError`；仍产出 3 条谱图，
每条 74963 点（来自同 bundle 的 `MSProfile.bin` 通道），绝对强度最大分别约
8022 / 8314 / 6717。被截断的 centroid 通道被静默跳过，而不是按声明块字节数报错。
**契约要求**：payload 短于声明的记录字节数，应抛 `FormatError`；通道解码 0 峰的
空通道守卫目前仅在注入测试数据时生效（`_injected` 分支），真实 fixture 上不触发。
**建议修法**：
1. 打开前按 tag 校验每个已声明 MS 通道的最小长度与 magic（profile 通道允许两种段头形态）；
2. 真实 bundle 上某通道解码 0 峰时同样报错，不得回退到另一个通道顶替；
3. 截断判定应基于记录区 stride × 声明扫描数，而不是“能从别的通道拿到轴/标签”。

### O1 — copper profile / centroid 文件选择分歧（观察项，不在本任务判定）

rainbow 直连同时列出 `MSPeak.bin`（4 扫描 / 40 峰）与 `MSProfile.bin`
（3 扫描 / 74963 点）。下列选择结果是**改动前历史快照**：当时组合 reader 默认
`centroid=False`，走 profile 路径产出 74963 点的 profile 网格轴。当前默认已改为
`centroid=True`（centroid 优先，与 rainbow delegate 自身默认一致）；profile 视图需
显式 `centroid=False, hrms=True` 请求。通道选择语义对照见
`docs/OPENARAW_CENTROID_DEFAULT.md`；显式 `centroid=True/False` 时的选择规则、混合
bundle 的通道命名与 `metadata.extra` 记录方式仍由实现方对照契约明确。本红队套件不
假设峰数正确，仅校验轴/强度对齐与有限值。

### O2 — 并发实现状态导致的瞬时失败（观察项）

会话期间 `src/agilent_raw/readers/` 被另一 worker 并行改写。一次中途运行曾瞬时出现
copper/amber 自动降级路径失败（rainbow 委派报 “MSScan record region does not tile
3 scans” / “MSProfile.bin magic 0x0000”）；稳定重跑后该现象消失。实现定稿后应重跑
本套件确认，避免把并发中间态记成最终结论。

## 6. SIM / 多通道回归（yellow 根因纠正）

**根因（已由集成方纠正，红队据此定测试口径）**：yellow 2616 条记录 = 1307 Scan +
1309 SIM，是两个并行录制通道；默认应全部保留。此前的“合并/通道数不符”判断不是
合并 bug。红队防止的错误方向是：为了让测试通过而丢弃 SIM 伴随通道。

覆盖要点：

- 默认打开双通道 bundle：`metadata.extra["channels"]` 同时列出 `data.ms`、`dataSim.ms`；
  `main_only=False`、`monitoring_filter=None`、`scan_types_filter=None`；每条谱图带 `source_file`。
- 元数据可验证：Scan 谱 `scan_type="Scan"`、`monitoring=False`；SIM 谱 `scan_type="SIM"`、
  `monitoring=True`；多通道 `scan_id` 带 `dataSim.ms:N` 前缀。
- 显式过滤：`monitoring=True` 仅留 SIM、`monitoring=False` 仅留 Scan；过滤设置回写
  `metadata.extra["monitoring_filter"]`。测试侧按 `scan_type`/`source_file` 分别比对，
  不在 reader 内默认预过滤。
- orange 真实 fixture：每条谱图的 `scan_type` 元数据非空。

> 限制：yellow 为外部大 fixture，本地未提交；SIM 多通道用测试内自建的最小 legacy
> `.ms` 字节镜像覆盖（`_two_channel_legacy_bundle`），其段结构参照 rainbow/OpenReadout
> 记录，不替代真实 yellow 端到端比对。`green` 多 MSD 通道在本套件未覆盖。

## 7. 负强度保真回归（silver 证据口径）

**证据**：silver ICP-MS scan 174/177/178 各有 1 个 m/z 12、intensity = −1；其余最大
强度 1.591e8，与 rainbow 后端同值。该负值来自原始基线/噪声，按原值保留：不 clip 到 0、
不替换成缺失码（NaN/0/None）、不丢弃该扫描。

红队口径由此从“普遍非负”改为：

- 校验规则只要求**有限值**（`np.isfinite`），不再要求强度 ≥ 0；
- m/z 仍必须非负；
- 适配器边界把含 −1.0 的记录原样透传：`np.testing.assert_array_equal` 逐点一致，
  扫描条数不减少；
- 模型层直接构造含负强度的 `Spectrum` 成功；NaN/Inf 仍抛 `FormatError`。

> 限制：silver 本地无 fixture；三条负强度扫描以适配器边界合成记录覆盖，负强度保真的
> 端到端逐点核对待外部 fixture 可用后补。无证据时不得把负值当缺失码处理。

## 8. 后端 oracle 比对

- `orange.D`：rainbow `chemstation.parse_ms` 469 行；适配器 469 谱，首条非零峰强度
  3083.0 一致（manifest 参考 m/z 150.0）。注意 rainbow legacy 用共享 851 点网格（行内
  非零 503），适配器用逐段 768 个打包对，两者表示层不同；本套件只做扫描数 + 首峰 +
  轴对齐核对，逐点网格比对由 `tests/test_real_samples.py` 的 manifest oracle 承担。
- 容差口径（来自 `golden_manifest.json`）：`scan_count` 精确；`rt_sec_atol=0.05`；
  `mz_atol_da=0.5`、`mz_rtol=2e-05`；`intensity_rtol=0.05`。

## 9. 错误处理建议（给实现方）

1. **截断优先于解码**：打开前按 tag/stride 校验每个通道长度；记录区不足以容纳声明扫描数
   时抛 `FormatError`，不要走到“能从别的通道取轴”的路径。
2. **空采集守卫对真实 fixture 生效**：通道解码 0 峰不是合法空采集；不得用另一通道顶替。
3. **失败聚合**：多后端失败时聚合全部原因（openaraw + rainbow），保留原始异常链，
   禁止静默回退到空迭代。
4. **长度字段先上限检查再分配**：点计数、段计数等未信长度先与文件体/内存上界比对，
   拒绝负数与超大值，避免 OOM。
5. **数值边界**：仅校验有限值；负强度、负 m/z 分开口径（强度保留，m/z 拒绝负值）。
6. **元数据可审计**：通道列表、扫描类型、监控过滤、索引来源、是否部分解码都写入
   `RunMetadata.extra` 与谱图 `metadata`，便于事后核对是否发生过滤/降级。

## 10. 未覆盖与边界

- 外部 fixture（yellow/silver/green/cyan/magenta）未入库；相关结论为合成边界 + 文档证据，
  端到端核对待样本根可用后执行。
- profile 压缩变体（LZF/RLE）在本套件未做压缩层攻击；legacy `.ms` GC/LC 计数变体、
  未知扫描类型码的降级路径未穷尽。
- 写回路径（mzML/ABF/text）不在本红队范围；另见 `tests/test_redteam_writers.py`（当前
  由其他 worker 编辑，存在语法错误，全量 collection 需 `--ignore`）。
- 本报告只基于公开源码、文档与已提交 fixture；不涉及绕过许可证或 DRM。

## 11. 修复后重跑记录

| 日期 | 命令 | 结果 | 备注 |
| --- | --- | --- | --- |
| 2026-12-17 | `python -m pytest tests/test_redteam_binary.py -q` | 46 passed, 1 failed（G2） | 基线；G1 已闭合 |
|  |  |  | 实现方修复 G2 后回填 |

## 12. 证据来源

- rainbow 仓库：https://github.com/evanyeyeye/rainbow
- rainbow chemstation：https://raw.githubusercontent.com/evanyeyeye/rainbow/main/rainbow/agilent/chemstation.py
- rainbow masshunter：https://raw.githubusercontent.com/evanyeyeye/rainbow/main/rainbow/agilent/masshunter.py
- OpenReadout：https://github.com/openreadout/openreadout
- OpenReadout layout：https://raw.githubusercontent.com/openreadout/openreadout/main/crates/openreadout-agilent-ms/src/layout.rs
- OpenReadout chem header：https://raw.githubusercontent.com/openreadout/openreadout/main/crates/openreadout-agilent-ms/src/chem_header.rs
- OpenARaw MSScan：https://sigilweaver.app/openaraw/docs/format/msscan
- PRONOM fmt/2101：https://pronom.nationalarchives.gov.uk/fmt/2101
- ProteoWizard 邮件列表（legacy `.ms` 讨论）：https://sourceforge.net/p/proteowizard/mailman/proteowizard-support/thread/CACGwobmdcpCsEN6gZiAo8r_5xSokEJ5yjqeFqGha6s6LOzEYiA@mail.gmail.com/
- 第一阶段逆向报告：`<workspace-artifact>`
