# 证据时间与声明卫生独立红队（Evidence Time/Claim Redteam）

- 审计时间：2026-12-17 21:05:39 (+08:00，Asia/Shanghai)
- 审计模式：只读扫描；未编辑任何 owner 文件，未 commit，未访问 remote。
- 配套机器可读证据：`artifacts/verification/evidence_time_claim_redteam.json`
- 说明：本仓库工作区与并行 owner 共享，扫描期间有新未跟踪测试出现；下列文件/行号锚定 21:05:39 基线状态。

## 1. 扫描口径

**在范围文件**（`git status --short` 中修改或未跟踪的 docs 与 `artifacts/verification/*.json`）：

| 文件 | 状态 |
| --- | --- |
| `docs/PERFORMANCE_REDTEAM_HOURLY.md` | modified |
| `artifacts/verification/performance_redteam_hourly.json` | modified |
| `docs/ATOMIC_OUTPUT_REDTEAM.md` | untracked |
| `docs/AUXILIARY_ABF_METADATA_REDTEAM.md` | untracked |
| `docs/DARWIN_BINARY_AUDIT.md` | untracked |
| `docs/INTEGRATION_MANIFEST.md` | untracked |
| `docs/LZF_CHANNEL_REDTEAM.md` | untracked |
| `artifacts/verification/integration_manifest.json` | untracked |

既有 wave 提交中的 tracked docs/JSON/日志只作为**被引用的历史快照**对照，不在本轮重新审计；凡在范围声明依赖这类快照，条目内会标明。

核查维度：未来时间、计划时间冒充实测、旧 HEAD/旧计数混入、共享工作区失败被忽略、无命令/日志的性能数字、本地路径泄漏。

## 2. 结论先行

- 共 **13 条**发现：**high 4 / medium 7 / low 2**。
- **没有发现晚于审计时钟的未来时间戳**；hourly 证据 JSON 早期草稿里的 21:20 未来时间已被置空并标注 basis。
- 最需要在发布前闭环的三件事：
  1. 集成清单仍把旧提交 `f8e40b6` 标为当前 HEAD（实际 HEAD 已到 `9fa3643`），且混入了旧基线的文件计数与旧 perf 快照（ETC-01/02/03/04）。
  2. D4-01 在仓库内存在**相反状态**：红队报告与清单记 1 failed 未闭合，Darwin 审计却记“9 例全绿已修复”（ETC-05）。
  3. 三份新文档泄漏了本机绝对路径与 `/tmp` venv 解释器路径（ETC-10）。
- 多项聚合通过计数（84 / 177 / 178）与并发压力 480 次探针结果没有留存命令、日志或机器可读产物（ETC-07/09）。

## 3. 基线事实（git 实测）

| 提交 | 提交时间 (+0800) | 该提交跟踪文件数 |
| --- | --- | ---: |
| `9a14151` | 20:32:56 | 143 |
| `80f9ded` | 20:50:34 | — |
| `f8e40b6` | 20:51:52 | 148 |
| `eea5323` | 20:57:24 | — |
| `9fa3643`（实际 HEAD） | 20:58:48 | 当前工作区跟踪 218 |

计数来源：`git ls-tree -r --name-only <commit> | wc -l` 与 `git ls-files | wc -l`。

## 4. 发现清单

严重度：**high**（发布状态/对外声明与证据矛盾，或公开产物泄漏本地路径）；**medium**（不可复算的计数/数字、当前记录混入旧快照、配套文件内部不一致）；**low**（时间口径或命名漂移）。
分类：`current_claim`（作为当前状态陈述）、`stale_snapshot`（早期时点快照，不能当现状读）、`inconsistency`（两份在范围记录互相矛盾）、`leak`（本地绝对路径）、`unverified_number`（无命令/日志/产物支撑的计数或数值）。

### ETC-01 旧 HEAD 被标为当前 HEAD — high · current_claim

- 文件：`artifacts/verification/integration_manifest.json:5`；配套 `docs/INTEGRATION_MANIFEST.md:4`
- 声明：`head_sha` = `f8e40b6e6714aa1e40036d7acf2af43b6da0edd2`，MD 称其为当前 HEAD。
- 核查：`git rev-parse HEAD` = `9fa36432d8371f55f9acd6475d8d56620b9725ad`；`f8e40b6` 之后还有 `eea5323`（20:57:24）与 `9fa3643`（20:58:48）两个提交。
- 问题：读者以 `f8e40b6` 为基线会漏掉两个后续 wave 提交，按过期工作区评估测试与证据新鲜度。
- 修复：工作区静止后把 `head_sha` 刷新为 `9fa3643`（或当时实际 HEAD）并重跑定向套件；若保留旧基线，改字段名为 `baseline_at_manifest_time`，另设 `head_at_audit`，避免旧基线被当成当前 HEAD。

