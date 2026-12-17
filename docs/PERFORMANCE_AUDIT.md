# 性能公平性红队审计（PERFORMANCE_AUDIT）

- 审查角色：独立性能红队，与性能实现 Agent 完全分离。
- 拥有的文件：`tests/test_performance_fairness.py`、本文件 `docs/PERFORMANCE_AUDIT.md`。
- 未改动：`benchmarks/bench_decode.py`、`benchmarks/bench_write.py`、`src/` 下任何实现，也未改动其他 worker 的测试与文档。
- 审查日期：2026-12-17（Asia/Shanghai），第二轮复核。仓库处于并行开发中，测试计数随提交变化；下文数字均为本次评审窗口内当次实测，复核时必须重跑。

## 0. 结论先行

1. **当前数据仍不足以支撑任何跨后端吞吐倍率结论。** 已提交 fixture 中 openaraw 全部阻塞；唯一同数据可比较的 orange.D 是单小 fixture、warm cache、亚秒级读数，跨轮比值不稳定。amber/copper/gold 上 agilent 均回退委派到 rainbow，agilent-vs-rainbow 属同后端自比，比较器已识别该对并标记不可比、不出倍率（FF-07b 已闭环）。
2. **100× 仍是远期 stretch，不是承诺，也没有测量基线。** 仓库文档中所有 “100×” 字样均处于 stretch / 未测量 / 不得承诺的语境；本红队未发现已登记的 100× 宣称（测试 FF-13 锁定该规则）。
3. **本轮复核：六项公平性缺口已闭环** —— 冷缓存守卫（FF-04）、零扫描守卫（FF-05）、委派后端记录（FF-07）、同委派自比检测（FF-07b）、RSS 旧别名去除与 provenance 披露（FF-10）、AcqData 源字节记账（FF-16）。公平性套件当次 0 xfail / 0 xpass。
4. **解码正确性在已提交 fixture 上转绿，但挂载语料本轮缺席，不能据此宣告全部变体闭环。** 已提交 fixture 的 real-sample 不变量当次 11 passed / 4 skipped（green 等大样本 opt-in 跳过）；yellow/cyan/magenta/silver/green 等变体需语料重新挂载后复测。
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
| 外部语料 | 本轮 `/tmp/agilent-rainbow-verify/tests/inputs` 未挂载；仅已提交 fixture 可测 | 目录列举 |

复现本红队测试：

```bash
cd /home/user/Doubao/chats/38461044007572994/agilent-raw
PYTHONPATH=src python -m pytest tests/test_performance_fairness.py -q -rx
```

当次结果：**26 passed, 1 skipped, 0 xfailed / 0 xpass**（§4 中 FF-07b、FF-10 残留均已转为普通通过）。

## 2. 实测后端矩阵（本轮，已提交 fixture）

驱动方式：直接调用 `bench_decode.run_decode_backend(backend, path, dataset, runs=1)`，逐样本逐后端记录状态 / 扫描数 / 峰数 / 峰口径 / 委派后端 / RSS 来源。时间为当次单轮 warm 读数，仅作口径核对，不作基线。

| 样本 | 家族 | agilent（契约读取器） | rainbow 1.10.0 | openaraw 2.0.0 |
| --- | --- | --- | --- | --- |
| `orange.D` | ChemStation LC-MS | ok · 469 扫描 · 282,512 峰 · raw-pairs · 委派 `chemstation` · e2e 0.120 s | ok · 469 扫描 · 248,409 峰 · binned-grid-nonzero · e2e 0.317 s | blocked：`AcqData directory not found` |
| `amber.D` | MassHunter HRMS profile | ok · 500 扫描 · 103,000 峰 · raw-pairs · **委派 `rainbow`** · e2e 0.265 s | ok · 500 扫描 · 103,000 峰 · raw-pairs · e2e 0.116 s | blocked：stride 96000 |
| `copper.D` | MassHunter centroid | ok · 4 扫描 · 112 峰 · raw-pairs · **委派 `rainbow`** · e2e 0.085 s | ok · 4 扫描 · 112 峰 · raw-pairs · e2e 0.069 s | blocked：stride 1024 |
| `gold.D` | MassHunter centroid | ok · 3 扫描 · 112 峰 · raw-pairs · **委派 `rainbow`** · e2e 0.070 s | ok · 3 扫描 · 112 峰 · raw-pairs · e2e 0.071 s | blocked：stride 768 |

