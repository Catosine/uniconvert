# 辅助色谱通道写出边界审计（真实 standalone .ch/.uv × DAD-only bundle）

- 审计日期：2026-12-17
- 仓库：`uniconvert-public`（`<workspace-root>/uniconvert-public`，HEAD `9a14151`）
- 归属文件：本报告 `docs/AUXILIARY_WRITER_BOUNDARY.md`、证据 JSON `artifacts/verification/auxiliary_writer_boundary.json`、可复现脚本 `scripts/verify_auxiliary_writer_boundary.py`
- 审计对象：`agilent_raw.convert` 对非 MS 辅助通道（UV/DAD/ELSD/模拟通道）的分类拒绝、partial 清理、ABF 通道导出与元数据保留
- 证据级别：**Linux 隔离 venv 实跑**（wheel 安装）；输入为共享语料中的真实 `.ch` / `.uv` / `.cg` / `.D` bundle，非合成数据

## 1. 结论摘要

| 指标 | 值 |
| --- | --- |
| 检查总数 | 11 |
| 通过 | 11 |
| 失败 | 0 |
| 转换用例总数 | 27 |
| 分类拒绝且无残留 | 25 |
| 转换成功（单通道 ABF） | 2 |
| 新缺陷 | 0 |

辅助通道不会被伪装成 MS 谱进入 mzML/MS1/MS2/MGF/MSP/CSV：所有辅助输入在这些谱导向目标上被 `FormatError: Acquisition contains no mass spectra` 拒绝，目标文件、sidecar 与 staged `.partial` 均无残留。ABF 是唯一通道导向的目标：两条均匀网格的单通道（UV `.ch`、ELSD 模拟 `.CH`）经 pyabf 回读峰点数与时间轴一致；三个多通道 bundle 受 ABF1 16 通道上限拒绝，同样无残留。MS 对照组 `amber.D` 可正常写出 500 条谱，说明拒绝是基于内容的，不是一刀切。

记录到 1 项**元数据保留观察**（非崩溃、非新缺陷）：通道检测器标签、信号名、方法、波长、原生文件名在 ABF sidecar 中未保留，仅留在读取器侧 `Chromatogram.metadata`。

## 2. 执行环境（隔离 venv 实测）

| 项 | 值 |
| --- | --- |
| 解释器 | Python 3.12.11（Linux x86_64） |
| 隔离环境 | `<scratch>/aux_boundary_venv` |
| 安装方式 | 仓库源码构建 wheel 装入隔离 venv；运行时导入 site-packages 中的包，非 `src/` 直连 |
| agilent-raw | 0.1.0 |
| numpy | 2.5.5（新 venv 解析；基础开发环境为 1.26.4） |
| rainbow-api | 1.10.0 |
| pyabf | 2.3.8 |
| openaraw | 2.0.0 |
| lxml | 6.2.1 |
| 语料根 | `<external-samples-root>` |
| 审计耗时 | 8.0 s（JSON `elapsed_seconds`） |

## 3. 样本矩阵（真实语料）

| 编号 | 输入 | 角色 | 读取路由 | MS 谱数 | 色谱通道数 |
| --- | --- | --- | --- | ---: | ---: |
| brown_d | `brown.D/` | ChemStation 辅助 bundle（loose `.ch`/`.uv`） | auxiliary | 0 | 216 |
| bronze_d | `bronze.D/` | DAD-only AcqData bundle（`.cg/.sp/.cd/.sd`） | auxiliary | 0 | 186 |
| brown_ch | `brown.D/dad1A.ch` | standalone UV `.ch` | auxiliary | 0 | 1 |
| orange_ch | `orange.D/ADC1A.CH` | standalone 模拟 `.CH`（ELSD） | auxiliary | 0 | 1 |
| brown_uv | `brown.D/dad1.uv` | standalone UV 光谱立方体 `.uv` | auxiliary | 0 | 211 |
| bronze_cg | `bronze.D/AcqData/DAD1.cg` | loose `.cg`（既有后缀边界） | —（构造器拒绝） | — | — |
| amber_d | `amber.D/` | MS 对照组 | masshunter_openaraw | 500 | 0 |

通道元数据采样（读取器侧）：UV 通道 `kind=UV`、携带波长与检测器；ELSD 通道 `kind=other`、`wavelength=None`、`detector=ELSD`。通道对象属性中不存在 `mz_array`。

## 4. 检查结果总览

| 类别 | 检查数 | 通过 | 失败 | 编号 |
| --- | ---: | ---: | ---: | --- |
| reader-context（分类/伪装防护） | 3 | 3 | 0 | R-01 ~ R-03 |
| ms-format-rejection（谱导向格式拒绝） | 2 | 2 | 0 | J-01, J-02 |
| abf-roundtrip（单通道回读） | 1 | 1 | 0 | A-01 |
| control（MS 对照） | 2 | 2 | 0 | A-06, A-07 |
| metadata-retention（元数据保留） | 2 | 2 | 0 | M-01, M-02 |
| text-csv-boundary（文本/CSV 边界） | 1 | 1 | 0 | M-03 |
| **合计** | **11** | **11** | **0** | — |

