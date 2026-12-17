# F-04 real-fixtures workflow 静态红队报告：lzf / amber profile / 失败保真 / 日志上传

> 审查对象：`.github/workflows/real-fixtures.yml`（Real Agilent fixtures 矩阵任务）
> 审查方式：**静态** YAML + 测试/脚本交叉阅读；未执行 hosted runner，未运行工作流，未修改 parser、未修改实现 workflow、未 commit。
> 关联既有材料：`docs/LZF_CHANNEL_REDTEAM.md`（reader 通道选择缺口 L-1/L-2）、`docs/REAL_FIXTURE_PARSER_ADVERSARIAL.md`（F-01 日志守卫解析缺口）。
> 本地核对：Python 3.12.11，pytest 9.2.0；工作流文件 73 行，矩阵 `ubuntu-latest` / `macos-latest` × Python 3.12。

## 1. 审查范围与判定原则

按任务给定四条对抗线逐项核查：

1. **显式 import lzf**：CI 是否在安装 extra 之后、解码之前显式验证 lzf codec 可导入；
2. **amber profile 通道真实性 + 500 scans / 103000 peaks 硬断言**：工作流运行的测试集里，amber 是否被断言为 profile 通道、扫描数与峰数是否为绝对硬断言；
3. **失败不被洗绿**：pytest 失败是否被 `always()` 守卫步骤、上传步骤或管道写法改判为成功；broad-skip 是否有守卫拦截；
4. **失败时日志上传**：测试步骤失败时日志能否作为 artifact 留存；测试前阶段失败是否有诊断产物。

判定口径：能被现有测试/脚本拦住的记为合理边界；缺闸门、可静默降级、只在生成产物里出现而不在 CI 测试集内断言的记为缺口。行号均对应当前工作树文件。

## 2. 逐项结论矩阵

| 对抗线 | 工作流现状（行号） | 结论 |
| --- | --- | --- |
| 显式 import lzf | L47-48 安装 `pytest` 与 `.[rainbow,lzf,validation]`；全文件无 `import lzf` 校验步骤 | **缺口 W-1**：安装 extra ≠ codec 可导入，无显式导入闸门 |
| amber profile 通道身份 | 测试清单 L58-63；`test_real_amber_profile_bundle` 仅断言谱级 `centroid is False` | **缺口 W-2a**：未断言解码来源通道为 MSProfile.bin/profile datafile |
| 500 scans 硬断言 | `tests/test_masshunter_rainbow.py:399`；`tests/test_real_samples.py:511` 对照 manifest `n_scans_total` | 合理边界 ✓（扫描数有断言） |
| 103000 peaks 硬断言 | 唯一绝对峰数断言在 `tests/test_bench_write_active.py:165`，**不在** L58-63 清单内；readback 只做同源回读比对 | **缺口 W-2b**：峰数未进入 CI 测试集闸门 |
| manifest 参考快照峰数 | `scripts/verify_real_outputs.py:709-773` 对照项无总峰数；`tests/golden_manifest.json` amber reference 无 `peak_count` | **缺口 W-2c**：参考快照未钉峰数 |
| pytest 失败保真 | L56 `set -euo pipefail`；L58-64 `pytest \| tee`；无 `\|\| true`、无 `continue-on-error` | 合理边界 ✓（管道写法不洗绿） |
| `always()` 上传步骤 | L66-72 `actions/upload-artifact@v4`，L67 `if: always()` | 合理边界 ✓（上传不重置 job 结论），但见 W-3b |
| broad-skip 守卫 | 工作流全文件无 `scripts/check_real_fixture_log.py` 引用 | **缺口 W-3a**：F-01 日志守卫未接入流水线 |
| 测试失败日志留存 | L57 创建 `artifacts/ci`；L64 tee 写日志；L71 上传 `artifacts/ci/*.log` | 合理边界 ✓（测试步骤失败时日志已落盘） |
| 测试前阶段失败留存 | L57 日志目录只在 pytest 步骤创建；L72 `if-no-files-found: error` | **缺口 W-4a**：下载/环境阶段失败无日志可传 |
| 失败时中间产物归档 | L71 仅 `*.log`；tmp_path 中间输出、审计 JSON 不上传 | **缺口 W-4b**：排障材料不足 |