本轮缺席、沿用上一轮挂载语料记录（**未复测**，仅留档）：`yellow.D`（GC-MS Scan+SIM）、`cyan.D`、`magenta.D`（LZF）、`silver.D`（ICP-MS）、`green.D`（4 通道 587,680 扫描）。

矩阵读出的关键事实：

- **openaraw 在已提交 fixture 上零个可比 ok 样本**：AcqData 样本 stride/LZF 失败，ChemStation 样本不在其格式范围。没有任何样本能做三后端同口径对比。
- **rainbow runner 已按布局传 `hrms=True, centroid=True` 并走 `scan(i)` 逐扫描轴**：amber/copper/gold 均解出非零扫描（原 FF-05 的空结果现象已消除）。
- **agilent 在三个 AcqData fixture 上全部回退委派到 rainbow**：amber/copper/gold 的 `delegate_backend="rainbow"`。这些样本上 agilent-vs-rainbow 是同一 rainbow 解码器外包适配器，**不得出倍率**；比较器已按归一化身份识别该同委派对并标记 `not_comparable`、倍率置 null（FF-07b 已闭环）。
- 峰口径：orange 上 agilent raw-pairs（282,512）vs rainbow binned-grid-nonzero（248,409），跨口径峰数/峰速率不可比；amber/copper/gold 两者同为 raw-pairs、峰数一致，但因同委派仍不可比。
- copper 4 扫描、gold 3 扫描，与 blocker B02/B03 记录的期望谱数一致；峰数 112。该结论仅限本轮已提交 fixture，挂载语料复测前不扩大宣告。

## 3. orange.D 读数的不稳定性（跨轮留档）

| 来源 | agilent e2e s | rainbow e2e s | 备注 |
| --- | --- | --- | --- |
| `artifacts/verification/bench_orange_20261217.json` | 0.1102 | 0.1399 | `--runs 1`，warm |
| `benchmarks/README.md` §4.1 登记 | 0.232 | 0.627 | 另一轮读数，文档标注 ≈2.7× |
| 第一轮评审（`--runs 3` 中位数） | 0.1736 | 0.5294 | agilent decode 三轮 0.1305 / 0.1608 / 0.2131 |
| 本轮单轮 | 0.1200 | 0.3170 | 口径见 §2 |

- 同一小 fixture、同一机器，e2e 比值跨轮摆动明显；decode 阶段单轮抖动可达 ±30% 以上。
- rainbow 的 `decode_s`（稠密网格在 `read()` 阶段已构建）与 agilent 阶段不可拆分；`stage_separable=false` 已标注，但解码单列速率仍被写进报告字段与文档表格。
- 结论：当前只能登记“单 fixture、warm、单次/少次”的区间读数，不能登记稳定基线，更不能外推跨样本倍率。

## 4. 逐条攻击发现

状态图例：✅ 规则已被当前测试锁定且当次通过；🟡 部分到位、仍有残留；🔴 开放缺口（测试 xfail 钉住）。

### FF-01 合成数据与真实数据隔离 — ✅
- 事实：`run_synthetic` 条目 `provisional=True`，独立在报告 `synthetic` 段，不进入 `real` 段；`source_bytes = peaks*16` 为虚构内部记账。
- 残留：合成条目的 `source_mb_per_s` 仅作管线自测，不得引用为厂商文件吞吐。
- 测试：`test_synthetic_section_is_provisional_and_kept_separate`、`test_real_report_never_carries_provisional_synthetic_entry`。

