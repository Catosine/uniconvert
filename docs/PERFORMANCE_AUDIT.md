# 性能公平性红队审计（PERFORMANCE_AUDIT）

- 审查角色：独立性能红队，与性能实现 Agent 完全分离。
- 拥有的文件：`tests/test_performance_fairness.py`、本文件 `docs/PERFORMANCE_AUDIT.md`。
- 未改动：`benchmarks/bench_decode.py`、`benchmarks/bench_write.py`、`src/` 下任何实现，也未改动其他 worker 的测试与文档。
- 审查日期：2026-12-17（Asia/Shanghai）。仓库处于并行开发中，测试计数随提交变化；下文数字均为本次评审窗口内当次实测，复核时必须重跑。

## 0. 结论先行

1. **当前数据不足以支撑任何跨后端吞吐倍率结论。** 语料内没有任何一个样本存在三个后端都可解码、且峰口径一致的可比结果；唯一可同数据比较的 orange.D 是单小 fixture、warm cache、亚秒级读数，三轮 e2e 比值在约 1.3× 到 3.0× 之间摆动，不稳定。
2. **100× 仍是远期 stretch，不是承诺，也没有测量基线。** 仓库文档中所有 “100×” 字样均处于 stretch / 未测量 / 不得承诺的语境；本红队未发现已登记的 100× 宣称（测试 FF-13 锁定该规则）。
3. **四类公平性缺口仍开放（已用 xfail 用例钉住）：** 冷缓存标签冒充实测（FF-04）、零扫描被记为成功（FF-05）、auto 回退委派后端不可观测（FF-07）、RSS 高水位归因错误（FF-10）；另有 AcqData 源字节记账为 0（FF-16）。
4. **解码正确性尚未闭环，性能头条必须后置。** golden 不变量仍有开放 blocker（B02/B03/B08/B09/B10/B14/B16/B17 等）。在这些关闭前，任何“更快”的数字都可能建立在漏扫描、错序或截断被放行的样本上。
5. **amber 证据的有效范围有限，不能外推。** 它只证明：rainbow 适配器对同一 rainbow 包的数组透明、mzML 写出相对这批内存数组无损回读。它**没有**验证 openaraw 轮子解码器、ChemStation 自研解码器，也没有覆盖 centroid / SIM / ICP-MS / LZF 等其他变体（见 §5）。

## 1. 审查环境与复现命令

| 项 | 值 | 来源 |
| --- | --- | --- |
| 操作系统 | Linux 6.6.95 x86_64, glibc 2.35 | `platform.platform()` |
| Python | 3.12.11 | `sys.version` |
| NumPy | 1.26.4 | `np.__version__` |
| pytest | 9.2.0 | `pip list` |
| psutil | 7.2.2 | `pip list` |
| rainbow-api | 1.10.0 | `pip list` |
| openaraw | 2.0.0 | `pip list` |
| python-lzf | 0.2.6 | `pip list` |
| pyteomics | 5.0.2；pymzml 2.6.1 | `pip list` |
| CPU | 2 vCPU | `psutil.cpu_count()` |
| 外部语料 | `/tmp/agilent-rainbow-verify/tests/inputs`（rainbow 公开测试语料挂载） | 目录列举 |

复现本红队测试：

```bash
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
PYTHONPATH=src python -m pytest tests/test_performance_fairness.py -q -rx
```

当次结果：**17 passed, 1 skipped, 4 xfailed**（4 个 xfail 对应 §4 中仍开放的缺口）。

全量套件当次结果（并行工作树，仅供基线参考，失败归属其他方向）：**14 failed, 704 passed, 5 skipped, 9 xfailed, 1 xpassed**（136.93 s）。

## 2. 实测后端矩阵（本次评审当次跑）

驱动方式：直接调用 `bench_decode.run_decode_backend(backend, path, dataset, runs=1)`，逐样本逐后端记录状态 / 扫描数 / 峰数 / 峰口径。样本来自挂载的公开语料与已提交 fixture（二者 amber/orange/copper/gold 字节一致，已核对 md5/sha256）。

