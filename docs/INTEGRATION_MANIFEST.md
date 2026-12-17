# 本轮集成清单（Integration Manifest）

- 刷新时点：2026-12-17 21:21 (+0800)；本清单按 git 现场重取，**不沿用旧快照的 HEAD、套件计数或归属**。
- 当前 HEAD：`ffc6f1e941519757ca66d430b9ffc54974d9e6c6`（`docs(verification): distinguish stale pytest cache from regressions`），分支 `main`；请求保护基线 `9a14151e2257ca1e1c17c35ada54c936294737b8`（`ci(macos): add verified real-fixture decoding and readback job`）。提交顺序按 `git log` 现场排列，不按记忆。
- 机器可读副本：`artifacts/verification/integration_manifest.json`。
- 环境：Python 3.12.11，pytest 9.2.0，Linux x86_64；定向命令统一为 `PYTHONPATH=src python3 -m pytest <target> -q`。
- 远端：`origin https://github.com/Catosine/uniconvert.git`；本地 `refs/remotes/*` 为 **0**，从未 fetch、从未 push，无远端 ref 可比对 ahead/behind。
- **当前 HEAD 完整套件仍在独立 worktree 执行中**（槽 `s_000zqAG79mF`），结果未返回；本清单不宣称最终全套绿。

## 1. 测试口径与共享 WIP 界定

- 本清单只登记本轮**定向套件**在刷新时点的实测结果；旧一轮全量 / 干净克隆 / 扩展语料套件计数属并行修复期历史快照，**不作为 HEAD 测试证据复述**。
- 状态：`committed`（已落入 Main 提交）、`wip_in_tree`（修复在未提交工作树内，定向证据已登记但未经 Main 复核）、`open`（尚无树内修复，仅发现项 / 排队项）。
- **共享 WIP 不是最终 HEAD**：工作树中 `convert.py` / `abf.py` 及一批未跟踪红队套件处于多 worker 并发中途改码状态；同一套件不同轮次结果可能波动（见 §3.3）。这些未提交改动与偶发失败均不构成 HEAD 通过或失败结论；WIP 落定后须全套复跑，确认无顺序 / 共享状态回归。
- 静态 / 合成 / Linux 本地检查不构成 macOS runner 执行证据；provisional 写基准不作为发布吞吐。

## 2. 已提交修复（HEAD `ffc6f1e` 可达）

表内提交按 `git log` 现场顺序（新→旧）排列；触碰文件与回归口径以提交内容为准。工作树中对应文件若再有本地改动，归入 §3 WIP 分组，不重复记为已提交。