### FF-02 不同扫描/峰集合被当作同一工作量 — 🟡
- 事实：raw-pairs 与 1-Da 分箱非零峰两种口径峰数不同；bench 记录 `peak_basis`，`comparable_pair` 在口径不一致时 withhold e2e/峰速率倍率。
- 残留：`peaks_per_s` / `peaks_per_s_e2e` 字段仍对两种口径照常输出；文档/验收表格若直接取这些列并列，仍可能被误读为可比。头条倍率必须只取自 `comparable_pair` 的 `comparable` 对。
- 通道口径另有 B09/B10：yellow 的 Scan/SIM 语义过滤需语料挂载后复测。
- 测试：`test_fair_ratio_withheld_across_peak_basis`、`test_fair_ratio_comparable_only_when_bases_match`、`test_comparable_pair_withholds_cross_basis_ratio`、`test_orange_scan_count_and_rt_range_match_across_backends`。

### FF-03 OpenARaw 失败样本的计数处理 — ✅（记账层面）
- 事实：阻塞/失败后端状态为 `blocked`/`error`，扫描、峰、速率字段为 `null`，保留人类可读原因；manifest 中标 `fails` 的条目必须带 detail，不得记为通过。
- 残留：报告没有一个显式“可比后端集合”视图，读者需要自行从 `blocked` 段排除被阻塞后端，避免把缺测当作落后。
- 测试：`test_openaraw_blocked_samples_carry_null_metrics_and_reason`、`test_manifest_does_not_pin_failing_backend_as_pass`。

### FF-04 冷/暖缓存混淆 — ✅ 已闭环
- 现状：`--cache cold` 时 `_try_drop_caches()` 尝试写 `/proc/sys/vm/drop_caches`；非 root/不可写时返回 `unsupported`，结果记 `blocked`，`cold_cache_invalidated=False`，`cache_note` 说明页缓存未丢弃，open/decode/e2e 与速率字段全部为 `null`，不再回写 `cold` 标签冒充实测冷读数。
- 测试：`test_cold_cache_run_is_marked_unavailable_not_timed`（普通通过）。

### FF-05 零扫描被记为成功 / 验证被绕过 — ✅ 已闭环
- 现状：rainbow/openaraw runner 在零谱图时抛 `BenchmarkIntegrityError`；`run_decode_backend` 对 `scans == 0` 记 `error`，扫描/峰/速率为 `null`。rainbow runner 已传 `hrms`/`centroid` 并走逐扫描轴，AcqData profile 样本解出非零扫描。
- 其他验证缺口：扫描数对账在 agilent 路径检查 `metadata.scan_count`；强度符号未在 bench 校验（与 B14 一致：silver 原生存在 -1 强度，不能简单裁剪）。
- 测试：`test_zero_scan_runner_is_recorded_error_not_ok`（空 runner 直接钉边界守卫）、`test_rainbow_parses_acqdata_profile_bundle_with_nonzero_scans`。

### FF-06 精度 / 压缩口径 — ✅（解码侧）
- 事实：解码数组保持 float64（orange 实测 `mz_array`/`intensity_array` 均为 `float64`）；写出基准按结果记录 `precision`/`compression`，默认 zlib/64，跨后端要求一致。
- 残留：rainbow 稠密矩阵原生存储为 uint32（orange 实测），bench 在计时前才转 f64；而 `payload_mb = peaks*16` 按 f64/f64 双精度估算所有后端的负载字节，高估了 rainbow 原生负载。负载字节口径应分别记录原生类型宽度。
- 测试：`test_decode_arrays_are_float64`、`test_write_bench_records_precision_and_compression`。

