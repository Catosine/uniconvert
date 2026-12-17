# green.D 全量单文件 mzML 独立回读（GREEN FULL MZML READBACK）

- 生成时间：2026-12-17T21:29:09+0800
- 检出路径：`<workspace-root>/uniconvert-public`（公开发布包克隆工作树）
- Git HEAD：`9a6472fa212ecfef7484025acdc3e6e13b263c9d`
- 样本路径：`<external-samples-root>/green.D`（仓库外固定大样本，未纳入默认测试套件）
- 结构化原始记录：`artifacts/verification/green_full_mzml_readback.json`
- 复跑脚本：`scripts/verify_green_full_mzml.py`
- 派生信号工作目录：`artifacts/verification/green_full_mzml_work/`（被 gitignore / 本地 exclude 覆盖，不入库）

> 本报告关闭此前 green 全量 mzML 探测遗留的回读缺口。运行未修改 `src/`、`tests/`，未执行 commit，未触碰 remote；工作区中其他既有的未提交改动与本次任务无关，保持原样未动。

## 1. 结论（先读）

- 四条 ChemStation MS 通道（MSD1–4.MS，全部 SIM / monitoring）合并为**一个单文件 mzML**，经 **pyteomics 5.0.2 流式逐谱回读**：**587,680** 张谱、**587,680** 个峰全部读回，与源基线和既有标定参考逐一一致。
- **9 项检查全部通过，0 失败**；谱头 `spectrumList count` 与流式实读计数一致；所有 m/z、强度均为有限值，无负 m/z，数组长度成对，无缺失 RT / 谱图 id。
- 每通道 12 张、共 **48 张**抽样谱图做逐点比对（m/z、强度、RT、谱图 id / 通道前缀），**48/48 一致，0 不符**。
- 派生 mzML 体积 **1,118,127,353 字节（约 1.04 GiB）**；本次未发现磁盘上留存的既有派生 mzML，文件由当前工作树 writer 重新生成。

### 1.1 与此前边界探测的关系

`docs/GREEN_EXPORT_RESOURCE.md` §3.2 的全量 mzML 边界探测只记录了体积（1,118,127,410 字节）与谱数（587,680），独立回读在当次会话内**未完成**（`not_completed_in_session`，`mzml_green_validated = false`）。本次在同一 bundle 上用当前 writer 重新生成（1,118,127,353 字节，与旧探测相差 57 字节，属两次工作树 / 快照差异，不作内容差异解读），并完成了端到端流式回读。

## 2. 环境与依赖

| 项 | 值 |
|---|---|
| Python | 3.12.11 |
| 平台 | Linux-6.6.95.bck.4-rc6-amd64-x86_64-with-glibc2.35 |
| NumPy | 1.26.4 |
| pyteomics | 5.0.2（mzML 独立回读读者） |
| pymzML | 2.6.1（版本备查，本次回读未使用） |
| psutil | 7.2.2 |

运行方式：`PYTHONPATH=src python3 scripts/verify_green_full_mzml.py`。原始 stdout 日志在清理派生物时删除且无法恢复，因此本报告不把单次墙钟耗时/RSS作为带完整日志的发布性能证据；数值仅保留为探索性观测，复跑以上述脚本与标量JSON为准。源读取器 `chemstation_ms`（LC-MS 变体）；mzML 写入走 `agilent_raw.convert`，writer 默认 **64 位浮点、zlib 压缩**。

采集元数据（读取器自文件头解析）：仪器 `LCMSC306.`；采集时间 `3 Feb 22  11:22 am -0500`；读取器 `agilent_chemstation_ms`。

## 3. 方法与口径