| ID | 标题 | 提交 | 落地内容 | 残留 / 待办 |
| --- | --- | --- | --- | --- |
| casefold-recheck | 区分陈旧 pytest 缓存与真实回归 | `ffc6f1e941519757ca66d430b9ffc54974d9e6c6` | `docs/CASEFOLD_CURRENT_RECHECK.md`、`artifacts/verification/casefold_current_recheck.json`、`logs/casefold_current_recheck_20261217.log` | 缓存陈旧导致的假回归与真实失败分开标注；回归结论以干净 worktree 复跑为准 |
| perf-anchor | 性能证据时点绑定到真实日志 | `40187479b69fa64cf6607ee7a2468d6baa53fb13` | `performance_redteam_hourly.json/.md` 与留存日志绑定实际命令 / 时点 | 见 perf 行残留 |
| darwin-doc | Darwin 静态可移植性审计留存 | `1a22f2485fe8f255d92554292fda2a78c05ff5e3` | `docs/DARWIN_BINARY_AUDIT.md` | 静态 / 合成结论，非 macOS runner 证据 |
| L1 | reader 侧尊重显式 profile / centroid 请求，不再被盘上 peak 顶替 | `95c976eca47f03e2f8adec929d9a9ca45577e0b3` | `masshunter_rainbow.py`、`masshunter_openaraw.py`；`test_lzf_channel_redteam.py`、`docs/LZF_CHANNEL_REDTEAM.md` | openaraw 适配层默认 / 时序回退分类仍有未跟踪红队失败（见 §3.2 L1-residual） |
| wtree | 发布测试支持关联 git worktree | `9fa36432d8371f55f9acd6475d8d56620b9725ad` | `test_docs_license.py` | — |
| claims | 发布口径对齐与公开证据净化 | `eea53237cd09297e84d64810d91db7c08012bdbc` | CHANGELOG/README/OKR/RELEASE 等与历史路径净化产物 | 93/93 计数待补日志或撤下（见 §6 旧语境） |
| SEC-06 | large-corpus job 的 URL 与 SHA-256 均硬校验，校验无条件执行；real-fixture skip 守卫脚本就位 | `16f56acb1b52bb76d1d5821ec1037b5b1d7227b6` | `.github/workflows/ci.yml`、`test_ci_workflow.py`、`test_ci_security_redteam.py`、`check_real_fixture_log.py`、`test_real_fixture_log_guard.py` | 守卫**尚未接线进 Main real-fixtures workflow**（见 F-01，正在执行）；仓内固定 bundle SHA-256 清单加固；hosted manual job 证据 |
| evidence | 台账 / 科学与可移植性证据留存 | `c6c43e481d85b87e2689ac37a3bfbb22e9c2a6ea` | 一批审计 JSON 与对应 docs | — |
| mzml-loc | mzML 源位置可移植（不写检出绝对路径） | `94e3739612357f25457f9da25ddd4ca53f407e9d` | `writers/mzml.py`；`test_mzml_source_location.py` | 跨克隆整文件 sha256 口径在文档中注明 |
| psims | validation extra 显式声明 `psims>=1.4`，NOTICE 补齐许可链，validation extras 自包含 | `57686130dbf48b0580b40e2246053fd2c9723a67` | `pyproject.toml`、`NOTICE.md`；`test_validation_extra_static.py`、`test_validation_extra_redteam.py`；许可 / 打包审计产物 | 干净克隆 mzML 字节级差异未查；隔离安装 e2e 在提交后刷新 |
| perf | 性能红队 D1 身份归一化、D2 write RSS 来源字段、D3 冷缓存标签 unsupported | `f8e40b6e6714aa1e40036d7acf2af43b6da0edd2` | `bench_decode.py`、`bench_write.py`、`test_performance_fairness.py`、`test_bench_write_active.py` | write 回读逐点容差比对；cold cache / 重复中位数；green 全量导出 + 独立回读（Q5，在执行） |
| A1/B1 | MassHunter casefold 单匹配；辅助通道后缀集对齐（`.cg/.sp` 接受，`.cd/.sd` 拒绝，AcqData 上溯 bundle） | `80f9ded59f5f6c96668b1d3124a09de13e087680` | `masshunter_rainbow.py`、`masshunter_openaraw.py`、`auxiliary.py`、`registry.py`；`test_darwin_static_portability.py`、`test_casefold_redteam.py`、`test_standalone_channels.py`、`test_auxiliary_loose_suffix.py` | hosted macOS runner 证据；同名大小写冲突 ambiguous 合成用例；修复后辅助通道审计重跑 |

### 2.1 性能定向证据（已提交）

- 留存日志 `logs/performance_redteam_hourly_20261217.log`：开始 `2026-12-17T21:02:57+08:00`，结束 `21:03:21+08:00`，**46 passed / 1 skipped**，退出码 0；skip 为 `AGILENT_RAW_INCLUDE_ALL` 未设置的大 bundle 用例。
- 该计数绑定到证据时点提交 `4018747`（当前 HEAD `ffc6f1e` 可达）；探索性探针数值不得脱离 JSON 的输入、basis 与 provisional 标记引用为发布性能倍率。

## 3. 工作树未提交 WIP（刷新时点 21:17，非 HEAD 结论）

