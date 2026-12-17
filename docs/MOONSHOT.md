# MOONSHOT — 四条验证轨道的可核查规划与证据引用

- 生成时间：2026-12-17 20:30 (+08:00)
- 配套结构化台账：[`../artifacts/verification/moonshot_evidence.json`](../artifacts/verification/moonshot_evidence.json)
- 范围：本文件只做**可核查的规划**与**当前仓库内证据的路径引用**；不重跑历史快照计数，不把愿景写成结论。
- 动作边界：本轮未修改 remote 配置、分支或引用，未执行 push，未创建提交；仅新增本文件与配套 JSON。`src/`、`tests/`、`benchmarks/`、`.github/` 不在本轮改动范围内。

## 0. 证据纪律

1. **事实与规划分离**：每条"当前证据"都指向仓库内可打开的文件与其中登记的字段；规划动作只写判据，不写成已达成状态。
2. **证据等级不混同**：同一适配器对同一参考后端的透明性记录，不等于两个独立解码器的科学互证；静态配置不等于真实执行；回读未通过不发布写出指标。
3. **跳过、阻塞、缺样本不计为通过**：非默认守卫、缺依赖、缺语料均单独登记。
4. **数字以当次产物为准**：历史台账中的旧快照计数与跨轮读数不在本文件复述；复核时按 §6 命令重跑并回填对应产物。
5. **样本边界**：manifest 内 fixture 为真实采集的切片 / m/z 窗口，不是完整原始运行；通过不代表全部仪器与固件变体闭环。

## 1. 轨道总览

| 轨道 | 当前证据状态 | 主要缺口 | 是否依赖外部权限 / 语料 |
| --- | --- | --- | --- |
| T1 独立厂商真值覆盖 | 部分：rainbow 标定 oracle + 独立解析器回读已在部分样本上登记 | centroid 样本缺独立数值参考；厂商导出参考仅覆盖单个样本；辅助通道参考比对有限 | 否（本地可先盘账）；补第二来源时需语料 |
| T2 OpenARaw stride / LZF 可解码性 | 缺口：当前语料中无 openaraw 成功解码的 AcqData 样本；失败原因已逐样本登记 | 失败模式未分流；缺正对照样本；清单依赖状态与本地安装存在漂移 | 正对照样本或上游变体清单需外部来源 |
| T3 真实 macOS | 缺口：无任何 darwin 执行记录；仅 CI YAML 声明与静态检查 | 远程匿名不可达、无凭证；macOS job 是否触发/通过无证据 | 是：需仓库所有者公开仓库或提供 scoped token 并触发 workflow |
| T4 green 大样本导出与可复现性能 | 部分：读取侧扫描对账与流式 / 留存两遍探针有产物；导出与回读按策略 deferred | green 全量导出未执行、无导出回读；解码为单轮 warm 读数，无重复中位数；写指标仍在门槛后 | 否（本地语料在盘即可复测）；写门槛解除需 CI 回读闭环 |

## 2. T1 独立厂商真值覆盖

### 2.1 当前证据（仓库内可核查）

- [`../tests/golden_manifest.json`](../tests/golden_manifest.json)：参考后端 `rainbow 1.10.0` 固定 commit 标定；逐条样本登记容差、provenance、caveats；`backend_status` 同时记录 rainbow 与 openaraw 状态。
- [`../artifacts/verification/all_real_samples.json`](../artifacts/verification/all_real_samples.json)：逐样本对照 rainbow 标定值（扫描数、RT 首尾、TIC 极值/总量/极值位、标定负峰）；`status_counts` 区分有 MS 参考的 verified 与无 MS 参考的 reader_ok 类；`policy` 登记 skip 不计通过、不用合成谱冒充真实采集、回读口径。
- [`../artifacts/verification/real_output_evidence.json`](../artifacts/verification/real_output_evidence.json)：五个样本的 mzML / MS1 / MS2 / MGF / MSP / CSV 导出，经独立解析器（pyteomics、pymzml、独立 CSV 行解析、pyteomics.ms2）回读；`scope` 列出实际覆盖样本，不外推。
- [`../artifacts/verification/redteam_variant_evidence.json`](../artifacts/verification/redteam_variant_evidence.json)：七变体双读者回读记录。
- [`../artifacts/verification/variant_evidence.json`](../artifacts/verification/variant_evidence.json)：证据等级分类（same-backend transparency / cross-backend / pinned rainbow snapshot / independent vendor export / independent XML readback）；厂商导出独立参考仅登记在单个 ICP-MS 样本上。
- [`../artifacts/verification/auxiliary_case_audit.json`](../artifacts/verification/auxiliary_case_audit.json)：辅助通道跨目录与松散扩展名旁路核对；一条扩展名路由缺陷已登记为 defect。
- [`../docs/VALIDATION.md`](../docs/VALIDATION.md) 覆盖表：centroid 两个样本明确标注缺独立厂商数值真值。