## 3. 已确认的合理边界（未发现洗绿）

- **R-1 管道退出码保真**：测试步骤 L56 `set -euo pipefail`，L58-64 `python -m pytest ... | tee <log>`；`pipefail` 保证 pytest 非零退出码贯穿管道。全文件检索无 `|| true`、无 `continue-on-error`、无 job 级容错声明。
- **R-2 `always()` 只控制证据收集**：上传步骤 L67 `if: always()` 保证失败后仍尝试收集 artifact；`actions/upload-artifact@v4` 本身不把已失败的 job 改判成功。job 结论仍由测试步骤的退出码决定。
- **R-3 测试步骤失败时日志存在**：tee 在流水线启动即创建 L64 日志文件，pytest 崩溃/失败前已有部分输出落盘；L71 的 `artifacts/ci/*.log` 路径与之一致。
- **R-4 fixture 下载带校验**：L50-52 调用 `scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold`；amber 清单含 `AcqData/MSProfile.bin`（`scripts/fetch_rainbow_fixtures.py:46-52`，条目在 :51），逐文件 SHA-256 校验。
- **R-5 500 scans 有硬断言**：`tests/test_masshunter_rainbow.py:399` `reader.metadata.scan_count == len(spectra) == 500`；`tests/test_real_samples.py:511` 对照 manifest `bundle_reference.n_scans_total`。
- **R-6 矩阵 fail-fast 不构成洗绿**：L26 `fail-fast: false` 是合理的平台隔离；单平台失败不会被另一平台成功掩盖。

## 4. 可复现缺口（静态定位，未改动任何文件）

### W-1（缺口）lzf 没有安装后显式导入闸门

- 位置：`.github/workflows/real-fixtures.yml:47-48`；`pyproject.toml:76-78`（`lzf = ["python-lzf"]`，未钉版本）；reader 回退 `src/agilent_raw/readers/masshunter_rainbow.py:509-526`；缺依赖转 skip `tests/test_real_samples.py:505-506`。
- 现象：工作流只在 L48 声明安装 `.[rainbow,lzf,validation]`，全文件没有 `python -c "import lzf"`（或等价的版本/后端记录）校验步骤。extra 解析成功不等于编译扩展在该平台可导入；macOS runner 若缺预编译 wheel，问题要等到解码阶段才暴露。
- 放大因素：reader 捕获 lzf 缺失后重试 `hrms=False, centroid=True`（`masshunter_rainbow.py:513-516`），对带 `MSPeak.bin` 的 bundle 可静默降级到 centroid 通道；`test_real_samples.py:505-506` 把 `DependencyError` 转成 `pytest.skip`，缺 lzf 在样本级表现为跳过而不是硬失败。
- 期望契约：安装步骤之后、pytest 之前增加显式导入断言（`import lzf`，记录版本）；profile 通道所依赖的 codec 在 CI 上必须证明可用，不靠解码时回退兜底。
- 修复方向（供 owner）：新增一步 `python -c "import lzf; print(lzf.__version__ if hasattr(lzf, '__version__') else 'ok')"`；必要时在 pyproject 给 `python-lzf` 钉版本或注明平台 wheel 约束。

### W-2a（缺口）amber profile 通道身份未硬断言

- 位置：`tests/test_masshunter_rainbow.py:395-413`（`test_real_amber_profile_bundle`）；磁盘通道 `tests/fixtures/amber.D/AcqData/MSProfile.bin`；manifest `tests/golden_manifest.json` amber 条目。
- 现象：测试断言 500 scans（:399）、谱级 `first.centroid is False`（:409）、极性/RT/有限性，但没有断言实际选中的 datafile 是 profile 通道（MSProfile.bin）。`centroid` 是谱级标志，不是通道身份；若解码器把另一个被标为 profile 的 trace 顶替进来，该标志仍可能为 False。
- 期望契约：断言选中通道的文件名/类别为 profile（与磁盘 `MSProfile.bin` 对应），而不仅是谱级 centroid 标志。
- 修复方向：reader 暴露选中通道名/kind，测试对照 manifest 通道清单断言。

### W-2b（缺口）103000 peaks 不在工作流测试集内做绝对断言