工作树处于多 worker 并发中途改码状态；下列分组为归属提示，不代认领修复。未跟踪集合随并发新增增长，当前 **46** 项；逐条清单与槽位归属以 `docs/AGENT_ROTATION_ROSTER.md` §2 为准。

### 3.1 跟踪修改（按归属提示分组）

| 分组 | 文件 | 状态 |
| --- | --- | --- |
| D4 / ABF src | `src/agilent_raw/convert.py`、`src/agilent_raw/writers/abf.py`、`tests/test_convert_error_contract.py` | wip_in_tree |
| F01 / F04 fixture 门 | `.github/workflows/real-fixtures.yml`、`scripts/check_real_fixture_log.py`、`tests/test_real_fixture_workflow.py` | in_progress（守卫接线 + lzf / amber 硬断言进行中） |
| 脱敏缺陷修复 | `scripts/sanitize_public_evidence.py` | done（轮换槽 `s_000z4vfGnOs`；对抗 27 passed、卫生 13 passed，未提交） |
| L1 / openaraw residual | `src/agilent_raw/readers/masshunter_openaraw.py` | wip_in_tree |
| Notebook | `notebooks/quickstart.ipynb`、`tests/test_notebook_acceptance.py` | wip_in_tree |
| 文档 / 证据台账（其他 wave owner） | `CHANGELOG.md`、`README.md`、`docs/ARCHITECTURE.md`、`docs/CEO_ACCEPTANCE.md`、`docs/CLI_TESTING.md`、`docs/FORMAT_SUPPORT.md`、`docs/LINUX.md`、`docs/MACOS_CI_REDTEAM.md`、`docs/MOONSHOT.md`、`docs/OKR.md`、`docs/PERFORMANCE_AUDIT.md`、`docs/PORTABILITY_AUDIT.md`、`docs/RED_TEAM_AUXILIARY.md`、`docs/RED_TEAM_BINARY.md`、`docs/RED_TEAM_TEXT.md`、`docs/RED_TEAM_WRITERS.md`、`docs/TEST_ISOLATION.md`、`docs/VALIDATION.md`、`docs/VARIANT_EVIDENCE.md`、`docs/ALL_REAL_SAMPLES.md`、`docs/HOURLY_RELEASE_EVIDENCE.md`、`docs/AGENT_ROTATION_ROSTER.md` | 未代认领 |

### 3.2 未跟踪在途产物（按方向分组，21:17 时点）

- D4 / flock 原子输出：`tests/test_atomic_output_concurrency.py`、`tests/test_atomic_output_redteam.py`、`tests/test_flock_process_redteam.py`、`docs/ATOMIC_OUTPUT_REDTEAM.md`、`docs/FLOCK_PROCESS_REDTEAM.md`、`artifacts/verification/flock_process_redteam.json`、`scripts/probe_flock_crash_semantics.py`。
- ABF provenance：`tests/test_auxiliary_abf_metadata_redteam.py`、`tests/test_auxiliary_abf_metadata_adversarial.py`、`docs/AUXILIARY_ABF_METADATA_REDTEAM.md`、`docs/AUXILIARY_ABF_METADATA_ADVERSARIAL.md`。
- L1 residual / openaraw：`tests/test_explicit_profile_semantics_redteam.py`、`tests/test_openaraw_centroid_default.py`、`docs/OPENARAW_CENTROID_DEFAULT.md`。
- MS2 前体契约：`tests/test_ms2_precursor_contract_redteam.py`、`docs/MS2_PRECURSOR_GAP.md`。
- green 全量 mzML 回读：`scripts/verify_green_full_mzml.py`、`docs/GREEN_FULL_MZML_READBACK.md`、`artifacts/verification/green_full_mzml_readback.run.log`（JSON / 报告未写出）。
- 证据卫生 / 脱敏 / 日志解析对抗：`tests/test_evidence_sanitizer_adversarial.py`、`tests/test_real_fixture_log_parser_adversarial.py`、`tests/test_evidence_freshness.py`、`docs/EVIDENCE_TIME_CLAIM_REDTEAM.md`、`docs/EVIDENCE_SANITIZER_ADVERSARIAL.md`、`docs/REAL_FIXTURE_PARSER_ADVERSARIAL.md`、`docs/REAL_FIXTURE_LZF_PROFILE_ADVERSARIAL.md` 及对应 JSON / 脚本。
- 其他验收 / 审计槽产物：提交完整性、psims 当前 HEAD、分发产物、Notebook 干净克隆、时钟作用域红队等文档 / JSON，见名册 §2.2。
- 本清单自身：`docs/INTEGRATION_MANIFEST.md`、`artifacts/verification/integration_manifest.json`。