| 样本 | 家族 | agilent（契约读取器） | rainbow 1.10.0 | openaraw 2.0.0 |
| --- | --- | --- | --- | --- |
| `orange.D` | ChemStation LC-MS | ok · 469 扫描 · 282,512 峰 · raw-pairs | ok · 469 扫描 · 248,409 峰 · binned-grid-nonzero | blocked：`AcqData directory not found`（格式范围不匹配） |
| `yellow.D` | ChemStation GC-MS（Scan+SIM 交织） | ok · 2,616 扫描 · 262,711 峰 | ok · 2,616 扫描 · 199,599 峰 · binned | blocked：`Cannot determine record stride for payload len 481344` |
| `amber.D` | MassHunter HRMS profile | ok · 500 扫描 · 103,000 峰；**委派后端 = rainbow** | ok · **0 扫描 · 0 峰**（默认 `rb.read()` 未返回 MS datafile） | blocked：`Cannot determine record stride for payload len 96000` |
| `cyan.D` | MassHunter profile | ok · 3 扫描 · 315,456 峰 | ok · 0 扫描 · 0 峰 | blocked：stride 576 |
| `magenta.D` | MassHunter profile（LZF） | ok · 3 扫描 · 382,848 峰 | ok · 0 扫描 · 0 峰 | blocked：`LZF: invalid back reference` |
| `silver.D` | MassHunter ICP-MS | ok · 1,861 扫描 · 3,722 峰 | ok · 0 扫描 · 0 峰 | blocked：stride 253096 |
| `copper.D` | MassHunter centroid | ok · 3 扫描 · 224,889 峰 | ok · 0 扫描 · 0 峰 | blocked：stride 1024 |
| `gold.D` | MassHunter centroid | ok · 3 扫描 · 224,889 峰 | ok · 0 扫描 · 0 峰 | blocked：stride 768 |
| `green.D` | ChemStation 多记录（4 通道） | ok · 587,680 扫描 · 587,680 峰 | ok · 587,680 扫描 · 587,680 峰 · binned | blocked：`AcqData directory not found` |

矩阵读出的关键事实：

- **openaraw 在本语料零个可比 ok 样本**：AcqData 样本全部 stride/LZF 失败，ChemStation 样本不在其格式范围。没有任何样本能做三后端同口径对比。
- **rainbow 跑 MassHunter AcqData 时返回空 datafile 列表**（amber/cyan/magenta/silver/copper/gold 均 0 扫描），但状态记为 `ok`。原因：bench 的 `_run_rainbow` 用默认 `rb.read(path)`，未传 `hrms=True`/`centroid=True`，也没有走内部适配器使用的 `file.scan(i)` 逐扫描轴；对这些布局共享 `ylabels`/`data` 取不到 MS 行。
- **agilent 在 AcqData 上是适配器，不是独立解码器**：registry 默认 `backend='auto'`，先试 openaraw 轮子，失败回退 rainbow。amber 上当次实测 `reader.backend_name == "rainbow"`（openaraw stride 失败后回退）。
- 峰数在 raw-pairs 与 binned-grid-nonzero 两种口径下天然不可比（orange 282,512 vs 248,409；yellow 262,711 vs 199,599）。
- green 的 agilent 峰数 = 扫描数（每扫描 1 峰）、copper/gold “3 扫描 / 224,889 峰” 等形态异常，归属开放正确性 blocker B02/B03，本审计不把这些峰数当作有效吞吐基数。

## 3. 同一 fixture、三轮读数的不稳定性（orange.D）

| 来源 | agilent e2e s | rainbow e2e s | 备注 |
| --- | --- | --- | --- |
| `artifacts/verification/bench_orange_20261217.json` | 0.1102 | 0.1399 | `--runs 1`，warm |
| `benchmarks/README.md` §4.1 登记 | 0.232 | 0.627 | 另一轮读数，文档标注 ≈2.7× |
| 本次评审（`--runs 3` 中位数） | 0.1736 | 0.5294 | agilent decode 三轮 0.1305 / 0.1608 / 0.2131 |

- 同一小 fixture、同一机器，e2e 比值在约 **1.3×–3.0×** 之间摆动；decode 阶段单轮抖动可达 ±30% 以上。
- rainbow 的 `decode_s`（稠密网格在 `read()` 阶段已构建）与 agilent 不可比；`stage_separable=false` 已标注，但解码单列速率仍被写进报告字段与文档表格。
- 结论：当前只能登记“单 fixture、warm、单次/少次”的区间读数，不能登记稳定基线，更不能外推跨样本倍率。