### ETC-02 旧基线文件计数错配到所标 HEAD — medium · inconsistency

- 文件：`artifacts/verification/integration_manifest.json:8`
- 声明：`tracked_file_count_at_head`: 143。
- 核查：`9a14151` = 143，`f8e40b6` = 148，当前跟踪集 = 218。143 属于基线 `9a14151`，不属于清单里命名的 HEAD `f8e40b6`。
- 修复：按实际命名的提交重新计数，或把计数改标为 `9a14151` 基线计数，不再表述为 at-HEAD 计数。

### ETC-03 同一份清单混用两个基线提交 — medium · inconsistency

- 文件：`artifacts/verification/integration_manifest.json:12`
- 声明：`scope.basis` 写 “current git status against HEAD 9a14151”，而 `repo.head_sha` 写 `f8e40b6`。
- 问题：文件分组与证据归属无法落到单一基线上。
- 修复：选定一个基线提交，两处字段一致；明确文件分组是对 `9a14151` 还是 `f8e40b6` 计算的。

### ETC-04 perf 行混入 O2 修复前快照 — high · stale_snapshot

- 文件：`artifacts/verification/integration_manifest.json:192-227`（notes 见 :220，pending 见 :222）；配套 `docs/INTEGRATION_MANIFEST.md:23`
- 声明：perf 行仍记 “write 回读仍仅比计数，逐点容差比对未补”，定向结果 35 passed / 1 skipped + 7 passed。
- 核查：`performance_redteam_hourly.json` fix_round_2（:246-254、:585）与 `PERFORMANCE_REDTEAM_HOURLY.md` §O2（:82-93、:13）已记录 O2 修复：逐点 RT/m/z/intensity 回读、`fidelity_status=verified`、46 passed / 1 skipped。
- 问题：当前集成清单内嵌了一份 O1/O2/O3 之前的快照；读清单的人会以为 write 回读仍只比计数，并引用 35+7 的旧计数。
- 修复：把 perf 行刷新到 O1-O3 后状态（逐点回读已修复；46 passed / 1 skipped 并附 hourly 验证日志）；或显式标注该行 “pre-O2 snapshot, superseded by PERFORMANCE_REDTEAM_HOURLY”，并移除“逐点回读未补”的待办。

### ETC-05 D4-01 状态在两份文档间相反 — high · inconsistency

- 文件：`docs/ATOMIC_OUTPUT_REDTEAM.md:7, 35, 125`；交叉：`integration_manifest.json:62, 76-82`、`docs/DARWIN_BINARY_AUDIT.md:195-222, 307-309`
- 声明：红队报告与清单记 D4 partial，`test_atomic_output_redteam.py` 8 passed / 1 failed（`test_concurrent_creators_do_not_clobber_each_other_without_overwrite`）；Darwin 审计 §3.4 D4-01 与 §6.1 记同一缺陷已修复，独立红队 9 例全绿。
- 核查：工作树确有提升/成对锁实现（`src/agilent_raw/convert.py:78,88,256,293`；`src/agilent_raw/writers/abf.py:585,588,687`），但本次只读扫描未重跑该红队用例，当前通过/失败未独立复现。
- 问题：同一仓库对 D4-01 同时持有“未闭合失败”与“已修复全绿”两种现状声明，发布材料不能两头挂。
- 修复：在静止工作树重跑 `PYTHONPATH=src python3 -m pytest tests/test_atomic_output_redteam.py -q`，留存结果与日志后只保留一种状态：全绿则更新红队报告与清单 D4 行为 fixed；仍失败则回退 Darwin 审计的全绿表述。不得用 xfail、删用例或放宽断言转绿。

### ETC-06 perf 定向计数三处不一致且缺日志映射 — medium · unverified_number

- 文件：`performance_redteam_hourly.json:521, 585`；交叉：`integration_manifest.json:205, 210`、`PERFORMANCE_REDTEAM_HOURLY.md:13`
- 声明：同一对测试模块出现三个计数：D1-D3 轮 17 passed + 7 passed；清单 perf 行 35 passed, 1 skipped + 7 passed；fix_round_2 / MD 46 passed, 1 skipped。
- 核查：留存日志 `logs/performance_redteam_hourly_20261217.log` 只覆盖 HEAD `9fa3643` 上的 46 passed / 1 skipped（21:02:57–21:03:21，退出 0）；17+7 与 35+7 没有附日志。
- 修复：每个计数标注轮次、精确命令、日志路径与 HEAD；归档被取代的旧轮次计数，不要与当前计数并列。