### FF-07 委派后端记录 — ✅ 已闭环；FF-07b 同委派自比检测 — ✅ 已闭环
- 已闭环：每条 agilent 结果记录 `delegate_backend`（openaraw / rainbow / chemstation / auxiliary 由 `backend_name` 或 `format_name` 解析）；amber 实测 `rainbow`、orange 实测 `chemstation`。
- FF-07b 已闭环：`comparable_pair` 按归一化后端身份比较（`delegate_backend` 缺省回退到条目自身 `backend` 名）；wrapper 委派与对端后端名相同（`agilent(rainbow)` vs `rainbow`、chemstation wrapper vs chemstation 对等条目）即判同后端 `not_comparable`，e2e/峰速率倍率置 `null`。对等条目在结果上回填自身后端到 `delegate_backend` 字段。
- 测试：`test_agilent_result_records_delegate_backend`、`test_comparable_pair_flags_wrapper_over_peer_delegate`（普通通过）。

### FF-08 同数据逐点等价性 — 🟡
- 已核对：orange 上 agilent 与 rainbow 扫描数均 469，RT 首末点一致（首 1.42 s / 末 178.60 s，atol 1e-3）。
- 未断言：跨峰口径不做逐点峰匹配；`compare_spectra` 按位置 zip 相减，未按 m/z 对齐。轴序/首峰正确性需 golden 复测（B08）。
- 测试：`test_orange_scan_count_and_rt_range_match_across_backends`、`test_orange_pointwise_comparison_is_recorded_not_assumed_match`。

### FF-09 amber 证据的有效边界 — ✅（边界本身已界定，禁止外推）
详见 §5。测试：`test_amber_evidence_scope_is_bounded_to_rainbow_adapter`、`test_amber_evidence_does_not_claim_openaraw_or_chemstation_parity`。

### FF-10 RSS 高水位归因 — 🟡 旧别名已去除；整进程口径归因为已知边界
- 已到位：`_rss_sample_mb()` 按平台返回 `peak_rss` / `current-rss-sample` / `ru_maxrss` 三种来源之一，并在结果上记录 `rss_source` 与 `rss_note`；非高水位来源不再冒用 peak 口径叙事。
- 本轮收口：仅当 `rss_source == "peak_rss"` 时才填充旧字段 `peak_rss_mb`；其余来源该别名为 `null`，下游不能再从别名读出高水位。样本只通过 `rss_sample_mb` / `rss_source` / `rss_note` 披露。
- 已知边界（非 xfail）：样本仍是整进程瞬时快照，跨后端/跨轮次累积，不能归因到单一后端；每后端独立子进程高水位快照尚未实现，如需该口径再开独立用例。
- 测试：`test_rss_source_is_recorded_honestly`、`test_rss_per_backend_high_water_is_attributed`（普通通过）。

### FF-11 坏数据 / 大数据资源边界 — 🟡
- 已通过：空目录、零字节 `.ms`、截断 `.ms` 均抛 `AgilentRawError`/`FormatError`；bench 记 `blocked`/`error`，不产出空采集结果。
- 开放：B16（坏 MSScan magic 被放行）、B17（截断 MSPeak.bin 被放行）需复测；本轮挂载语料缺席，green 级大数据未在本窗口复测。
- 测试：`test_empty_and_truncated_inputs_raise_loudly`、`test_bench_records_malformed_fixture_as_error_not_ok`、`test_large_bundle_scan_count_parity`（slow/external，需 `AGILENT_RAW_INCLUDE_ALL=1`）。

### FF-12 冷缓存与大数据测量条件 — ⏸
- 冷缓存守卫已就位（FF-04），但 root 丢缓存的真实冷读数本轮未具备条件；大数据默认跳过，需显式环境变量开启。无机器/后端版本登记的历史基线。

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

### FF-16 AcqData 源字节记账 — ✅ 已闭环
- 现状：`_is_ms_file()` 同时按基名集合（`msprofile.bin`/`msscan.bin`/`mspeak.bin`/`msmasscal.bin`）与点后缀匹配；`MSScan.bin` 扫描索引进计入。实测 amber.D `source_bytes=625,508`（非 0），copper 259,157、gold 258,901、orange 1,159,656。
- 测试：`test_acqdata_source_bytes_count_profiles_and_scan_index`。