1. **定位既有产物**：先查 `GREEN_MZML_PATH` 环境变量，再查 gitignored 工作目录；均未找到既有派生 mzML，遂用当前 writer 经 `convert(green.D, out, "mzml", writer_options={"overwrite": True})` 生成。
2. **源基线**：用项目自身读取器重新打开 `green.D`，逐谱统计每通道扫描数、峰数、RT 区间，并按通道抽取首、末与均匀间隔共 12 张样本谱图留存源数值。
3. **独立回读**：pyteomics `mzml.read` 流式逐谱解码，不回存谱图数组；统计总扫描 / 峰数、有限性、负 m/z、数组配对、RT / id 完整性，并按全局序号对齐抽样谱图。
4. **比对基准**：回读计数 / 区间同时对源基线与锁定参考标量（`green-chemstation-multi-ms`）核对。

容差（64 位浮点 mzML 数组）：m/z `atol=1e-6, rtol=2e-5`；强度 `rtol=1e-5`；RT `atol=1e-6 s`。

## 4. 源基线与参考标定

| 通道 | 扫描数 | 峰数 | RT 起 (s) | RT 止 (s) | 采集模式 |
|---|---:|---:|---:|---:|---|
| MSD1.MS | 147,192 | 147,192 | 2.835 | 8861.585 | SIM |
| MSD2.MS | 147,217 | 147,217 | 2.848 | 8863.105 | SIM |
| MSD3.MS | 147,251 | 147,251 | 2.860 | 8865.168 | SIM |
| MSD4.MS | 146,020 | 146,020 | 64.273 | 8869.644 | SIM |
| **合计** | **587,680** | **587,680** | — | — | — |

源基线重读数与锁定参考标量逐通道精确一致。MS 通道字节合计 18,808,776（17.94 MiB）；`DAD1.UV` 辅助紫外通道不参与本次质谱导出。

## 5. 派生 mzML 与资源记录

| 项 | 观测值 |
|---|---:|
| 产物路径（仓库相对） | `artifacts/verification/green_full_mzml_work/green_full.mzML` |
| 产物字节 | 1,118,127,353（约 1.04 GiB） |
| 写入谱数 | 587,680 |
| SHA-256 | `e1a1c1d8e3dc774fa47a49064b0ca850be14d0c96f934c8d7d1a3022ea4f4af5` |
| 生成耗时 | 267.335 s |
| 生成 RSS 后 | 31.164 MiB |
| 进程 RSS 高水位（`ru_maxrss` 回退） | 188.805 MiB |
| 摘要 SHA-256 计算耗时 | 10.509 s |

### 5.1 分阶段资源与耗时

| 阶段 | 耗时 (s) | RSS 前 (MiB) | RSS 后 (MiB) | 高水位 RSS (MiB) |
|---|---:|---:|---:|---:|
| 源基线读取（项目读取器） | 87.223 | 20.398 | 169.523 | 187.273 |
| mzML 生成（当前 writer，流式） | 267.335 | 24.164 | 31.164 | 188.805 |
| 产物 SHA-256（分块） | 10.509 | — | — | — |
| pyteomics 流式回读 | 444.502 | 69.574 | 158.074 | 188.805 |
| **合计** | **809.569** | — | — | — |

资源口径：RSS 为整进程口径（解释器、NumPy、读取器 / 写入器与本测量各阶段合计），不能归因到单一后端或通道；`ru_maxrss` 为内核整进程高水位回退。回读遍只保留 48 张抽样谱图，其余谱图随流释放。本机为 2 vCPU 共享环境，墙钟时间受并发负载与页缓存影响，**不是稳定基线，也不用于跨后端倍率比较**。

## 6. 回读结果

### 6.1 全局计数与有限性

| 指标 | 回读值 |
|---|---:|
| 流式扫描数 | 587,680 |
| 流式峰数 | 587,680 |
| 谱头声明谱数 | 587,680 |
| 非有限 m/z | 0 |
| 非有限强度 | 0 |
| 负 m/z | 0 |
| 数组长度不配对 | 0 |
| 缺失 RT | 0 |
| 缺失谱图 id | 0 |

### 6.2 逐通道回读映射