- 位置：工作流测试清单 `.github/workflows/real-fixtures.yml:58-63`；唯一绝对峰数断言 `tests/test_bench_write_active.py:161-165`（`amber["scans"] == 500`、`amber["peaks"] == 103000`），该文件**未列入** L58-63。
- 现状旁证：`scripts/verify_real_outputs.py:276` 计算 `peak_count`、`:663` 计算 `peaks_read_back`；但 `tests/test_real_output_readback.py:150-158` 只断言同源回读的 `peaks_match` / `count_match` / `rt_match`，不对照 pinned 103000。103000 只出现在生成产物 `artifacts/verification/amber_evidence.json:10`、`artifacts/verification/all_real_samples.json:1903`，不是 CI 闸门。
- 风险：amber profile 通道被截断或降采样（峰数少于 103000），只要回读与同源解码逐点一致、扫描数 500 对上，工作流测试仍绿；峰数漂移在 CI 内不可见。
- 期望契约：在工作流运行的测试集里加入 amber 绝对峰数硬断言（500 scans / 103000 peaks），或把峰数纳入 manifest 参考快照并在对照函数中校验（见 W-2c）。
- 修复方向：把 `test_bench_write_active.py` 的 amber 断言拆出一个不依赖写基准报告的纯解码/回读用例纳入 L58-63，或在 `test_real_samples.py` / `test_real_output_readback.py` 增加绝对峰数对照。

### W-2c（缺口）manifest 参考快照未钉总峰数，对照函数不校验峰数

- 位置：`scripts/verify_real_outputs.py:709-773`（`compare_manifest_reference`）；`tests/golden_manifest.json` amber reference 字段：`n_scans, rt_min_first, rt_min_last, rt_monotonic_nondecreasing, tic_max, tic_max_scan_index, tic_total, first_scan_nonzero_peak, mz_axis, tolerances`，**无 `peak_count`**。
- 现象：参考对照覆盖扫描数、RT、TIC、首峰、负峰、单调性；总峰数不在快照内，解码出的峰数漂移不会触发 reference mismatch。
- 期望契约：参考快照补 `peak_count: 103000`（amber），对照函数增加峰数 exact 校验。

### W-3a（缺口）F-01 broad-skip 日志守卫未接入工作流

- 位置：`.github/workflows/real-fixtures.yml` 全文件（检索无 `check_real_fixture_log`）；守卫脚本 `scripts/check_real_fixture_log.py`。
- 现象：后端/oracle/夹具缺失时 pytest 记 `SKIPPED` 且退出码仍为 0；工作流在测试步骤之后没有任何步骤解析 tee 出的日志、校验 passed 地板与 skip 预算/白名单。broad-skip 运行可以让 CI 绿。
- 期望契约：测试步骤之后增加守卫步骤，解析 `artifacts/ci/*.log`；passed 低于地板、skip 超预算/非白名单、存在 failed/errors 时 job 失败。
- 备注：守卫脚本自身的解析缺口另见 `docs/REAL_FIXTURE_PARSER_ADVERSARIAL.md`（A-1…F-1）；接入前应先闭合那些 parser 缺口。

### W-3b（缺口）日志只留存、不在 CI 内裁决；无 junit 聚合

- 位置：`.github/workflows/real-fixtures.yml:58-64`；无 `--junitxml`，无独立日志裁决步骤。
- 现象：CI 判定只看 pytest 退出码；skip 策略、计数对账、失败分类都不在流水线内执行。日志作为 artifact 事后人工检查。
- 期望契约：要么接入 W-3a 的守卫步骤裁决日志，要么导出 junit XML 供后续步骤聚合统计跳过/失败。

### W-4a（缺口）测试前阶段失败没有日志可上传

- 位置：`.github/workflows/real-fixtures.yml:57`（`mkdir -p artifacts/ci` 只在 pytest 步骤）；L50-52 下载步骤；L71-72 artifact `path: artifacts/ci/*.log` + `if-no-files-found: error`。
- 现象：checkout / setup-python / fixture 下载 / 采集阶段失败时，`artifacts/ci` 尚未创建，日志文件不存在；上传步骤以 `if-no-files-found: error` 失败关闭，但不产出任何诊断 artifact（下载脚本的 stdout/stderr 只留在 job 日志里）。
- 期望契约：日志目录在最早步骤创建；下载/环境步骤输出同样 tee 到可上传日志；或对无文件场景降级为 `warn` 并归档其他诊断。