## 5. amber 独立证据：验证了什么，没验证什么

证据产物：`artifacts/verification/amber_evidence.json`、`artifacts/verification/amber.mzML`、`scripts/verify_amber_evidence.py`。

第一轮只读复核（未重写证据产物），本轮未重跑该脚本：

| 核对项 | 证据登记值 | 复核结论 |
| --- | --- | --- |
| `MSScan.bin` SHA256 | `f60c1647…100859` | 重算一致，fixture 身份 ✅ |
| 扫描 / 峰数 | 500 / 103,000 | 重新读取一致 ✅ |
| 科学负载 SHA256 | `ee55fe76…52d941f` | 按脚本同样打包规则重算一致 ✅ |
| 适配器 vs 直连 rainbow 逐点 | 0 不一致 | 逐扫描比对 m/z、强度、RT，0 不一致 ✅ |
| mzML SHA256 | `e7f29576…9c8147` | 文件哈希一致 ✅ |

**这份证据能证明的：**
1. fixture 与上游记录字节一致；
2. 我们的 **rainbow 适配器** 对 rainbow 包产出的数组是透明的（没有重排、改值）；
3. 写出的 mzML 用独立解析器 pyteomics 回读，相对这批内存数组无损（500/103000）。

**这份证据不能证明的（禁止外推）：**
- **不是 openaraw 轮子解码器的验证**：脚本强制 `backend="rainbow"`；amber 上 openaraw stride 失败，证据里没有 openaraw 路径的逐点比对。
- **不是 ChemStation 自研解码器的验证**：orange/yellow/green 走另一套 `.ms` 解码器，amber 证据不覆盖。
- **不是厂商测量真值**：直连 rainbow 与适配器是同一后端的两个视图；mzML 回读比对的是同源内存数组。科学准确性需另以上游 Agilent BioConfirm 类真值样本评估（证据 `scope_note` 已声明）。
- **不覆盖其他变体**：centroid（copper/gold）、SIM（yellow dataSim）、ICP-MS（silver）、LZF profile（magenta）、多记录交织（green）均未在该证据内逐点验证。

## 6. 正确性前置条件现状（性能头条的闸门）

| Blocker | 现象 | 本轮证据 |
| --- | --- | --- |
| B02 / B03 | copper 双通道误选、gold 谱数不符 | 本轮已提交 fixture：copper 4 扫描、gold 3 扫描，与期望谱数一致；挂载语料复测前不宣告彻底关闭 |
| B08 | orange 首峰 m/z / 轴序 | 本轮 real-sample 不变量通过；逐点顺序等价仍待 golden 复测 |
| B09 / B10 | yellow Scan/SIM 通道语义 | 语料缺席，未复测 |
| B14 | silver 原生强度 -1 口径 | 语料缺席，未复测 |
| B16 / B17 | 坏 magic、截断 MSPeak.bin 被放行 | 未复测，保持开放 |

在上述 blocker 于挂载语料上复测关闭前，性能段只登记方法学与单 fixture 区间读数，不发布对外吞吐结论。

## 7. 建议优先级（给实现/基准方，本红队不代改）

1. ~~**FF-07b**~~ 已闭环：比较器按归一化身份识别“wrapper 委派 == 对端后端名”，对等条目回填自身后端；同委派对一律 `not_comparable`，不出 e2e/峰速率倍率。
2. ~~**FF-10**~~ 别名已收口：非高水位来源不再填充 `peak_rss_mb` 别名；每后端独立子进程高水位快照仍是后续可选项，非当前公平性阻塞。
3. **先关正确性 blocker**（B08/B09/B10/B14/B16/B17）再谈吞吐；语料重新挂载后复测 yellow/cyan/magenta/silver/green。
4. **跨口径峰速率不进头条**；同数据集同口径、非同委派才允许比较 e2e/扫描速率。
5. **补大数据流式/内存上限用例**；green 级样本纳入慢测试与 RSS 边界检查。
6. **冷缓存**：具备 root 条件时跑真实 `drop_caches` 冷读数并登记；否则继续标注不可用。
7. 负载字节按原生类型宽度分别记录，避免 f64 口径高估 rainbow 原生存储。

