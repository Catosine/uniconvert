# 性能方向 B 独立红队 · Hourly 复核（D1–D3、O1–O3 修复轮）

- 首轮红队任务记录：2026-12-17 20:32 (+08:00)；两轮修复证据文件最后写入：20:51:45–20:51:46 (+08:00)，集成提交 `f8e40b6`：20:51:52 (+08:00)。早期阶段完成时刻无独立命令日志，不写未经证实的精确时间。
- 仓库：`uniconvert-public`
- 角色：独立性能红队；修复轮由实现 owner 在同一分离约束下完成，红队复核修复前后实测。
- 约束：未修改 `src/`、`remote/`；未 commit；新缺陷普通记录、不标 xfail；不为发布倍率调整结果；不重跑旧 42/57 项套件。
- 证据 JSON：`artifacts/verification/performance_redteam_hourly.json`

## 结论先行

首轮五项公平性假设的主守卫成立。首轮发现的 **D1–D3** 与第二轮留下的 **O1–O3** 共 6 项已修复并补聚焦测试；聚焦探针前后对比如下，decode/write 既有守卫未观察到回归。剩余 **O4–O5 为观察项**，不阻塞当前结论。

- 聚焦测试：`test_performance_fairness.py` + `test_bench_write_active.py` 共 **46 passed，1 skipped**（green opt-in 按环境跳过）。旧套件未重跑。
- 未在任何已归档报告中发现被发布的跨后端倍率；amber 同后端逐点一致只覆盖该样本，不外推其他变体。

## 假设核对与修复状态

| 假设 | 首轮/二轮结论 | 当前状态 | 依据 |
| --- | --- | --- | --- |
| H1 delegate 归一化 | 身份串未 strip/lower（D1） | **已修复** | `bench_decode.py` `_normalize_identity` |
| H2 cold unsupported | write 标签不一致、未尝试 drop（D3） | **已修复** | `bench_write.py` `_effective_write_cache` |
| H3 RSS 来源 | write 瞬时样本填 peak 别名（D2） | **已修复** | `bench_write.py` `WriteResult` RSS 字段 |
| H4 同 backend / peak_basis 不可比 | pair 层拒绝；entry 层跨口径速率仍发布（O1） | **已修复**：entry 层非基准 basis 峰值/载荷速率扣留 | `bench_decode.py` `_withhold_non_reference_basis_rates` |
| H5 green 大样本默认排除 | 成立 | 维持成立 | manifest、`test_real_samples.py:225-231` |
| readback 数值保真 | 只比对计数（O2） | **已修复**：逐点 RT/m/z/intensity 容差比较；不可逐点时降级 count-only 并阻断保真结论 | `bench_write.py` `_check_readback` |
| RSS 释放语义 | note 与注释措辞矛盾（O3） | **已修复**：采样前释放数组，note/注释/详情统一 | `bench_decode.py` runner、`_RSS_NOTE_WHOLE_PROCESS`、`build_report` |

## 已修复缺口（修复前后实测）

### D1 delegate 身份归一化 — 已修复

**修复**：`_normalize_identity()` 对身份名 `strip().casefold()` 后再比较；`_agilent_delegate` 读出的后端名同口径归一化。

**探针前后对比**（同一数据集、两条 `ok` 条目）：

| delegate | peer | 修复前 | 修复后 |
| --- | --- | --- | --- |
| `rainbow` | `rainbow` | not_comparable | not_comparable |
| `Rainbow` | `rainbow` | **comparable（漏判）** | not_comparable |
| ` openaraw ` | `openaraw` | **comparable（漏判）** | not_comparable |
| `OPENARAW` | `openaraw` | **comparable（漏判）** | not_comparable |

### D2 write RSS 来源标注 — 已修复

**修复**：`WriteResult` 增加 `rss_source/rss_sample_mb/rss_note`；runner 改用共用 `_rss_sample_mb()`；`peak_rss_mb` 别名仅在 `rss_source == "peak_rss"` 时填充。

**探针前后对比**（synthetic，experimental opt-in，zlib/64，warm）：