### W-4b（缺口）失败时仅上传文本日志，中间产物与审计 JSON 丢弃

- 位置：`.github/workflows/real-fixtures.yml:71`（`path: artifacts/ci/*.log`）。
- 现象：解码/readback 失败时，`tmp_path` 内的中间导出、审计结果 JSON、部分写出的 mzML/MS2 不上传；排障只能依赖 pytest 文本日志。
- 期望契约：失败时一并归档审计产物与临时输出目录（可按 matrix 分目录）。

## 5. 观察项（未转为工作流改动，供 owner 决策）

- **O-1 未设置 `AGILENT_RAW_SAMPLE_INCLUDE_ALL`**：工作流无 `env:` 块，large/secondary 样本在 CI 恒跳过，与 58 passed / 4 skipped 排练基线一致。需确认这是显式策略而非遗漏；若要覆盖全量样本，应在工作流 env 中显式开启并同步守卫地板。
- **O-2 `python-lzf` 未钉版本**：`pyproject.toml:77` 无版本约束；跨平台（ubuntu/macOS）wheel 可用性只在实际 runner 上才能暴露，本地静态审查无法验证。
- **O-3 macOS 仍是静态边界**：本报告未执行 hosted macOS runner；macOS 上 lzf wheel、reader 行为需以上传的 runner 日志为准（`docs/CI.md` 已声明该边界）。
- **O-4 样本级 skip 条件分散**：`tests/test_real_samples.py:196,206,210,230,240,254,505-506,623` 多处 skip 分支；在 CI 夹具齐备、依赖装全的前提下不应触发。一旦触发，未接入守卫（W-3a）时不会被流水线拦截。
- **O-5 审计脚本的峰数是自洽比对**：`verify_real_outputs.py:246-278` 的峰数统计来自当前解码；readback 比对的是“解码 ↔ 导出回读”，不是“解码 ↔ 上游 rainbow 快照”。峰数漂移只能靠 manifest 快照（W-2c）或独立基准报告（W-2b）发现。

## 6. 核对命令与边界

```bash
cd /home/user/Doubao/chats/38461044007572994/uniconvert-public
# 静态核对：工作流无守卫/junit/continue-on-error 引用
grep -nE "check_real_fixture|junit|continue-on-error|AGILENT_RAW_SAMPLE" \
  .github/workflows/real-fixtures.yml
# 工作流测试清单内是否有 103000 绝对断言（预期：仅 test_bench_write_active.py 命中）
grep -rn "103000" tests/
# 既有实现测试回归（未被本次改动触碰）
python -m pytest tests/test_real_fixture_workflow.py -q
```

- 本次红队只新增本报告；未修改 `.github/workflows/real-fixtures.yml`、未修改 reader/测试实现、未触碰 F-01 owner 文件（`scripts/check_real_fixture_log.py`、`tests/test_real_fixture_log_guard.py`、`tests/test_real_fixture_log_parser_adversarial.py`）。
- 未 commit、未推送 remote；工作树内其他并行改动不属于本报告范围。

## 7. Owner 修复状态（2026-12-17 复测）

- **已闭合**：W-1（显式 `import lzf` 步骤）、W-2a（amber 选中通道 `native_file == MSProfile.bin` 硬断言）、W-2b（500 scans / 103000 peaks 绝对硬断言进入 workflow 步骤）、W-3a（F-01 守卫 `if: always()` 接线，读取同一 tee 日志，非零中断 job）、W-4a（`artifacts/ci` 早建，下载 / 环境阶段 tee 诊断日志）。
- **边界（未在本轮闭合）**：W-2c manifest `peak_count` 快照；W-3b JUnit XML 聚合（裁决改由守卫步骤完成）；W-4b `tmp_path` 中间导出归档（仅上传仓库内审计 JSON 与文本日志）。
- 静态契约由 `tests/test_real_fixture_workflow.py` 锁定；口径与残留限制见 [`REAL_FIXTURE_SKIP_GUARD.md`](REAL_FIXTURE_SKIP_GUARD.md) §3、§6。