### 3.3 在途定向实测（WIP，不作 HEAD 证据）

> 下列定向计数为本轮工作树时点观测；当前 HEAD 完整套件仍在独立 worktree 执行（`artifacts/verification/d4_full_latest.log` 尚无汇总行），未形成最终全套结论。`d4_targeted_extra.log` 记录定向扩展 **212 passed**。

| 方向 | 定向套件 | 本轮观测 | 备注 |
| --- | --- | --- | --- |
| D4 | `test_atomic_output_concurrency.py` + `test_atomic_output_redteam.py` | 合并本轮 **54 passed**；前几轮出现过 flock EAGAIN/EACCES 重试计数、无 token 释放等失败，重跑未稳定复现 | 同目标并发提升 / 覆盖契约与锁重试时序仍在 WIP；失败轮次属共享中途状态，不计 HEAD |
| ABF | `test_auxiliary_abf_metadata_redteam.py` | **12 passed**（基线 provenance 8 项已在工作树落地） | 未提交；待 Main 落定 + 独立复核 + 全套不回归 |
| ABF 对抗 | `test_auxiliary_abf_metadata_adversarial.py` | **30 passed / 4 failed** | 失败：非有限 `native_metadata` / `wavelengths` 在 strict 与 resample 两路径的清洗或丢弃 |
| L1 residual | `test_explicit_profile_semantics_redteam.py` | 随 reader 提交回归绿 | openaraw 适配另测 |
| openaraw 默认 | `test_openaraw_centroid_default.py` | **6 failed** | 默认 / 迭代时序回退下 centroid 分类与文档边界断言未对齐；WIP |
| MS2 契约 | `test_ms2_precursor_contract_redteam.py` | 本批 **20 passed / 10 failed**，其中 **6** 项失败落在 gap reader | 隔离窗口 / CE / 前体 m/z 未提升到模型、未在 mzML / 文本方言 / CLI / manifest 中透出；WIP |
| flock 进程 | `test_flock_process_redteam.py` | 1 项失败：报告产物的 Linux 实测 / macOS 静态边界记录 | WIP |

> 上述失败用例均为普通断言，未标 xfail、未删除；WIP 落定后须按 §1 全套复跑确认。

## 4. Main 已有文件（不可覆盖）

请求保护基线 `9a14151` 触碰 / 新增：

- `.github/workflows/real-fixtures.yml`
- `README.md`
- `docs/CEO_ACCEPTANCE.md`
- `docs/CI.md`
- `logs/real_fixture_ci_rehearsal.log`
- `tests/test_real_fixture_workflow.py`

基线之后落 Main 的波次提交（§2）连同全部跟踪文件构成 Main 基线；波次改动未经文件 owner 复核不得覆盖其内容。本清单只新增自身与配套 JSON，未修改 `src/` 或其他跟踪文件。工作树中其他 owner 的本地修改（§3.1）提交前须与对应 owner 核对。

## 5. 开放项与待认证队列

### 5.1 开放项登记