| 字段 | 修复前 | 修复后 |
| --- | --- | --- |
| `rss_source` | 无字段 | `current-rss-sample` |
| `rss_sample_mb` | 无字段 | 121.16 MB |
| `peak_rss_mb`（别名） | 121.211 MB（瞬时样本） | `None` |
| readback | match（仅计数） | match（逐点，见 O2） |

> 本机无 `peak_rss` 高水位来源，样本为瞬时整进程采样；数字随负载波动，不作峰值或跨后端比较依据。

### D3 write cold 统一 unsupported — 已修复

**修复**：write bench 不执行 root `drop_caches`；cold 未失效时报告层与条目层均记 `cache="unsupported"`，`cold_cache_invalidated=False`，时间指标/速率置空，不伪造 drop 步骤。

| 场景 | 修复前 | 修复后 |
| --- | --- | --- |
| 报告层 / 条目 cache | `cold` | `unsupported` |
| `write_s` / `peaks_per_s` | null | null |
| 实验性 cold | 标签 `cold` | `unsupported`，计数/readback 保留，计时与速率 null |

### O1 entry 层跨 basis 速率扣留 — 已修复

**修复**：`_withhold_non_reference_basis_rates()` 在报告组装时识别本报告基准 basis（agilent 包装器优先，否则首个 ok 条目）；非基准 basis 的 ok 条目将 `peaks_per_s`、`peaks_per_s_e2e`、`payload_mb_per_s`、`payload_mb_per_s_e2e` 置空，标记 `basis_rates_withheld` 与说明；`spectra_per_s` 扫描速率保留（扫描集奇偶另行核对）。pair 层倍率原本就扣留，entry 层对齐同一规则。

**orange 实测（修复后）**：

| 后端 | basis | peaks_per_s | payload_mb_per_s | spectra_per_s | 扣留 |
| --- | --- | --- | --- | --- | --- |
| agilent | raw-pairs | 888034.31 | 13.55 | 1474.23 | 否（基准） |
| rainbow | binned-grid-nonzero | `null` | `null` | 5602.17 | 是 |
| openaraw | raw-pairs | `null` | `null` | `null` | blocked |

三组 pair 均 `not_comparable`，`peak_rate_ratio` 为 null。

### O2 write readback 逐点保真 — 已修复

**修复**：`_check_readback` 先核对 scan/peak 计数，再逐点比较 RT（atol 0.05 s）、m/z（rtol 2e-5，atol 0.5 Da）、intensity（rtol 0.05）。readback 输出：

- `status: match` + `mode: pointwise`：计数与逐点值/RT 均在容差内，`fidelity_status=verified`，可支持无损结论；
- `status: mismatch` + `mode: pointwise`：计数或逐点值/RT 不符，条目降级 `error`，保真阻断；
- `mode: count-only`：计数一致但数组/RT 无法逐点比对，`fidelity_status=blocked`，**不得发布无损结论**。

**探针实测（修复后）**：

- synthetic warm：120/120 scans、12598/12598 peaks，`pointwise` / `match` / `verified`；
- 变异探针（首帧 intensity ×2）：`mismatch` / `pointwise`，`scan 0: intensity arrays differ outside tolerance`，保真 `blocked`。

### O3 RSS 注释与释放语义统一 — 已修复

**修复**：real 与 synthetic 路径在采样 RSS 前 `del summaries` + `gc.collect()` 释放当前后端数组；`_RSS_NOTE_WHOLE_PROCESS`、runner、`build_report` 注释与 equivalence detail 统一为"数组在 RSS 采样前释放，但 RSS 仍是整进程数字，不可归因到单个后端"，删除"后端间不释放"/"定时过程释放以约束 RSS"等相互矛盾的表述。

**复核**：orange warm `rss_source=current-rss-sample`、别名 `null`，note 含"released before the RSS sample"；整进程样本仍随负载波动（本轮 43.9–88.6 MB），不读成峰值。

### 改动文件与测试

改动文件（仅 benchmark、README 与测试；`src/`、`remote/` 未动）：