转换用例分布（27）：

| 输出路径 | 拒绝清理 | 转换成功 |
| --- | ---: | ---: |
| MS 导向（mzml / ms1 / csv × 5 辅助样本） | 15 | 0 |
| MS 导向补充（mgf / ms2 / msp × brown_d、brown_ch） | 6 | 0 |
| loose `.cg` → mzml（既有边界） | 1 | 0 |
| ABF 多通道 bundle（brown_d / bronze_d / brown_uv） | 3 | 0 |
| ABF 单通道（brown_ch / orange_ch） | 0 | 2 |

## 5. 分项验证

### 5.1 分类与“谱伪装”防护（R-01 ~ R-03）

- **R-01**：五个辅助输入路由到 `auxiliary`；`amber.D` 路由到 `masshunter_openaraw`。
- **R-02**：辅助输入 `iter_spectra()` 全部为 0；对照组 500 条谱。
- **R-03**：抽样的色谱通道对象均无 `mz_array` 属性——色谱通道在模型层没有 m/z 峰列表字段，不能被当作 MS 谱序列化。

### 5.2 谱导向格式拒绝矩阵（J-01, J-02）

对 5 个辅助样本跑 `mzml` / `ms1` / `csv`，并对 `brown.D` 与 `dad1A.ch` 补充 `mgf` / `ms2` / `msp`：

- 22 个 MS 导向用例全部抛 `FormatError: Acquisition contains no mass spectra`。
- 拒绝后：目标文件不存在、`.json` sidecar 不存在、staging 目录无 `.{dest}.*.partial` 残留。
- `bronze_cg`（loose `.cg`）抛 `UnsupportedFormatError: not an auxiliary channel file … expected a .ch/.uv file or a .d directory`，同样无残留；这是既有后缀边界（见第 7 节），不计为新缺陷。

### 5.3 ABF 边界（A-01, A-07 对照）

**单通道转换成功并经 pyabf 回读：**

| 通道 | 源点数 | 时间范围 (s) | 中位 dt (s) | 类别 | 单位 | pyabf 通道标签 | 量化最大误差 | 截断点 |
| --- | ---: | ---: | ---: | --- | --- | --- | ---: | ---: |
| `dad1A.ch`（UV 254 nm） | 1351 | -2.25 → 537.75 | 0.400 | UV | mAU | `dad1A.ch (mAU)` | 0.01526 | 0 |
| `ADC1A.CH`（ELSD） | 1787 | 0.017 → 178.617 | 0.100 | other | mAU | `ADC1A.CH (mAU)` | 0.00153 | 0 |

两条通道：pyabf 回读 `sweepPointCount` 与 sidecar `source_points` 一致；时间轴未重采样（`target_points == source_points`，`edge_hold=false`，`oversampled=false`）；sidecar `lossy=true` 表示 ABF int16 量化本身被计为有损，时间网格保持原始采样。

**多通道 bundle 拒绝：**

| 输入 | 通道数 | 拒绝原因 |
| --- | ---: | --- |
| `brown.D` | 216 | `FormatError: ABF1 supports at most 16 ADC channels; received 216.` |
| `bronze.D` | 186 | `FormatError: ABF1 supports at most 16 ADC channels; received 186.` |
| `dad1.uv` | 211 | `FormatError: ABF1 supports at most 16 ADC channels; received 211.` |

三者均无目标文件、sidecar 或 partial 残留。

### 5.4 时间轴与通道元数据保留（M-01 ~ M-03）

**ABF sidecar 保留的字段**（每条通道）：`id`、`kind`、`unit`、`source_points`、`source_start`、`source_end`、`source_dt_median`、`target_points`、`edge_hold`、`oversampled`、`clipped_samples`、`max_abs_quantization_error`、`near_zero_rounding_count`。时间轴起点、终点、采样间隔在 sidecar 中可核对。

**未带入 ABF 容器的源元数据**（留在读取器侧 `Chromatogram.metadata`）：`detector`（UV / ELSD）、`signal`（原始通道信号名）、`method`（方法文件名）、`wavelengths`、`native_file`、`native_metadata`、立方体通道的 `channel_label`。ABF1 格式本身没有波长/检测器字段；sidecar 的 `channels[]` 块当前也未补齐这些字段。