| 通道 | 回读扫描 | 回读峰 | RT 起 (s) | RT 止 (s) | 计数 / RT 对齐 |
|---|---:|---:|---:|---:|---|
| MSD1.MS | 147,192 | 147,192 | 2.835 | 8861.585 | ✓ |
| MSD2.MS | 147,217 | 147,217 | 2.848 | 8863.105 | ✓ |
| MSD3.MS | 147,251 | 147,251 | 2.860 | 8865.168 | ✓ |
| MSD4.MS | 146,020 | 146,020 | 64.273 | 8869.644 | ✓ |

通道归属由谱图 id 前缀（`<通道文件名>:<通道内序号>`）保留；回读通道计数与源基线、参考标量一致。

### 6.3 抽样逐点比对

- 抽样：每通道首、末与 10 个均匀间隔点，共 48 张；逐点核对 m/z、强度、RT、谱图 id 与通道前缀。
- 结果：**48/48 一致，不符明细为空**。抽样数值（源 vs 回读）见 JSON `comparison.sample_records`。
- 本 bundle 每扫描 1 个峰（centroid / SIM），峰数与扫描数同量级；不同口径之间不做峰速率比较。

### 6.4 检查汇总

| # | 检查 | 状态 | 要点 |
|---:|---|---|---|
| 1 | `total_scans_vs_source` | pass | 回读扫描数 = 源基线 587,680 |
| 2 | `total_peaks_vs_source` | pass | 回读峰数 = 源基线 587,680 |
| 3 | `total_scans_vs_reference` | pass | 回读扫描数 = 参考标量 587,680 |
| 4 | `total_peaks_vs_reference` | pass | 回读峰数 = 参考标量 587,680 |
| 5 | `header_count_match` | pass | 谱头声明数 = 流式实读数 |
| 6 | `per_channel_counts_rt` | pass | 四通道计数 / RT 区间对齐源基线与参考 |
| 7 | `finite_values` | pass | 有限值、无负 m/z、数组配对 |
| 8 | `rt_and_id_present` | pass | 每张谱均有 id 与 RT |
| 9 | `sampled_pointwise` | pass | 48/48 抽样逐点一致 |

汇总：`checks_total=9`，`checks_passed=9`，`checks_failed=0`，`independent_readback_complete=true`。

## 7. 边界与未外推（必读）

- **same-backend 回读不等于科学正确性。** mzML 由第三方解析器 pyteomics 独立解码，但源基线是项目**自身读取器**——即 writer 消费的同一后端。逐点一致只证明在该 bundle 上的 **writer/reader 往返保真**；它**不是**对仪器原始测量值、定量精度、质量校准或科学正确性的独立证明，也未与厂商库、第二后端或独立真值对照。
- 证据仅覆盖 `green.D` 这一固定大样本的四条 SIM 通道；不代表其他 Agilent 变体、全扫描 / MS/MS 采集或其他格式同样通过。
- 未报告任何跨后端倍率或提速结论；本次耗时为共享主机上的单次墙钟观测，散布受并发调度与页缓存影响。
- mzML 为 64 位浮点、zlib 压缩；本批未校验受控词表之外的谱窗口、隔离宽度、活化方法等元数据语义（SIM 通道无 MS/MS 前体）。
- `DAD1.UV` 辅助紫外通道未导出为质谱谱图。

## 8. 约束声明

- 未修改 `src/`、`tests/`、`scripts/` 下既有文件（本次仅新增本脚本、本文档与标量 JSON）；未添加、删除或推送 remote 引用；未执行 `git commit`。
- 派生 mzML 留在被忽略的工作目录（`.gitignore` 的 `artifacts/**/*.mzML` 与本地 exclude 的 `artifacts/verification/green_full_mzml_work/` 双重覆盖）；入库证据仅为本报告与标量 JSON，大文件不入库、不 push。
- JSON 记录运行时工作树状态；HEAD 与既有未提交改动归属见第 0 节说明，本次任务不替其他既有改动背书。