### 2.2 缺口

- centroid 样本没有独立 MS 数值参考；适配器与 rainbow 的对照属于同后端透明性，不能当作跨解码器科学一致。
- 厂商导出 CSV 形式的独立数值参考仅覆盖单个样本；不存在第二个独立解码器 oracle（受 T2 阻塞）。
- 纯辅助通道 bundle 的通道级参考比对尚未闭环；松散 `.cg/.sp/.cd/.sd` 扩展名路由缺陷待处理或登记阻断。

### 2.3 下一小时（本地、只读、不改代码）

1. 按 manifest 逐条样本登记证据等级：pinned rainbow snapshot / independent vendor export / independent XML readback / 无参考；结果写入配套 JSON 台账，不改动 `tests/` 与 `src/`。
2. 交叉核对 `all_real_samples.json` 逐样本状态与 manifest 参考可用性；列出"读取正常但无 MS 参考"的条目，避免在叙述中被并入 verified。
3. 复核辅助通道审计产物的 defect / boundary 条目归属，确认其未被计入读取通过。

### 2.4 本周

1. 为 centroid 样本补第二来源参考值，或在 manifest 中显式标记 N/A；不允许用同后端对照替代。
2. 为 UV / CAD 等辅助通道补通道级参考比对；松散扩展名路由缺陷关闭或进入阻断登记。
3. 把已落地的独立解析器回读断言纳入受控套件（默认 / 扩展分级保持不变）；跳过仍单独计数。

### 2.5 达成判据

- 每个 MS 样本都登记参考来源、后端版本、容差与证据等级；无参考样本显式标注。
- 导出回读所用解析器与本仓 writer 实现相互独立；覆盖样本与格式在产物 `scope` 中列明。
- 缺口以清单形式登记，不以少量切片推断全格式覆盖。

## 3. T2 OpenARaw stride / LZF 可解码性

### 3.1 当前证据（仓库内可核查）

- [`../tests/golden_manifest.json`](../tests/golden_manifest.json)：各样本 `backend_status.openaraw` 逐条登记 `fails` / `unsupported_format` 与具体 detail；secondary backend 注明状态为 2026-12-17 本机绑定实测，失败只作证据、不计通过。
- [`../artifacts/verification/variant_evidence.json`](../artifacts/verification/variant_evidence.json)：五个 AcqData 变体的 openaraw 探针条目，异常类型与消息留档；扫描数 / 峰数 / 速率字段为 null，不补全。
- [`../src/agilent_raw/readers/masshunter_openaraw.py`](../src/agilent_raw/readers/masshunter_openaraw.py)：后端懒加载；`auto` 路径回退 rainbow；实际后端标识与回退错误可查询；已产出谱图后失败不重启回退，避免重复扫描。
- [`../src/agilent_raw/readers/masshunter_rainbow.py`](../src/agilent_raw/readers/masshunter_rainbow.py)：LZF 压缩段依赖可选包 `python-lzf`，缺依赖走依赖诊断。
- [`../docs/PERFORMANCE_AUDIT.md`](../docs/PERFORMANCE_AUDIT.md) §2：已提交 fixture 上 openaraw 无可比 ok 样本；失败样本的指标记 null 并保留原因。

### 3.2 缺口

- 当前语料内没有任何 openaraw 成功解码的 AcqData 样本，跨后端科学比对无法成立。
- 失败模式尚未分流：记录 stride 推断失败、LZF 段解析错误、I/O 缺失、格式范围不匹配各自占比；尚不能判断是 wheel 变体不支持、语料变体特殊，还是适配器问题。
- manifest 中 rainbow 依赖阻塞状态与本机实际可选依赖版本可能存在漂移，需要按当次安装状态刷新。

### 3.3 下一小时（本地、只读）

1. 对已挂载的 AcqData bundle 强制 `backend="openaraw"` 做只读探针：记录异常类型、消息、载荷长度、扫描数 null 状态，与 manifest 条目逐条对照。
2. 核对本机 openaraw / python-lzf 实际版本与 manifest 状态；漂移项在台账中标注"待刷新"，不改清单文件。
3. 汇总失败模式分类表（stride / LZF / I/O / unsupported），作为本周分流的输入。