## 4. 逐条攻击发现

状态图例：✅ 规则已被当前测试锁定且当次通过；🟡 部分到位、仍有残留；🔴 开放缺口（测试 xfail 钉住）。

### FF-01 合成数据与真实数据隔离 — ✅
- 事实：`run_synthetic` 条目 `provisional=True`，独立在报告 `synthetic` 段，不进入 `real` 段；`source_bytes = peaks*16` 为虚构内部记账。
- 残留：合成条目的 `source_mb_per_s` 仅作管线自测，不得引用为厂商文件吞吐。
- 测试：`test_synthetic_section_is_provisional_and_kept_separate`、`test_real_report_never_carries_provisional_synthetic_entry`。

### FF-02 不同扫描/峰集合被当作同一工作量 — 🟡
- 问题：raw-pairs 与 1-Da 分箱非零峰两种口径峰数不同；bench 虽记录 `peak_basis`，但 `peaks_per_s` / `peaks_per_s_e2e` 对两种口径都照常输出，文档/验收表格仍把 rainbow 解码峰速率（约 20.9M 峰/s）与 agilent（约 4.22M 峰/s）并列。
- 规则：跨口径不得出峰速率倍率；同数据集同口径下只允许比较扫描数与 e2e 时间；扫描集合必须先一致。
- 通道口径另有 B09/B10：yellow 的 Scan/SIM 语义过滤未在 bench 层对齐。
- 测试：`test_fair_ratio_withheld_across_peak_basis`、`test_fair_ratio_comparable_only_when_bases_match`、`test_orange_scan_count_and_rt_range_match_across_backends`。

### FF-03 OpenARaw 失败样本的计数处理 — ✅（记账层面）
- 事实：阻塞/失败后端状态为 `blocked`/`error`，扫描、峰、速率字段为 `null`，保留人类可读原因；manifest 中标 `fails` 的条目必须带 detail，不得记为通过。
- 残留：报告没有一个显式“可比后端集合”视图，读者需要自行从 `blocked` 段排除被阻塞后端，避免把缺测当作落后。
- 测试：`test_openaraw_blocked_samples_carry_null_metrics_and_reason`、`test_manifest_does_not_pin_failing_backend_as_pass`。

### FF-04 冷/暖缓存混淆 — 🔴
- 问题：CLI 接受 `--cache cold`，但代码路径中没有任何 `/proc/sys/vm/drop_caches` 动作；`cache` 字段只是把命令行标签回写进报告。所有计时都在页缓存命中的暖状态下进行；同进程内多次重复复用缓存页，后端按 agilent→rainbow→openaraw 顺序执行，后排后端受益于前排预热。
- 要求：没有 root 丢缓存步骤时，冷缓存必须记为“不可用/未测量”，不得回写一个 `cold` 标签冒充实测冷读数。
- 测试：`test_cold_cache_run_is_marked_unavailable_not_timed`（xfail，缺口 FF-04）。

### FF-05 零扫描被记为成功 / 验证被绕过 — 🔴
- 问题：MassHunter AcqData 上 rainbow 默认读取返回空 datafile 列表，结果 `status=ok, scans=0, peaks=0, decode_s≈0`。一个承载 MS 二进制的样本解出 0 扫描属于解码失败，不是空设计；`validate_arrays` 因没有谱图产出而根本不会触发。
- 其他验证缺口：扫描数对账只在 agilent 路径检查 `metadata.scan_count`，rainbow/openaraw 没有声明扫描数交叉核对；强度符号未在 bench 校验（这一点与 B14 一致：silver 原生存在 -1 强度，不能简单裁剪）。
- 测试：`test_zero_scan_ms_bundle_is_not_reported_ok`（xfail，缺口 FF-05）。

### FF-06 精度 / 压缩口径 — ✅（解码侧）
- 事实：解码数组保持 float64（orange 实测 `mz_array`/`intensity_array` 均为 `float64`）；写出基准按结果记录 `precision`/`compression`，默认 zlib/64，跨后端要求一致。
- 残留：rainbow 稠密矩阵原生存储为 uint32（orange 实测 `data.dtype=uint32`），bench 在计时前才转 f64；而 `payload_mb = peaks*16` 按 f64/f64 双精度估算所有后端的负载字节，高估了 rainbow 原生负载。负载字节口径应分别记录原生类型宽度。
- 测试：`test_decode_arrays_are_float64`、`test_write_bench_records_precision_and_compression`。