## 8. 测试—审计对照

| 测试（`tests/test_performance_fairness.py`） | 审计条目 | 当次状态 |
| --- | --- | --- |
| `test_synthetic_section_is_provisional_and_kept_separate` | FF-01 | passed |
| `test_real_report_never_carries_provisional_synthetic_entry` | FF-01 | passed |
| `test_fair_ratio_withheld_across_peak_basis` | FF-02 | passed |
| `test_fair_ratio_comparable_only_when_bases_match` | FF-02 | passed |
| `test_comparable_pair_withholds_cross_basis_ratio` | FF-02 | passed |
| `test_openaraw_blocked_samples_carry_null_metrics_and_reason` | FF-03 | passed |
| `test_manifest_does_not_pin_failing_backend_as_pass` | FF-03 | passed |
| `test_cold_cache_run_is_marked_unavailable_not_timed` | FF-04 | passed（已闭环） |
| `test_zero_scan_runner_is_recorded_error_not_ok` | FF-05 | passed（已闭环） |
| `test_rainbow_parses_acqdata_profile_bundle_with_nonzero_scans` | FF-05 | passed |
| `test_agilent_result_records_delegate_backend` | FF-07 | passed（字段已闭环） |
| `test_comparable_pair_flags_wrapper_over_peer_delegate` | FF-07b | passed（已闭环） |
| `test_orange_scan_count_and_rt_range_match_across_backends` | FF-02/FF-08 | passed |
| `test_orange_pointwise_comparison_is_recorded_not_assumed_match` | FF-08 | passed |
| `test_amber_evidence_scope_is_bounded_to_rainbow_adapter` | FF-09 | passed |
| `test_amber_evidence_does_not_claim_openaraw_or_chemstation_parity` | FF-09 | passed |
| `test_rss_source_is_recorded_honestly` | FF-10 | passed |
| `test_rss_per_backend_high_water_is_attributed` | FF-10 | passed（别名已收口） |
| `test_empty_and_truncated_inputs_raise_loudly` | FF-11 | passed |
| `test_bench_records_malformed_fixture_as_error_not_ok` | FF-11 | passed |
| `test_large_bundle_scan_count_parity` | FF-11/FF-12 | skipped（需 opt-in） |
| `test_docs_do_not_commit_to_a_100x_speedup` | FF-13 | passed |
| `test_write_benchmark_suspended_publishes_no_throughput` | FF-14 | passed |
| `test_write_and_decode_stages_are_not_collapsed` | FF-14 | passed |
| `test_decode_arrays_are_float64` | FF-06/FF-15 | passed |
| `test_write_bench_records_precision_and_compression` | FF-06 | passed |
| `test_acqdata_source_bytes_count_profiles_and_scan_index` | FF-16 | passed（已闭环） |

## 9. 未决与未知

- 本评审窗口内仓库并行改动，全量套件计数以当次命令重跑为准；本轮未重跑全量套件，仅跑公平性文件与已提交 fixture 的 real-sample 用例。
- 外部挂载语料本轮缺席，yellow/cyan/magenta/silver/green 的后端状态、扫描集合与 blocker 复测结果待语料恢复后补测。
- openaraw 轮子在本环境无可解码样本，其解码器正确性/性能**无证据**，既不判通过也不判失败。
- 冷缓存真实读数、跨机器基线、msconvert 对比均未具备条件（msconvert 不在 PATH，契约禁止下载厂商二进制）。
- amber mzML 回读仅覆盖该 fixture；其他写出格式（MS1/MS2/MGF/MSP/CSV/ABF）的独立读法对拍仍在各自方向闭环中。