### 3.4 本周

1. 取得至少一个可被 openaraw 解码的 AcqData 正对照样本；若无法取得，则依据上游文档书面登记该 wheel 已覆盖的变体集合与已知边界。
2. 分流 stride 与 LZF 失败：可复现的问题向上游反馈；本仓侧只保留可复跑探针与原因记录。
3. 每个打开的 bundle 都可查询实际服务后端与回退错误；强制后端不被静默切换。

### 3.5 达成判据

- 每个尝试过 openaraw 的样本都有状态（ok / blocked / error / unsupported）与人类可读原因；缺测指标为 null，不推算。
- 存在正对照样本，或 wheel 变体边界有上游依据；失败后端不得在任何汇总中记为本项目通过。

## 4. T3 真实 macOS

### 4.1 当前证据（仓库内可核查）

- [`../artifacts/verification/macos_actions.json`](../artifacts/verification/macos_actions.json)：`macos_runs.observed=false`、`run_count=0`；runner 系统 / 架构 / Python 版本 / 测试总数 / 失败明细 / 日志均为 null；匿名探测全部 404 或限流；未改动 workflow、remote 或引用，未触发 dispatch。
- [`../docs/MACOS_EXECUTION.md`](../docs/MACOS_EXECUTION.md)：核验渠道、权限歧义与需要所有者执行的事项清单。
- [`../docs/DARWIN_BINARY_AUDIT.md`](../docs/DARWIN_BINARY_AUDIT.md)：Darwin 可移植性静态 / 合成审查；报告自身明确未在 macOS 真机或 runner 上执行，不构成平台运行证据。
- [`../.github/workflows/ci.yml`](../.github/workflows/ci.yml)：本地副本声明 `ubuntu-latest` / `macos-latest` 与 Python 矩阵；这是 YAML 声明，不是执行记录。
- [`../tests/test_ci_workflow.py`](../tests/test_ci_workflow.py)、[`../tests/test_platform_static.py`](../tests/test_platform_static.py)：仅做 YAML 解析与元数据静态断言。
- [`../docs/BLOCKERS.md`](../docs/BLOCKERS.md)：macOS 实跑为开放阻断项，负责人为仓库所有者 / 主 Agent。

### 4.2 缺口

- 仓库内不存在任何 darwin 真实执行日志或产物；本地 Linux 结果不能计入平台证据。
- 远程在匿名访问下不可达，无可用于触发 workflow 的 scoped token；手动大语料任务仅 ubuntu 且受 secrets 门禁，不覆盖 macOS。

### 4.3 下一小时（本地、只读）

1. 清点仓库内全部平台相关产物，确认没有被误标为 macOS 执行结果的日志或计数。
2. 列出静态-only 检查清单（YAML 矩阵断言、元数据断言），明确其证据等级。
3. 在配套 JSON 中预置未来真实运行需要回填的字段：run URL、commit SHA、runner OS/架构、Python 版本、通过/失败/跳过总数、失败用例与日志链接；本轮不填数。

### 4.4 本周（依赖所有者动作）

1. 仓库所有者将仓库公开，或提供带 workflow 作用域的 scoped token。
2. 通过 `workflow_dispatch`、向 `main` 推送或发起 PR 触发例行矩阵。
3. 触发后重跑 macOS 核验，采集真实 job 记录并回填 `macos_actions.json`；远程 YAML 与本地副本做一致性比对。

### 4.5 达成判据

- 存在真实 runner 产物：run URL、commit SHA、操作系统 / 架构、Python 版本、测试总数与失败明细可追溯。
- YAML 矩阵条目始终只记为声明；未取得真实运行前，平台状态保持未执行。

## 5. T4 green 大样本导出与可复现性能

### 5.1 当前证据（仓库内可核查）