### FF-07 委派后端不可观测，存在同后端自比循环 — 🔴
- 问题：registry 的 `MassHunterReader(backend='auto')` 先 openaraw、失败回退 rainbow；但 `DecodeResult` 不记录实际服务的委派后端（`backend_name`）。回退到 rainbow 时，“agilent vs rainbow” 只是在同一 rainbow 外包一层适配器；“agilent vs openaraw” 则混入了解码器选择。
- 事实依据：amber 上当次实测 `backend_name == "rainbow"`；`open_raw(..., backend='openaraw'/'rainbow')` 可强制后端，但 bench 结果里没有该字段。
- 要求：每条解码结果必须暴露委派后端标识；强制指定后端时不得静默切换；回退决策与错误聚合要可查（对应 KR1.2）。
- 测试：`test_agilent_result_records_delegate_backend`（xfail，缺口 FF-07）。

### FF-08 同数据逐点等价性 — 🟡
- 已核对：orange 上 agilent 与 rainbow 扫描数均 469，RT 首末点一致（首 1.42 s / 末 178.60 s，atol 1e-3）。
- 未断言：跨峰口径不做逐点峰匹配；`compare_spectra` 按位置 zip 相减，未按 m/z 对齐。B08 轴降序/首峰 m/z 不符（1000 vs 150）会被位置比对误判，也说明解码顺序正确性尚未闭环。
- 测试：`test_orange_scan_count_and_rt_range_match_across_backends`、`test_orange_pointwise_comparison_is_recorded_not_assumed_match`。

### FF-09 amber 证据的有效边界 — ✅（边界本身已界定，禁止外推）
详见 §5。测试：`test_amber_evidence_scope_is_bounded_to_rainbow_adapter`、`test_amber_evidence_does_not_claim_openaraw_or_chemstation_parity`。

### FF-10 RSS 高水位归因错误 — 🔴
- 事实：本 Linux 上 `psutil.Process().memory_full_info()` 没有 `peak_rss` 属性（实测 `hasattr(..., "peak_rss") == False`），`_peak_rss_mb()` 回退到 `memory_info().rss`（瞬时驻留），但字段仍命名为 `peak_rss_mb` 并按高水位口径写入报告。
- 归因问题：RSS 是整进程高水位，累积了合成自测段、所有后端、所有重复轮次；`summaries` 列表在 runner 返回前一直持有全部解码数组，后端之间没有释放。该数字不能归属到某一个后端。
- 要求：每后端独立快照、数组在后端间释放；平台无高水位来源时如实标注为 current RSS，不得沿用 peak 命名。
- 测试：`test_rss_measurement_source_is_honest_on_this_platform`（xfail，缺口 FF-10）。

### FF-11 坏数据 / 大数据资源边界 — 🟡
- 已通过：空目录、零字节 `.ms`、截断 `.ms` 均抛 `AgilentRawError`/`FormatError`；bench 记 `blocked`/`error`，不产出空采集结果。
- 开放：B16（坏 MSScan magic 被放行）、B17（截断 MSPeak.bin 被放行）。
- 大数据：green.D 587,680 扫描可解码，矩阵中 rainbow 路径 RSS 升到约 470 MB；bench 没有显式内存上限/流式边界用例。
- 测试：`test_empty_and_truncated_inputs_raise_loudly`、`test_bench_records_malformed_fixture_as_error_not_ok`、`test_large_bundle_scan_count_parity`（slow/external，需 `AGILENT_RAW_INCLUDE_ALL=1`）。

### FF-12 冷缓存与大数据测量条件 — 🔴/⏸
- 冷缓存未测（见 FF-04）；大数据默认跳过，需显式环境变量开启。无机器/后端版本登记的历史基线。

### FF-13 100× 夸大 — ✅
- 事实：`docs/` 内所有 “100×/100x” 字样均处于 stretch、未测量、无基线、不得承诺的语境；未发现已登记的 speedup 头条。
- 规则固化：文档行若出现 100× 倍率，必须带有 stretch/无测量/不得承诺等限定词；标题行由其小节正文限定。
- 测试：`test_docs_do_not_commit_to_a_100x_speedup`。