### ETC-07 聚合套件计数与单样本耗时无留存输出 — medium · unverified_number

- `docs/ATOMIC_OUTPUT_REDTEAM.md:100`：相邻契约回归 84 passed，无命令/日志。
- `docs/AUXILIARY_ABF_METADATA_REDTEAM.md:107`：相关套件 178 passed / 1 skipped，无日志。
- `docs/DARWIN_BINARY_AUDIT.md:323-324`：合并 MassHunter / redteam binary / registry / platform / linux-compat 套件 177 passed；amber RT 2.452 s。
- 核查：`logs/` 下既有日志分别为 18 passed（linux_compat）、928 passed/19 skipped（clean clone）、58 passed/4 skipped（real fixture）、942 passed/5 skipped（acceptance）、46 passed/1 skipped（hourly perf），均对不上 84/177/178。
- 修复：为每个聚合计数附留存输出（或日志路径 + HEAD + 命令）并给出分套件明细；否则降级为“本轮未重测”，不要发布无明细的合并通过数。

### ETC-08 探针计时/速率/RSS 数值无原始输出 — medium · unverified_number

- 文件：`performance_redteam_hourly.json:123, 133, 155, 296, 312-314, 527, 540, 545, 565, 590-599`
- 涉及数值：D2 修复前 write_s 0.024132 / RSS 121.211 MB；O5 green 20.702 s、683.8 MB、194.0 MB；G1 open/decode/e2e 0.0851/0.0212/0.1063 s；修复后 RSS 43.887 / 121.16 / 134.785 MB、write_s 0.02513；O1 peaks_per_s 888034.31、spectra 1474.23 / 5602.17。
- 核查：`verification_log` 块（:5-13）只覆盖 pytest 46-pass 运行，不采集基准探针 stdout；探针条目只写了 runner，没有命令行、输出产物或重复中位数。
- 修复：每个对外引用的探针数值记录调用命令、fixture、缓存状态、重复次数与原始输出 JSON/stdout 位置；一次性手工观察值需标注，不得进入任何汇总速率。

### ETC-09 并发压力 480 次探针无产物 — medium · unverified_number

- 文件：`docs/DARWIN_BINARY_AUDIT.md:217-220, 310-311`
- 声明：16 进程 × 30 轮 = 480 次 ABF 提交；修复前 0 主/sidecar 错配；修复后 480 次尝试、30 次唯一提升、0 错配、0 意外异常、0 暂存/锁残留。
- 核查：树内没有对应命令、日志或机器可读探针产物，仅叙述性描述。
- 修复：把压力探针输出（赢家数、错配数、残留暂存/锁数）存为 `artifacts/verification/` JSON，附调用命令与 HEAD；否则把零失败措辞弱化为样本观察。

### ETC-10 本地绝对路径与 /tmp venv 泄漏 — high · leak

- `docs/LZF_CHANNEL_REDTEAM.md:3`：家目录绝对路径（`<home>/<workspace>/uniconvert-public`，完整串见对应文件）
- `docs/AUXILIARY_ABF_METADATA_REDTEAM.md:4`：同上绝对路径
- `docs/AUXILIARY_ABF_METADATA_REDTEAM.md:121`：复现块 `cd` 到该家目录绝对路径
- `docs/AUXILIARY_ABF_METADATA_REDTEAM.md:130`：`<tmp-venv>/bin/python`（本机 `/tmp` 下 venv 解释器绝对路径）
- 核查：在范围两份 JSON 未发现 `/home` 或 `/tmp` 绝对路径；manifest 的 `<repo-root>`、`<external-samples>` 占位符已脱敏。
- 修复：主目录路径替换为 `<repo-root>`；venv 解释器行改为 `python3` 或占位符 `.<venv>/bin/python`；发布前用既有路径卫生测试扫一遍 docs。

### ETC-11 快照时间与定稿时间混为一个 generated_at — low · inconsistency