- `benchmarks/bench_decode.py`：身份归一化、entry 层 basis 速率扣留、RSS 采样前释放、note/注释对齐。
- `benchmarks/bench_write.py`：RSS 来源字段、cold unsupported、逐点 readback 与保真状态。
- `benchmarks/README.md`：速率扣留规则、RSS 释放语义、readback 模式说明。
- `tests/test_performance_fairness.py`：新增身份归一化参数化、entry basis 速率扣留、readback 逐点验证、变异失配探测、RSS 语义对齐等聚焦测试。
- `tests/test_bench_write_active.py`：RSS 检查对齐新 schema，旧归档兼容读取。

聚焦测试复现：

```bash
cd <repo-root>
PYTHONPATH=src python3 -m pytest tests/test_performance_fairness.py tests/test_bench_write_active.py -q
```

当前 HEAD `9fa36432d8371f55f9acd6475d8d56620b9725ad` 的留存日志为 `logs/performance_redteam_hourly_20261217.log`：开始 2026-12-17T21:02:57+08:00，结束 21:03:21+08:00，结果 **46 passed / 1 skipped**，退出码 0。探索性探针数值不得脱离本 JSON 的输入、basis 与 provisional 标记引用为发布性能倍率。

## 剩余观察项（未阻塞，建议跟进）

- **O4 归档报告为旧 schema**：`bench_orange_20261217.json`（`delegate_backend=null`、`rss_source=null`、`peak_rss_mb=25.15/28.01`）与 `bench_write_latest.json`（无 `rss_source`）不可作为峰值 RSS 或 delegate 身份证据引用；建议标注 superseded 或按新 schema 重生成，active 测试已做兼容读取。
- **O5 green 为 SIM 共享 m/z 轴样本**：四通道 147192+147217+147251+146020=587680 scans，`peak_count=scan_count`（每扫描 1 峰）。其峰值速率只反映 SIM 单峰记录，不代表全扫描峰密度；大样本吞吐应以 scans/s 与驻留内存表述。

## 已验证成立的守卫（修复后复核）

1. **cold unsupported（decode/write）**：cold 未失效记 `unsupported`，计时/RSS 全 null，`cold_cache_invalidated=false`，note 保留。
2. **RSS 别名不冒用 peak**：非 `peak_rss` 来源时别名 `null`，来源字段与样本值如实记录。
3. **可比性拒绝规则**：basis 不一致、blocked、同委派派对均 `not_comparable`；pair 倍率 null；entry 层非基准 basis 峰值/载荷速率同样扣留。
4. **失败后端保留原因、指标置空**：openaraw blocked 保留 `AcqData directory not found`，scans/peaks/decode 全 null。
5. **green 默认排除**：bench 源码不引用 manifest/green；manifest `default:false`；测试非默认条目 skip；测量仅在独立 `large_sample_green` opt-in 段。
6. **writer 默认挂起**：默认 `suspended`， blocked 指标 null、`provisional=true`；decode 耗时单独记 `fixture_decode_s`，不折进 write e2e；msconvert 不在 PATH，禁止下载厂商二进制。
7. **无普遍倍率**：归档 comparison 段未填充 e2e/peak 倍率；文档 "100×" 仅出现在边界/stretch goal/否定表述。
8. **synthetic 不冒充真实**：独立顶层段，`provisional=true`（120/12598）。

## 正确性边界

- amber 证据：500 scans / 103000 peaks，MSScan SHA256 `f60c1647…00859`，payload SHA256 `ee55fe76…2d941f`，直接 rainbow 与 pyteomics 回读在该样本逐点一致。
- 该证据只证明 **该 amber 样本上的适配器透明性与 mzML 无损转换**；不外推其他变体、厂商格式、BioConfirm 真值，也不覆盖 openaraw 服务的包。本语料 openaraw 全部 blocked，其侧正确性与性能本轮无证据。

## 本轮未覆盖

- 未重跑旧 42/57 项公平性套件；green.D 本轮未解码；experimental writer 只在 synthetic 上逐点验证，真实样本 writer 回读未重跑；压缩/精度矩阵与资源上限未压测。