### FF-14 只测 writer 不得冒充端到端 — ✅
- 事实：decode 基准 `e2e_s = open_s + decode_s`；write 基准 `e2e_s = write_s`，不含解码。writer 默认 `WRITER_SUSPENDED=True`，回读闭环前不产出写出文件、不发布写吞吐。
- 残留：“e2e” 一词被两个阶段复用；decode 的 e2e 不是 raw→mzML 全管线，对外材料需明确区分。
- 测试：`test_write_benchmark_suspended_publishes_no_throughput`、`test_write_and_decode_stages_are_not_collapsed`。

### FF-15 解码精度锁定 — ✅
见 FF-06。测试：`test_decode_arrays_are_float64`。

### FF-16 AcqData 源字节记账为 0 — 🔴
- 事实：`collect_source_bytes` 的后缀是点前缀形式（`.msprofile.bin` 等），而 AcqData 基名是 `MSProfile.bin`/`MSScan.bin`/`MSPeak.bin`（点前无词干），`endswith` 不匹配；`MSScan.bin` 扫描索引字节也未计入。实测 amber.D `source_bytes=0`（磁盘总字节 631,244），导致 `source_mb_per_s` 为 0/无意义。
- 要求：后缀匹配改为按基名/词干模式；扫描索引文件纳入源字节口径。
- 测试：本审计发现；建议在 FF-06 同组补充记账断言（当前 benchmark 归属实现方修复，本红队不改 bench）。

## 5. amber 独立证据：验证了什么，没验证什么

证据产物：`artifacts/verification/amber_evidence.json`、`artifacts/verification/amber.mzML`、`scripts/verify_amber_evidence.py`。

本次只读复核（未重写证据产物）：

| 核对项 | 证据登记值 | 本次复核 | 结论 |
| --- | --- | --- | --- |
| `MSScan.bin` SHA256 | `f60c1647…100859` | 重新计算一致 | ✅ fixture 身份 |
| 扫描 / 峰数 | 500 / 103,000 | 重新读取一致 | ✅ |
| 科学负载 SHA256 | `ee55fe76…52d941f` | 按脚本同样打包规则重算一致 | ✅ |
| 适配器 vs 直连 rainbow 逐点 | 0 不一致 | 逐扫描比对 m/z、强度、RT，0 不一致 | ✅ 当次修订成立 |
| mzML SHA256 | `e7f29576…9c8147` | 文件哈希一致 | ✅ |

**这份证据能证明的：**
1. fixture 与上游记录字节一致；
2. 我们的 **rainbow 适配器** 对 rainbow 包产出的数组是透明的（没有重排、改值）；
3. 写出的 mzML 用独立解析器 pyteomics 回读，相对这批内存数组无损（500/103000）。

**这份证据不能证明的（禁止外推）：**
- **不是 openaraw 轮子解码器的验证**：脚本强制 `backend="rainbow"`；amber 上 openaraw  stride 失败，证据里没有 openaraw 路径的逐点比对。
- **不是 ChemStation 自研解码器的验证**：orange/yellow/green 走另一套 `.ms` 解码器，amber 证据不覆盖。
- **不是厂商测量真值**：直连 rainbow 与适配器是同一后端的两个视图；mzML 回读比对的是同源内存数组。科学准确性需另以上游 Agilent BioConfirm 类真值样本评估（证据 `scope_note` 已声明）。
- **不覆盖其他变体**：centroid（copper/gold）、SIM（yellow dataSim）、ICP-MS（silver）、LZF profile（magenta）、多记录交织（green）均未在该证据内逐点验证。

## 6. 仍开放的正确性前置条件（性能头条的闸门）

引用 `docs/BLOCKERS.md`，以下 blocker 关闭前不登记对外吞吐结论：

| Blocker | 现象 | 对性能公平性的影响 |
| --- | --- | --- |
| B02 / B03 | copper 7 谱（应 4）、gold 6 谱（应 3），双通道误选 | 扫描/峰集合错误，吞吐基数无效 |
| B08 | orange 首峰 m/z 1000 vs 150，轴非升序 | 逐点等价未过；位置比对不可靠 |
| B09 / B10 | yellow Scan/SIM 通道语义未区分 | 扫描集合口径与参考不一致 |
| B14 | silver 原生强度 -1 待定 | 强度校验/裁剪口径需先定论 |
| B16 / B17 | 坏 magic、截断 MSPeak.bin 被放行 | 坏数据资源边界未闭环 |