- `integration_manifest.json:3`：`generated_at` 20:50:00，而其命名 HEAD `f8e40b6` 提交于 20:51:52——清单记录了一个在所述生成时刻尚不存在的提交。
- `INTEGRATION_MANIFEST.md:3`：生成时间 20:55，晚于配套 JSON 的 20:50:00，也晚于文件 mtime 20:53。
- `performance_redteam_hourly.json:3, 5-13`：`generated_at` 20:51:46（basis 标为证据文件 mtime），但文件 21:03 才定稿，`verification_log` 跨 21:02:57–21:03:21；mtime basis 已不再对应定稿时刻。
- 修复：拆成 `evidence_snapshot_at`（观察/mtime）与 `record_finalized_at`（末次写入）两个字段；MD 与 JSON 时间戳保持一致；字段时间不得早于其所引提交。

### ETC-12 共享工作区失败分诊未全部带入清单待办 — medium · stale_snapshot

- 文件：`integration_manifest.json:53-56, 87-90`；交叉：`docs/INTEGRATION_FAILURE_TRIAGE.md:77-86`、`.pytest_cache/v/cache/lastfailed`
- 声明：清单待办带入了 D4 原子输出失败，但分诊缓存观察到的两条 casefold registry 用例（`test_registry_ambiguous_acqdata_casefold_raises_format_error`、`test_registry_ambiguous_legacy_ms_casefold_raises_format_error`）未反映到 A1 待办。
- 核查：两条 registry 用例仍存在于 `tests/test_casefold_redteam.py:110, 122`。`lastfailed` 缓存约 37 条，部分节点 ID 在当前测试文件中已改名或不存在，属陈旧缓存，不能当当前失败清单引用。
- 修复：在静止树重跑两条 registry 用例与原子套件，结果记入清单待办；`lastfailed` 视为一次性缓存，未重跑不得引用其节点 ID。

### ETC-13 解释器版本标签漂移 — low · inconsistency

- 文件：`docs/DARWIN_BINARY_AUDIT.md:215`
- 声明：压力探针环境标 “Python 3.12”；其余在范围记录均为 3.12.11（`integration_manifest.json:15`、`performance_redteam_hourly.json:24`、`AUXILIARY_ABF_METADATA_REDTEAM.md:28`）。
- 修复：探针结果处记录完整解释器版本 `3.12.11`。

## 5. 已核验干净的项

1. **无未来时间**：在范围文件内没有晚于 21:05:39 +08:00 的时间戳；hourly JSON 草稿的 21:20 未来时间已替换为 `timestamp: null` + `evidence_recorded_at` / `timestamp_basis`（`performance_redteam_hourly.json:3, 503-505, 575-577`）。
2. **计划时间未冒充实测**：清单 Q1–Q5 队列项分别标注 `precondition` 与 `current_state`（`integration_manifest.json:391-426`）；hourly MD 明确说明早期阶段完成时刻无独立命令日志，不写未经证实的精确时间（`PERFORMANCE_REDTEAM_HOURLY.md:3`）。
3. **旧全量计数未复用为 HEAD 证据**：清单 scope 与 not_claimed 明确旧全量/干净克隆/扩展语料计数不是本轮 HEAD 测试证据（`integration_manifest.json:13, 429`；`INTEGRATION_MANIFEST.md:10, 96`）。
4. **修复前快照已显式标注**：SEC-06 的 `ci_security_audit.json` 与 `auxiliary_case_audit.json` 被标明为修复前采样、待刷新（`integration_manifest.json:151, 184`；`INTEGRATION_MANIFEST.md:33-34`）。
5. **JSON 占位符已脱敏**：在范围 JSON 使用 `<repo-root>` / `<external-samples>`，无绝对路径。
6. **provisional 与边界标注保留**：synthetic 写条目带 `provisional: true`；O4/O5 为观察项而非阻塞结论；未覆盖清单写明 green.D 本轮未解码、experimental writer 仅在 synthetic 上验证（`performance_redteam_hourly.json:494-500`）。

## 6. 待闭环事项

- 在静止树重跑 `test_atomic_output_redteam.py`、`test_casefold_redteam.py` 及两条 registry ambiguous 用例；凭新日志解决 ETC-05、ETC-12，再发布任何状态结论。
- 确认清单 perf 行 35+7 与 hourly 首轮 17+7 是否对应已归档的早期运行；补日志或移除被取代计数（ETC-06）。
- 扫描基线后出现新的未跟踪 `tests/test_explicit_profile_semantics_redteam.py`，需核对 `docs/LZF_CHANNEL_REDTEAM.md` 的测试文件映射是否仍准确。
- 共享工作区 986 passed / 7 failed / 9 skipped 快照未保留原始 traceback（lastfailed 缓存已被后续并发运行覆盖）；今后任何全量结论必须来自新的完整运行，不得引用该快照。