- [`../artifacts/verification/green_streaming_performance.json`](../artifacts/verification/green_streaming_performance.json)：`reference_parity` 总扫描数与逐通道扫描数对账一致；流式单遍与留存两遍分别计时；RSS 来源标注为 whole-process 当前采样 + `ru_maxrss` 高水位回退；`scope_limitations` 登记单遍 warm、2 vCPU 主机、不报跨后端比值；`cross_backend_ratio_reported=false`、`headline_speedup_claim=false`。叙述件：[`../docs/GREEN_STREAMING_PERFORMANCE.md`](../docs/GREEN_STREAMING_PERFORMANCE.md)。
- [`../artifacts/verification/all_real_samples.json`](../artifacts/verification/all_real_samples.json) `large_sample_green`：bundle 在盘状态、manifest 标定 recording、读取探针资源实测；导出按 manifest `roundtrip=false` 策略 deferred。
- [`../tests/test_performance_fairness.py`](../tests/test_performance_fairness.py) FF-12：大 bundle 扫描集合对等用例，标记 `slow` / `external`，受环境开关与语料挂载门禁；只比扫描集合，不跨峰口径比峰数。
- [`../artifacts/verification/bench_write_latest.json`](../artifacts/verification/bench_write_latest.json)：写出基准默认 suspended；opt-in 结果标 provisional；独立回读匹配是发布写出指标的前置条件；warm cache、`runs=1`；冷缓存因无 drop_caches 权限记 unsupported。
- [`../benchmarks/README.md`](../benchmarks/README.md) 硬规则与 [`../benchmarks/WRITE_RESULTS.md`](../benchmarks/WRITE_RESULTS.md) 门槛条件：不丢扫描/峰、不降精度、不跳校验；合成与真实分段；阻塞后端记原因、缺数记 null。

### 5.2 缺口

- green 全量 mzML / CSV 导出尚未执行；导出产物没有独立回读记录。
- green 解码读数为单遍 warm 区间值，无重复中位数；RSS 为 whole-process 口径，不能归到单通道或单后端；本地无冷缓存测量条件。
- 写出指标在 CI 回读门槛闭环前保持 suspended；当前 opt-in 数字不得进入对外汇总。

### 5.3 下一小时（本地、只读 / 临时产物）

1. 确认 green.D 语料路径在盘；若在盘，按现有脚本重跑只读对等探针，结果写入带日期的新产物，不覆盖既有 JSON。
2. 复核导出仍处于 deferred 状态：本轮不生成 green 全量导出文件，不引用任何写出吞吐数字。
3. 核对性能产物的机器、CPU、后端版本、样本、cache、runs 字段齐全；缺失指标保持 null。

### 5.4 本周

1. 在受控慢路径中执行 green 全量导出（临时 mzML / CSV），用独立解析器回读扫描数、峰数与逐点数组；回读匹配结果登记到新产物。
2. green 解码补重复运行中位数；分段记录 open / decode / write / close；decode 与 write 的 e2e 不混用。
3. 写出指标仅在回读 `match` 后登记；压缩 / 精度跨后端保持一致；合成数据条目继续标 provisional，不代理厂商文件吞吐。

### 5.5 达成判据

- green 导出回读匹配有产物记录；语料挂载时对等用例可执行。
- 性能报告登记机器、后端与版本、样本、cache 状态、runs；冷缓存不可测时明确标 unsupported，不回写冷标签。
- 同委派后端对与跨峰口径对不出倍率；缺测字段为 null。

## 6. 复跑入口（只读复核）

```bash
# 真实样本（默认 / 扩展分级；样本根按本机语料路径设置）
PYTHONPATH=src AGILENT_RAW_SAMPLE_ROOT=<corpus-root> \
  python3 -m pytest tests/test_real_samples.py -v -ra
PYTHONPATH=src AGILENT_RAW_SAMPLE_ROOT=<corpus-root> AGILENT_RAW_SAMPLE_INCLUDE_ALL=1 \
  python3 -m pytest tests/test_real_samples.py -v -ra

# 性能公平性守卫（含大 bundle 对等用例，默认 skip）
PYTHONPATH=src python3 -m pytest tests/test_performance_fairness.py -q -rx

# 基准（写出默认 suspended；opt-in 结果保持 provisional）
python3 benchmarks/bench_decode.py --fixture tests/fixtures/orange.D --runs 3 \
  --json-out artifacts/verification/bench_decode_orange.json
python3 benchmarks/bench_write.py --no-fixture --json-out artifacts/verification/bench_write.json
```

## 7. 边界与不主张事项

- 不发布任何吞吐倍率头条；同委派后端对、跨峰口径对不报比值；冷缓存未实测不写冷读数。
- 不宣称无格式边界的通用转换；清单覆盖的仪器 / 固件变体以 manifest 与产物 `scope` 为准。
- 不写稳定发布、生产可用或套件完成式表述；当前为开发快照，开放阻断项以 [`../docs/BLOCKERS.md`](../docs/BLOCKERS.md) 为准。
- 跳过、阻塞、缺样本不计通过；回读未匹配不发布写出指标；合成 / provisional 数字不引用为厂商文件性能。
- CI YAML 声明不作为 macOS 执行证据；macOS 状态在取得真实 runner 记录前保持未执行。
- 本轮未操作 remote，未创建提交；新增文件仅限本文件与配套 JSON。