## 7. 建议优先级（给实现/基准方，本红队不代改）

1. **先关正确性 blocker**，再谈任何吞吐数字；golden 不变量全绿前，性能段只登记方法学与区间。
2. **零扫描 MS 样本记 blocked/error**；rainbow runner 按布局传 `hrms`/`centroid` 并走 `scan(i)` 逐扫描轴，与内部适配器对齐。
3. **结果记录委派后端标识**；强制后端不静默回退；回退错误聚合可查。
4. **RSS 改为每后端快照并在后端间释放数组**；无高水位来源时改标 current RSS，去掉 peak 命名。
5. **修 AcqData 源字节记账**（FF-16），扫描索引进计入；负载字节按原生类型宽度分别记。
6. **冷缓存**：具备 root 条件时 `drop_caches` 并守卫，否则明确标注不可用，不得回写 cold 标签。
7. **跨口径峰速率不进头条**；同数据集同口径才允许比较 e2e/扫描速率。
8. **补大数据流式/内存上限用例**；green 级样本纳入慢测试与 RSS 边界检查。

## 8. 测试—审计对照

| 测试（`tests/test_performance_fairness.py`） | 审计条目 | 当次状态 |
| --- | --- | --- |
| `test_synthetic_section_is_provisional_and_kept_separate` | FF-01 | passed |
| `test_real_report_never_carries_provisional_synthetic_entry` | FF-01 | passed |
| `test_fair_ratio_withheld_across_peak_basis` | FF-02 | passed |
| `test_fair_ratio_comparable_only_when_bases_match` | FF-02 | passed |
| `test_openaraw_blocked_samples_carry_null_metrics_and_reason` | FF-03 | passed |
| `test_manifest_does_not_pin_failing_backend_as_pass` | FF-03 | passed |
| `test_cold_cache_run_is_marked_unavailable_not_timed` | FF-04 | xfail（开放） |
| `test_zero_scan_ms_bundle_is_not_reported_ok` | FF-05 | xfail（开放） |
| `test_agilent_result_records_delegate_backend` | FF-07 | xfail（开放） |
| `test_orange_scan_count_and_rt_range_match_across_backends` | FF-02/FF-08 | passed |
| `test_orange_pointwise_comparison_is_recorded_not_assumed_match` | FF-08 | passed |
| `test_amber_evidence_scope_is_bounded_to_rainbow_adapter` | FF-09 | passed |
| `test_amber_evidence_does_not_claim_openaraw_or_chemstation_parity` | FF-09 | passed |
| `test_rss_measurement_source_is_honest_on_this_platform` | FF-10 | xfail（开放） |
| `test_empty_and_truncated_inputs_raise_loudly` | FF-11 | passed |
| `test_bench_records_malformed_fixture_as_error_not_ok` | FF-11 | passed |
| `test_large_bundle_scan_count_parity` | FF-11/FF-12 | skipped（需 opt-in） |
| `test_docs_do_not_commit_to_a_100x_speedup` | FF-13 | passed |
| `test_write_benchmark_suspended_publishes_no_throughput` | FF-14 | passed |
| `test_write_and_decode_stages_are_not_collapsed` | FF-14 | passed |
| `test_decode_arrays_are_float64` | FF-06/FF-15 | passed |
| `test_write_bench_records_precision_and_compression` | FF-06 | passed |
| （无独立红队测试；bench 归属实现方修复） | FF-16 | 文档记录缺口：AcqData `source_bytes=0` |

## 9. 未决与未知

- 本评审窗口内仓库并行改动，全量套件计数以当次命令重跑为准；本审计不替代各方向的专项红队结论。
- openaraw 轮子在本语料无可解码样本，其解码器正确性/性能在本环境**无证据**，既不判通过也不判失败。
- 冷缓存吞吐、跨机器基线、msconvert 对比均未具备条件（msconvert 不在 PATH，契约禁止下载厂商二进制）。
- amber mzML 回读仅覆盖该 fixture；其他写出格式（MS1/MS2/MGF/MSP/CSV/ABF）的独立读法对拍仍在各自方向闭环中。