| 标记 | 来源 | 状态 | 事项 | 归属 |
| --- | --- | --- | --- | --- |
| D4 | `docs/ATOMIC_OUTPUT_REDTEAM.md`；convert / abf | wip_in_tree，仍开放 | 同目标并发创建的提升 / 覆盖契约、flock 重试时序与成对锁释放；锁 payload 所有者 / 时间戳契约在 WIP 中对齐 | convert / writer owner |
| ABF | `docs/AUXILIARY_ABF_METADATA_REDTEAM.md` | wip_in_tree，provenance 基线已绿、对抗清洗开放 | sidecar `channels[]` 检测器 / 信号 / 波长 / 原生文件 / 方法 / 来源 / 通道标签 / 原生元数据清单；非有限值清洗或丢弃契约未闭环 | ABF owner（D4 邻接） |
| L1 | `95c976e`；`docs/LZF_CHANNEL_REDTEAM.md` | reader 侧已提交；openaraw 适配 residual 开放 | 显式 profile 不被盘上 centroid 顶替；openaraw 默认 / 时序回退分类待对齐 | reader / openaraw 适配 owner |
| F-01 | `docs/REAL_FIXTURE_SKIP_GUARD.md`；`macos_ci_redteam.json`；槽 `s_000zqAGg180` | **in_progress** | parser 只取最后一个合法 terminal 摘要并校验节点总数；守卫脚本与测试就位，但 `if: always()` 守卫步骤尚未接线进 `.github/workflows/real-fixtures.yml`；hosted 运行证据未返回 | CI owner（实现槽在跑） |
| F-04 | `macos_ci_redteam.json`；`docs/LZF_CHANNEL_REDTEAM.md`；槽 `s_000zqAGg180` | **in_progress** | macOS 缺 `python-lzf` 时 profile 通道静默降级；reader 侧请求门控已在 `95c976e` 修正；runner 侧 import lzf + amber profile 通道存在 / scans=500 / peaks=103000 硬断言正在接；arm64 wheel 可用性与 macOS 运行证据待 F01 槽一并闭合 | CI / reader owner |
| B36 | `docs/BLOCKERS.md`；`docs/MACOS_EXECUTION.md` | open | 无可见 macOS runner 执行证据；本地 Mac 离线，匿名 Actions 探针不可见。静态 YAML / Linux 结果 / 合成用例不得记为 macOS 通过 | 仓库维护者 + CI owner |
| push | `artifacts/verification/github_remote_state.json` | open（未授权） | 仅匿名；`refs/remotes/*` = 0，从未 fetch / push；404 / 403 / 401-equivalent，远端 ref 状态不可见 | 仓库维护者 |
| green 全量 mzML | `docs/MOONSHOT.md` §5；`green_export_resource.json`；槽 `s_000zqAG7bnc` | **in_progress**（非 deferred） | 约 1.04 GiB 派生 mzML 正在由 pyteomics 流式逐谱回读 scan / peak 数、有限 m/z 强度、RT / 通道映射与抽样数值；回读 JSON / 报告尚未写出，结果未返回，不得记为回读通过。读取侧扫描对账与流式 / 留存两遍探针为先 | writer / 性能 owner；科学验收 owner |
| MS2 | `docs/MS2_PRECURSOR_GAP.md`；槽 `s_000zqAG7QUX` | wip_in_tree，差距分析在跑 | MS2 仅 silver 变体为真实 MS2；gap reader 隔离窗口 / CE / 前体 m/z 未提升到模型、未在 mzML / 文本方言 / CLI / manifest 中透出；最小合成契约普通失败保留，未 xfail / skip | reader / writer owner |

### 5.2 排队队列