**文本/CSV 路径（M-03）**：静态扫描 `writers/text.py`，未引用 `iter_chromatograms` 或 `Chromatogram`——MS1/MS2/CSV/MGF/MSP 文本写入器只消费谱列表。辅助通道没有纯文本导出路径；辅助输入到 CSV 走谱列表分支，空谱在提交前被拒绝，不会产出只有表头的 CSV，也不会把色谱时间轴/通道元数据写进文本表。

### 5.5 对照组

- **A-06**：`amber.D` → mzML 提交 500 条谱，与读取器谱数一致；拒绝边界按内容生效。
- **A-07**：`amber.D` → ABF 走“谱派生 TIC 回退”路径，严格模式下 MS 扫描时间网格非等距（最大 dt 偏差 0.5 s，中位 dt 0.499 s），抛 `FormatError: ABF channel TIC time grid is not equally spaced …`。这是 MS/TIC 路径行为，不属于辅助通道边界；需要插值时可走 `resample=True` 的有损 ABF。

## 6. 观察、限制与未覆盖项

1. **元数据保留缺口（观察，非缺陷）**：检测器标签、信号名、方法、波长、原生文件名不进入 ABF sidecar。若下游需要追踪通道来源，建议在 sidecar `channels[]` 中补充这些字符串字段。
2. **`lossy=true` 语义**：即使未重采样，ABF int16 量化也被 sidecar 标记为 `lossy`；本审计以量化误差（0.01526 / 0.00153）与零截断点佐证回读保真度。
3. **pyabf 采样率近似**：pyabf `sampleRate` 为整数 Hz 近似（2.5 Hz 记为 2 Hz，10.0 Hz 记为 10 Hz）；真实网格以 sidecar `source_dt_median` / `target_grid.delta_t` 为准。
4. **未覆盖降级路径**：多通道 bundle 与非均匀 TIC 未尝试 `resample=True` 插值导出；resample 行为由既有 ABF 写入器测试覆盖。
5. **纯文本通道导出缺失**：辅助通道目前只有 ABF 一个容器目标；CSV/文本无色谱通道表格式。
6. **读者级比对不在本审计**：路由正确性、通道计数、与 rainbow 原生解码的逐点一致性归既有 pytest 套件与 `auxiliary_case_audit.json`（23 项通过、4 项既有边界），本审计只在转换/写出层核对分类、清理与元数据流向。

## 7. 与既有测试和审计的边界

- `tests/test_mzml_writer.py`（writer32，32 用例）：mzML 写出矩阵、守卫、转义、流归属。
- `tests/test_redteam_writers.py`（50 用例）与 `tests/test_redteam_core.py`（55 用例）：写入器对抗、双读取器往返。
- `tests/test_auxiliary*.py`、`tests/test_standalone_channels.py`、`tests/test_registry_real_layouts.py` 与 `artifacts/verification/auxiliary_case_audit.json`：读取器路由、通道解码、rainbow oracle 比对、后缀边界 B1/B2/B3/B4。

本审计新增的是上述未承担的**写出层**维度：真实辅助输入到六种谱导向格式的分类拒绝与 partial/sidecar 清理、真实单通道 ABF 的 pyabf 回读与网格核对、多通道 ABF 上限拒绝、ABF sidecar 元数据保留/丢失清单、文本/CSV 无色谱消费路径的静态确认。未重复既有用例的计数与 oracle 点值。

## 8. 本地复现

```bash
# 1. 隔离 venv 与依赖
python3 -m venv <scratch>/aux_boundary_venv
<scratch>/aux_boundary_venv/bin/python -m pip install --upgrade pip
cd <workspace-root>/uniconvert-public
<scratch>/aux_boundary_venv/bin/pip wheel . --no-deps -w <scratch>/aux_audit_wheels
<scratch>/aux_boundary_venv/bin/pip install <scratch>/aux_audit_wheels/agilent_raw-0.1.0-py3-none-any.whl \
    "rainbow-api>=1.10" "pyabf>=2.3" "openaraw>=2.0" "lxml>=5.0"

# 2. 运行边界审计（staging 在 <scratch>/aux_boundary_out，每次运行清空）
<scratch>/aux_boundary_venv/bin/python scripts/verify_auxiliary_writer_boundary.py
```

产物：`artifacts/verification/auxiliary_writer_boundary.json`（环境版本、逐用例异常与残留扫描、ABF 回读与 sidecar 证据、元数据保留清单、备注）。退出码 0 表示检查全部通过且无缺陷用例；非 0 时失败明细见 JSON `checks[*].status == "fail"` 与 `defects[]`。

## 9. 变更约束留档

- 本次审计未编辑 `src/` 下任何源码；wheel 构建产生的 `build/`、`*.egg-info` 缓存已清理。工作树中 `src/` 既有的未提交改动属于其他并行工作，不在本审计范围内。
- 未执行任何 remote 操作（无 fetch / push / PR）。
- 未提交 commit；本审计新增文件仅为本报告、证据 JSON 与复现脚本。