| 队列 | 事项 | 前置条件 | 当前状态 | 归属 |
| --- | --- | --- | --- | --- |
| Q1 | GitHub 认证 + 非强制 push | 仓库公开，或提供 scoped token；认证后 `ls-remote` / `fetch` 只读核对 ahead/behind | 仅匿名；0 remote ref；从未 fetch / push | 仓库维护者 |
| Q2 | Actions macOS hosted run | Q1 远端可见后触发 workflow | 0 observed run；B36 open | 维护者 + CI owner |
| Q3 | 本地 Mac 执行 | 本地 Mac 在线可达 | 本地 Mac 离线 | 本地操作者 |
| Q4 | 独立厂商真值补源 | 第二来源参考值，或 manifest 标 N/A | copper/gold/centroid 样本缺独立数值真值；同后端对照不得替代 | 科学验收 owner |
| Q5 | green 全量导出 + 独立回读 | green 语料在盘；受控慢路径；独立解析器回读 | **in_progress**：`s_000zqAG7bnc` 流式回读中，回读产物未写出；读取侧扫描对账一致先记录，全量 mzML/CSV 回读结果待返回 | writer / 性能 owner |

### 5.3 当前 20 槽分工（对话层时点回报，明细见 `docs/AGENT_ROTATION_ROSTER.md`）

口径以名册为准；进程列表 / 目录代理不能归名到个人，PID 不映射方向。

- 工作槽 **working = 20**（平台 cap 20）：**原有 active 3 + 本轮新任务 17**；不沿用旧快照"恢复旧槽 17 + 新建 3"的拆分。`idle` / `done` / `terminated` 为历史波次归类，**不计入当前并发**；不虚报 22 / 40 路并发。
- 原有 active：`o_000zDW2l63A`（编排）、`m_0cwrBVM9LiW`（主集成）、`s_000zDW2PFPw`（遗留真实样本黄金测试）；遗留归档槽 `s_000zo4pXyPx` 仍被唤起，计数以编排板为准。
- 本轮 17 新槽（`s_000zqAG7*`）覆盖：提交完整性、psims 当前 HEAD 验收、证据时间红队、当前 HEAD 全套、ABF 对抗红队、显式 profile 红队、OpenARaw 默认语义、green 全量 mzML 回读、MS2 前体红队、Notebook 干净克隆、时钟作用域红队、集成清单刷新、分发产物审计、fixture 日志解析红队、证据脱敏红队、flock 进程红队、OKR / 阻断刷新。
- 实现 / 轮换槽：`s_000zqAGg180`（F01/F04 fixture 门实现，in progress）；`s_000z4vfGnOs`（证据脱敏缺陷修复，**完成槽原位轮换**自脱敏红队槽）。
- 四个业务方向：T1 独立厂商真值 → Q4；T2 OpenARaw stride / LZF 可解码性；T3 真实 macOS → Q2、Q3；T4 green 大样本导出与可复现性能 → Q5。跨方向角色：OKR 负责人、Moonshot 规划、core / binary / writer / text / auxiliary / 性能公平性红队；实现与复核不同槽自证。

## 6. 未主张、边界与旧语境计数

- **942 / 928 / 93 属旧语境，不作本轮 HEAD 证据**：942 passed / 0 failed / 5 skipped 是带本地夹具的**开发检出**旧一轮结果；928 passed / 0 failed / 19 skipped 是清理历史后的**干净公开克隆**旧一轮结果；`93/93` 扩展检查无日志 / 命令 / 产物可复核（见 `docs/RELEASE_CLAIMS_AUDIT.md` CNT-01…04、B34-09）。两套收集总数均为 947，环境不等价；本清单不复述为当前 HEAD 套件结论。
- 旧全量 / 干净克隆 / 扩展套件计数不是本轮 HEAD 测试证据；静态 / 合成 Linux 检查不是 macOS runner 执行证据。
- 本轮未 fetch、未 push、未创建提交；远端 URL / 分支 / ref / 工作流未改动。
- provisional 写基准不发布为吞吐数字；同后端适配器一致不是双解码器科学互证。
- D4 同目标并发提升契约、ABF 对抗清洗、openaraw 默认回退、MS2 前体字段提升在对应 WIP 闭环前保持开放。
- 本清单引用的审计产物结论以产物自述为准；未逐一独立复算，复核时按 `docs/OKR_EVIDENCE.md` §8 规则重跑并覆盖旧读数。
